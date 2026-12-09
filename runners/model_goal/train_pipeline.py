"""Multi-Stage Post-Training Orchestrator (TRL SFT/DPO + Prime-RL/Verifiers/Harbor + NeMo-RL + ModelOpt).

Eliminates Uplift Factory's two previous bottlenecks:
  1. Single-stage SFT-only search selecting by validation NLL, and
  2. 1 MB base64-chunked adapter transfer + mandatory local Ollama merge.

Instead, generates runnable, pinned, on-GPU stage artifacts and dispatches them
across Colab (`L4`/`G4`/`A100`/`H100`), Prime Compute, SSH multi-GPU, or dry-run.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from typing import Any


def render_stage1_sft_script(
    blueprint: dict[str, Any],
    dataset_path: str,
    output_dir: str,
    *,
    lora_rank: int = 64,
    lora_alpha: int = 128,
    learning_rate: float = 1.5e-4,
    epochs: int = 1,
) -> str:
    model_id = blueprint["selected_base_model"]["model_id"]
    precision = blueprint["selected_base_model"]["training_precision"]
    disable_thinking = blueprint["domain"] == "writing_humanization"
    return textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        \"\"\"Stage 1: HF TRL SFTTrainer + PEFT LoRA + On-GPU BF16 Merge.\"\"\"
        import json, os, torch
        from pathlib import Path
        from datasets import load_dataset
        from peft import LoraConfig
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        from trl import SFTConfig, SFTTrainer

        MODEL_ID = {model_id!r}
        DATASET_PATH = {dataset_path!r}
        OUT_DIR = Path({output_dir!r})
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        USE_QLORA = {precision == 'qlora_nf4'!r}
        DISABLE_THINKING = {disable_thinking!r}

        tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, trust_remote_code=False)
        if tokenizer.pad_token is None and tokenizer.eos_token is not None:
            tokenizer.pad_token = tokenizer.eos_token

        load_kwargs = {{"device_map": "auto", "torch_dtype": torch.bfloat16}}
        if USE_QLORA:
            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=torch.bfloat16,
            )
        model = AutoModelForCausalLM.from_pretrained(MODEL_ID, **load_kwargs)

        ds = load_dataset("json", data_files=DATASET_PATH, split="train")
        if DISABLE_THINKING:
            ds = ds.map(lambda r: {{"chat_template_kwargs": {{"enable_thinking": False}}}})

        peft_cfg = LoraConfig(
            r={lora_rank},
            lora_alpha={lora_alpha},
            lora_dropout=0.05,
            bias="none",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
            task_type="CAUSAL_LM",
        )
        args = SFTConfig(
            output_dir=str(OUT_DIR / "adapter"),
            per_device_train_batch_size=2,
            gradient_accumulation_steps=8,
            num_train_epochs={epochs},
            learning_rate={learning_rate},
            lr_scheduler_type="cosine",
            warmup_ratio=0.05,
            bf16=True,
            completion_only_loss=True,
            max_length=4096,
            logging_steps=10,
            save_strategy="no",
            report_to="none",
        )
        trainer = SFTTrainer(
            model=model,
            processing_class=tokenizer,
            train_dataset=ds,
            peft_config=peft_cfg,
            args=args,
        )
        trainer.train()
        merged = trainer.model.merge_and_unload()
        merged_dir = OUT_DIR / "merged_bf16"
        merged.save_pretrained(merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(merged_dir)
        (OUT_DIR / "stage1_summary.json").write_text(json.dumps({{
            "stage": "stage1_sft",
            "base_model": MODEL_ID,
            "merged_dir": str(merged_dir),
            "lora_rank": {lora_rank},
            "learning_rate": {learning_rate},
            "rows": len(ds),
        }}, indent=2))
        """
    )


def render_stage2_on_policy_dpo_script(
    blueprint: dict[str, Any],
    sft_merged_dir: str,
    dpo_pairs_jsonl: str,
    output_dir: str,
    *,
    lora_rank: int = 32,
    lora_alpha: int = 64,
    beta: float = 0.1,
    learning_rate: float = 5.0e-5,
) -> str:
    precision = blueprint["selected_base_model"]["training_precision"]
    return textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        \"\"\"Stage 2: On-Policy Contrastive DPO (HF TRL DPOTrainer) + On-GPU BF16 Merge.\"\"\"
        import json, torch
        from pathlib import Path
        from datasets import load_dataset
        from peft import LoraConfig
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        from trl import DPOConfig, DPOTrainer

        REF_MODEL_DIR = {sft_merged_dir!r}
        DPO_DATASET = {dpo_pairs_jsonl!r}
        OUT_DIR = Path({output_dir!r})
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        USE_QLORA = {precision == 'qlora_nf4'!r}

        tokenizer = AutoTokenizer.from_pretrained(REF_MODEL_DIR, trust_remote_code=False)
        if tokenizer.pad_token is None and tokenizer.eos_token is not None:
            tokenizer.pad_token = tokenizer.eos_token

        load_kwargs = {{"device_map": "auto", "torch_dtype": torch.bfloat16}}
        if USE_QLORA:
            load_kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=torch.bfloat16,
            )
        model = AutoModelForCausalLM.from_pretrained(REF_MODEL_DIR, **load_kwargs)
        ds = load_dataset("json", data_files=DPO_DATASET, split="train")

        peft_cfg = LoraConfig(
            r={lora_rank},
            lora_alpha={lora_alpha},
            lora_dropout=0.05,
            bias="none",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
            task_type="CAUSAL_LM",
        )
        dpo_args = DPOConfig(
            output_dir=str(OUT_DIR / "adapter"),
            beta={beta},
            per_device_train_batch_size=1,
            gradient_accumulation_steps=16,
            num_train_epochs=1,
            learning_rate={learning_rate},
            lr_scheduler_type="cosine",
            warmup_ratio=0.05,
            bf16=True,
            max_length=4096,
            logging_steps=10,
            save_strategy="no",
            report_to="none",
        )
        trainer = DPOTrainer(
            model=model,
            ref_model=None,  # PEFT implicit frozen reference weights from merged Stage-1 SFT
            args=dpo_args,
            train_dataset=ds,
            processing_class=tokenizer,
            peft_config=peft_cfg,
        )
        trainer.train()
        merged = trainer.model.merge_and_unload()
        merged_dir = OUT_DIR / "merged_bf16"
        merged.save_pretrained(merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(merged_dir)
        (OUT_DIR / "stage2_summary.json").write_text(json.dumps({{
            "stage": "stage2_on_policy_dpo",
            "ref_model": REF_MODEL_DIR,
            "merged_dir": str(merged_dir),
            "lora_rank": {lora_rank},
            "beta": {beta},
            "pairs": len(ds),
        }}, indent=2))
        """
    )


def render_stage3_prime_rl_and_nemo_configs(
    blueprint: dict[str, Any],
    checkpoint_dir: str,
    env_id: str,
    *,
    target_token_budget: int = 512,
    length_penalty_lambda: float = 0.35,
    max_steps: int = 400,
    ipo_eps: float = 0.3,
    algo: str = "grpo",
    opd_teacher_name: str | None = None,
    opd_teacher_base_url: str | None = None,
) -> dict[str, str]:
    """Emit Prime Intellect `prime-rl` (+ IPO + pass-rate length penalty + parity guards) TOML & NeMo-RL YAML."""
    optimizer = "muon" if blueprint["hardware"].get("bf16_supported", True) else "adamw"
    base_model_id = str((blueprint.get("selected_base_model") or {}).get("model_id") or checkpoint_dir)
    low_mid = base_model_id.lower()
    is_hybrid_recurrent = any(h in low_mid for h in ("qwen3.5", "qwen3.8", "nemotron", "mamba", "inkling"))
    is_text_only_vlm = any(h in low_mid for h in ("qwen3.5", "qwen3.8-flash-next", "nemotron-3.5-super"))
    is_gemma = "gemma" in low_mid

    algo_block = f'type = {json.dumps(algo)}\n'
    if algo == "opd" and opd_teacher_name and opd_teacher_base_url:
        algo_block += (
            "\n[orchestrator.train.algo.teacher]\n"
            f"name = {json.dumps(opd_teacher_name)}\n"
            f"base_url = {json.dumps(opd_teacher_base_url)}\n"
        )

    vllm_extra = []
    if is_hybrid_recurrent:
        vllm_extra.append('mamba_cache_dtype = "float32"')
    if "qwen" in low_mid:
        vllm_extra.append('tool_call_parser = "qwen3_coder"')
        vllm_extra.append('reasoning_parser = "qwen3"')
    vllm_extra_str = ("\n" + "\n".join(vllm_extra)) if vllm_extra else ""
    mm_block = (
        "\n[inference.vllm.limit_mm_per_prompt]\nimage = 0\nvideo = 0\n"
        if is_text_only_vlm
        else ""
    )
    renderer_name = "gemma2" if is_gemma else ("nemotron-3.5" if "nemotron" in low_mid else "qwen3")
    flatten_line = "flatten_system_role = true\n" if is_gemma else ""

    prime_rl_toml = textwrap.dedent(
        f"""\
        # Prime Intellect prime-rl + verifiers v1 + Harbor async RL with IPO mismatch mask & pass-rate length penalty
        max_steps = {max_steps}
        seq_len = 4096

        [model]
        name = {json.dumps(checkpoint_dir)}

        [model.lora]
        rank = 32
        alpha = 64

        [trainer]
        matmul_precision = "highest"

        [trainer.loss]
        type = "ipo"
        eps = {ipo_eps}

        [trainer.optim]
        type = {json.dumps(optimizer)}
        lr = 5e-5

        [orchestrator]
        batch_size = 64
        rollouts_per_example = 8
        max_staleness = 16

        [orchestrator.concurrency]
        max_inflight = 256
        rollout_timeout_sec = 3600

        [orchestrator.renderer]
        name = {json.dumps(renderer_name)}
        enable_thinking = {json.dumps(blueprint.get("domain") != "writing_humanization")}
        {flatten_line}
        [orchestrator.train]
        group_size = 8

        [orchestrator.train.algo]
        {algo_block.strip()}

        [orchestrator.train.algo.length_penalty]
        type = "linear"
        pass_rate_scaled = true
        num_output_tokens_weight = 0.01
        num_input_tokens_weight = 0.01
        num_turns_weight = 0.01

        [orchestrator.env]
        id = {json.dumps(env_id)}
        args = {{ target_token_budget = {target_token_budget}, length_penalty_lambda = {length_penalty_lambda}, held_out_detectors_forbidden = true }}

        [inference]
        enable_fp32_lm_head = true

        [inference.vllm]
        max_model_len = 8192
        enable_prefix_caching = true{vllm_extra_str}
        {mm_block}"""
    )

    nemo_rl_yaml = textwrap.dedent(
        f"""\
        # NVIDIA NeMo-RL + NeMo Gym GRPO/DAPO recipe with reasoning-token budget shaping
        policy:
          model_name: {checkpoint_dir}
          precision: bfloat16
          lora:
            enabled: true
            rank: 32
            alpha: 64
        grpo:
          num_prompts_per_step: 32
          num_generations_per_prompt: 8
          max_steps: {max_steps}
          clip_eps_low: 0.2
          clip_eps_high: 0.28
          kl_coef: 0.01
        reward:
          verifiers_env: {env_id}
          token_efficiency:
            enabled: true
            target_tokens: {target_token_budget}
            excess_token_penalty_lambda: {length_penalty_lambda}
          strict_held_out_firewall: true
        """
    )

    modelopt_py = textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        \"\"\"Stage 4: NVIDIA Model-Optimizer (modelopt) FP8/INT4 Export for High-Throughput vLLM/TRT-LLM.\"\"\"
        import argparse, torch
        from pathlib import Path
        from transformers import AutoModelForCausalLM, AutoTokenizer

        def main():
            p = argparse.ArgumentParser()
            p.add_argument("--checkpoint", default={checkpoint_dir!r})
            p.add_argument("--out", required=True)
            p.add_argument("--quant", default="fp8", choices=("fp8", "nvfp4", "int4_awq"))
            args = p.parse_args()
            import modelopt.torch.quantization as mtq
            from modelopt.torch.export import export_hf_checkpoint

            model = AutoModelForCausalLM.from_pretrained(args.checkpoint, torch_dtype=torch.bfloat16, device_map="auto")
            tokenizer = AutoTokenizer.from_pretrained(args.checkpoint)
            cfg = mtq.FP8_DEFAULT_CFG if args.quant == "fp8" else (mtq.NVFP4_DEFAULT_CFG if args.quant == "nvfp4" else mtq.INT4_AWQ_CFG)
            mtq.quantize(model, cfg)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            export_hf_checkpoint(model, export_dir=str(out))
            tokenizer.save_pretrained(out)
            print(f"Exported {{args.quant}} ModelOpt checkpoint -> {{out}}")

        if __name__ == "__main__":
            main()
        """
    )

    return {
        "prime_rl_grpo.toml": prime_rl_toml,
        "nemo_rl_grpo.yaml": nemo_rl_yaml,
        "modelopt_export.py": modelopt_py,
    }


def materialize_stage_bundle(
    blueprint: dict[str, Any],
    work_dir: Path,
    *,
    sft_jsonl: Path,
    dpo_jsonl: Path | None = None,
    env_id: str = "techtree/goal-verifier",
    target_token_budget: int = 512,
) -> dict[str, str]:
    """Write all executable multi-stage scripts & configs into `work_dir/stages/`."""
    stages_dir = work_dir / "stages"
    stages_dir.mkdir(parents=True, exist_ok=True)

    s1_path = stages_dir / "stage1_sft.py"
    s1_out = str(work_dir / "checkpoints" / "stage1_sft")
    s1_path.write_text(
        render_stage1_sft_script(blueprint, str(sft_jsonl), s1_out),
        encoding="utf-8",
    )

    s2_path = stages_dir / "stage2_dpo.py"
    s2_out = str(work_dir / "checkpoints" / "stage2_dpo")
    s2_path.write_text(
        render_stage2_on_policy_dpo_script(
            blueprint,
            f"{s1_out}/merged_bf16",
            str(dpo_jsonl or (work_dir / "data" / "dpo_train.jsonl")),
            s2_out,
        ),
        encoding="utf-8",
    )

    stage34 = render_stage3_prime_rl_and_nemo_configs(
        blueprint,
        f"{s2_out}/merged_bf16",
        env_id,
        target_token_budget=target_token_budget,
    )
    written: dict[str, str] = {
        "stage1_sft": str(s1_path),
        "stage2_dpo": str(s2_path),
    }
    for fname, content in stage34.items():
        path = stages_dir / fname
        path.write_text(content, encoding="utf-8")
        written[fname] = str(path)
    return written

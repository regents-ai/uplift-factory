"""Mandatory "Fit-a-Trainer" Preflight Gate (`runners/recipes/preflight_fit.py`).

Implements Lesson 2 from Prime Intellect's `recipes/data/rl/fake.toml`:
before launching expensive multi-hour Colab/cluster waves, verify at ~0 CU / <60s:
  1. `completion_only_loss` non-empty survival check (catches `dependabot` `SKILL.md > max_length`
     dropping 100% of examples with `ValueError: num_samples=0` BEFORE booting a GPU!).
  2. Worst-case `max_length` synthetic VRAM fit & `>= 10%` free VRAM headroom for uneven MoE routing.
  3. Honest recipe promotion status (`untested` -> `fit_only`; never `tested` without real data!).
"""

from __future__ import annotations

import textwrap
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PreflightFitReport:
    passed: bool
    recommended_status: str  # "fit_only" if passed else "failed_preflight"
    max_length: int
    total_examples: int
    surviving_examples: int
    dropped_examples: int
    longest_prompt_tokens: int
    estimated_peak_gib: float
    gpu_vram_gib: float
    free_headroom_fraction: float
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _approx_tokens(text: str) -> int:
    # Conservative 3.4 chars/token estimate for code/markdown/JSON prompts when no HF tokenizer is passed.
    return max(1, int(len(text or "") / 3.4) + 8)


def check_completion_only_survival(
    examples: list[dict[str, Any]],
    *,
    max_length: int,
    token_len_fn: Any | None = None,
    min_survival_rate: float = 0.90,
) -> dict[str, Any]:
    """Verify examples survive `completion_only_loss=True` truncation at `max_length`."""
    if not examples:
        return {
            "passed": False,
            "total": 0,
            "surviving": 0,
            "dropped": 0,
            "longest_prompt_tokens": 0,
            "error": "Empty training dataset passed to preflight check.",
        }
    counter = token_len_fn or _approx_tokens
    surviving = 0
    longest_prompt = 0
    for ex in examples:
        prompt_txt = ex.get("prompt", "")
        if isinstance(prompt_txt, list):
            prompt_txt = "\n".join(str(m.get("content", "")) for m in prompt_txt)
        comp_txt = ex.get("completion", "")
        if isinstance(comp_txt, list):
            comp_txt = "\n".join(str(m.get("content", "")) for m in comp_txt)
        p_len = int(counter(str(prompt_txt)))
        c_len = max(1, int(counter(str(comp_txt))))
        longest_prompt = max(longest_prompt, p_len)
        # If prompt alone reaches/exceeds max_length, completion tokens get masked out -> example dropped!
        if p_len + 1 < max_length and (p_len + min(c_len, 4)) <= max_length:
            surviving += 1

    total = len(examples)
    dropped = total - surviving
    rate = surviving / total
    err = ""
    if surviving == 0:
        err = (
            f"ALL {total}/{total} examples would be dropped under completion_only_loss=True at max_length={max_length} "
            f"(longest prompt ~{longest_prompt} tokens). Raise max_length >= {longest_prompt + 256}!"
        )
    elif rate < min_survival_rate:
        err = (
            f"Only {surviving}/{total} ({rate:.1%}) examples survive completion_only_loss at max_length={max_length} "
            f"(< {min_survival_rate:.0%} floor; longest prompt ~{longest_prompt} tokens)."
        )
    return {
        "passed": err == "",
        "total": total,
        "surviving": surviving,
        "dropped": dropped,
        "survival_rate": round(rate, 4),
        "longest_prompt_tokens": longest_prompt,
        "error": err,
    }


def estimate_vram_fit(
    *,
    params_billions: float,
    quantization: str,
    max_length: int,
    batch_size: int,
    gpu_vram_gib: float,
    gradient_checkpointing: bool = True,
    is_moe: bool = False,
    min_free_fraction: float = 0.10,
) -> dict[str, Any]:
    """Conservative analytical VRAM check enforcing Prime Intellect's >=10% MoE routing headroom rule."""
    q = quantization.lower()
    if "4bit" in q or "nf4" in q or "qlora" in q:
        weight_bytes_per_param = 0.65
    elif "fp8" in q:
        weight_bytes_per_param = 1.15
    else:
        weight_bytes_per_param = 2.05  # BF16

    weights_gib = params_billions * weight_bytes_per_param
    # LoRA adapters + FP32 master optimizer states (~3% of params in FP32 x 3 buffers)
    lora_opt_gib = max(0.8, params_billions * 0.18)
    act_scale = 0.00055 if gradient_checkpointing else 0.0022
    activations_gib = batch_size * max_length * act_scale * (1.25 if is_moe else 1.0)
    cuda_overhead_gib = 1.6
    peak_gib = round(weights_gib + lora_opt_gib + activations_gib + cuda_overhead_gib, 2)
    free_frac = round((gpu_vram_gib - peak_gib) / max(1.0, gpu_vram_gib), 4)
    passed = free_frac >= min_free_fraction
    return {
        "passed": passed,
        "estimated_peak_gib": peak_gib,
        "gpu_vram_gib": gpu_vram_gib,
        "free_headroom_fraction": free_frac,
        "min_free_fraction": min_free_fraction,
        "error": (
            ""
            if passed
            else (
                f"Estimated peak VRAM {peak_gib:.2f} GiB leaves only {free_frac:.1%} headroom on {gpu_vram_gib:.1f} GiB GPU "
                f"(required >= {min_free_fraction:.0%}; lower batch_size/max_length or switch to qlora_nf4/larger GPU)."
            )
        ),
    }


_GPU_VRAM_MAP = {
    "T4": 15.0,
    "L4": 22.4,
    "A100": 40.0,
    "A100_40GB": 40.0,
    "A100_80GB": 80.0,
    "H100": 80.0,
    "G4": 96.0,
    "G4_96GB": 96.0,
    "H200": 141.0,
    "B200": 180.0,
    "B300": 262.0,
}


def run_preflight_fit(
    composed_recipe: dict[str, Any],
    *,
    sample_examples: list[dict[str, Any]] | None = None,
    params_billions: float = 9.0,
    gpu_tier: str | None = None,
    token_len_fn: Any | None = None,
) -> PreflightFitReport:
    """Run local zero-CU preflight fit checks on a composed 3-layer recipe before booting GPUs."""
    t_cfg = composed_recipe.get("trainer") or {}
    t_model = t_cfg.get("model") or {}
    d_cfg = composed_recipe.get("data") or {}
    dep = composed_recipe.get("deployment") or {}
    meta = composed_recipe.get("meta") or {}

    max_length = int(t_model.get("max_length") or composed_recipe.get("seq_len") or 2048)
    min_req_len = int(d_cfg.get("min_required_max_length") or 0)
    quant = str(t_model.get("quantization") or "bf16_lora")
    bsz = int(t_model.get("per_device_train_batch_size") or 1)
    gc_on = bool(t_model.get("gradient_checkpointing", True))
    is_moe = "moe" in str(meta.get("architecture") or "").lower() or "moe" in str(meta.get("params") or "").lower()
    min_free = float(d_cfg.get("min_free_vram_fraction", 0.10))

    raw_gpu = (gpu_tier or str(dep.get("gpu") or "L4")).upper().split()[0]
    gpu_vram = _GPU_VRAM_MAP.get(raw_gpu, 22.4)
    # Multi-GPU / multi-node sharding divides weight VRAM across trainer GPUs
    num_train_gpus = int(dep.get("num_train_gpus") or (int(dep.get("num_train_nodes", 1)) * 8 if dep.get("type") == "multi_node" else 1))
    eff_params = params_billions / max(1, num_train_gpus)

    errors: list[str] = []
    warnings: list[str] = []

    if min_req_len > 0 and max_length < min_req_len:
        errors.append(
            f"Data overlay requires min_required_max_length={min_req_len}, but compute overlay sets max_length={max_length}."
        )

    total = surviving = dropped = longest = 0
    if sample_examples is not None:
        surv = check_completion_only_survival(
            sample_examples,
            max_length=max_length,
            token_len_fn=token_len_fn,
        )
        total = surv["total"]
        surviving = surv["surviving"]
        dropped = surv["dropped"]
        longest = surv["longest_prompt_tokens"]
        if not surv["passed"]:
            errors.append(surv["error"])

    vram = estimate_vram_fit(
        params_billions=eff_params,
        quantization=quant,
        max_length=max_length,
        batch_size=bsz,
        gpu_vram_gib=gpu_vram,
        gradient_checkpointing=gc_on,
        is_moe=is_moe,
        min_free_fraction=min_free,
    )
    if not vram["passed"]:
        errors.append(vram["error"])
    elif vram["free_headroom_fraction"] < 0.15:
        warnings.append(
            f"Tight VRAM headroom ({vram['free_headroom_fraction']:.1%}); verify peak allocated memory with fake.toml before full run."
        )

    passed = len(errors) == 0
    return PreflightFitReport(
        passed=passed,
        recommended_status="fit_only" if passed else "failed_preflight",
        max_length=max_length,
        total_examples=total,
        surviving_examples=surviving,
        dropped_examples=dropped,
        longest_prompt_tokens=longest,
        estimated_peak_gib=vram["estimated_peak_gib"],
        gpu_vram_gib=gpu_vram,
        free_headroom_fraction=vram["free_headroom_fraction"],
        errors=errors,
        warnings=warnings,
    )


def build_remote_fake_fit_driver(
    *,
    model_id: str,
    max_length: int,
    batch_size: int = 1,
    quantization: str = "qlora_nf4",
    min_free_fraction: float = 0.10,
) -> str:
    """Emit a 60-second GPU synthetic max_length fit probe (analogous to PI's `recipes/data/rl/fake.toml`)."""
    use_4bit = any(k in quantization.lower() for k in ("4bit", "nf4", "qlora"))
    return textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        \"\"\"60-second GPU Fit-a-Trainer Preflight (`fake.toml` equivalent).\"\"\"
        import json, time, torch
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import AutoModelForCausalLM, BitsAndBytesConfig

        MODEL_ID = {model_id!r}
        MAX_LEN = {int(max_length)}
        BSZ = {int(batch_size)}
        USE_4BIT = {bool(use_4bit)!r}
        MIN_FREE = {float(min_free_fraction)}

        torch.cuda.reset_peak_memory_stats()
        total_gib = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
        kw = {{"device_map": "auto", "dtype": torch.bfloat16}}
        if USE_4BIT:
            kw["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16,
            )
        m = AutoModelForCausalLM.from_pretrained(MODEL_ID, **kw)
        m.config.use_cache = False
        if USE_4BIT:
            m = prepare_model_for_kbit_training(m, use_gradient_checkpointing=True)
        else:
            m.gradient_checkpointing_enable(gradient_checkpointing_kwargs={{"use_reentrant": False}})
        m = get_peft_model(m, LoraConfig(r=16, lora_alpha=32, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"))
        opt = torch.optim.AdamW(m.parameters(), lr=1e-5)

        t0 = time.monotonic()
        for step in range(2):
            x = torch.randint(1, 1000, (BSZ, MAX_LEN), device="cuda")
            out = m(input_ids=x, labels=x)
            out.loss.backward()
            opt.step()
            opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize()
        dt = max(1e-6, time.monotonic() - t0)
        alloc_gib = torch.cuda.max_memory_allocated() / (1024 ** 3)
        resv_gib = torch.cuda.max_memory_reserved() / (1024 ** 3)
        free_frac = (total_gib - alloc_gib) / max(1e-6, total_gib)
        res = {{
            "ok": free_frac >= MIN_FREE,
            "status": "fit_only" if free_frac >= MIN_FREE else "failed_preflight",
            "gpu": torch.cuda.get_device_name(0),
            "total_vram_gib": round(total_gib, 2),
            "peak_allocated_gib": round(alloc_gib, 2),
            "peak_reserved_gib": round(resv_gib, 2),
            "free_headroom_fraction": round(free_frac, 4),
            "tok_per_sec": round((2 * BSZ * MAX_LEN) / dt, 1),
        }}
        print(json.dumps(res, indent=2), flush=True)
        raise SystemExit(0 if res["ok"] else 2)
        """
    )

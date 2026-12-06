"""Trusted code submitted to the one already reserved runtime. Customer rows are data."""

import gc
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def projection_targets(model_type, family):
    if family == "attention_lora":
        return ["q_proj", "v_proj"]
    attention = ["q_proj", "k_proj", "v_proj", "o_proj"]
    # For the pinned MoE, listing an expert projection suffix would make PEFT
    # wrap the fused expert parameter bank. Attention stays bounded and trainable.
    if model_type == "qwen3_moe":
        return attention
    # On dense and hybrid architectures, omit fused state-space projections.
    return attention + ["up_proj", "down_proj", "gate_proj"]


# The controller prepends FACTORY_MODEL_INPUT as one literal data assignment.
def train(payload, device="cuda"):
    from datasets import Dataset
    from huggingface_hub import snapshot_download
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig
    from trl import SFTConfig, SFTTrainer

    torch.manual_seed(42)
    source = payload["source"]
    folder = Path(
        snapshot_download(
            source["repository"],
            revision=source["revision"],
            allow_patterns=list(source["files"]),
        )
    )
    for name, expected in source["files"].items():
        with (folder / name).open("rb") as inp:
            if "sha256:" + hashlib.file_digest(inp, "sha256").hexdigest() != expected:
                raise ValueError(
                    "The remote base weights differ from the measured starting model"
                )
    tokenizer = AutoTokenizer.from_pretrained(folder, trust_remote_code=False)
    if tokenizer.pad_token is None and tokenizer.eos_token is not None:
        tokenizer.pad_token = tokenizer.eos_token
    use_bf16 = device == "cuda" and torch.cuda.get_device_capability(0)[0] >= 8
    dtype = torch.bfloat16 if use_bf16 else (torch.float16 if device == "cuda" else torch.float32)
    model = AutoModelForCausalLM.from_pretrained(
        folder,
        trust_remote_code=False,
        dtype=dtype,
        low_cpu_mem_usage=True,
    ).to(device)
    rows = payload["rows"]
    if len(rows) < 2:
        raise ValueError("Training needs separate fit and validation rows")
    # Fixed work-only validation subset on every round, even across named runtimes.
    rows = sorted(
        rows,
        key=lambda row: hashlib.sha256(
            json.dumps(row, sort_keys=True).encode()
        ).digest(),
    )
    n_val = max(1, len(rows) // 5)
    seq_len = int(payload.get("seq_len", 1024))

    def tokens(row):
        if tokenizer.chat_template:
            try:
                prefix = tokenizer.apply_chat_template(
                    row["prompt"],
                    add_generation_prompt=True,
                    tokenize=False,
                    enable_thinking=False,
                )
            except TypeError:
                prefix = tokenizer.apply_chat_template(
                    row["prompt"],
                    add_generation_prompt=True,
                    tokenize=False,
                )
        else:
            prefix = row["prompt"][0]["content"] + "\n"
        question = tokenizer.encode(prefix, add_special_tokens=False)
        answer_text = row["completion"][0]["content"]
        answer = tokenizer.encode(answer_text, add_special_tokens=False)
        if tokenizer.eos_token_id is not None:
            answer.append(tokenizer.eos_token_id)
        if not answer or len(question) + len(answer) > seq_len:
            raise ValueError("A model example does not fit the agreed context")
        ids = torch.tensor([question + answer], device=device)
        labels = ids.clone()
        labels[:, : len(question)] = -100
        return {"input_ids": ids, "labels": labels}

    val_rows = rows[:n_val]
    fit_rows = rows[n_val:]
    validation = [tokens(r) for r in val_rows]
    # Validate all fit rows fit seq_len before starting training.
    _ = [tokens(r) for r in fit_rows]

    def validation_losses(m):
        m.eval()
        with torch.no_grad():
            return [m(**r).loss.item() for r in validation]

    original_losses = validation_losses(model)
    baseline_loss = sum(original_losses) / len(original_losses)

    targets = projection_targets(model.config.model_type, payload["family"])
    lora_rank = int(payload.get("lora_rank", 16))
    lora_alpha = int(payload.get("lora_alpha", lora_rank * 2))
    lora_dropout = float(payload.get("lora_dropout", 0.0))
    peft_config = LoraConfig(
        r=lora_rank,
        lora_alpha=lora_alpha,
        lora_dropout=lora_dropout,
        bias="none",
        target_modules=targets,
        task_type="CAUSAL_LM",
        revision=source["revision"],
    )

    rate = float(payload["learning_rate"])
    passes = max(1, int(payload.get("passes", 1)))
    grad_accum = int(payload.get("gradient_accumulation_steps", min(4, max(1, len(fit_rows)))))
    grad_accum = max(1, min(grad_accum, len(fit_rows)))
    lr_scheduler_type = str(payload.get("lr_scheduler_type", "cosine"))
    warmup_ratio = float(payload.get("warmup_ratio", 0.1 if lr_scheduler_type != "constant" else 0.0))
    max_grad_norm = float(payload.get("max_grad_norm", 1.0))
    weight_decay = float(payload.get("weight_decay", 0.01))

    chat_kwargs = {"enable_thinking": False} if tokenizer.chat_template else {}
    train_records = []
    used_teacher_completions = False
    for r in fit_rows:
        comp = r.get("teacher_completion") or r["completion"]
        if r.get("teacher_completion"):
            used_teacher_completions = True
        if isinstance(comp, str):
            comp = [{"role": "assistant", "content": comp}]
        rec = {
            "prompt": r["prompt"],
            "completion": comp,
        }
        if chat_kwargs:
            rec["chat_template_kwargs"] = chat_kwargs
        train_records.append(rec)
    train_dataset = Dataset.from_list(train_records)

    teacher_model_id = payload.get("teacher_model")
    distillation_mode = "none"
    with tempfile.TemporaryDirectory(prefix="uf-trl-") as trainer_out:
        started = time.monotonic()
        if teacher_model_id:
            from trl import DistillationConfig, DistillationTrainer

            distillation_mode = "trl_distillation_trainer"
            distill_args = DistillationConfig(
                output_dir=trainer_out,
                per_device_train_batch_size=1,
                gradient_accumulation_steps=grad_accum,
                num_train_epochs=passes,
                learning_rate=rate,
                lr_scheduler_type=lr_scheduler_type,
                warmup_steps=warmup_ratio if warmup_ratio > 0 else 0,
                weight_decay=weight_decay,
                max_grad_norm=max_grad_norm,
                max_length=seq_len,
                bf16=use_bf16,
                fp16=False,
                seed=42,
                logging_steps=1,
                save_strategy="no",
                report_to="none",
            )
            trainer = DistillationTrainer(
                model=model,
                teacher_model=teacher_model_id,
                args=distill_args,
                train_dataset=train_dataset,
                processing_class=tokenizer,
                peft_config=peft_config,
            )
        else:
            if used_teacher_completions:
                distillation_mode = "teacher_completion_sft"
            sft_args = SFTConfig(
                output_dir=trainer_out,
                per_device_train_batch_size=1,
                gradient_accumulation_steps=grad_accum,
                num_train_epochs=passes,
                learning_rate=rate,
                lr_scheduler_type=lr_scheduler_type,
                warmup_steps=warmup_ratio if warmup_ratio > 0 else 0,
                weight_decay=weight_decay,
                adam_beta1=0.9,
                adam_beta2=0.999,
                max_grad_norm=max_grad_norm,
                max_length=seq_len,
                completion_only_loss=True,
                bf16=use_bf16,
                fp16=False,
                seed=42,
                logging_steps=1,
                save_strategy="no",
                report_to="none",
            )
            trainer = SFTTrainer(
                model=model,
                processing_class=tokenizer,
                train_dataset=train_dataset,
                peft_config=peft_config,
                args=sft_args,
            )

        trainer.train()
        train_seconds = time.monotonic() - started

    losses = [
        {"step": entry["step"], "loss": round(float(entry["loss"]), 6)}
        for entry in trainer.state.log_history
        if "loss" in entry and math.isfinite(float(entry["loss"]))
    ]
    if not losses:
        raise ValueError("TRL trainer recorded no finite training losses")

    measured_losses = validation_losses(trainer.model)
    trained_loss = sum(measured_losses) / len(measured_losses)
    if not math.isfinite(trained_loss):
        raise ValueError("Nonfinite validation loss")

    output = Path(".uplift-model-round")
    trainer.model.save_pretrained(output, safe_serialization=True)
    # Restore repository name in adapter_config.json instead of any local cache path.
    cfg_path = output / "adapter_config.json"
    cfg_data = json.loads(cfg_path.read_text())
    cfg_data["base_model_name_or_path"] = source["repository"]
    cfg_data["revision"] = source["revision"]
    cfg_path.write_text(json.dumps(cfg_data, indent=2) + "\n")

    files = {}
    for name in ("adapter_config.json", "adapter_model.safetensors"):
        with (output / name).open("rb") as inp:
            files[name] = [
                (output / name).stat().st_size,
                hashlib.file_digest(inp, "sha256").hexdigest(),
            ]

    chip_name = torch.cuda.get_device_name() if device == "cuda" else "CPU"
    mem_gib = round(
        (
            torch.cuda.get_device_properties(0).total_memory
            if device == "cuda"
            else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        )
        / 2**30,
        1,
    )
    global_step = int(trainer.state.global_step)
    del trainer, model, validation, train_dataset
    gc.collect()
    if device == "cuda":
        torch.cuda.empty_cache()

    return {
        "validation_nll": trained_loss,
        "validation_losses": measured_losses,
        "base_validation_losses": original_losses,
        "target_modules": targets,
        "lora_rank": lora_rank,
        "lora_alpha": lora_alpha,
        "lora_dropout": lora_dropout,
        "lr_scheduler_type": lr_scheduler_type,
        "warmup_ratio": warmup_ratio,
        "gradient_accumulation_steps": grad_accum,
        "max_grad_norm": max_grad_norm,
        "distillation": distillation_mode,
        "base_nll": baseline_loss,
        "validation_cases": n_val,
        "training_cases": len(fit_rows),
        "steps": global_step,
        "learning_rate": rate,
        "losses": [{"loss": losses[0]["loss"]}, {"loss": losses[-1]["loss"]}] if len(losses) >= 2 else losses,
        "loss_history": losses,
        "train_seconds": round(train_seconds, 3),
        "files": files,
        "versions": {k: version(k) for k in ("torch", "transformers", "peft", "trl", "accelerate")},
        "machine": {
            "device": device,
            "chip": chip_name,
            "memory_gib": mem_gib,
        },
    }


if "FACTORY_MODEL_INPUT" in globals():
    pins = {
        "transformers": "5.26.0",
        "peft": "0.22.0",
        "trl": "1.19.0",
        "accelerate": "1.16.0",
    }
    try:
        ready = all(version(name) == pin for name, pin in pins.items())
    except PackageNotFoundError:
        ready = False
    if not ready:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                *(f"{n}=={v}" for n, v in pins.items()),
            ],
            check=True,
        )
    print("FACTORY_MODEL_RESULT " + json.dumps(train(FACTORY_MODEL_INPUT)))  # noqa: F821 (controller-supplied literal)

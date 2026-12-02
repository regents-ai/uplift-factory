"""Trusted code submitted to the one already reserved runtime. Customer rows are data."""

import hashlib
import json
import math
import os
import subprocess
import sys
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
    from huggingface_hub import snapshot_download
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model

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
    model = AutoModelForCausalLM.from_pretrained(
        folder,
        trust_remote_code=False,
        dtype=torch.bfloat16 if device == "cuda" else torch.float32,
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

    def tokens(row):
        if tokenizer.chat_template:
            prefix = tokenizer.apply_chat_template(
                row["prompt"],
                add_generation_prompt=True,
                tokenize=False,
                enable_thinking=False,
            )
        else:
            prefix = row["prompt"][0]["content"] + "\n"
        question = tokenizer.encode(prefix, add_special_tokens=False)
        answer = tokenizer.encode(
            row["completion"][0]["content"], add_special_tokens=False
        )
        if tokenizer.eos_token_id is not None:
            answer.append(tokenizer.eos_token_id)
        if not answer or len(question) + len(answer) > 1024:
            raise ValueError("A model example does not fit the agreed context")
        ids = torch.tensor([question + answer], device=device)
        labels = ids.clone()
        labels[:, : len(question)] = -100
        return {"input_ids": ids, "labels": labels}

    validation = [tokens(r) for r in rows[:n_val]]
    fitting = [tokens(r) for r in rows[n_val:]]

    def validation_losses(model):
        model.eval()
        with torch.no_grad():
            return [model(**r).loss.item() for r in validation]

    original_losses = validation_losses(model)
    baseline_loss = sum(original_losses) / len(original_losses)
    targets = projection_targets(model.config.model_type, payload["family"])
    config = LoraConfig(
        r=8,
        lora_alpha=16,
        lora_dropout=0.0,
        bias="none",
        target_modules=targets,
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, config)
    model.train()
    # Train one additional complete pass in each trial, restarting from the same base.
    rate = payload["learning_rate"]
    optimizer = torch.optim.AdamW(
        (p for p in model.parameters() if p.requires_grad), lr=rate
    )
    started = time.monotonic()
    losses = []
    for _ in range(payload["passes"]):
        for row in fitting:
            optimizer.zero_grad()
            loss = model(**row).loss
            if not math.isfinite(loss.item()):
                raise ValueError("Nonfinite training loss")
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
    measured_losses = validation_losses(model)
    trained_loss = sum(measured_losses) / len(measured_losses)
    output = Path(".uplift-model-round")
    model.save_pretrained(output, safe_serialization=True)
    files = {}
    for name in ("adapter_config.json", "adapter_model.safetensors"):
        with (output / name).open("rb") as inp:
            files[name] = [
                (output / name).stat().st_size,
                hashlib.file_digest(inp, "sha256").hexdigest(),
            ]
    return {
        "validation_nll": trained_loss,
        "validation_losses": measured_losses,
        "base_validation_losses": original_losses,
        "target_modules": targets,
        "base_nll": baseline_loss,
        "validation_cases": n_val,
        "training_cases": len(fitting),
        "steps": len(losses),
        "learning_rate": rate,
        "losses": [{"loss": losses[0]}, {"loss": losses[-1]}],
        "train_seconds": time.monotonic() - started,
        "files": files,
        "versions": {k: version(k) for k in ("torch", "transformers", "peft")},
        "machine": {
            "device": device,
            "chip": torch.cuda.get_device_name() if device == "cuda" else "CPU",
            "memory_gib": round(
                (
                    torch.cuda.get_device_properties(0).total_memory
                    if device == "cuda"
                    else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
                )
                / 2**30,
                1,
            ),
        },
    }


if "FACTORY_MODEL_INPUT" in globals():
    pins = {"transformers": "5.24.1", "peft": "0.22.0", "accelerate": "1.16.0"}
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

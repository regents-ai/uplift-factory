"""Train real LoRA candidates via TRL 1.19.0 SFTTrainer / DistillationTrainer and retain the best validation loss on training-only data."""

import base64
import hashlib
import json
import math
import shutil
from pathlib import Path
from train_prime_rl import files_digest, serve_merged_adapter

DRIVER = Path(__file__).with_name("managed_model_remote.py")
FILES = ("adapter_config.json", "adapter_model.safetensors")


def prepare(spec):
    # No trained incumbent exists until the first actual LoRA checkpoint. Every
    # candidate is also compared to the untouched base on the same validation rows.
    return {"candidate": None, "score": None, "metric": "negative_validation_nll"}


def last_result(output, marker):
    for line in reversed(output.splitlines()):
        if line.startswith(marker):
            return line[len(marker) :]
    raise ValueError("The training runtime returned no complete result")


def _trial_hyperparams(spec, trial):
    """Select configurable LoRA rank, grad accumulation, and cosine warmup schedule per search trial."""
    attempt = int(trial.get("family_attempt", 1))
    variant = str(trial.get("variant", ""))
    default_rank = int(spec.get("lora_rank", 16 if attempt % 2 == 1 else 8))
    lora_alpha = int(spec.get("lora_alpha", default_rank * 2))
    schedule = str(spec.get("lr_scheduler_type", "cosine"))
    warmup_ratio = float(spec.get("warmup_ratio", 0.1 if schedule != "constant" else 0.0))
    grad_accum = int(spec.get("gradient_accumulation_steps", 4))
    passes = int(spec.get("passes", 1 + attempt))
    lr = float(spec["learning_rate"]) * (0.5 if variant.endswith("half_rate") else 1.0)
    return {
        "passes": passes,
        "learning_rate": lr,
        "lora_rank": default_rank,
        "lora_alpha": lora_alpha,
        "lr_scheduler_type": schedule,
        "warmup_ratio": warmup_ratio,
        "gradient_accumulation_steps": grad_accum,
        "max_grad_norm": float(spec.get("max_grad_norm", 1.0)),
        "seq_len": int(spec.get("seq_len", 1024)),
        "teacher_model": spec.get("teacher_model"),
    }


def run_round(spec, best, number, execute, trial):
    rows = [json.loads(line) for line in Path(spec["rows"]).read_text().splitlines() if line.strip()]
    hparams = _trial_hyperparams(spec, trial)
    payload = {
        "source": spec["source"],
        "rows": rows,
        "family": trial["family"],
        "round": number,
        **hparams,
    }
    # Only the plan's training rows and the frozen, verified source manifest are sent.
    response = execute(
        "FACTORY_MODEL_INPUT = " + repr(payload) + "\n" + DRIVER.read_text()
    )
    info = json.loads(last_result(response, "FACTORY_MODEL_RESULT "))
    score = -float(info["validation_nll"])
    if not math.isfinite(score):
        raise ValueError("Invalid model validation loss")
    candidate = best
    if best is None or score > -best["validation_nll"]:
        folder = Path(f".model-round-{number}")
        folder.mkdir(exist_ok=True)
        for filename in FILES:
            size, expected = info["files"][filename]
            if type(size) is not int or not 0 < size <= 2**30:
                raise ValueError("Invalid adapter size")
            dest = folder / filename
            with dest.open("wb") as stream:
                for offset in range(0, size, 1024 * 1024):
                    code = f"""# FACTORY_MODEL_CHUNK
import base64
from pathlib import Path
with (Path('.uplift-model-round') / {filename!r}).open('rb') as data:
    data.seek({offset})
    print('FACTORY_MODEL_BYTES ' + base64.b64encode(data.read(1048576)).decode())
"""
                    chunk = base64.b64decode(
                        last_result(execute(code), "FACTORY_MODEL_BYTES "),
                        validate=True,
                    )
                    if len(chunk) != min(1024 * 1024, size - offset):
                        raise ValueError("Incomplete model transfer")
                    stream.write(chunk)
            with dest.open("rb") as inp:
                if hashlib.file_digest(inp, "sha256").hexdigest() != expected:
                    raise ValueError("The transferred adapter failed verification")
        candidate = dict(info, round=number)
    return {
        "candidate": candidate,
        "proposal": {
            "source_weights": spec["source"],
            "variant": trial["variant"],
            "fit_rows_sha256": hashlib.sha256(
                Path(spec["rows"]).read_bytes()
            ).hexdigest(),
            "passes": payload["passes"],
            "lora_rank": info.get("lora_rank", hparams["lora_rank"]),
            "lora_alpha": info.get("lora_alpha", hparams["lora_alpha"]),
            "lr_scheduler_type": info.get("lr_scheduler_type", hparams["lr_scheduler_type"]),
            "warmup_ratio": info.get("warmup_ratio", hparams["warmup_ratio"]),
            "gradient_accumulation_steps": info.get("gradient_accumulation_steps", hparams["gradient_accumulation_steps"]),
            "target_modules": info["target_modules"],
            "learning_rate": payload["learning_rate"],
            "measurement": info,
        },
        "score": score,
        "observations": [
            {
                "nll": info["validation_nll"],
                "base_nll": info["base_nll"],
                "validation_cases": info["validation_cases"],
                "training_cases": info["training_cases"],
            }
        ],
    }


def export(spec, best, directory):
    from time import monotonic

    if not best:
        raise ValueError("No complete model checkpoint was available")
    folder = directory / "adapter"
    shutil.copytree(
        directory / f".model-round-{best['round']}", folder, dirs_exist_ok=True
    )
    started = monotonic()
    served = serve_merged_adapter(
        Path(spec["model_training_runner"]),
        folder,
        spec["source"]["repository"],
        json.dumps(spec["source"]),
        spec["model"],
        spec["ollama"],
    )
    serve_seconds = monotonic() - started
    grad_accum = int(best.get("gradient_accumulation_steps", 1))
    return {
        "backend": "managed_colab_trl",
        "mode": "sft",
        "inference_prompt_mode": "no_skill",
        "versions": best["versions"],
        "machine": best["machine"],
        "weights": served["weights"],
        "lora": {
            "rank": best.get("lora_rank", 16),
            "alpha": best.get("lora_alpha", 32),
            "dropout": best.get("lora_dropout", 0.0),
            "target_modules": best.get("target_modules", "all-linear"),
        },
        "optimizer": {
            "name": "AdamW",
            "learning_rate": best["learning_rate"],
            "schedule": best.get("lr_scheduler_type", "cosine"),
            "warmup_ratio": best.get("warmup_ratio", 0.1),
            "max_grad_norm": best.get("max_grad_norm", 1.0),
        },
        "distillation": best.get("distillation", "none"),
        "steps": best["steps"],
        "batch_size": grad_accum,
        "seq_len": int(spec.get("seq_len", 1024)),
        "cases": best["training_cases"],
        "rows": best["steps"] * grad_accum,
        "passes": (best["steps"] * grad_accum) / best["training_cases"],
        "losses": best["losses"],
        "seconds": {
            "train": best["train_seconds"],
            "serve": serve_seconds,
            "total": best["train_seconds"] + serve_seconds,
        },
        "adapter": {"folder": "adapter", "files": files_digest(folder)},
        "served": served["served"],
    }

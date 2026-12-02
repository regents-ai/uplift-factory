"""Train real LoRA candidates and retain the best validation loss on training-only data."""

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


def run_round(spec, best, number, execute, trial):
    rows = [json.loads(line) for line in Path(spec["rows"]).read_text().splitlines()]
    payload = {
        "source": spec["source"],
        "rows": rows,
        "family": trial["family"],
        "round": number,
        "passes": 1 + (trial["family_attempt"] - 1) // 2,
        "learning_rate": spec["learning_rate"]
        * (0.5 if trial["variant"].endswith("half_rate") else 1),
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
    return {
        "backend": "managed_colab_peft",
        "mode": "sft",
        "inference_prompt_mode": "no_skill",
        "versions": best["versions"],
        "machine": best["machine"],
        "weights": served["weights"],
        "lora": {
            "rank": 8,
            "alpha": 16,
            "dropout": 0.0,
            "target_modules": best.get("target_modules", "all-linear"),
        },
        "optimizer": {
            "name": "AdamW",
            "learning_rate": best["learning_rate"],
            "schedule": "constant",
        },
        "steps": best["steps"],
        "batch_size": 1,
        "seq_len": 1024,
        "cases": best["training_cases"],
        "rows": best["steps"],
        "passes": best["steps"] / best["training_cases"],
        "losses": best["losses"],
        "seconds": {
            "train": best["train_seconds"],
            "serve": serve_seconds,
            "total": best["train_seconds"] + serve_seconds,
        },
        "adapter": {"folder": "adapter", "files": files_digest(folder)},
        "served": served["served"],
    }

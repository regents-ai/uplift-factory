"""Trains a model on its job's training plan on this Mac with a LoRA adapter, and serves the trained model.

    python train.py --plan DIR --source PROOF --learning-rate LR --name NAME --ollama ADDRESS --report FILE

DIR is the plan a job's training plan step wrote for Prime Intellect's prime-rl
(`runners/training_plan/plan.py`): `sft.toml` and the training rows in the dataset
folder it names. Nothing else of the job is read, so no held-out case can be.

The run follows the plan: a LoRA adapter of the rank and alpha `sft.toml` sets, on the
weights it names (pinned in `weights.MODELS`, read from this machine's Hugging Face
cache), for its `max_steps` steps of `batch_size` rows each, at most `seq_len` tokens a
row. The rows are taken in turn from passes over the training rows, each pass in its
own order from one seeded shuffle, so every step has a full batch. Where the plan
leaves a setting to prime-rl's defaults, the run takes them (prime-rl v0.10.0's
`prime_rl.configs`): LoRA dropout 0 on its default modules, AdamW with weight decay
0.01 and betas 0.9 and 0.999, gradients clipped at norm 1.0, a constant learning rate,
the loss on the answer alone, seed 0. The learning rate is LR, the one a person
approved: prime-rl's default, 1e-6, moves a LoRA adapter very little in ten steps.
Hugging Face's TRL runs it, with PEFT's adapter, on Apple's GPU (MPS), one row at a
time with each step's rows accumulated, in bfloat16 as the weights come.

Writes, into the working folder:

- `adapter/`: the trained adapter, PEFT's `adapter_model.safetensors` and
  `adapter_config.json`;
- FILE: the settings as run, the rows and passes, each step's loss, how long loading,
  training, merging and serving took, the memory Apple's GPU held at the end of
  training, the machine, the packages' versions, each adapter file's sha256 and size,
  and the trained model as Ollama serves it, with its weights' digest.

The adapter, merged into the weights, is served through Ollama at ADDRESS as NAME
(`serve.py`): the weights' own files with the trained tensors in place of theirs. The
merged tensors are not kept here.

When the weights are not on this machine, Apple's GPU is not available or Ollama is not
running, it says which on its last line and exits with status 2, writing nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
import tomllib
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

# The weights and rows are read from this machine alone: Hugging Face's libraries must
# not try the network for them.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_DATASETS_OFFLINE"] = "1"

import torch
from datasets import Dataset
from peft import LoraConfig
from peft.tuners.lora import LoraLayer
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

import serve
from weights import NotHere, digest_of, model_settings, verified_source

# prime-rl v0.11.0's defaults for what the plan leaves unset.
TARGET_MODULES = [
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
    "experts",
    "fc1_latent_proj",
    "fc2_latent_proj",
]
DROPOUT = 0.0
WEIGHT_DECAY = 0.01
BETAS = (0.9, 0.999)
MAX_NORM = 1.0
SEED = 0

ADAPTER = Path("adapter")
# Kept only while the trained model is made in Ollama.
SCRATCH = Path("training-scratch")


def plan(folder: Path) -> dict:
    settings = tomllib.loads((folder / "sft.toml").read_text())
    data = settings["data"]
    dataset_name = data["source"][0]["dataset"] if "source" in data else data["name"]
    return {
        "weights": settings["model"]["name"],
        "rank": settings["model"]["lora"]["rank"],
        "alpha": settings["model"]["lora"]["alpha"],
        "dataset": folder / dataset_name / "train.jsonl",
        "batch_size": data["batch_size"],
        "seq_len": data["seq_len"],
        "max_steps": settings["max_steps"],
    }


def ordered(rows: list[dict], count: int) -> list[dict]:
    """`count` rows, taken in turn from passes over `rows`, each pass shuffled in order."""
    shuffle = random.Random(SEED)
    order: list[int] = []
    while len(order) < count:
        one_pass = list(range(len(rows)))
        shuffle.shuffle(one_pass)
        order += one_pass
    return [rows[index] for index in order[:count]]


def machine() -> dict:
    def sysctl(name: str) -> str:
        return subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, check=True).stdout.strip()

    return {"chip": sysctl("machdep.cpu.brand_string"), "memory_gib": int(sysctl("hw.memsize")) // 2**30, "device": "mps"}


def files(folder: Path) -> dict:
    return {
        path.name: {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size_bytes": path.stat().st_size}
        for path in sorted(folder.iterdir())
    }


def load(paths: dict[str, Path], proof: dict):
    # Expose only the checked files to Transformers, so it cannot select a
    # different checkpoint or local Python module from the cache.
    with TemporaryDirectory(dir=".") as local:
        for name, path in paths.items():
            (Path(local) / name).symlink_to(path)

        tokenizer = AutoTokenizer.from_pretrained(local, local_files_only=True, trust_remote_code=False)
        model = AutoModelForCausalLM.from_pretrained(
            local, local_files_only=True, trust_remote_code=False, use_safetensors=True, dtype=torch.bfloat16
        )
        if any(digest_of(path) != proof["files"][name] for name, path in paths.items()):
            raise NotHere("The source files changed while loading weights")

    # The adapter names the exact revision and public repository, never a
    # temporary directory on this machine.
    model.name_or_path = proof["repository"]
    model.config.name_or_path = proof["repository"]
    return tokenizer, model.to("mps")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--source", type=json.loads, required=True)
    parser.add_argument("--learning-rate", type=float, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()

    settings = plan(args.plan)
    try:
        model_cfg = model_settings(settings["weights"])
        paths, proof = verified_source(settings["weights"], args.source)
        if not torch.backends.mps.is_available():
            raise NotHere("Apple's GPU (MPS) is not available on this machine")
        serve.request(args.ollama, "/api/tags").close()
        started = time.monotonic()
        tokenizer, model = load(paths, proof)
    except (NotHere, serve.NotRunning) as missing:
        print(missing, file=sys.stderr)
        return 2

    loaded = time.monotonic()

    rows = [json.loads(line) for line in settings["dataset"].read_text().splitlines()]
    trained_rows = ordered(rows, settings["max_steps"] * settings["batch_size"])
    template = dict(model_cfg["chat_template_kwargs"])
    if args.thinking is not None:
        template["enable_thinking"] = args.thinking
    dataset = Dataset.from_list([{**row, "chat_template_kwargs": template} for row in trained_rows])

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=dataset,
        peft_config=LoraConfig(
            r=settings["rank"],
            lora_alpha=settings["alpha"],
            lora_dropout=DROPOUT,
            target_modules=TARGET_MODULES,
            task_type="CAUSAL_LM",
            revision=proof["revision"],
        ),
        args=SFTConfig(
            output_dir=str(SCRATCH / "trainer"),
            per_device_train_batch_size=1,
            gradient_accumulation_steps=settings["batch_size"],
            max_steps=settings["max_steps"],
            train_sampling_strategy="sequential",
            learning_rate=args.learning_rate,
            lr_scheduler_type="constant",
            warmup_steps=0,
            weight_decay=WEIGHT_DECAY,
            adam_beta1=BETAS[0],
            adam_beta2=BETAS[1],
            max_grad_norm=MAX_NORM,
            max_length=settings["seq_len"],
            completion_only_loss=True,
            seed=SEED,
            logging_steps=1,
            save_strategy="no",
            report_to="none",
        ),
    )
    adapted = sorted({name.rsplit(".", 1)[-1] for name, module in trainer.model.named_modules() if isinstance(module, LoraLayer)})
    trainer.train()
    trained = time.monotonic()
    memory = torch.mps.driver_allocated_memory() / 2**30
    losses = [{"step": entry["step"], "loss": entry["loss"]} for entry in trainer.state.log_history if "loss" in entry]

    trainer.model.save_pretrained(ADAPTER)
    # PEFT writes a blank model card beside the adapter; the report says what it is.
    (ADAPTER / "README.md").unlink()
    merged = trainer.model.merge_and_unload()
    # transformers saves no sampling settings without sampling on; these are not served
    # (`serve.py` serves the weights' own), so this only lets the save through.
    merged.generation_config.do_sample = True
    merged.save_pretrained(SCRATCH / "merged")
    merged_at = time.monotonic()

    try:
        paths, proof = verified_source(settings["weights"], proof)
        merged_tensors = SCRATCH / "merged" / serve.TENSORS
        digest = serve.serve(
            args.ollama,
            args.name,
            paths,
            proof,
            tensors=merged_tensors if merged_tensors.exists() else SCRATCH / "merged",
        )
    finally:
        shutil.rmtree(SCRATCH)
    served = time.monotonic()

    report = {
        "versions": {package: version(package) for package in ["torch", "transformers", "peft", "trl", "accelerate", "datasets"]},
        "machine": machine(),
        "weights": proof,
        "lora": {"rank": settings["rank"], "alpha": settings["alpha"], "dropout": DROPOUT, "modules": adapted},
        "optimizer": {"name": "adamw", "learning_rate": args.learning_rate, "schedule": "constant", "weight_decay": WEIGHT_DECAY, "betas": list(BETAS), "max_norm": MAX_NORM},
        "steps": settings["max_steps"],
        "batch_size": settings["batch_size"],
        "seq_len": settings["seq_len"],
        "cases": len(rows),
        "rows": len(trained_rows),
        "passes": len(trained_rows) / len(rows),
        "thinking": template,
        "losses": losses,
        "seconds": {
            "load": round(loaded - started, 1),
            "train": round(trained - loaded, 1),
            "merge": round(merged_at - trained, 1),
            "serve": round(served - merged_at, 1),
            "total": round(served - started, 1),
        },
        "gpu_memory_gib": round(memory, 2),
        "adapter": {"folder": str(ADAPTER), "files": files(ADAPTER)},
        "served": {"model": args.name, "weights": digest},
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

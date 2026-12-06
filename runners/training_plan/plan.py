"""Writes a model's training plan for Prime Intellect's prime-rl, and checks it with prime-rl's own loader.

    python plan.py --training DIR --model HF_REPO --run-name NAME --report FILE

DIR holds the training cases alone, in the Evals case format: `description.md` and
`cases/`, one `<id>.json` file per case with a `prompt` and its `answer`. HF_REPO is the
Hugging Face repository of the weights training would start from. Nothing here trains,
downloads or reaches any network.

Writes, into the working folder:

- `plan/dataset/train.jsonl`: one row per training case, in the prompt and completion
  columns prime-rl's SFT trainer reads (`prompt` the case's prompt as a user message,
  `completion` its answer as the assistant's reply);
- `plan/sft.toml`: the settings for prime-rl's `sft` command at v0.12.0: LoRA
  supervised fine-tuning of HF_REPO on `dataset` (the folder beside it), for EPOCHS passes
  over the cases, with no validation or evaluation section, so the run reads nothing but
  the training cases;
- FILE: the plan's settings, the cases it holds, and two checks. `settings` is the
  result of parsing `plan/sft.toml` with prime-rl's own loader
  (`prime_rl.utils.config.cli(SFTConfig)`, which its `sft` command runs first), with the
  loader's message when it refuses it. `dataset` is the result of reading the dataset
  back with Hugging Face datasets as prime-rl's trainer does
  (`load_dataset(name, None, split="train")`).

prime-rl's loader takes a model only with a renderer that matches its chat template.
When none is registered for HF_REPO, this tool names one only from `RENDERERS`, each
with the evidence that its template is the registered model's; otherwise the loader's
refusal is the finding.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import tomllib
import warnings
from importlib.metadata import version
from pathlib import Path
from typing import Any

# The dataset is read back from this folder only: Hugging Face's libraries must not try
# the network for it.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_DATASETS_OFFLINE"] = "1"

PRIME_RL = "v0.12.0"
PRIME_RL_COMMIT = "0c846e03b025a65b3c9a62a439f547a48ecc938a"
OPTIMIZERS = ("adamw", "muon")
DEFAULT_OPTIMIZER = "adamw"
LORA_RANK = 16
LORA_ALPHA = 32.0
BATCH_SIZE = 8
RL_GROUP_SIZE = 4
RL_OPTIMIZATION_DTYPE = "float32"
RL_REDUCE_DTYPE = "float32"
SEQ_LEN = 4096
EPOCHS = 3

PLAN = Path("plan")
SETTINGS = PLAN / "sft.toml"
RL_SETTINGS = PLAN / "rl.toml"
DATASET = PLAN / "dataset"
ROWS = DATASET / "train.jsonl"

# Renderers named for models renderers 0.3.0 does not register, each with why its
# template is the registered model's.
RENDERERS = {
    "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16": {
        "name": "nemotron-3",
        "evidence": (
            "registered for nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16; both models' "
            "chat_template.jinja on Hugging Face are the same file (sha256 "
            "ab7813c3abdd9cb655905a410728b26c7884eca45ddfab8d9f931553485a7862), and both "
            "are NemotronHForCausalLM"
        ),
    }
}


def cases(training: Path) -> list[tuple[str, dict[str, str]]]:
    return [(path.stem, json.loads(path.read_text())) for path in sorted((training / "cases").glob("*.json"))]


def renderer(model: str) -> dict[str, Any]:
    from renderers.base import MODEL_RENDERER_MAP

    if model in MODEL_RENDERER_MAP:
        return {"name": MODEL_RENDERER_MAP[model], "how": "registered"}
    if model in RENDERERS:
        return {**RENDERERS[model], "how": "named"}
    return {"name": None, "how": "none"}


def toml(
    model: str,
    chosen: dict[str, Any],
    run_name: str,
    max_steps: int,
    *,
    lora_rank: int = LORA_RANK,
    lora_alpha: float = LORA_ALPHA,
    batch_size: int = BATCH_SIZE,
    seq_len: int = SEQ_LEN,
    optimizer: str = DEFAULT_OPTIMIZER,
) -> str:
    renderer_table = f'\n[renderer]\nname = "{chosen["name"]}"\n' if chosen["how"] == "named" else ""
    return (
        f"max_steps = {max_steps}\n"
        f'\n[model]\nname = "{model}"\noptimization_dtype = "bfloat16"\nreduce_dtype = "bfloat16"\n'
        f"\n[model.lora]\nrank = {lora_rank}\nalpha = {lora_alpha}\n"
        f'\n[optim]\ntype = "{optimizer}"\n'
        f"{renderer_table}"
        f"\n[data]\nbatch_size = {batch_size}\nseq_len = {seq_len}\n"
        f'\n[[data.source]]\nname = "train"\ndataset = "{DATASET.name}"\n'
        f"\n[ckpt]\n"
        f'\n[run]\nname = "{run_name}"\n'
    )


def check_settings() -> dict[str, Any]:
    from prime_rl.configs.entrypoints.sft import SFTConfig
    from prime_rl.utils.config import cli
    from pydantic_config.cli import ConfigFileError

    # The loader reads `data.source[].dataset` relative to where it runs, as `sft` would beside it.
    here = Path.cwd()
    os.chdir(PLAN)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            config = cli(SFTConfig, args=["@", SETTINGS.name])
    except ConfigFileError as refused:
        return {"valid": False, "message": str(refused).strip()}
    finally:
        os.chdir(here)
    return {
        "valid": True,
        "model": config.model.name,
        "renderer": getattr(config.renderer, "name", None),
        "lora": {"rank": config.model.lora.rank, "alpha": config.model.lora.alpha},
        "optimizer": config.optim.type,
        "data": config.data.source[0].dataset,
        "max_steps": config.max_steps,
        "validation": config.val is not None,
        "evaluation": config.eval is not None,
    }


def rl_toml(
    model: str,
    chosen: dict[str, Any],
    package: str,
    run_name: str,
    max_steps: int,
    *,
    lora_rank: int = LORA_RANK,
    lora_alpha: float = LORA_ALPHA,
    batch_size: int = BATCH_SIZE,
    rl_group_size: int = RL_GROUP_SIZE,
    seq_len: int = SEQ_LEN,
    optimization_dtype: str = RL_OPTIMIZATION_DTYPE,
    reduce_dtype: str = RL_REDUCE_DTYPE,
    optimizer: str = DEFAULT_OPTIMIZER,
    ckpt_interval: int | None = None,
) -> str:
    renderer_table = (
        f'\n[orchestrator.renderer]\nname = "{chosen["name"]}"\n' if chosen["how"] == "named" else ""
    )
    interval = ckpt_interval if ckpt_interval is not None else max(1, min(5, max_steps))
    offload = "full" if optimizer in ("adamw", "sign_sgd") else "optimizer"
    return (
        f"max_steps = {max_steps}\n"
        f"seq_len = {seq_len}\n"
        f"dashboard = false\n"
        f'\n[model]\nname = "{model}"\n'
        f"\n[deployment]\n"
        f'type = "single_node"\n'
        f"gpus_per_node = 1\n"
        f"num_train_gpus = 1\n"
        f"num_infer_gpus = 0\n"
        f'\n[weight_broadcast]\ntype = "filesystem"\n'
        f'\n[trainer.model]\noffload = "{offload}"\noptimization_dtype = "{optimization_dtype}"\nreduce_dtype = "{reduce_dtype}"\n'
        f"\n[trainer.model.lora]\nrank = {lora_rank}\nalpha = {lora_alpha}\n"
        f'\n[trainer.optim]\ntype = "{optimizer}"\n'
        f'\n[trainer.loss]\ntype = "ipo"\neps = 0.2\nmax_importance_ratio = 5.0\n'
        f"\n[orchestrator]\nbatch_size = {batch_size}\nmax_staleness = 1\n"
        f"{renderer_table}"
        f"\n[orchestrator.train]\ngroup_size = {rl_group_size}\n"
        f'\n[[orchestrator.train.source]]\nname = "{package}"\n'
        f'\n[orchestrator.train.source.algo]\ntype = "grpo"\nloss_aggregation = "prompt"\n'
        f'\n[orchestrator.train.source.curriculum.sampler]\ntype = "difficulty_pool"\nseed = 42\n'
        f"\n[orchestrator.train.source.curriculum.sampler.pools.hard]\nthreshold = 0.85\nweight = 0.5\n"
        f"\n[orchestrator.train.source.curriculum.sampler.pools.frontier]\nthreshold = 0.999\nweight = 3.0\n"
        f"\n[orchestrator.train.source.curriculum.sampler.pools.easy]\nthreshold = 1.0\nweight = 0.15\n"
        f'\n[orchestrator.train.source.curriculum.gates.zero_advantage]\ntype = "advantage_range"\nreject_min = 0.0\nreject_max = 0.0\n'
        f'\n[orchestrator.train.source.env.taskset]\nid = "{package}"\n'
        f"\n[orchestrator.train.source.env.agent]\nmax_turns = 1\nnetwork_notice = false\n"
        f'\n[orchestrator.train.source.env.agent.harness]\nid = "null"\n'
        f'\n[orchestrator.train.source.env.agent.runtime]\ntype = "subprocess"\n'
        f"\n[ckpt]\ninterval = {interval}\n"
        f'\n[run]\nname = "{run_name}"\n'
    )


def check_rl_settings(environment: Path) -> dict[str, Any]:
    from prime_rl.configs.entrypoints.rl import RLConfig
    from prime_rl.utils.config import cli
    from pydantic_config.cli import ConfigFileError

    sys.dont_write_bytecode = True
    src = str((environment / "src").resolve())
    sys.path.insert(0, src)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            config = cli(RLConfig, args=["@", str(RL_SETTINGS)])
    except (ConfigFileError, ModuleNotFoundError, ValueError) as refused:
        return {"valid": False, "message": str(refused).strip()}
    finally:
        if src in sys.path:
            sys.path.remove(src)
    return {
        "valid": True,
        "model": config.model.name,
        "lora": {"rank": config.trainer.model.lora.rank, "alpha": config.trainer.model.lora.alpha},
        "optimizer": config.trainer.optim.type,
        "offload": str(config.trainer.model.offload),
        "optimization_dtype": str(config.trainer.model.optimization_dtype),
        "reduce_dtype": str(config.trainer.model.reduce_dtype),
        "sources": [s.resolved_name for s in config.orchestrator.train.source],
        "max_steps": config.max_steps,
        "group_size": config.orchestrator.train.group_size,
    }


def check_dataset() -> dict[str, Any]:
    from datasets import load_dataset

    with tempfile.TemporaryDirectory() as cache:
        dataset = load_dataset(str(DATASET), None, split="train", cache_dir=cache)
        return {"rows": len(dataset), "columns": sorted(dataset.column_names)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--training", type=Path, required=True)
    parser.add_argument("--environment", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--lora-rank", type=int, default=LORA_RANK)
    parser.add_argument("--lora-alpha", type=float, default=LORA_ALPHA)
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--rl-group-size", type=int, default=RL_GROUP_SIZE)
    parser.add_argument(
        "--rl-optimization-dtype",
        choices=("float32", "bfloat16"),
        default=RL_OPTIMIZATION_DTYPE,
        help="Trainer optimizer/reduce dtype for RL LoRA updates (default: float32 to prevent BF16 underflow under offload=full)",
    )
    parser.add_argument(
        "--optimizer",
        choices=OPTIMIZERS,
        default=DEFAULT_OPTIMIZER,
        help="Trainer optimizer (default: adamw; muon uses offload=optimizer when RL is enabled)",
    )
    parser.add_argument("--seq-len", type=int, default=SEQ_LEN)
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument("--max-steps", type=int, default=None)
    args = parser.parse_args()

    found = cases(args.training)
    if not found:
        print(f"Training folder {args.training} contains no cases/*.json files", file=sys.stderr)
        return 2
    if args.batch_size <= 0 or args.rl_group_size <= 0:
        print("batch_size and rl_group_size must be positive integers", file=sys.stderr)
        return 2
    if args.environment is not None and args.batch_size < args.rl_group_size:
        print(
            f"batch_size ({args.batch_size}) must be >= rl_group_size ({args.rl_group_size}) for RL",
            file=sys.stderr,
        )
        return 2
    max_steps = args.max_steps if args.max_steps is not None else max(1, math.ceil(args.epochs * len(found) / args.batch_size))
    if max_steps <= 0:
        print("max_steps must be positive", file=sys.stderr)
        return 2
    chosen = renderer(args.model)

    DATASET.mkdir(parents=True, exist_ok=True)
    with ROWS.open("w") as out:
        for _key, case in found:
            row = {
                "prompt": [{"role": "user", "content": case["prompt"]}],
                "completion": [{"role": "assistant", "content": case["answer"]}],
            }
            out.write(json.dumps(row) + "\n")
    SETTINGS.write_text(
        toml(
            args.model,
            chosen,
            args.run_name,
            max_steps,
            lora_rank=args.lora_rank,
            lora_alpha=args.lora_alpha,
            batch_size=args.batch_size,
            seq_len=args.seq_len,
            optimizer=args.optimizer,
        )
    )

    rl_check = None
    rl_plan_path = None
    if args.environment is not None:
        package = tomllib.loads((args.environment / "pyproject.toml").read_text())["project"]["name"]
        rl_run_name = args.run_name[:-4] + "-rl" if args.run_name.endswith("-sft") else args.run_name + "-rl"
        RL_SETTINGS.write_text(
            rl_toml(
                args.model,
                chosen,
                package,
                rl_run_name,
                max_steps,
                lora_rank=args.lora_rank,
                lora_alpha=args.lora_alpha,
                batch_size=args.batch_size,
                rl_group_size=args.rl_group_size,
                seq_len=args.seq_len,
                optimization_dtype=args.rl_optimization_dtype,
                reduce_dtype=args.rl_optimization_dtype,
                optimizer=args.optimizer,
            )
        )
        rl_check = check_rl_settings(args.environment)
        rl_plan_path = str(RL_SETTINGS)

    report = {
        "prime_rl": {"release": PRIME_RL, "commit": PRIME_RL_COMMIT, "configs": version("prime-rl-configs")},
        "renderers": version("renderers"),
        "datasets": version("datasets"),
        "model": args.model,
        "renderer": chosen,
        "cases": [key for key, _case in found],
        "plan": {
            "settings": str(SETTINGS),
            "rl_settings": rl_plan_path,
            "dataset": str(ROWS),
            "lora_rank": args.lora_rank,
            "lora_alpha": args.lora_alpha,
            "batch_size": args.batch_size,
            "rl_group_size": args.rl_group_size,
            "rl_optimization_dtype": args.rl_optimization_dtype,
            "optimizer": args.optimizer,
            "seq_len": args.seq_len,
            "epochs": args.epochs,
            "max_steps": max_steps,
        },
        "settings": check_settings(),
        "rl_settings": rl_check,
        "dataset": check_dataset(),
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

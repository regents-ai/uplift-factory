"""Improves a Skill with Microsoft's SkillOpt, for a bounded number of rounds.

    python improve.py --tasks DIR --skill DIR --model NAME --ollama ADDRESS \
        --improver-protocol openai_compatible --improver-address URL \
        --improver-model NAME [--improver-key-env NAME] \
        --max-tokens N [--temperature T] --rounds N --edit-budget N

SkillOpt's trainer runs on the job's working cases in DIR, the only cases this step is
given (`skill_env.SkillTasks`): each round it runs the Skill on them, has its optimiser
reflect on the failures and successes, merges what it proposes into at most
`--edit-budget` edits, and keeps the edited Skill only when it solves more of them than
the Skill it started the round with. SkillOpt keeps its two parts apart, each with its
own address, model and key. The target, which answers the tasks, is the model Ollama
serves at ADDRESS, the one the factory measures, at temperature 0 with its thinking on,
so SkillOpt's check compares the Skills and not the model's sampling. The optimiser,
which reflects and proposes the edits, is the improver (`improver`), an OpenAI-compatible
one only, at most N tokens a reply (SkillOpt itself allows no more than 16,384): SkillOpt
has no backend that asks Anthropic's Messages API with an effort, so an Anthropic
improver is refused before anything is asked. SkillOpt sends the optimiser the
temperature given and nothing else of the sampling, so no top p or seed is fixed and
its proposals differ from run to run. The key is handed to
SkillOpt's optimiser alone, never written into its configuration, and the target is
never sent it. SkillOpt's epoch-end slow update and meta-Skill, which change the Skill
outside that check, are off; so is its own test split.

Writes, into the working folder:

- `candidate/`: the Skill folder as it came, with SKILL.md replaced by SkillOpt's best
  Skill. The original is never changed. When no edit was kept, it is the original.
- `improvement.json`: SkillOpt's version and source, the target model and its weights'
  digest, the target's settings and its tokens, the improver's model, the settings sent
  to it, its requests and their tokens, the edit budget, the round budget and how many
  rounds kept their edits, had them turned down or proposed none, and the share of the
  tasks the original and the candidate solved.
- `skillopt/`: everything SkillOpt wrote: its config, each round's attempts and
  conversations, the proposed edits, every Skill version and its summary.

DIRs are best given relative to the working folder, as the factory gives them:
SkillOpt records them in its own files.

When Ollama is not running or does not have the model, or the improver's key is not set,
or the improver is not reachable, refuses or does not have its model, it says which on
its last line and exits with status 2, writing nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.error
import urllib.request
from importlib.metadata import distribution
from pathlib import Path
from typing import Any

from skillopt.config import flatten_config
from skillopt.engine.trainer import ReflACTTrainer
from skillopt.model.openai_compatible_backend import configure_openai_compatible

import improver
from skill_env import SkillTasks

TEMPERATURE = 0.0
MAX_TOKENS = 4096
TIMEOUT_SECONDS = 600
MINIBATCH_SIZE = 8
SEED = 42
# SkillOpt counts the target's tokens under this stage, and the optimiser's under the others.
TARGET_STAGE = "target"

REPORT = "improvement.json"
CANDIDATE = "candidate"
SKILLOPT = "skillopt"


def weights(ollama: str, model: str) -> str:
    """The `sha256:` digest Ollama reports for `model`'s weights."""
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=10) as response:
            models = json.load(response)["models"]
    except (urllib.error.URLError, OSError) as error:
        raise improver.Unavailable(f"Ollama is not running at {ollama}") from error
    digests = [entry["digest"] for entry in models if entry["name"] == model]
    if not digests:
        raise improver.Unavailable(f"Ollama at {ollama} has no model {model}; pull it with: ollama pull {model}")
    return "sha256:" + digests[0]


def skillopt_source() -> dict[str, str]:
    """SkillOpt's version and the source archive it was built from (uv.lock pins its sha256)."""
    dist = distribution("skillopt")
    return {"version": dist.version, "source": json.loads(dist.read_text("direct_url.json"))["url"]}


def config(
    *,
    tasks: int,
    skill: Path,
    model: str,
    ollama: str,
    optimizer: improver.Improver,
    temperature: float | None,
    rounds: int,
    edit_budget: int,
) -> dict[str, Any]:
    """SkillOpt's configuration for the run, in its own structured form. It holds no key."""
    return flatten_config(
        {
            "model": {
                "backend": "openai_compatible",
                "optimizer_backend": "openai_compatible",
                "target_backend": "openai_compatible",
                "optimizer": optimizer.model,
                "target": model,
                "reasoning_effort": "",
                "rewrite_reasoning_effort": "",
                "openai_compatible_timeout_seconds": TIMEOUT_SECONDS,
                "target_openai_compatible_base_url": f"{ollama}/v1",
                "target_openai_compatible_temperature": TEMPERATURE,
                "target_openai_compatible_max_tokens": MAX_TOKENS,
                "optimizer_openai_compatible_base_url": optimizer.address,
                "optimizer_openai_compatible_temperature": temperature,
                "optimizer_openai_compatible_max_tokens": optimizer.max_tokens,
            },
            # One step per round: a round's batch is every task.
            "train": {"num_epochs": rounds, "batch_size": tasks, "accumulation": 1, "seed": SEED},
            "gradient": {
                "minibatch_size": MINIBATCH_SIZE,
                "merge_batch_size": MINIBATCH_SIZE,
                "analyst_workers": 1,
                "failure_only": False,
            },
            "optimizer": {
                "learning_rate": edit_budget,
                "min_learning_rate": edit_budget,
                "lr_scheduler": "constant",
                "lr_control_mode": "fixed",
                "skill_update_mode": "patch",
                "use_slow_update": False,
                "use_meta_skill": False,
                "use_skill_aware_reflection": False,
            },
            "evaluation": {
                "use_gate": True,
                "gate_metric": "hard",
                "sel_env_num": 0,
                "test_env_num": 0,
                "eval_test": False,
            },
            "env": {
                "name": "skill_tasks",
                "skill_init": str(skill / "SKILL.md"),
                "out_root": SKILLOPT,
            },
        }
    )


def tokens(stages: dict[str, dict[str, int]]) -> dict[str, int]:
    """The calls and tokens of `stages`, SkillOpt's token summary by stage, together."""
    return {
        field: sum(stage[field] for stage in stages.values())
        for field in ("calls", "prompt_tokens", "completion_tokens")
    }


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    # SkillOpt's optimiser backends cannot ask Anthropic's Messages API with an effort.
    improver.add_arguments(parser, protocols=("openai_compatible",))
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--edit-budget", type=int, required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
        optimizer = improver.from_args(args)
    except improver.Unavailable as unavailable:
        print(unavailable, file=sys.stderr)
        return 2

    # The optimiser's key, for its own client alone: the target's stays empty.
    configure_openai_compatible(optimizer_api_key=optimizer.key or "")

    tasks = len(list(args.tasks.glob("*.json")))
    original = (args.skill / "SKILL.md").read_text()
    cfg = config(
        tasks=tasks,
        skill=args.skill,
        model=args.model,
        ollama=args.ollama,
        optimizer=optimizer,
        temperature=args.temperature,
        rounds=args.rounds,
        edit_budget=args.edit_budget,
    )
    adapter = SkillTasks(
        tasks=args.tasks,
        seed=SEED,
        max_tokens=MAX_TOKENS,
        edit_budget=args.edit_budget,
        minibatch_size=MINIBATCH_SIZE,
    )
    summary = ReflACTTrainer(cfg, adapter).train()

    best = Path(SKILLOPT, "best_skill.md").read_text()
    shutil.copytree(args.skill, CANDIDATE)
    Path(CANDIDATE, "SKILL.md").write_text(best)

    stages = {stage: used for stage, used in summary["token_summary"].items() if stage != "_total"}
    target = {stage: used for stage, used in stages.items() if stage == TARGET_STAGE}

    report = {
        "skillopt": skillopt_source(),
        "model": args.model,
        "weights": digest,
        "settings": {"temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, "thinking": True},
        "tokens": tokens(target),
        "improver": {
            "model": optimizer.model,
            "settings": {"temperature": args.temperature, "max_tokens": optimizer.max_tokens},
            "tokens": tokens({stage: used for stage, used in stages.items() if stage != TARGET_STAGE}),
        },
        "edit_budget": args.edit_budget,
        "rounds": {
            "budget": args.rounds,
            "kept": summary["total_accepts"],
            "turned_down": summary["total_rejects"],
            "no_edits": summary["total_skips"],
        },
        "tasks": tasks,
        "original": {"score": summary["baseline_selection_hard"], "sha256": sha256(original)},
        "candidate": {"score": summary["best_selection_hard"], "sha256": sha256(best)},
        "changed": best != original,
    }
    Path(REPORT).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

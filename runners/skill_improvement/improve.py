"""Improves a Skill with Microsoft's SkillOpt, for a bounded number of rounds.

    python improve.py --tasks DIR --skill DIR --model NAME --ollama ADDRESS \
        --improver-protocol PROTOCOL --improver-address URL \
        --improver-model NAME [--improver-key-env NAME] \
        --max-tokens N [--temperature T] [--effort LEVEL] \
        --allowance-cents C --price-prompt P --price-completion P \
        --spend-record FILE --rounds N --edit-budget N

SkillOpt's trainer runs on the job's working cases in DIR, the only cases this step is
given (`skill_env.SkillTasks`): each round it runs the Skill on them, has its optimiser
reflect on the failures and successes, merges what it proposes into at most
`--edit-budget` edits, and keeps the edited Skill only when it solves more of them than
the Skill it started the round with. SkillOpt keeps its two parts apart. The target,
which answers the tasks, is the model Ollama serves at ADDRESS, the one the factory
measures, at temperature 0 with its thinking on, so SkillOpt's check compares the
Skills and not the model's sampling; it is never sent the improver's key. The
optimiser, which reflects and proposes the edits, is the improver (`improver`), asked
in its PROTOCOL through `optimiser`: an OpenAI-compatible one by SkillOpt itself, at
the temperature given and nothing else of the sampling, each reply at most N tokens
and what SkillOpt asks for; an Anthropic one through Anthropic's SDK, at the effort
given, each reply at most N tokens, thinking included. SkillOpt's epoch-end slow
update and meta-Skill, which change the Skill outside that check, are off; so is its
own test split.

Every request to the improver is counted against the step's allowance, C cents at its
price of P cents a million prompt and completion tokens (`allowance`), and kept in FILE
as each one is sent and answered. A request the allowance cannot cover is not sent, and
the improving ends there: the candidate is the best Skill SkillOpt had kept by then, the
original when no round had finished.

Writes, into the working folder:

- `candidate/`: the Skill folder as it came, with SKILL.md replaced by SkillOpt's best
  Skill. The original is never changed. When no edit was kept, it is the original.
- `improvement.json`: SkillOpt's version and source, the target model and its weights'
  digest, the target's settings and its tokens, the improver's model, the settings sent
  to it, its tokens, its allowance, what it spent and how many requests were sent and
  refused, and each request sent, the edit budget, the round budget and how many rounds
  finished, kept their edits, had them turned down or proposed none, and the share of
  the tasks the original and the candidate solved.
- `skillopt/`: everything SkillOpt wrote: its config, each round's attempts and
  conversations, the proposed edits, every Skill version and its summary.

DIRs are best given relative to the working folder, as the factory gives them:
SkillOpt records them in its own files.

When Ollama is not running or does not have the model, or the improver's key is not set,
or the improver is not reachable, refuses or does not have its model, it says which on
its last line and exits with status 2, writing nothing. When an Anthropic improver's
reply is not whole, declined or cut off, the replies were still paid for:
`improvement.json` says why (`error`) beside the improver's model, settings, tokens and
allowance, with no candidate, and it exits with status 1.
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
from skillopt.model import get_token_summary

import allowance
import improver
import optimiser
from skill_env import SkillTasks

TEMPERATURE = 0.0
MAX_TOKENS = 4096
TIMEOUT_SECONDS = 600
MINIBATCH_SIZE = 8
SEED = 42
# SkillOpt counts the target's tokens under this stage.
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
    chosen: improver.Improver,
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
                "optimizer": chosen.model,
                "target": model,
                "reasoning_effort": "",
                "rewrite_reasoning_effort": "",
                "openai_compatible_timeout_seconds": TIMEOUT_SECONDS,
                "target_openai_compatible_base_url": f"{ollama}/v1",
                "target_openai_compatible_temperature": TEMPERATURE,
                "target_openai_compatible_max_tokens": MAX_TOKENS,
                "optimizer_openai_compatible_base_url": chosen.address,
                "optimizer_openai_compatible_temperature": temperature,
                "optimizer_openai_compatible_max_tokens": chosen.max_tokens,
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


def target_tokens() -> dict[str, int]:
    """The target's calls and tokens, from SkillOpt's token summary."""
    used = get_token_summary().get(TARGET_STAGE, {})
    return {field: used.get(field, 0) for field in ("calls", "prompt_tokens", "completion_tokens")}


def standing() -> tuple[str, list[str]]:
    """SkillOpt's best Skill so far and what each finished round did with its edits, as
    SkillOpt keeps them to resume a run: after the original's check and after each
    round, `runtime_state.json` names the best Skill's version (`skills/skill_vNNNN.md`),
    and once a round has finished, `history.json` holds each one's action. Read the same
    way whether the run finished or the allowance ended it partway through a round."""
    state = json.loads(Path(SKILLOPT, "runtime_state.json").read_text())
    best = Path(SKILLOPT, "skills", f"skill_v{state['best_step']:04d}.md").read_text()
    history = Path(SKILLOPT, "history.json")
    actions = [step["action"] for step in json.loads(history.read_text())] if history.exists() else []
    return best, actions


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    improver.add_arguments(parser)
    allowance.add_arguments(parser)
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--edit-budget", type=int, required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
        chosen = improver.from_args(args)
    except improver.Unavailable as unavailable:
        print(unavailable, file=sys.stderr)
        return 2

    given = {"temperature": args.temperature, "effort": args.effort}
    settings = {name: value for name, value in given.items() if value is not None}
    spend = allowance.from_args(args)
    optimiser.install(chosen, spend, settings)

    tasks = len(list(args.tasks.glob("*.json")))
    original = (args.skill / "SKILL.md").read_text()
    cfg = config(
        tasks=tasks,
        skill=args.skill,
        model=args.model,
        ollama=args.ollama,
        chosen=chosen,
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

    report: dict[str, Any] = {
        "skillopt": skillopt_source(),
        "model": args.model,
        "weights": digest,
        "settings": {"temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, "thinking": True},
    }
    try:
        ReflACTTrainer(cfg, adapter).train()
    except allowance.Refused as refused:
        print(f"The improving ended here, with the best Skill so far: {refused}", file=sys.stderr)
    except optimiser.Stopped as stopped:
        report |= {
            "tokens": target_tokens(),
            "improver": {"model": chosen.model, "settings": {**settings, "max_tokens": chosen.max_tokens}, **spend.report()},
            "edit_budget": args.edit_budget,
            "tasks": tasks,
            "original": {"sha256": sha256(original)},
            "error": str(stopped),
        }
        Path(REPORT).write_text(json.dumps(report, indent=2) + "\n")
        print(stopped, file=sys.stderr)
        return 1

    best, actions = standing()
    shutil.copytree(args.skill, CANDIDATE)
    Path(CANDIDATE, "SKILL.md").write_text(best)

    report |= {
        "tokens": target_tokens(),
        "improver": {"model": chosen.model, "settings": {**settings, "max_tokens": chosen.max_tokens}, **spend.report()},
        "edit_budget": args.edit_budget,
        # Counted as SkillOpt's own summary counts them.
        "rounds": {
            "budget": args.rounds,
            "finished": len(actions),
            "kept": sum("accept" in action for action in actions),
            "turned_down": actions.count("reject"),
            "no_edits": actions.count("skip_no_patches"),
        },
        "tasks": tasks,
        "original": {"score": adapter.solved[sha256(original)], "sha256": sha256(original)},
        "candidate": {"score": adapter.solved[sha256(best)], "sha256": sha256(best)},
        "changed": best != original,
    }
    Path(REPORT).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

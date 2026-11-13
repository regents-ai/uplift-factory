"""Measures Skills on sets of tasks: each task once in each arm.

    python measure.py --tasks NAME=DIR [--tasks NAME=DIR ...] [--without-skill]
        --skill NAME=DIR [--skill NAME=DIR ...] --model NAME --ollama ADDRESS --report FILE

An arm is a way of asking: `without_skill` (with `--without-skill`) sends the task's
prompt alone; each `--skill NAME=DIR` arm sends DIR's SKILL.md as the system message
first. Every arm runs every task in every set (`skill_tasks.SkillTasks`) through Prime
Intellect's Verifiers against a model Ollama serves at ADDRESS, with the same
settings: temperature 0, at most 4096 tokens, and the model's thinking left on, as it
comes. A reply that, trimmed, is exactly the task's answer solves it; a reply cut off
by the token limit before it answers solves nothing. Writes, into the working folder:

- FILE: the model and its weights' digest, the settings, each arm's score on each set
  (the share of its tasks solved) and every task's reply and result in each arm;
- `traces.jsonl`: every message sent to the model and its reply, one task and arm per
  line.

When Ollama is not running or does not have the model, it says which on its last line
and exits with status 2, writing nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.error
import urllib.request
from importlib.metadata import version
from pathlib import Path
from typing import Any

import verifiers.v1 as vf

TEMPERATURE = 0.0
MAX_TOKENS = 4096
WITHOUT_SKILL = "without_skill"

TRACES = "traces.jsonl"


class Missing(Exception):
    """Something the measurement needs is not on this machine."""


class RunFailed(Exception):
    """Some task's rollout ended in an error, so the arm has no honest result."""


def weights(ollama: str, model: str) -> str:
    """The `sha256:` digest Ollama reports for `model`'s weights."""
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=10) as response:
            models = json.load(response)["models"]
    except (urllib.error.URLError, OSError) as error:
        raise Missing(f"Ollama is not running at {ollama}") from error
    digests = [entry["digest"] for entry in models if entry["name"] == model]
    if not digests:
        raise Missing(f"Ollama at {ollama} has no model {model}; pull it with: ollama pull {model}")
    return "sha256:" + digests[0]


async def run(*, tasks: Path, skill: Path | None, ollama: str, model: str) -> list[vf.Trace]:
    taskset: dict[str, Any] = {"id": "skill-tasks", "tasks": str(tasks)}
    if skill is not None:
        taskset["system_prompt"] = str(skill / "SKILL.md")
    env = vf.load_environment(
        vf.resolve_env_config(
            {
                "taskset": taskset,
                "agent": {
                    "harness": {"id": "skill-tasks"},
                    "runtime": {"type": "subprocess"},
                    "network_notice": False,
                    "max_turns": 1,
                },
            }
        )
    )
    ctx = vf.ModelContext(
        model=model,
        client=vf.EvalClientConfig(base_url=f"{ollama}/v1", api_key_var="OLLAMA_API_KEY"),
        sampling=vf.SamplingConfig(temperature=TEMPERATURE, max_tokens=MAX_TOKENS),
    )
    # One task at a time, so each reply is the model's alone.
    async with env.serving():
        episodes = [
            await env.run_slot(slot, ctx)
            for task in env.taskset
            for slot in env.slots(task, 1)
        ]

    traces = [trace for episode in episodes for trace in episode.traces]
    failed = [trace for trace in traces if not trace.ok]
    if failed:
        errors = "; ".join(
            f"{trace.task.key}: {trace.last_error.message if trace.last_error else 'not ok'}"
            for trace in failed
        )
        raise RunFailed(f"{len(failed)} of {len(traces)} tasks failed: {errors}")
    return traces


def solved(trace: vf.Trace) -> bool:
    return trace.rewards["exact"].score == 1.0


def score(traces: list[vf.Trace]) -> dict[str, Any]:
    count = sum(solved(trace) for trace in traces)
    return {"score": count / len(traces), "solved": count}


def named(text: str) -> tuple[str, Path]:
    name, separator, path = text.partition("=")
    if not (name and separator and path):
        raise argparse.ArgumentTypeError(f"expected NAME=DIR, got {text!r}")
    return name, Path(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=named, action="append", required=True)
    parser.add_argument("--without-skill", action="store_true")
    parser.add_argument("--skill", type=named, action="append", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    task_sets = dict(args.tasks)
    arms: dict[str, Path | None] = {WITHOUT_SKILL: None} if args.without_skill else {}
    arms.update(dict(args.skill))

    traces = {
        (arm, task_set): asyncio.run(run(tasks=tasks, skill=skill, ollama=args.ollama, model=args.model))
        for arm, skill in arms.items()
        for task_set, tasks in task_sets.items()
    }
    by_key = {pair: {trace.task.key: trace for trace in found} for pair, found in traces.items()}
    answers = {
        task_set: {path.stem: json.loads(path.read_text())["answer"] for path in tasks.glob("*.json")}
        for task_set, tasks in task_sets.items()
    }

    report = {
        "verifiers": version("verifiers"),
        "model": args.model,
        "weights": digest,
        "settings": {"temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, "thinking": True},
        "tasks": {task_set: len(answers[task_set]) for task_set in task_sets},
        "arms": {
            arm: {task_set: score(traces[(arm, task_set)]) for task_set in task_sets}
            for arm in arms
        },
        "results": [
            {
                "task_set": task_set,
                "task": key,
                "answer": answers[task_set][key],
                **{
                    arm: {"reply": trace.last_reply, "solved": solved(trace)}
                    for arm in arms
                    for trace in [by_key[(arm, task_set)][key]]
                },
            }
            for task_set in task_sets
            for key in sorted(answers[task_set])
        ],
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")

    with Path(TRACES).open("w") as out:
        for (arm, task_set), arm_traces in traces.items():
            for trace in arm_traces:
                record = {
                    "arm": arm,
                    "task_set": task_set,
                    "task": trace.task.key,
                    "messages": [{"role": m.role, "content": m.content} for m in trace.messages],
                    "completion_tokens": trace.usage.completion_tokens if trace.usage else None,
                }
                out.write(json.dumps(record) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

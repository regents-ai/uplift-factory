"""Measures a Skill's baseline: each task once without the Skill and once with it.

    python baseline.py --tasks DIR --skill DIR --model NAME --ollama ADDRESS

Both arms run the same tasks (`skill_tasks.SkillTasks`) through Prime Intellect's
Verifiers against a model Ollama serves at ADDRESS, with the same settings: temperature
0, at most 512 tokens, no thinking. The arm with the Skill sends its SKILL.md as the
system message. Writes, into the working folder:

- `baseline.json`: the model and its weights' digest, the settings, each arm's score
  (the share of tasks solved) and every task's reply and result in each arm;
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
MAX_TOKENS = 512
NO_THINKING: dict[str, Any] = {"reasoning_effort": "none"}

REPORT = "baseline.json"
TRACES = "traces.jsonl"


class Missing(Exception):
    """Something the baseline needs is not on this machine."""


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


async def arm(*, tasks: Path, skill: Path | None, ollama: str, model: str) -> list[vf.Trace]:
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
        sampling=vf.SamplingConfig(temperature=TEMPERATURE, max_tokens=MAX_TOKENS, **NO_THINKING),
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    common = {"tasks": args.tasks, "ollama": args.ollama, "model": args.model}
    without = asyncio.run(arm(skill=None, **common))
    with_skill = asyncio.run(arm(skill=args.skill, **common))
    answers = {path.stem: json.loads(path.read_text())["answer"] for path in args.tasks.glob("*.json")}

    report = {
        "verifiers": version("verifiers"),
        "model": args.model,
        "weights": digest,
        "settings": {"temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, "thinking": False},
        "tasks": len(without),
        "without_skill": score(without),
        "with_skill": score(with_skill),
        "results": [
            {
                "task": plain.task.key,
                "answer": answers[plain.task.key],
                "without_skill": {"reply": plain.last_reply, "solved": solved(plain)},
                "with_skill": {"reply": skilled.last_reply, "solved": solved(skilled)},
            }
            for plain, skilled in zip(without, with_skill, strict=True)
        ],
    }
    Path(REPORT).write_text(json.dumps(report, indent=2) + "\n")

    with Path(TRACES).open("w") as out:
        for name, traces in (("without_skill", without), ("with_skill", with_skill)):
            for trace in traces:
                record = {
                    "arm": name,
                    "task": trace.task.key,
                    "messages": [{"role": m.role, "content": m.content} for m in trace.messages],
                    "completion_tokens": trace.usage.completion_tokens if trace.usage else None,
                }
                out.write(json.dumps(record) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

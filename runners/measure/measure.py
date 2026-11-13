"""Measures arms on sets of tasks: each task asked the same number of times in each arm.

    python measure.py (--tasks NAME=DIR | --environment NAME=DIR) [...]
        --arm NAME[=SKILL_DIR] [--arm ...] --repeats N --model NAME --ollama ADDRESS
        --report FILE

A task set is either a folder of task files (`--tasks`, the Skill line's
`skill_tasks.SkillTasks`) or a Verifiers environment package (`--environment`, the
folder holding its `pyproject.toml`, whose taskset is loaded by the package's name, as
an installed environment would be). An arm is a way of asking: `--arm NAME` sends each
task's prompt alone; `--arm NAME=SKILL_DIR` sends SKILL_DIR's SKILL.md as the system
message first. Every arm asks every task in every set `--repeats` times (Verifiers'
rollouts per task) through Prime Intellect's Verifiers, with the one-reply harness
(`one_reply.OneReply`), against a model Ollama serves at ADDRESS, with the same
settings: the model's own sampling defaults (temperature 1, top p 0.95, as
nemotron-3-nano publishes them), so the repeats show how much its answers vary; at most
4096 tokens; the model's thinking left on, as it comes. An attempt solves its task when
the task's reward is 1 (for both task sets: the reply, trimmed, is exactly the answer);
a reply cut off by the token limit before it answers solves nothing.

Two arms on the same set are compared with the Cochran-Mantel-Haenszel test, each task
its own stratum (solved or not, by arm), with the continuity correction, two-sided: it
asks whether the difference in solved attempts is larger than the repeats alone
produce, when either arm is as likely as the other to solve each task. With one repeat
it is McNemar's test. The p value comes from the standard normal distribution of the
Python standard library (`statistics.NormalDist`); a difference with p of 0.05 or more
is within chance.

Writes, into the working folder:

- FILE: the model and its weights' digest, the settings, the number of tasks in each
  set, each arm's solved attempts on each set, the comparisons, and every task's
  answer, replies and solved attempts in each arm;
- `traces.jsonl`: every message sent to the model and its reply, one attempt per line.

When Ollama is not running or does not have the model, it says which on its last line
and exits with status 2, writing nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
import tomllib
import urllib.error
import urllib.request
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path
from statistics import NormalDist
from typing import Any

import verifiers.v1 as vf

TEMPERATURE = 1.0
TOP_P = 0.95
MAX_TOKENS = 4096
LEVEL = 0.05
TEST = "Cochran-Mantel-Haenszel, tasks as strata, continuity-corrected, two-sided"

TRACES = "traces.jsonl"


class Missing(Exception):
    """Something the measurement needs is not on this machine."""


class RunFailed(Exception):
    """Some attempt's rollout ended in an error, so the arm has no honest result."""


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


def task_set(text: str, kind: str) -> tuple[str, dict[str, Any]]:
    """A `--tasks` or `--environment` NAME=DIR as its name and Verifiers taskset config."""
    name, path = named(text)
    if kind == "tasks":
        return name, {"id": "skill-tasks", "tasks": str(path)}
    # The package is loaded from its source folder by its name, as installed, and left
    # as the step that built it wrote it: no compiled files.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(path / "src"))
    project = tomllib.loads((path / "pyproject.toml").read_text())["project"]
    return name, {"id": project["name"]}


async def run(
    *, taskset: dict[str, Any], skill: Path | None, ollama: str, model: str, repeats: int
) -> list[vf.Trace]:
    taskset = dict(taskset)
    if skill is not None:
        taskset["system_prompt"] = str(skill / "SKILL.md")
    env = vf.load_environment(
        vf.resolve_env_config(
            {
                "taskset": taskset,
                "agent": {
                    "harness": {"id": "one-reply"},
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
        sampling=vf.SamplingConfig(temperature=TEMPERATURE, top_p=TOP_P, max_tokens=MAX_TOKENS),
    )
    # One attempt at a time, so each reply is the model's alone.
    async with env.serving():
        episodes = [
            await env.run_slot(slot, ctx)
            for task in env.taskset
            for slot in env.slots(task, repeats)
        ]

    traces = [trace for episode in episodes for trace in episode.traces]
    failed = [trace for trace in traces if not trace.ok]
    if failed:
        errors = "; ".join(
            f"{trace.task.key}: {trace.last_error.message if trace.last_error else 'not ok'}"
            for trace in failed
        )
        raise RunFailed(f"{len(failed)} of {len(traces)} attempts failed: {errors}")
    return traces


def solved(trace: vf.Trace) -> bool:
    return trace.reward == 1.0


def counts(tasks: dict[str, list[vf.Trace]]) -> dict[str, tuple[int, int]]:
    """Each task's solved attempts and attempts."""
    return {key: (sum(map(solved, attempts)), len(attempts)) for key, attempts in tasks.items()}


def p_value(a: dict[str, tuple[int, int]], b: dict[str, tuple[int, int]]) -> float:
    """The Cochran-Mantel-Haenszel test of arms `a` and `b`, each task's solved attempts
    and attempts by task: how likely a difference at least this large is when the
    repeats alone make it."""
    deviation = 0.0
    variance = 0.0
    for key, (solved_a, n_a) in a.items():
        solved_b, n_b = b[key]
        total = n_a + n_b
        solved_all = solved_a + solved_b
        deviation += solved_b - n_b * solved_all / total
        variance += n_a * n_b * solved_all * (total - solved_all) / (total**2 * (total - 1))
    if variance == 0:
        # Every task came out the same in every attempt of both arms: no difference.
        return 1.0
    z = max(abs(deviation) - 0.5, 0.0) / variance**0.5
    return 2 * (1 - NormalDist().cdf(z))


def by_task(traces: list[vf.Trace]) -> dict[str, list[vf.Trace]]:
    found: dict[str, list[vf.Trace]] = defaultdict(list)
    for trace in traces:
        found[trace.task.key].append(trace)
    return dict(sorted(found.items()))


def score(traces: list[vf.Trace]) -> dict[str, Any]:
    count = sum(map(solved, traces))
    return {"solved": count, "attempts": len(traces), "score": count / len(traces)}


def named(text: str) -> tuple[str, Path]:
    name, separator, path = text.partition("=")
    if not (name and separator and path):
        raise argparse.ArgumentTypeError(f"expected NAME=DIR, got {text!r}")
    return name, Path(path)


def arm(text: str) -> tuple[str, Path | None]:
    name, _separator, path = text.partition("=")
    if not name:
        raise argparse.ArgumentTypeError(f"expected NAME or NAME=SKILL_DIR, got {text!r}")
    return name, Path(path) if path else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sets = parser.add_mutually_exclusive_group(required=True)
    sets.add_argument("--tasks", type=lambda text: task_set(text, "tasks"), action="append")
    sets.add_argument("--environment", type=lambda text: task_set(text, "environment"), action="append")
    parser.add_argument("--arm", type=arm, action="append", required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    task_sets = dict(args.tasks or args.environment)
    arms = dict(args.arm)

    traces = {
        (arm_name, set_name): asyncio.run(
            run(taskset=taskset, skill=skill, ollama=args.ollama, model=args.model, repeats=args.repeats)
        )
        for arm_name, skill in arms.items()
        for set_name, taskset in task_sets.items()
    }
    tasks = {pair: by_task(found) for pair, found in traces.items()}
    first = next(iter(arms))

    report = {
        "verifiers": version("verifiers"),
        "model": args.model,
        "weights": digest,
        "settings": {
            "temperature": TEMPERATURE,
            "top_p": TOP_P,
            "max_tokens": MAX_TOKENS,
            "thinking": True,
            "repeats": args.repeats,
        },
        "tasks": {set_name: len(tasks[(first, set_name)]) for set_name in task_sets},
        "arms": {
            arm_name: {set_name: score(traces[(arm_name, set_name)]) for set_name in task_sets}
            for arm_name in arms
        },
        "test": TEST,
        "comparisons": [
            {
                "task_set": set_name,
                "arms": [a, b],
                "difference": score(traces[(b, set_name)])["solved"] - score(traces[(a, set_name)])["solved"],
                "p_value": (p := p_value(counts(tasks[(a, set_name)]), counts(tasks[(b, set_name)]))),
                "within_chance": p >= LEVEL,
            }
            for set_name in task_sets
            for a, b in itertools.combinations(arms, 2)
        ],
        "results": [
            {
                "task_set": set_name,
                "task": key,
                "answer": attempts[0].task.data.answer,
                **{
                    arm_name: {
                        "solved": sum(map(solved, tasks[(arm_name, set_name)][key])),
                        "replies": [trace.last_reply for trace in tasks[(arm_name, set_name)][key]],
                    }
                    for arm_name in arms
                },
            }
            for set_name in task_sets
            for key, attempts in tasks[(first, set_name)].items()
        ],
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")

    with Path(TRACES).open("w") as out:
        for (arm_name, set_name), arm_traces in traces.items():
            for trace in arm_traces:
                record = {
                    "arm": arm_name,
                    "task_set": set_name,
                    "task": trace.task.key,
                    "messages": [{"role": m.role, "content": m.content} for m in trace.messages],
                    "completion_tokens": trace.usage.completion_tokens if trace.usage else None,
                }
                out.write(json.dumps(record) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

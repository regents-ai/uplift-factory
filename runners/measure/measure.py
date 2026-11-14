"""Asks one case once, through Prime Intellect's Verifiers, and writes how it went.

    python measure.py (--tasks DIR | --environment DIR) --case ID [--skill SKILL_DIR]
        --model NAME --ollama ADDRESS --temperature T --top-p P --max-tokens N
        --report FILE

The case set is either a folder of task files (`--tasks`, the Skill line's
`skill_tasks.SkillTasks`) or a Verifiers environment package (`--environment`, the
folder holding its `pyproject.toml`, whose taskset is loaded by the package's name, as
an installed environment would be). Only the case whose key is ID is asked, chosen with
Verifiers' own task selection. With `--skill`, SKILL_DIR's SKILL.md is sent as the
system message first; without it, the case's prompt goes alone.

The case is asked once, with the one-reply harness (`one_reply.OneReply`), against a
model Ollama serves at ADDRESS, with the sampling given (the factory passes the
settings every measurement shares, `UpliftFactory.Factory.Measurement`); the model's
thinking is left on, as it comes. The attempt solves its case when the case's reward is
1 (the reply, trimmed, is exactly the answer); a reply cut off by the token limit
before it answers solves nothing.

Writes, into the working folder, once the model has reported its tokens:

- FILE: Verifiers' version, the model and its weights' digest, the case, its answer,
  the reply, its reward, whether it solved the case, the prompt and completion tokens
  the model reported, and the error the attempt ended in (`null` when none);
- `traces.jsonl`: every message sent to the model and its reply.

When Ollama is not running or does not have the model, or the set has no case ID, it
says which on its last line and exits with status 2, writing nothing. When the
attempt ends in an error, or the model reports no token counts, it says which on its
last line and exits with status 1: FILE is written all the same when the model had
reported tokens, since they were spent, and its error says why the attempt has no
result.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tomllib
import urllib.error
import urllib.request
from importlib.metadata import version
from pathlib import Path
from typing import Any

import verifiers.v1 as vf

TRACES = "traces.jsonl"


class Missing(Exception):
    """Something the attempt needs is not on this machine."""


class NotRunning(Missing):
    """Ollama does not answer at its address."""


class NoModel(Missing):
    """Ollama answers but does not have the model."""


def weights(ollama: str, model: str) -> str:
    """The `sha256:` digest Ollama reports for `model`'s weights."""
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=10) as response:
            models = json.load(response)["models"]
    except (urllib.error.URLError, OSError) as error:
        raise NotRunning(f"Ollama is not running at {ollama}") from error
    digests = [entry["digest"] for entry in models if entry["name"] == model]
    if not digests:
        raise NoModel(f"Ollama at {ollama} has no model {model}; pull it with: ollama pull {model}")
    return "sha256:" + digests[0]


def task_set(path: Path, kind: str) -> dict[str, Any]:
    """A `--tasks` or `--environment` folder as its Verifiers taskset config."""
    if kind == "tasks":
        return {"id": "skill-tasks", "tasks": str(path)}
    # The package is loaded from its source folder by its name, as installed, and left
    # as the step that built it wrote it: no compiled files.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(path / "src"))
    project = tomllib.loads((path / "pyproject.toml").read_text())["project"]
    return {"id": project["name"]}


def error(trace: vf.Trace) -> str | None:
    """Why an attempt has no honest result: the error its rollout ended in, or that the
    model reported no token counts; None when it has one."""
    if not trace.ok:
        return trace.last_error.message if trace.last_error else "the rollout did not finish"
    if trace.usage is None:
        return "the model reported no token counts"
    return None


def sampling(args: argparse.Namespace) -> vf.SamplingConfig:
    return vf.SamplingConfig(temperature=args.temperature, top_p=args.top_p, max_tokens=args.max_tokens)


def report(file: str, *, model: str, digest: str, trace: vf.Trace) -> int:
    """FILE for one attempt's trace, written once the model has reported its tokens, and
    the exit status: 0 for an honest result, 1 for none, saying why on the last line."""
    why = error(trace)
    if trace.usage is not None:
        record = {
            "verifiers": version("verifiers"),
            "model": model,
            "weights": digest,
            "case": trace.task.key,
            "answer": trace.task.data.answer,
            "reply": trace.last_reply,
            "reward": trace.reward,
            "solved": why is None and trace.reward == 1.0,
            "prompt_tokens": trace.usage.prompt_tokens,
            "completion_tokens": trace.usage.completion_tokens,
            "error": why,
        }
        Path(file).write_text(json.dumps(record, indent=2) + "\n")
    if why is None:
        return 0
    print(f"{trace.task.key}: {why}", file=sys.stderr)
    return 1


def traces(trace: vf.Trace) -> None:
    """`traces.jsonl` for one attempt's trace."""
    messages = [{"role": m.role, "content": m.content} for m in trace.messages]
    Path(TRACES).write_text(json.dumps({"case": trace.task.key, "messages": messages}) + "\n")


async def ask(
    *, taskset: dict[str, Any], case: str, skill: Path | None, ollama: str, model: str, sampling: vf.SamplingConfig
) -> vf.Trace:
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
    tasks = list(env.taskset.select(vf.SelectConfig(include=vf.TaskMatchConfig(keys=[case]))))
    if not tasks:
        raise Missing(f"the case set has no case {case}")
    ctx = vf.ModelContext(
        model=model,
        client=vf.EvalClientConfig(base_url=f"{ollama}/v1", api_key_var="OLLAMA_API_KEY"),
        sampling=sampling,
    )
    async with env.serving():
        [slot] = env.slots(tasks[0], 1)
        episode = await env.run_slot(slot, ctx)
    [trace] = episode.traces
    return trace


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sets = parser.add_mutually_exclusive_group(required=True)
    sets.add_argument("--tasks", type=Path)
    sets.add_argument("--environment", type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--temperature", type=float, required=True)
    parser.add_argument("--top-p", type=float, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    taskset = task_set(args.tasks, "tasks") if args.tasks else task_set(args.environment, "environment")

    try:
        digest = weights(args.ollama, args.model)
        trace = asyncio.run(
            ask(
                taskset=taskset,
                case=args.case,
                skill=args.skill,
                ollama=args.ollama,
                model=args.model,
                sampling=sampling(args),
            )
        )
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    if trace.usage is not None:
        traces(trace)
    return report(args.report, model=args.model, digest=digest, trace=trace)


if __name__ == "__main__":
    sys.exit(main())

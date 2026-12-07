"""Measures the model Ollama serves on this machine at the sound tasks, in Harbor's own trials.

    python baseline.py --tasks DIR --task NAME [--task NAME ...] --repeats N
        --pass-bar BAR --model NAME --ollama ADDRESS --report FILE [--mode MODE]

Each task NAME in DIR is attempted N times, each time in a fresh container with no
network (`no_network_docker.NoNetworkDockerEnvironment`), by Harbor's trial runner with
`one_reply.OneReply` in place of an agent: the model is asked once, from this process
over this machine's own address, for a bash script; the script runs once in the
container. The optional multi_turn mode uses `multi_turn.MultiTurn`, which returns
the command's output to the model before its next reply in the same container.
Either way the task's own check (`tests/test.sh`) gives the reward. An attempt
passes when its reward reaches BAR, as in the soundness check.
The candidate and check share the trial container. Scores assume the candidate
leaves grading intact.

Harbor builds every trial before any runs; a refused task stops the step before anything
starts.

Writes FILE: Harbor's and Docker's versions, the model and its weights' digest, the
settings, the pass bar, each task's rewards and passed attempts, the totals, and every
container Docker started, with its network mode as Docker reported it while it ran. Each
trial's records are under `trials/`. One-reply diagnostics are kept separately
under `one-reply/`; multi-turn conversations are held in memory. When Ollama is
not running or does not have the model, an attempt
was not scored, or Docker started anything but one container with no network for each
attempt, or left one, it says which on its last line and exits with status 1, writing no
FILE.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from harbor.models.trial.config import AgentConfig

import multi_turn
import one_reply
from no_network_docker import Refused
from trials import Broken, Containers, failure, reward, run, started, task_files, trial, versions

TRIALS = Path("trials")


def weights(ollama: str, model: str, *, local_only: bool = False) -> str:
    """The `sha256:` digest Ollama reports for `model`'s weights."""
    try:
        open_url = multi_turn.local_opener().open if local_only else urllib.request.urlopen
        with open_url(f"{ollama.rstrip('/')}/api/tags", timeout=10) as response:
            models = json.load(response)["models"]
    except (urllib.error.URLError, OSError) as error:
        raise Broken(f"Ollama is not running at {ollama}") from error
    digests = [entry["digest"] for entry in models if entry["name"] == model]
    if not digests:
        raise Broken(f"Ollama at {ollama} has no model {model}; pull it with: ollama pull {model}")
    return "sha256:" + digests[0]


async def baseline(
    tasks: Path, names: list[str], repeats: int, bar: float, model: str, ollama: str,
    mode: str = "one_reply", soundness: Path | None = None, *, concurrency: int = 2,
    tool_calling_mode: str = "auto",
) -> dict[str, Any]:
    if repeats <= 0 or not names:
        raise Broken("Need at least one task and repeats >= 1 for baseline")
    agent_kwargs: dict[str, Any] = {"ollama": ollama}
    if mode == "multi_turn":
        if not multi_turn.is_loopback(ollama):
            raise Broken("Multi-turn evaluation requires a local Ollama address")
        resolved_tc = multi_turn.resolve_tool_calling_mode(tool_calling_mode, model)
        import_path = "multi_turn:MultiTurn"
        ask = multi_turn.NATIVE_ASK if resolved_tc == "native" else multi_turn.ASK
        limits = {"max_turns": multi_turn.MAX_TURNS, "tool_calling_mode": resolved_tc}
        agent_kwargs["tool_calling_mode"] = resolved_tc
    elif mode == "one_reply":
        import_path, ask = "one_reply:OneReply", one_reply.ASK
        limits = {}
    else:
        raise Broken("Choose one_reply or multi_turn for the baseline")

    report: dict[str, Any] = {
        **versions(),
        "model": model,
        "weights": weights(ollama, model, local_only=mode == "multi_turn"),
        "mode": mode,
        "settings": {
            "temperature": one_reply.TEMPERATURE,
            "top_p": one_reply.TOP_P,
            "max_tokens": one_reply.MAX_TOKENS,
            **limits,
        },
        "ask": ask,
        "pass_bar": bar,
        "repeats": repeats,
    }
    agent = AgentConfig(import_path=import_path, model_name=model, kwargs=agent_kwargs)
    try:
        if any(name in {"", ".", ".."} or Path(name).name != name for name in names):
            raise Refused("use a task folder name, without a path")
        hashes = {name: task_files(tasks / name) for name in names}
        if soundness:
            checked = {
                row["task"]: row.get("file_hashes")
                for row in json.loads(soundness.read_bytes())["tasks"]
                if row["sound"]
            }
            if any(checked.get(name) != hashes[name] for name in names):
                raise Refused("tasks differ from the soundness check or lack file proof; run soundness again")
        planned = [
            (name, await trial(tasks / name, agent, f"{name}__{attempt}", TRIALS))
            for name in names
            for attempt in range(1, repeats + 1)
        ]
    except Refused as refusal:
        raise Broken(f"a task was refused: {refusal}") from refusal

    sem = asyncio.Semaphore(max(1, concurrency))

    async def run_one(name, planned_trial):
        async with sem:
            return (name, await planned_trial.run())

    async with Containers() as containers:
        results = list(await asyncio.gather(*(run_one(name, pt) for name, pt in planned)))
    report["containers"] = containers.check(trials=len(planned))

    for _name, result in results:
        started(result)
        if mode == "multi_turn" and result.exception_info is not None:
            raise Broken(f"{result.trial_name} did not finish: {failure(result)}")
        if reward(result) is None:
            raise Broken(f"{result.trial_name} was not scored: {failure(result)}")

    report["tasks"] = []
    for name in names:
        if task_files(tasks / name) != hashes[name]:
            raise Broken(f"task {name} changed during the baseline")
        rewards = [reward(result) for task, result in results if task == name]
        report["tasks"].append({
            "task": name, "rewards": rewards, "passed": sum(r >= bar for r in rewards),
            "file_hashes": hashes[name],
        })
    report["attempts"] = len(results)
    report["passed"] = sum(task["passed"] for task in report["tasks"])
    report["score"] = report["passed"] / report["attempts"]
    return report


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--task", action="append", required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--pass-bar", type=float, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--soundness", type=Path)
    parser.add_argument("--mode", choices=("one_reply", "multi_turn"), default="one_reply")
    parser.add_argument("--tool-calling-mode", choices=multi_turn.VALID_TOOL_CALLING_MODES, default="auto")
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()

    report = await baseline(
        args.tasks, args.task, args.repeats, args.pass_bar, args.model, args.ollama,
        args.mode, args.soundness, concurrency=args.concurrency,
        tool_calling_mode=args.tool_calling_mode,
    )
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))

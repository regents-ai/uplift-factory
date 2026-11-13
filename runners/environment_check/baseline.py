"""Measures the model Ollama serves on this machine at the sound tasks, with one reply
per attempt, in Harbor's own trials.

    python baseline.py --tasks DIR --task NAME [--task NAME ...] --repeats N
        --pass-bar BAR --model NAME --ollama ADDRESS --report FILE

Each task NAME in DIR is attempted N times, each time in a fresh container with no
network (`no_network_docker.NoNetworkDockerEnvironment`), by Harbor's trial runner with
`one_reply.OneReply` in place of an agent: the model is asked once, from this process
over this machine's own address, for a bash script; the script runs once in the
container; and the task's own check (`tests/test.sh`) gives the reward. This is one reply
per attempt, not an agent run: the model never sees the container or what its script
did. An attempt passes when its reward reaches BAR, the reward the task's known-good
solution reached in the soundness check.

Harbor builds every trial before any runs; a refused task stops the step before anything
starts.

Writes FILE: Harbor's and Docker's versions, the model and its weights' digest, the
settings, the pass bar, each task's rewards and passed attempts, the totals, and every
container Docker started, with its network mode as Docker reported it while it ran. Each
trial's own files are under `trials/`; its `agent/reply.json` keeps the message, the
reply and the script. When Ollama is not running or does not have the model, an attempt
was not scored, or Docker started anything but one container with no network for each
attempt, or left one, it says which on its last line and exits with status 1, writing no
FILE.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from harbor.models.trial.config import AgentConfig

import one_reply
from no_network_docker import Refused
from trials import Broken, Containers, failure, reward, run, started, trial, versions

TRIALS = Path("trials")


def weights(ollama: str, model: str) -> str:
    """The `sha256:` digest Ollama reports for `model`'s weights."""
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=10) as response:
            models = json.load(response)["models"]
    except (urllib.error.URLError, OSError) as error:
        raise Broken(f"Ollama is not running at {ollama}") from error
    digests = [entry["digest"] for entry in models if entry["name"] == model]
    if not digests:
        raise Broken(f"Ollama at {ollama} has no model {model}; pull it with: ollama pull {model}")
    return "sha256:" + digests[0]


async def baseline(
    tasks: Path, names: list[str], repeats: int, bar: float, model: str, ollama: str
) -> dict[str, Any]:
    report: dict[str, Any] = {
        **versions(),
        "model": model,
        "weights": weights(ollama, model),
        "settings": {
            "temperature": one_reply.TEMPERATURE,
            "top_p": one_reply.TOP_P,
            "max_tokens": one_reply.MAX_TOKENS,
        },
        "ask": one_reply.ASK,
        "pass_bar": bar,
        "repeats": repeats,
    }
    agent = AgentConfig(import_path="one_reply:OneReply", model_name=model, kwargs={"ollama": ollama})
    try:
        planned = [
            (name, await trial(tasks / name, agent, f"{name}__{attempt}", TRIALS))
            for name in names
            for attempt in range(1, repeats + 1)
        ]
    except Refused as refusal:
        raise Broken(f"a task was refused: {refusal}") from refusal

    async with Containers() as containers:
        results = [(name, await planned_trial.run()) for name, planned_trial in planned]
    report["containers"] = containers.check(trials=len(planned))

    for _name, result in results:
        started(result)
        if reward(result) is None:
            raise Broken(f"{result.trial_name} was not scored: {failure(result)}")

    report["tasks"] = []
    for name in names:
        rewards = [reward(result) for task, result in results if task == name]
        report["tasks"].append({"task": name, "rewards": rewards, "passed": sum(r >= bar for r in rewards)})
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
    args = parser.parse_args()

    report = await baseline(args.tasks, args.task, args.repeats, args.pass_bar, args.model, args.ollama)
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))

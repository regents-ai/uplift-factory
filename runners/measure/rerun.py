"""Measures a reported eval's environment again, with Verifiers' own run command, beside its baseline.

    python rerun.py --environment DIR --baseline FILE --repeats N --model NAME
        --ollama ADDRESS --report FILE

DIR is the environment package the eval's build step wrote (the folder holding its
`pyproject.toml`); its taskset is loaded by the package's name, as an installed
environment would be. FILE is the baseline's report (`measure.py`'s), which holds each
case's solved attempts.

Every case is asked `--repeats` times through Verifiers' own run command (`vf-run`,
`verifiers.v1.cli.run`), with the settings every measurement shares (`measure.py`): the
one-reply harness (`one_reply.OneReply`), the model's own sampling (temperature 1, top
p 0.95), at most 4096 tokens, the model's thinking on, one attempt at a time, against
the model NAME that Ollama serves at ADDRESS. The run command writes its own results
into `runs/rerun/` (`traces.jsonl`, every attempt and its reward, and the run's
settings), which this reads back with Verifiers' own reader. An attempt passes when its
reward is 1.

The rerun is compared with the baseline by the test every measurement uses (Cochran-
Mantel-Haenszel, each case its own stratum; `measure.p_value`).

Writes, into the working folder, FILE: measure's report shape with two arms,
`baseline` and `rerun`, on the set `cases`; the baseline's model and weights beside the
rerun's; and every case's answer, the baseline's solved attempts, and the rerun's
replies and solved attempts.

When Ollama is not running or does not have the model, it says which on its last line
and exits with status 2, writing nothing. When an attempt ends in an error it says
which and exits with status 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path
from typing import Any

import verifiers.v1 as vf
from verifiers.v1.cli import run as vf_run
from verifiers.v1.task import WireTaskData
from verifiers.v1.utils.trace_store import read_episodes

import measure

RUNS = Path("runs")
RUN = "rerun"
SET = "cases"


def run(package: str, *, model: str, ollama: str, repeats: int) -> list[vf.Trace]:
    """Every case asked `repeats` times by Verifiers' run command; its saved attempts."""
    vf_run.main(
        [
            package,
            "--env.agent.harness.id", "one-reply",
            "--env.agent.runtime.type", "subprocess",
            "--env.agent.max-turns", "1",
            "--env.agent.network-notice", "false",
            "-m", model,
            "--client.base-url", f"{ollama}/v1",
            "--client.api-key-var", "OLLAMA_API_KEY",
            "--sampling.temperature", str(measure.TEMPERATURE),
            "--sampling.top-p", str(measure.TOP_P),
            "--sampling.max-tokens", str(measure.MAX_TOKENS),
            "-r", str(repeats),
            "-c", "1",
            "-o", str(RUNS),
            "--run.dir", RUN,
        ]
    )
    episodes = read_episodes(RUNS / RUN, vf.Trace[WireTaskData, Any, Any])
    traces = [trace for episode in episodes for trace in episode.traces]
    failed = [trace for trace in traces if not trace.ok]
    if failed:
        errors = "; ".join(
            f"{trace.task.key}: {trace.last_error.message if trace.last_error else 'not ok'}"
            for trace in failed
        )
        raise measure.RunFailed(f"{len(failed)} of {len(traces)} attempts failed: {errors}")
    return traces


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    try:
        digest = measure.weights(args.ollama, args.model)
    except measure.Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    _name, taskset = measure.task_set(f"{SET}={args.environment}", "environment")
    try:
        traces = run(taskset["id"], model=args.model, ollama=args.ollama, repeats=args.repeats)
    except measure.RunFailed as failed:
        print(failed, file=sys.stderr)
        return 1

    baseline = json.loads(args.baseline.read_text())
    reference = next(iter(baseline["arms"]))
    before = {
        result["task"]: (result[reference]["solved"], baseline["settings"]["repeats"])
        for result in baseline["results"]
    }
    tasks: dict[str, list[vf.Trace]] = defaultdict(list)
    for trace in traces:
        tasks[trace.task.key].append(trace)
    after = measure.counts(tasks)
    rerun_score = measure.score(traces)
    p = measure.p_value(before, after)
    baseline_score = {
        "solved": (solved := sum(count for count, _attempts in before.values())),
        "attempts": (attempts := sum(attempts for _count, attempts in before.values())),
        "score": solved / attempts,
    }

    report = {
        "verifiers": version("verifiers"),
        "run": "vf-run",
        "model": args.model,
        "weights": digest,
        "baseline": {"model": baseline["model"], "weights": baseline["weights"]},
        "settings": {
            "temperature": measure.TEMPERATURE,
            "top_p": measure.TOP_P,
            "max_tokens": measure.MAX_TOKENS,
            "thinking": True,
            "repeats": args.repeats,
        },
        "tasks": {SET: len(after)},
        "arms": {"baseline": {SET: baseline_score}, "rerun": {SET: rerun_score}},
        "test": measure.TEST,
        "comparisons": [
            {
                "task_set": SET,
                "arms": ["baseline", "rerun"],
                "difference": rerun_score["solved"] - baseline_score["solved"],
                "p_value": p,
                "within_chance": p >= measure.LEVEL,
            }
        ],
        "results": [
            {
                "task_set": SET,
                "task": result["task"],
                "answer": result["answer"],
                "baseline": {"solved": before[result["task"]][0]},
                "rerun": {
                    "solved": after[result["task"]][0],
                    "replies": [trace.last_reply for trace in tasks[result["task"]]],
                },
            }
            for result in baseline["results"]
        ],
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

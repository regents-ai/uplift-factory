"""Asks one case of a reported eval's environment once, with Verifiers' own run command.

    python rerun.py --environment DIR --case ID --model NAME --ollama ADDRESS
        --temperature T --top-p P --max-tokens N --report FILE

DIR is the environment package the eval's build step wrote (the folder holding its
`pyproject.toml`); its taskset is loaded by the package's name, as an installed
environment would be.

The case whose key is ID is asked once through Verifiers' own run command (`vf-run`,
`verifiers.v1.cli.run`, its `--select.include.keys` choosing the case), with the
settings `measure.py` asks with: the one-reply harness (`one_reply.OneReply`), the
sampling given, the model's thinking on, against the model NAME that Ollama serves at
ADDRESS. The run command writes its own results into `runs/rerun/` (`traces.jsonl`,
the attempt and its reward, and the run's settings), which this reads back with
Verifiers' own reader. The attempt passes when its reward is 1.

Writes, into the working folder, once the model has reported its tokens, FILE, in
`measure.py`'s shape: Verifiers' version, the model and its weights' digest, the case,
its answer, the reply, its reward, whether it passed, the prompt and completion tokens
the model reported, and the error the attempt ended in (`null` when none).

When Ollama is not running or does not have the model, it says which on its last line
and exits with status 2, writing nothing. When the attempt ends in an error, or the
model reports no token counts, it says which on its last line and exits with status 1:
FILE is written all the same when the model had reported tokens, since they were
spent, and its error says why the attempt has no result.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter
import verifiers.v1 as vf
from verifiers.v1.cli import run as vf_run
from verifiers.v1.episode import Episode
from verifiers.v1.task import WireTaskData
from verifiers.v1.utils.trace_store import TRACES_FILE

import measure

RUNS = Path("runs")
RUN = "rerun"
_EPISODE_ADAPTER = TypeAdapter(Episode[WireTaskData, Any, Any])


def read_episodes(results_dir: Path) -> list[Episode[WireTaskData, Any, Any]]:
    traces_path = results_dir / TRACES_FILE
    if not traces_path.is_file():
        return []
    return [
        _EPISODE_ADAPTER.validate_json(line)
        for line in traces_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def run(package: str, *, case: str, model: str, ollama: str, args: argparse.Namespace) -> vf.Trace:
    """The case asked once by Verifiers' run command; its saved attempt."""
    try:
        vf_run.main(
            [
                package,
                "--select.include.keys", case,
                "--env.agent.harness.id", "one-reply",
                "--env.agent.runtime.type", "subprocess",
                "--env.agent.max-turns", "1",
                "--env.agent.network-notice", "false",
                "-m", model,
                "--client.base-url", f"{ollama}/v1",
                "--client.api-key-var", "OLLAMA_API_KEY",
                "--sampling.temperature", str(args.temperature),
                "--sampling.top-p", str(args.top_p),
                "--sampling.max-tokens", str(args.max_tokens),
                "-r", "1",
                "-c", "1",
                "-o", str(RUNS),
                "--run.dir", RUN,
            ]
        )
    except SystemExit as exit:
        # The run command exits with 1 when its attempt is not ok; the saved attempt
        # says why.
        if exit.code != 1:
            raise
    episodes = read_episodes(RUNS / RUN)
    traces = [trace for episode in episodes for trace in episode.traces]
    if not traces:
        raise measure.Missing(f"the environment has no case {case}")
    [trace] = traces
    return trace


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--temperature", type=float, required=True)
    parser.add_argument("--top-p", type=float, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--scorer", choices=("exact", "brier", "crps", "everystate-conform"), default="exact")
    parser.add_argument("--judge-rubric")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    try:
        digest = measure.weights(args.ollama, args.model)
        taskset = measure.task_set(args.environment, "environment")
        trace = run(taskset["id"], case=args.case, model=args.model, ollama=args.ollama, args=args)
    except measure.Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    judge, judge_error = measure.score_with_judge(
        trace,
        ollama=args.ollama,
        model=args.model,
        digest=digest,
        rubric=args.judge_rubric,
    )
    return measure.report(
        args.report,
        model=args.model,
        digest=digest,
        trace=trace,
        judge=judge,
        judge_error=judge_error,
        scorer=args.scorer,
    )


if __name__ == "__main__":
    sys.exit(main())

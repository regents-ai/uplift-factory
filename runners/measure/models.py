"""Measures a small candidate model and its reference model on the same held-out cases.

    python models.py --tasks NAME=DIR --candidate MODEL --reference MODEL --repeats N
        --ollama ADDRESS --report FILE

DIR is a folder of case files (`skill_tasks.SkillTasks`: `<id>.json`, each with a
`prompt` and its `answer`). Each model Ollama serves at ADDRESS is asked every case
`--repeats` times, each case's prompt alone, the way `measure.py` asks every arm: the
same one-reply harness, sampling settings and token limit, and an attempt solves its
case when the reply, trimmed, is exactly the answer. When both are measured, they are
compared with `measure.py`'s Cochran-Mantel-Haenszel test, the candidate against the
reference.

The candidate must be served here: when Ollama is not running or does not have it, the
last line says which and the tool exits with status 2, writing nothing. A reference
Ollama does not have is not measured, and FILE says so; nothing is pulled.

Writes, into the working folder, FILE (each model, its weights' digest or why it was not
measured, the settings, the number of cases, each measured model's solved attempts, the
comparison, and every case's answer, replies and solved attempts by model) and
`traces.jsonl` (every message sent and its reply, one attempt per line).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from measure import (
    LEVEL,
    MAX_TOKENS,
    TEMPERATURE,
    TEST,
    TOP_P,
    TRACES,
    Missing,
    by_task,
    counts,
    p_value,
    run,
    score,
    solved,
    task_set,
    weights,
)

CANDIDATE = "candidate"
REFERENCE = "reference"
NOT_MEASURED = "no reference model on this machine"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=lambda text: task_set(text, "tasks"), required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    set_name, taskset = args.tasks

    try:
        models = {CANDIDATE: {"model": args.candidate, "weights": weights(args.ollama, args.candidate)}}
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2
    try:
        models[REFERENCE] = {"model": args.reference, "weights": weights(args.ollama, args.reference)}
    except Missing:
        models[REFERENCE] = {"model": args.reference, "weights": None, "not_measured": NOT_MEASURED}

    measured = [role for role, model in models.items() if model["weights"]]
    traces = {
        role: asyncio.run(
            run(taskset=taskset, skill=None, ollama=args.ollama, model=models[role]["model"], repeats=args.repeats)
        )
        for role in measured
    }
    tasks = {role: by_task(found) for role, found in traces.items()}

    report = {
        "verifiers": version("verifiers"),
        "models": models,
        "settings": {
            "temperature": TEMPERATURE,
            "top_p": TOP_P,
            "max_tokens": MAX_TOKENS,
            "thinking": True,
            "repeats": args.repeats,
        },
        "tasks": {set_name: len(tasks[CANDIDATE])},
        "arms": {role: {set_name: score(traces[role])} for role in measured},
        "test": TEST,
        "comparisons": [
            {
                "task_set": set_name,
                "arms": [REFERENCE, CANDIDATE],
                "difference": score(traces[CANDIDATE])["solved"] - score(traces[REFERENCE])["solved"],
                "p_value": (p := p_value(counts(tasks[REFERENCE]), counts(tasks[CANDIDATE]))),
                "within_chance": p >= LEVEL,
            }
        ]
        if REFERENCE in measured
        else [],
        "results": [
            {
                "task_set": set_name,
                "task": key,
                "answer": attempts[0].task.data.answer,
                **{
                    role: {
                        "solved": sum(map(solved, tasks[role][key])),
                        "replies": [trace.last_reply for trace in tasks[role][key]],
                    }
                    for role in measured
                },
            }
            for key, attempts in tasks[CANDIDATE].items()
        ],
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")

    with Path(TRACES).open("w") as out:
        for role, role_traces in traces.items():
            for trace in role_traces:
                record = {
                    "arm": role,
                    "model": models[role]["model"],
                    "task_set": set_name,
                    "task": trace.task.key,
                    "messages": [{"role": m.role, "content": m.content} for m in trace.messages],
                    "completion_tokens": trace.usage.completion_tokens if trace.usage else None,
                }
                out.write(json.dumps(record) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

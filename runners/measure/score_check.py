"""Checks that the scorer tells each Skill case's known-good answer from a wrong one.

    python score_check.py --set NAME DIR [--set NAME DIR ...] --report FILE

Scores every case file in each set's folder DIR with the scorer every Skill
measurement uses (`skill_tasks.reward`), with no model: the case's answer must pass,
and both an empty reply and the case's wrong answer must fail. A case with no wrong
answer cannot be checked.

Writes FILE, into the working folder: the scorer, each set's number of cases, and each
case's set, id and problems, an empty list when it passes. Exits 0 once FILE is
written, whatever it found.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from skill_tasks import reward

SCORER = "skill_tasks.reward: the reply, trimmed, is exactly the answer"


def passes(reply: str | None, answer: str) -> bool:
    return reward(reply, answer) == 1.0


def problems(case: dict) -> list[str]:
    """What keeps a case's score from telling a right answer from a wrong one."""
    found = []
    if not passes(case["answer"], case["answer"]):
        found.append("its answer does not score as passing")
    if passes("", case["answer"]):
        found.append("an empty reply scores as passing")
    if case.get("wrong") is None:
        found.append("it has no wrong answer to check")
    elif passes(case["wrong"], case["answer"]):
        found.append("its wrong answer scores as passing")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", nargs=2, action="append", metavar=("NAME", "DIR"), required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    sets = {}
    cases = []
    for name, folder in args.set:
        files = sorted(Path(folder).glob("*.json"))
        sets[name] = len(files)
        for path in files:
            case = json.loads(path.read_text())
            cases.append({"set": name, "case": path.stem, "problems": problems(case)})

    report = {"scorer": SCORER, "sets": sets, "cases": cases}
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

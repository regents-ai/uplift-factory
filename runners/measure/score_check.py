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

import proper_scoring
from skill_tasks import reward

SCORER = "skill_tasks.reward: the reply, trimmed, is exactly the answer"
SCORERS = {
    "exact": SCORER,
    "brier": "proper_scoring.score_brier: strictly proper Brier score (p - y)^2 over probabilities in [0, 1]",
    "crps": "proper_scoring.score_crps: strictly proper quantile CRPS 2 * mean(pinball_loss) over monotonic quantiles",
}


def passes(reply: str | None, answer: str) -> bool:
    return reward(reply, answer) == 1.0


def problems(case: dict, *, scorer: str = "exact") -> list[str]:
    """What keeps a case's score from telling a right answer from a wrong one."""
    if scorer == "brier":
        found: list[str] = []
        try:
            outcome = proper_scoring.parse_binary_outcome(case["answer"])
        except ValueError as exc:
            return [f"its answer is not a valid binary outcome: {exc}"]
        good_reply = case.get("good", str(outcome))
        good = proper_scoring.score_brier(good_reply, case["answer"])
        if not good["valid"] or good["score"] > 0.25:
            found.append("its known-good forecast does not beat climatology")
        empty = proper_scoring.score_brier("", case["answer"])
        if empty["valid"] or empty["score"] != 1.0:
            found.append("an empty reply does not fail closed")
        bad_range = proper_scoring.score_brier("1.5", case["answer"])
        if bad_range["valid"] or bad_range["score"] != 1.0:
            found.append("an out-of-range probability does not fail closed")
        wrong_reply = case.get("wrong")
        if wrong_reply is None:
            found.append("it has no wrong answer to check")
        else:
            wrong = proper_scoring.score_brier(wrong_reply, case["answer"])
            if wrong["valid"] and wrong["score"] <= good["score"]:
                found.append("its wrong forecast scores at least as well as its known-good forecast")
        return found

    if scorer == "crps":
        found = []
        try:
            realized = proper_scoring.parse_realized_value(case["answer"])
        except ValueError as exc:
            return [f"its answer is not a valid finite outcome: {exc}"]
        good_reply = case.get("good") or json.dumps({"0.1": realized, "0.5": realized, "0.9": realized})
        good = proper_scoring.score_crps(good_reply, case["answer"])
        if not good["valid"] or good["score"] is None:
            found.append("its known-good quantile forecast does not score as valid")
        empty = proper_scoring.score_crps("", case["answer"])
        if empty["valid"] or empty["reward"] != 0.0:
            found.append("an empty reply does not fail closed")
        crossed = proper_scoring.score_crps(
            json.dumps({"0.1": realized + 5.0, "0.5": realized, "0.9": realized - 5.0}),
            case["answer"],
        )
        if crossed["valid"] or crossed["reward"] != 0.0:
            found.append("a quantile-crossing forecast does not fail closed")
        wrong_reply = case.get("wrong")
        if wrong_reply is None:
            found.append("it has no wrong answer to check")
        else:
            wrong = proper_scoring.score_crps(wrong_reply, case["answer"])
            if good["valid"] and wrong["valid"] and wrong["score"] is not None and wrong["score"] <= good["score"]:
                found.append("its wrong forecast scores at least as well as its known-good forecast")
        return found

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
    parser.add_argument("--scorer", choices=("exact", "brier", "crps"), default="exact")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    sets = {}
    cases = []
    for name, folder in args.set:
        files = sorted(Path(folder).glob("*.json"))
        sets[name] = len(files)
        for path in files:
            case = json.loads(path.read_text())
            cases.append({"set": name, "case": path.stem, "problems": problems(case, scorer=args.scorer)})

    report = {"scorer": SCORERS[args.scorer], "sets": sets, "cases": cases}
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

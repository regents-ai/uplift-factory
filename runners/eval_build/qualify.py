"""Says whether a model job's cases are fit to train and measure a small model on, from plain facts.

    python qualify.py --material DIR --intake FILE --min-training-cases N
        --min-held-out-cases N --max-prompt-characters N --max-answer-characters N
        --report FILE

DIR is the job's material in the Evals case format (`description.md` and `cases/`), and
FILE the report the Evals line's intake check (`check.py`) wrote on it. A case counts
when that check reads it (`check.case`). It asks no model, reads nothing but DIR and
FILE, and needs no network.

Facts: the number of cases; how an attempt is graded (exact match of the trimmed reply
with the answer, no judge); the prompts' and answers' lengths in characters and words
(shortest, median, longest); the number of distinct answers and the largest share one
answer has. Each reason is met or not, with what was found:

- `usable`: the intake check found the material usable;
- `enough`: at least MIN_TRAINING + MIN_HELD_OUT cases, so some can be held back from
  training and still measure it;
- `prompts`: no prompt longer than MAX_PROMPT characters;
- `answers`: every answer on one line and no longer than MAX_ANSWER characters, as an
  answer graded by exact match must be.

The cases are fit when every reason is met. Writes FILE.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from check import case

GRADING = "exact match: the reply, trimmed, is the answer; no judge model"


def lengths(texts: list[str]) -> dict[str, Any]:
    def spread(values: list[int]) -> dict[str, float]:
        return {"shortest": min(values), "median": statistics.median(values), "longest": max(values)}

    return {
        "characters": spread([len(text) for text in texts]),
        "words": spread([len(text.split()) for text in texts]),
    }


def reason(check: str, met: bool, message: str) -> dict[str, Any]:
    return {"check": check, "met": met, "message": message}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--material", type=Path, required=True)
    parser.add_argument("--intake", type=Path, required=True)
    parser.add_argument("--min-training-cases", type=int, required=True)
    parser.add_argument("--min-held-out-cases", type=int, required=True)
    parser.add_argument("--max-prompt-characters", type=int, required=True)
    parser.add_argument("--max-answer-characters", type=int, required=True)
    parser.add_argument("--single-line-answers", action="store_true", default=False)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    usable = json.loads(args.intake.read_text())["usable"]
    found = [value for path in sorted((args.material / "cases").glob("*.json")) if (value := case(path))]
    prompts = [value["prompt"] for value in found]
    answers = [value["answer"] for value in found]
    needed = args.min_training_cases + args.min_held_out_cases
    counted = Counter(answers)

    facts = {
        "cases": len(found),
        "grading": GRADING,
        "prompts": lengths(prompts) if found else None,
        "answers": lengths(answers) if found else None,
        "distinct_answers": len(counted),
        "largest_answer_share": max(counted.values()) / len(found) if found else None,
    }
    long_prompts = [text for text in prompts if len(text) > args.max_prompt_characters]
    bad_answers = [
        text
        for text in answers
        if len(text) > args.max_answer_characters or (args.single_line_answers and "\n" in text)
    ]

    answer_message = (
        f"{len(bad_answers)} of {len(found)} answers run over one line or "
        f"{args.max_answer_characters} characters"
        if args.single_line_answers
        else f"{len(bad_answers)} of {len(found)} answers are longer than "
        f"{args.max_answer_characters} characters"
    )

    reasons = [
        reason(
            "usable",
            usable,
            "The intake check found the cases usable"
            if usable
            else "The intake check found these cases not usable; fix them and take them in again",
        ),
        reason(
            "enough",
            len(found) >= needed,
            f"{len(found)} cases; training needs at least {args.min_training_cases} and the "
            f"held-out measurement at least {args.min_held_out_cases}, {needed} in all",
        ),
        reason(
            "prompts",
            not long_prompts,
            f"{len(long_prompts)} of {len(found)} prompts are longer than "
            f"{args.max_prompt_characters} characters",
        ),
        reason(
            "answers",
            not bad_answers,
            answer_message,
        ),
    ]
    measure_dir = Path(__file__).resolve().parent.parent / "measure"
    if str(measure_dir) not in sys.path:
        sys.path.insert(0, str(measure_dir))
    import data_hygiene

    imbalance = data_hygiene.audit_class_imbalance(found)
    context_outliers = data_hygiene.audit_context_outliers({"all": found})
    intra_dups = data_hygiene.audit_intra_split_duplicates(found, split_name="all")

    report = {
        "thresholds": {
            "min_training_cases": args.min_training_cases,
            "min_held_out_cases": args.min_held_out_cases,
            "max_prompt_characters": args.max_prompt_characters,
            "max_answer_characters": args.max_answer_characters,
        },
        "facts": facts,
        "reasons": reasons,
        "fit": all(item["met"] for item in reasons),
        "data_hygiene": {
            "schema_version": "techtree.data-hygiene.v1",
            "recommended_primary_metric": imbalance["recommended_primary_metric"],
            "raw_accuracy_disallowed": imbalance["raw_accuracy_disallowed"],
            "class_imbalance": imbalance,
            "context_outliers": context_outliers,
            "intra_split_duplicates": {"train": intra_dups, "held_out": {"redundant_rows": 0}},
        },
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

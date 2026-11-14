"""Summarises a measurement file written by baseline.py.

    uv run --no-project python /tmp/tt-experiment-1114/scripts/summarise.py FILE.jsonl [--cases DIR] [--failures]

Prints the solved share per repeat, token and time totals, and (with --failures) each
failed attempt beside its recorded answer.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--failures", action="store_true")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.file.read_text().splitlines() if line.strip()]
    by_repeat = collections.defaultdict(list)
    for row in rows:
        by_repeat[row["repeat"]].append(row)
    for repeat, group in sorted(by_repeat.items()):
        solved = sum(r["solved"] for r in group)
        errors = sum(r["error"] is not None for r in group)
        print(f"repeat {repeat}: {solved}/{len(group)} solved ({solved / len(group):.1%}), errors {errors}")
    prompt_tokens = sum(r["prompt_tokens"] or 0 for r in rows)
    completion_tokens = sum(r["completion_tokens"] or 0 for r in rows)
    seconds = sum(r["seconds"] or 0 for r in rows)
    print(f"attempts {len(rows)}, prompt tokens {prompt_tokens}, completion tokens {completion_tokens}, model time {seconds / 60:.1f} min")
    per_case = collections.defaultdict(list)
    for row in rows:
        per_case[row["case"]].append(row["solved"])
    always = sum(all(v) for v in per_case.values())
    never = sum(not any(v) for v in per_case.values())
    print(f"cases {len(per_case)}: always solved {always}, never solved {never}, mixed {len(per_case) - always - never}")
    if args.failures:
        for row in rows:
            if row["solved"]:
                continue
            answer = ""
            if args.cases:
                answer = json.loads((args.cases / f"{row['case']}.json").read_text())["answer"]
            reply = (row["reply"] or "").strip().replace("\n", " ")[:120]
            print(f"  r{row['repeat']} {row['case']:<40} want {answer!r:<28} got {reply!r}")


if __name__ == "__main__":
    main()

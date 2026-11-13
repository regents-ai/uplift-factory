"""Checks that an eval's material can become a suite: its shape, its duplicates, its size.

    python check.py --material DIR --min-cases N --report FILE

DIR holds `description.md`, what the customer's agent does, and `cases/`, one
`<id>.json` file per case: a JSON object with a `prompt` (the input, as the agent is
asked it) and its known-good `answer`, both text and nothing else. An attempt passes
when its reply, with the whitespace around it removed, is exactly the answer, so:

- `description`: description.md must hold some text;
- `shape`: each case file must be such an object, with neither field empty;
- `spaces`: an answer must have no whitespace around it, or no reply could match it;
- `duplicate`: no prompt may be in two cases (with the same answer, the case counts
  twice; with another, the cases contradict each other);
- `too_few`: at least N usable cases, so one case is not most of the score.

Writes FILE: the number of case files, whether the material is usable (no findings),
and each finding with the cases it names. Reads nothing but DIR and needs no network.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


def case(path: Path) -> dict[str, str] | None:
    try:
        value = json.loads(path.read_text())
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not (isinstance(value, dict) and set(value) == {"prompt", "answer"}):
        return None
    if not all(isinstance(field, str) and field.strip() for field in value.values()):
        return None
    return value


def finding(check: str, cases: list[str], message: str) -> dict[str, Any]:
    return {"check": check, "cases": cases, "message": message}


def findings(material: Path, min_cases: int) -> tuple[int, list[dict[str, Any]]]:
    found = []
    description = material / "description.md"
    if not (description.is_file() and description.read_text().strip()):
        found.append(finding("description", [], "description.md says nothing about the work"))

    paths = sorted((material / "cases").glob("*.json"))
    cases = {path.stem: case(path) for path in paths}

    unreadable = [key for key, value in cases.items() if value is None]
    if unreadable:
        found.append(
            finding("shape", unreadable, "Each case is one JSON object with a prompt and its answer, both text")
        )
    usable = {key: value for key, value in cases.items() if value is not None}

    spaced = [key for key, value in usable.items() if value["answer"] != value["answer"].strip()]
    if spaced:
        found.append(finding("spaces", spaced, "An answer has spaces or line breaks around it, so no reply can match it"))

    by_prompt: dict[str, list[str]] = defaultdict(list)
    for key, value in usable.items():
        by_prompt[value["prompt"].strip()].append(key)
    for keys in by_prompt.values():
        if len(keys) > 1:
            answers = {usable[key]["answer"] for key in keys}
            message = (
                "The same prompt is in more than one case"
                if len(answers) == 1
                else "The same prompt has different answers"
            )
            found.append(finding("duplicate", keys, message))

    if len(usable) < min_cases:
        found.append(
            finding("too_few", [], f"{len(usable)} usable cases; a suite needs at least {min_cases}")
        )
    return len(paths), found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--material", type=Path, required=True)
    parser.add_argument("--min-cases", type=int, required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    count, found = findings(args.material, args.min_cases)
    report = {"cases": count, "min_cases": args.min_cases, "usable": not found, "findings": found}
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

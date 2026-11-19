"""Builds Harbor tasks from an explicit list of CSV deduplication examples.

The intake source gives environment-cases.json and examples/<file>.csv. Each
case chooses exact, trimmed or by-column deduplication. This generator reads
only bounded data files. It never interprets a Skill or runs supplied code.
The engine checks the generated tasks with Harbor and runs its soundness tests
before measuring an agent on them.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
from pathlib import Path

FORMAT = "csv-dedupe/1"
MAX_CASES = 32
MAX_BYTES = 64 * 1024
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
CSV_NAME = re.compile(r"[a-zA-Z0-9_-]{1,60}\.csv")
IMAGE = re.compile(r"[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}")
CHECK = """import csv
from pathlib import Path

path = Path("/app/result.csv")
if path.is_symlink() or not path.is_file() or path.stat().st_size > 131072:
    raise SystemExit(1)
with path.open(newline="", encoding="utf-8") as file:
    raise SystemExit(int(list(csv.reader(file, strict=True)) != EXPECTED))
"""
VERIFY = """#!/bin/bash
mkdir -p /logs/verifier
if python3 /tests/check.py; then echo 1; else echo 0; fi > /logs/verifier/reward.txt
"""


class Refused(ValueError):
    """Unusable input, recorded without the customer's case contents."""


def read(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise Refused(f"{path.name} must be a regular file inside the intake")
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Refused(f"{path.name} is larger than {MAX_BYTES} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refused(f"{path.name} must be UTF-8") from error


def manifest(source: Path, wanted: int) -> list[dict]:
    try:
        data = json.loads(read(source / "environment-cases.json"))
    except (ValueError, RecursionError) as error:
        if isinstance(error, Refused):
            raise
        raise Refused("environment-cases.json is not valid JSON") from error
    if type(data) is not dict or set(data) != {"format", "cases"} or data["format"] != FORMAT:
        raise Refused("environment-cases.json must declare format csv-dedupe/1 and its cases")
    cases = data["cases"]
    if type(cases) is not list or len(cases) != wanted or not 1 <= wanted <= MAX_CASES:
        raise Refused(f"Give exactly the agreed number of cases (between 1 and {MAX_CASES})")
    return cases


def fields(case: dict) -> tuple[str, str, str, str | None]:
    if type(case) is not dict or not {"id", "file", "operation"} <= set(case):
        raise Refused("Each case needs an id, a file and an operation")
    name, file, operation = (case[field] for field in ("id", "file", "operation"))
    if not isinstance(name, str) or len(name) > 63 or not NAME.fullmatch(name):
        raise Refused("Case ids must be lowercase words or digits joined by hyphens")
    if not isinstance(file, str) or not CSV_NAME.fullmatch(file):
        raise Refused("Case files must name a .csv file directly in examples/")
    if operation not in ("exact", "trimmed", "by-column"):
        raise Refused(f"{name}: operation must be exact, trimmed or by-column")
    extra = set(case) - {"id", "file", "operation"}
    column = case.get("column")
    if operation == "by-column":
        if extra != {"column"} or not isinstance(column, str) or not column:
            raise Refused(f"{name}: by-column needs one column name")
    elif extra:
        raise Refused(f"{name}: unexpected entries for this operation")
    return name, file, operation, column


def rows_of(contents: str, name: str) -> list[list[str]]:
    try:
        rows = list(csv.reader(io.StringIO(contents, newline=""), strict=True))
    except csv.Error as error:
        raise Refused(f"{name}: the example is not valid CSV") from error
    if (
        len(rows) < 3
        or len(rows) > 1025
        or not rows[0]
        or len(rows[0]) > 32
        or any(len(row) != len(rows[0]) for row in rows)
        or any(not header for header in rows[0])
        or len(set(rows[0])) != len(rows[0])
    ):
        raise Refused(f"{name}: use a unique header and 2 to 1024 equal-width data rows")
    return rows


def expected(rows: list[list[str]], operation: str, column: str | None, name: str) -> list[list[str]]:
    header, *data = rows
    if operation == "by-column" and column not in header:
        raise Refused(f"{name}: the selected column is absent")
    index = header.index(column) if operation == "by-column" else None
    if operation == "trimmed":
        data = [[cell.strip() for cell in row] for row in data]
    output = [header]
    seen = set()
    for row in data:
        key = row[index] if index is not None else tuple(row)
        if key not in seen:
            output.append(row)
            seen.add(key)
    if len(output) == len(rows):
        raise Refused(f"{name}: the example needs at least one duplicate under its operation")
    return output


def answer_for(operation: str, column: str | None) -> str:
    if operation == "by-column":
        return f"Keep the first row for each value of column {json.dumps(column)}."
    if operation == "trimmed":
        return "Trim whitespace from each field in each data row, then keep the first of each distinct trimmed row."
    return "Keep the first of each distinct row, comparing all fields exactly."


def write_task(folder: Path, name: str, image: str, instruction: str, source: str, output: list[list[str]]) -> None:
    for part in ("environment", "tests", "solution"):
        (folder / part).mkdir(parents=True, exist_ok=False)
    (folder / "task.toml").write_text(
        f'schema_version = "1.4"\n\n'
        f'[task]\nname = "techtree/csv-{name}"\ndescription = "Deduplicate CSV rows."\n\n'
        '[verifier]\ntimeout_sec = 60.0\n\n'
        '[agent]\ntimeout_sec = 300.0\n\n'
        f'[environment]\ndocker_image = "{image}"\nworkdir = "/app"\n'
        'network_mode = "no-network"\ncpus = 1\nmemory_mb = 1024\n',
        encoding="utf-8",
    )
    (folder / "instruction.md").write_text(
        "Read /app/input.csv and write /app/result.csv. Keep the original header and row order.\n"
        + instruction + "\n",
        encoding="utf-8",
    )
    (folder / "environment" / "input.csv").write_text(source, encoding="utf-8", newline="")
    (folder / "tests" / "test.sh").write_text(VERIFY, encoding="utf-8")
    (folder / "tests" / "check.py").write_text(f"EXPECTED = {output!r}\n" + CHECK, encoding="utf-8")
    verified = io.StringIO(newline="")
    csv.writer(verified, lineterminator="\r\n").writerows(output)
    # Quote the fixture as a string literal so a value can never become shell syntax.
    (folder / "solution" / "solve.sh").write_text(
        "#!/bin/bash\npython3 - <<'PYTHON'\nfrom pathlib import Path\n"
        f"Path('/app/result.csv').write_bytes({verified.getvalue().encode()!r})\nPYTHON\n",
        encoding="utf-8",
    )


def generate(source: Path, image: str, wanted: int, tasks: Path) -> dict:
    if len(image) > 255 or not IMAGE.fullmatch(image):
        raise Refused("Give an already installed Python image named by digest alone")
    cases = manifest(source, wanted)
    examples = source / "examples"
    if examples.is_symlink() or not examples.is_dir():
        raise Refused("The intake must hold a regular examples/ directory")
    recipes = []
    names = set()
    for case in cases:
        name, file, operation, column = fields(case)
        if name in names:
            raise Refused(f"{name}: a case id appears more than once")
        names.add(name)
        contents = read(examples / file)
        answer = expected(rows_of(contents, name), operation, column, name)
        recipes.append((name, answer_for(operation, column), contents, answer))
    tasks.mkdir(exist_ok=False)
    for name, instruction, contents, answer in recipes:
        write_task(tasks / name, name, image, instruction, contents, answer)
    return {"usable": True, "format": FORMAT, "tasks": sorted(names), "image": image}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--wanted", type=int, required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = generate(args.source, args.image, args.wanted, args.tasks)
    except Refused as error:
        report = {"usable": False, "reason": str(error)}
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

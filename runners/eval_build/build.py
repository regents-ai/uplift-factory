"""Packages an eval's cases as a Prime Intellect Verifiers environment, without publishing it.

    python build.py --material DIR --package NAME --statement TEXT --report FILE [--reject ID ...]

DIR is the eval's material, checked at intake: `description.md` and `cases/<id>.json`.
Each `--reject ID` leaves the case `ID` out, as the job's review rejected it.
Writes, into the working folder:

- `environment/`: the package, in the shape Verifiers documents for an environment
  ("Building environments", Verifiers 0.5.0) and the Environments Hub takes with
  `prime env push`: `pyproject.toml` (its name, version, description, the Verifiers it
  needs and Hatchling as its build backend), `README.md` (the work, the cases, the
  scoring and the agreed meaning of a pass), and `src/<module>/`, whose `__init__.py`
  exports the taskset (`package/taskset.py`) and whose `cases/` holds the cases;
- `validation/`: Verifiers' own model-free check of the package (`vf-validate`): on
  every case, the known-good answer passes and an untouched attempt fails;
- `dist/`: the package's wheel, built by Hatchling, as the Hub would build it;
- FILE: the package's name, version and id, the number of cases, the rejected cases,
  the validation's counts and the wheel's name.

A package whose validation does not pass on every case says so on its last line and
exits with status 1. Needs no network and no model.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from verifiers.v1.cli import validate

import reward_ledger

ENVIRONMENT = Path("environment")
VALIDATION = Path("validation")
DIST = Path("dist")
VERSION = "0.1.0"
TEMPLATE = Path(__file__).parent / "package" / "taskset.py"


def pyproject(name: str, module: str, cases: int) -> str:
    return f"""[project]
name = "{name}"
version = "{VERSION}"
description = "{name}: {cases} cases with known-good answers, scored by exact match (single turn)."
readme = "README.md"
requires-python = ">=3.11"
dependencies = ["verifiers=={version("verifiers")}"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/{module}"]
"""


def readme(name: str, module: str, description: str, statement: str, cases: int) -> str:
    return f"""# {name}

A single-turn environment for [Verifiers](https://github.com/PrimeIntellect-ai/verifiers)
{version("verifiers")}.

## Work

{description.strip()}

## Cases

{cases} cases, each a prompt with one known-good answer, one `<id>.json` file each in
`src/{module}/cases/`.

## Scoring

- `exact` (reward): 1 when the reply, with the whitespace around it removed, is exactly
  the case's answer; otherwise 0. No judge model scores anything.

A pass, as agreed: {statement.strip()}

## Load

```toml
[env.taskset]
id = "{name}"
```

The package exports its taskset and no harness: the agent under test brings its own.
"""


def write(material: Path, name: str, statement: str, rejected: list[str]) -> tuple[str, int]:
    module = name.replace("-", "_")
    source = ENVIRONMENT / "src" / module
    shutil.copytree(
        material / "cases",
        source / "cases",
        ignore=lambda _folder, files: [file for file in files if Path(file).stem in rejected],
    )
    shutil.copy(TEMPLATE, source / "taskset.py")
    (source / "__init__.py").write_text(
        'from .taskset import Cases\n\n__all__ = ["Cases"]\n'
    )
    cases = len(list((source / "cases").glob("*.json")))
    (ENVIRONMENT / "pyproject.toml").write_text(pyproject(name, module, cases))
    description = (material / "description.md").read_text()
    (ENVIRONMENT / "README.md").write_text(readme(name, module, description, statement, cases))
    return module, cases


def validated(name: str, module: str) -> dict[str, int]:
    """Verifiers' gold and noop checks of every case, with the package loaded from its
    source folder by its name, as installed, leaving no compiled files in it."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str((ENVIRONMENT / "src").resolve()))
    validate.main([name, "--runtime.type", "subprocess", "-o", str(VALIDATION), "--run.dir", module])
    summary = json.loads((VALIDATION / module / validate.SUMMARY_FILE).read_text())
    return {
        "cases": summary["total"],
        "valid": summary["outcomes"]["valid"],
        "gold": summary["checks"]["gold"]["valid"],
        "noop": summary["checks"]["noop"]["valid"],
    }


def wheel() -> str:
    subprocess.run(
        [sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-d", str(DIST.resolve())],
        cwd=ENVIRONMENT,
        check=True,
    )
    [built] = DIST.glob("*.whl")
    return built.name


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--material", type=Path, required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--statement", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--reject", action="append", default=[])
    args = parser.parse_args()

    module, cases = write(args.material, args.package, args.statement, args.reject)
    validation = validated(args.package, module)
    if validation["valid"] != cases:
        print(
            f"Verifiers' validation passed {validation['valid']} of {cases} cases; "
            f"see {VALIDATION / module / validate.RESULTS_FILE}",
            file=sys.stderr,
        )
        return 1

    ledger = reward_ledger.build_reward_ledger(
        candidate=args.package,
        components=[
            reward_ledger.RewardComponent.from_scores(
                "vf_validate_gold",
                baseline=0.0,
                candidate=validation["gold"] / cases if cases else 0.0,
                raw={"gold": validation["gold"], "cases": cases},
            ),
            reward_ledger.RewardComponent.from_scores(
                "vf_validate_noop",
                baseline=0.0,
                candidate=validation["noop"] / cases if cases else 0.0,
                raw={"noop": validation["noop"], "cases": cases},
            ),
        ],
    ).to_dict()

    report = {
        "package": args.package,
        "module": module,
        "version": VERSION,
        "verifiers": version("verifiers"),
        "hatchling": version("hatchling"),
        "environment": str(ENVIRONMENT),
        "cases": cases,
        "rejected": sorted(args.reject),
        "validation": validation,
        "reward_ledger": ledger,
        "wheel": str(DIST / wheel()),
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Checks the tasks an operator supplies for an environment, with Harbor's own task loader.

    python tasks.py --tasks DIR --wanted N --report FILE

DIR holds one folder per task in Harbor's task format (Harbor 0.24.0, task schema 1.4):
`instruction.md`, `task.toml`, `environment/` (how the task's container is built),
`tests/test.sh` (the check, which writes the task's reward) and `solution/solve.sh` (a
known-good solution). Each task is loaded as Harbor loads it (`harbor.models.task.task.
Task`), which reads `task.toml` against Harbor's schema and checks that the tests and
the solution stay inside the task's folder. Then:

- `harbor`: Harbor refuses to load the task, with its reason;
- `instruction`: the task asks nothing (an empty `instruction.md`);
- `solution`: the task has no known-good solution (`solution/solve.sh`), so it cannot
  be shown to be sound;
- `network`: the task's environment, agent or check may reach the network: every one
  must be Harbor's `no-network`, as the factory runs nothing with a network;
- `too_few`: fewer usable tasks than the N agreed.

Writes FILE: Harbor's version, the number of task folders, the number agreed, the usable
tasks by name, whether the set is usable (no findings), and each finding with the tasks
it names. Runs no task, starts no container, and needs no network.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from harbor.models.task.config import NetworkMode
from harbor.models.task.task import Task

CHECKS = {
    "harbor": "Harbor cannot load the task",
    "instruction": "The task's instruction.md asks nothing",
    "solution": "The task has no known-good solution, solution/solve.sh",
    "network": "The task may reach the network; set network_mode = \"no-network\"",
}


def problems(folder: Path) -> list[tuple[str, str]]:
    """What is wrong with the task in `folder`, as (check, detail) pairs."""
    try:
        task = Task(folder)
    except Exception as error:  # Harbor's loader raises whatever its parsers raise.
        reason = str(error).strip()
        return [("harbor", reason.splitlines()[0] if reason else type(error).__name__)]

    found = []
    if not task.has_steps and not task.instruction.strip():
        found.append(("instruction", ""))
    if task.paths.discovered_solve_path is None:
        found.append(("solution", ""))
    config = task.config
    phases = [config.environment.network_mode, config.agent.network_mode, config.verifier.network_mode]
    if config.verifier.environment is not None:
        phases.append(config.verifier.environment.network_mode)
    if any(mode not in (None, NetworkMode.NO_NETWORK) for mode in phases):
        found.append(("network", ""))
    return found


def check(tasks: Path, wanted: int) -> dict[str, Any]:
    folders = sorted(path for path in tasks.iterdir() if path.is_dir())
    by_task = {folder.name: problems(folder) for folder in folders}
    usable = [name for name, found in by_task.items() if not found]

    findings = []
    for check_name, message in CHECKS.items():
        named = [(name, detail) for name, found in by_task.items() for check, detail in found if check == check_name]
        if named:
            findings.append(
                {
                    "check": check_name,
                    "tasks": [name for name, _detail in named],
                    "message": message,
                    "details": {name: detail for name, detail in named if detail},
                }
            )
    if len(usable) < wanted:
        findings.append(
            {
                "check": "too_few",
                "tasks": [],
                "message": f"{len(usable)} usable tasks; {wanted} were agreed",
                "details": {},
            }
        )
    return {
        "harbor": version("harbor"),
        "tasks": len(folders),
        "wanted": wanted,
        "usable_tasks": usable,
        "usable": not findings,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--wanted", type=int, required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    report = check(args.tasks, args.wanted)
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

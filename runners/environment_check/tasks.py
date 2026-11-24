"""Checks the tasks an operator supplies for an environment, with Harbor's own task loader.

    python tasks.py --tasks DIR --wanted N --report FILE

DIR holds one folder per task in Harbor's task format (Harbor 0.27.0, task schema 1.4):
`instruction.md`, `task.toml` (whose `[environment]` names the task's image by digest
alone, `docker_image = "name@sha256:..."`, with no tag), `environment/` (files copied
into the task's container), `tests/test.sh` (the check, which writes the task's reward) and
`solution/solve.sh` (a known-good solution). Each task is loaded as Harbor loads it
(`harbor.models.task.task.Task`), which reads `task.toml` against Harbor's schema and
checks that the tests and the solution stay inside the task's folder. Then:

- `harbor`: Harbor refuses to load the task, with its reason;
- `instruction`: the task asks nothing (an empty `instruction.md`);
- `solution`: the task has no known-good solution (`solution/solve.sh`), so it cannot
  be shown to be sound;
- `shape`: the task has steps, or its check runs in a container of its own: the
  factory runs each task as one step, checked in the task's own container;
- `network`: the task's environment, agent or check may reach the network: every one
  must be Harbor's `no-network`, as the factory runs nothing with a network;
- `image`: the task's container is not an image named by digest alone, or would be
  built (`environment/Dockerfile`) or run beside services of its own
  (`environment/docker-compose.yaml`), as nothing is built or pulled during a job
  (`no_network_docker.definition_problem`);
- `host_settings`: the task asks for environment variables, MCP servers or custom
  artifact collection;
- `too_few`: fewer usable tasks than the N agreed.

Whether the image is on this machine is known only to Docker, which this check does not
reach: the soundness check (`soundness.py`) refuses a task whose image is not.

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
from harbor.models.task.verifier_mode import task_has_any_separate_verifier

from no_network_docker import definition_problem
from trials import host_settings_problem

CHECKS = {
    "harbor": "Harbor cannot load the task",
    "instruction": "The task's instruction.md asks nothing",
    "solution": "The task has no known-good solution, solution/solve.sh",
    "shape": "The task must be one step, checked in its own container",
    "network": "The task may reach the network; set network_mode = \"no-network\"",
    "image": "The task's container must be an image already built, named by digest alone",
    "host_settings": "The task asks for unsupported host settings",
}


def problems(folder: Path) -> list[tuple[str, str]]:
    """What is wrong with the task in `folder`, as (check, detail) pairs."""
    try:
        task = Task(folder)
    except Exception as error:  # Harbor's loader raises whatever its parsers raise.
        reason = str(error).strip()
        return [("harbor", reason.splitlines()[0] if reason else type(error).__name__)]

    config = task.config
    if task.has_steps:
        return [("shape", "it has steps")]
    found = []
    if not task.instruction.strip():
        found.append(("instruction", ""))
    if task.paths.discovered_solve_path is None:
        found.append(("solution", ""))
    if task_has_any_separate_verifier(config):
        found.append(("shape", "its check runs in a container of its own"))
    phases = [config.environment.network_mode, config.agent.network_mode, config.verifier.network_mode]
    if any(mode not in (None, NetworkMode.NO_NETWORK) for mode in phases):
        found.append(("network", ""))
    image = definition_problem(task.paths.environment_dir, config.environment.docker_image)
    if image is not None:
        found.append(("image", image))
    if problem := host_settings_problem(config):
        found.append(("host_settings", problem))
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

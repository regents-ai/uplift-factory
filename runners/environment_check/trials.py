"""What the soundness check and the baseline share: Harbor's own trials of tasks, each in
`no_network_docker.NoNetworkDockerEnvironment`, and every container Docker starts while
they run, with its network as Docker reports it.

Every trial is built before any runs, so a task Harbor refuses is refused before
anything starts. The trials then run one after another, and `Containers` reads each
container Docker starts from Docker's own event stream and asks Docker for its network
mode while it runs. The step fails (`Broken`) unless Docker started exactly one container
for each trial, every one read back from Docker with network mode `none`, and none is
left once the trials end. Docker reports every container started on this machine, so a
container another program starts while the trials run fails the step too.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import signal
import stat
import subprocess
import time
from collections.abc import Awaitable
from importlib.metadata import version
from pathlib import Path
from typing import Any

from harbor.models.trial.config import AgentConfig, EnvironmentConfig, TaskConfig, TrialConfig
from harbor.models.trial.result import TrialResult
from harbor.models.task.config import TaskConfig as TaskDefinition
from harbor.models.task.task import Task
from harbor.models.task.verifier_mode import task_has_any_separate_verifier
from harbor.trial.trial import Trial

from no_network_docker import IMPORT_PATH, Refused


class Broken(Exception):
    """The step has no honest result, and why."""


def host_settings_problem(config: TaskDefinition) -> str | None:
    """Refuse task settings that request host-side setup or collection."""
    if config.environment.env or config.verifier.env or config.solution.env:
        return "task-defined environment variables are not supported"
    if config.environment.mcp_servers:
        return "task-defined MCP servers are not supported"
    if config.artifacts or config.verifier.collect:
        return "task-defined artifact collection is not supported"
    return None


def task_files(task: Path) -> dict[str, str]:
    """Fingerprint the exact task files a report can hand over."""
    if task.is_symlink() or not task.is_dir():
        raise Refused("the task must be a regular directory")

    hashes = {}
    try:
        for directory, folders, files in task.walk(on_error=_raise):
            for name in folders + files:
                path = directory / name
                kind = path.lstat().st_mode
                if stat.S_ISDIR(kind):
                    continue
                if not stat.S_ISREG(kind) or name in {".env", ".env.local", ".envrc"}:
                    raise Refused("task files must be regular files without local environment settings")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                hashes[path.relative_to(task).as_posix()] = digest
    except OSError as error:
        raise Refused("the task files could not be read") from error
    return dict(sorted(hashes.items()))


def _raise(error: OSError) -> None:
    raise error


async def trial(task: Path, agent: AgentConfig, name: str, trials: Path) -> Trial:
    """Harbor's trial of the task in `task` with `agent`, built and checked; nothing has started."""
    definition = Task(task)
    if definition.has_steps or task_has_any_separate_verifier(definition.config):
        raise Refused("each task must have one step and use a shared verifier container")
    if problem := host_settings_problem(definition.config):
        raise Refused(problem)
    return await Trial.create(
        TrialConfig(
            task=TaskConfig(path=task),
            trial_name=name,
            trials_dir=trials,
            agent=agent,
            environment=EnvironmentConfig(import_path=IMPORT_PATH),
        )
    )


def reward(result: TrialResult) -> float | None:
    """The reward the task's check gave the trial, or None when it gave none."""
    rewards = result.verifier_result.rewards if result.verifier_result else None
    return rewards.get("reward") if rewards else None


def failure(result: TrialResult) -> str:
    """What went wrong in the trial, on one line."""
    info = result.exception_info
    if info is None:
        return "its check wrote no reward"
    message = info.exception_message.strip()
    return f"{info.exception_type}: {message.splitlines()[0]}" if message else info.exception_type


def started(result: TrialResult) -> None:
    """Fails the step when the trial's container never got as far as its agent."""
    if result.agent_execution is None:
        raise Broken(f"{result.trial_name} did not start: {failure(result)}")


def docker() -> str:
    """The Docker Engine's version."""
    return subprocess.run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def versions() -> dict[str, str]:
    return {"harbor": version("harbor"), "docker": docker()}


async def inspect(container: str) -> dict[str, Any]:
    """The container's name, image and network mode, as Docker reports them now."""
    process = await asyncio.create_subprocess_exec(
        "docker",
        "container",
        "inspect",
        "--format",
        "{{json .Name}} {{json .Config.Image}} {{json .HostConfig.NetworkMode}}",
        container,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await process.communicate()
    if process.returncode != 0:
        return {"id": container, "name": None, "image": None, "network": None}
    name, image, network = (json.loads(part) for part in output.decode().split(" "))
    return {"id": container, "name": name.lstrip("/"), "image": image, "network": network}


class Containers:
    """Every container Docker starts while this is open, from Docker's event stream, each
    with its network mode as Docker reports it while the container runs."""

    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    async def __aenter__(self) -> Containers:
        # The stream starts from this moment, whenever Docker begins sending it.
        since = f"{time.time():.6f}"
        self._events = await asyncio.create_subprocess_exec(
            *["docker", "events", "--since", since, "--filter", "type=container"],
            *["--filter", "event=start", "--format", "{{.Actor.ID}}"],
            stdout=asyncio.subprocess.PIPE,
        )
        self._reading = asyncio.create_task(self._read())
        return self

    async def _read(self) -> None:
        assert self._events.stdout is not None
        async for line in self._events.stdout:
            self.seen.append(await inspect(line.decode().strip()))

    async def __aexit__(self, *_exc: object) -> None:
        self._events.terminate()
        await self._events.wait()
        await self._reading

    def check(self, trials: int) -> dict[str, Any]:
        """What Docker started, once every trial has ended; `Broken` unless it was one
        container for each trial, every one with no network, and none is left."""
        gone = [c["id"][:12] for c in self.seen if c["network"] is None]
        if gone:
            raise Broken(f"Docker removed a container before its network could be read: {', '.join(gone)}")
        networked = [f"{c['name']} ({c['network']})" for c in self.seen if c["network"] != "none"]
        if networked:
            raise Broken(f"a container ran with a network other than none: {', '.join(networked)}")
        if len(self.seen) != trials:
            raise Broken(f"Docker started {len(self.seen)} containers for {trials} trials")
        present = subprocess.run(
            ["docker", "ps", "--all", "--quiet", "--no-trunc"], capture_output=True, text=True, check=True
        ).stdout.split()
        left = [c["name"] for c in self.seen if c["id"] in present]
        if left:
            raise Broken(f"containers were left behind: {', '.join(left)}")
        return {"started": len(self.seen), "network": "none", "left": 0, "containers": self.seen}


def run(main: Awaitable[int]) -> int:
    """Runs `main`, cancelled by a SIGTERM so that Harbor stops and removes the containers
    of the trial under way, as it does for a cancelled trial; `Broken` ends it with its
    reason as its last line and status 1."""

    async def cancellable() -> int:
        loop = asyncio.get_running_loop()
        task = asyncio.ensure_future(main)
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
        return await task

    try:
        return asyncio.run(cancellable())
    except Broken as broken:
        print(broken)
        return 1

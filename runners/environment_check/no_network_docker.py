"""Harbor's local Docker environment, with no network for any container and nothing
pulled or built.

The factory's soundness check and baseline (`soundness.py`, `baseline.py`) run each task
with Harbor's own trial runner, agents and checks, in this environment, which Harbor's
trial configuration names by its import path (`no_network_docker:NoNetworkDockerEnvironment`).
It is Harbor 0.31.0's `DockerEnvironment` with these internals replaced:

- `_requires_egress_control`: always false, so Harbor never starts its network-control
  helper container, nor the container it runs first to probe Docker's kernel for it;
- `_docker_compose_paths`: Harbor's own `docker-compose-no-network.yaml`
  (`network_mode: none` for the task's container) and `docker-compose-no-pull.yaml`
  (`pull_policy: never`) laid over the files Harbor chose, so the container has no
  network at all and Docker never fetches its image;
- `validate_network_policy_support`: every network policy but Harbor's `no-network` is
  refused, so a task whose environment, agent or check asks for another network mode is
  refused, never run with less than it asked for;
- `_compose_process_env`: disable Compose's automatic loading of project environment files;
- `_compose_env_file_args`: pass no `--env-file` flags to Compose (preventing Harbor
  0.31.0 from passing a task's `environment/.env` file);
- `_validate_definition`: the task's container must come from an image already on this
  machine, named by digest alone (`docker_image = "name@sha256:..."` in the task's
  `[environment]`, with no tag), with no `environment/Dockerfile` to build and no
  `environment/docker-compose.yaml` of its own services; anything else is refused. With
  an image named and nothing to build, Harbor's `start` runs the image as it is.

A tag beside the digest is refused: Docker ignores it, and while Docker Desktop's engine
rests, its stand-in answers that an image named by tag and digest is not there.

Harbor checks both while it builds a trial, before anything starts, and a refusal is
raised as `Refused` with its reason. The task's container is then the only container a
trial starts; the scripts read every container's network mode back from Docker while it
runs (`trials.Containers`).

Each internal above belongs to Harbor's version pinned in `pyproject.toml`. When that
version changes, read each one again in the new Harbor, check that this file still keeps
every container off the network, and then set `HARBOR` below to the new version:
`internals.py` fails until both match.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

from harbor.environments.definition import COMPOSE_FILE_NAME, DOCKERFILE_NAME
from harbor.environments.docker import COMPOSE_NO_NETWORK_PATH
from harbor.environments.docker.docker import DockerEnvironment
from harbor.models.task.config import NetworkMode, NetworkPolicy

# The Harbor version whose internals this file was last checked against.
HARBOR = "0.31.0"

IMPORT_PATH = "no_network_docker:NoNetworkDockerEnvironment"

COMPOSE_NO_PULL_PATH = Path(__file__).with_name("docker-compose-no-pull.yaml")

# A reference by digest alone: a name whose last part has no tag, then `@sha256:` and
# the 64 hex digits of the digest.
BY_DIGEST = re.compile(r"(?:[^@\s/]+/)*[^@\s/:]+@sha256:[0-9a-f]{64}")


class Refused(Exception):
    """The task cannot run here, and why; nothing has started."""


def definition_problem(environment_dir: Path, docker_image: str | None) -> str | None:
    """Why the task's container cannot be made without building or pulling, if it cannot."""
    if not docker_image or not BY_DIGEST.fullmatch(docker_image):
        return 'set docker_image in [environment] to an image named by digest alone, "name@sha256:...", with no tag'
    if (environment_dir / DOCKERFILE_NAME).exists():
        return f"remove environment/{DOCKERFILE_NAME}: nothing is built during a job"
    if (environment_dir / COMPOSE_FILE_NAME).exists():
        return f"remove environment/{COMPOSE_FILE_NAME}: the task's container runs alone"
    return None


def on_this_machine(docker_image: str) -> bool:
    """Whether Docker already holds the image named by `docker_image`."""
    inspected = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", docker_image],
        capture_output=True,
        text=True,
    )
    return inspected.returncode == 0


class NoNetworkDockerEnvironment(DockerEnvironment):
    @staticmethod
    def _requires_egress_control(
        *,
        startup_network_policy: NetworkPolicy,
        phase_network_policies: Sequence[NetworkPolicy],
    ) -> bool:
        return False

    @property
    def _docker_compose_paths(self) -> list[Path]:
        return [*super()._docker_compose_paths, COMPOSE_NO_NETWORK_PATH, COMPOSE_NO_PULL_PATH]

    def validate_network_policy_support(self, network_policy: NetworkPolicy | None = None) -> None:
        mode = (network_policy or self.network_policy).network_mode
        if mode != NetworkMode.NO_NETWORK:
            raise Refused(f'the task asks for network mode "{mode.value}"; every task runs with "no-network"')

    def _compose_process_env(self, include_os_env: bool = True) -> dict[str, str]:
        env = super()._compose_process_env(include_os_env=include_os_env)
        env.pop("COMPOSE_ENV_FILES", None)
        env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        return env

    def _compose_env_file_args(self) -> list[str]:
        return []

    def _validate_definition(self):
        if self.task_env_config.env:
            raise Refused("task-defined environment variables are not supported")
        image = self.task_env_config.docker_image
        problem = definition_problem(self.environment_dir, image)
        if problem is not None:
            raise Refused(problem)
        if not on_this_machine(image):
            raise Refused(f"the image {image} is not on this machine; nothing is pulled during a job")

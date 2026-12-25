"""Checks that the Harbor internals `no_network_docker.py` replaces are still there, as it
replaces them.

    python internals.py

`no_network_docker.HARBOR` names the Harbor version that file was last read against.
Prints `ok` and exits 0 unless:

- the installed Harbor, pinned in `pyproject.toml`, is another version;
- an internal it replaces is no longer on Harbor's `DockerEnvironment` as the same kind
  of member (method, static method or property) with the same signature as its
  replacement;
- Harbor's `docker-compose-no-network.yaml` no longer sets the task's container's
  network mode to `none`, and nothing else.

Then it names each difference on its own line and exits 1. It cannot show that Harbor
still calls each internal where it did; only reading the new Harbor shows that, which is
why `HARBOR` is changed by hand, after reading it.
"""

from __future__ import annotations

import inspect
import sys
from importlib.metadata import version

from harbor.environments.docker import COMPOSE_NO_NETWORK_PATH
from harbor.environments.docker.docker import DockerEnvironment

from no_network_docker import HARBOR, NoNetworkDockerEnvironment

REPLACED = [
    "_requires_egress_control",
    "_docker_compose_paths",
    "_compose_process_env",
    "_compose_env_file_args",
    "validate_network_policy_support",
    "_validate_definition",
]

NO_NETWORK = "services:\n  main:\n    network_mode: none\n"


def member(klass: type, name: str) -> str | None:
    """What `klass` has under `name`: its kind and signature, or None."""
    found = inspect.getattr_static(klass, name, None)
    if found is None:
        return None
    if isinstance(found, property):
        return "property"
    return f"{type(found).__name__} {inspect.signature(getattr(klass, name), eval_str=True)}"


def differences() -> list[str]:
    found = []
    installed = version("harbor")
    if installed != HARBOR:
        found.append(f"Harbor {installed} is installed; no_network_docker.py was read against Harbor {HARBOR}")
    for name in REPLACED:
        harbor, replacement = member(DockerEnvironment, name), member(NoNetworkDockerEnvironment, name)
        if harbor != replacement:
            found.append(f"{name}: Harbor has {harbor or 'nothing'}; no_network_docker.py has {replacement}")
    if COMPOSE_NO_NETWORK_PATH.read_text() != NO_NETWORK:
        found.append(f"{COMPOSE_NO_NETWORK_PATH.name} no longer sets network_mode: none alone")
    return found


def main() -> int:
    found = differences()
    print("\n".join(found) if found else "ok")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

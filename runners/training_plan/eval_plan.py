"""Writes an eval job's prime-rl v0.12.0 evaluation settings and validates them
with prime-rl's own `EvalConfig` loader against the job's built Verifiers environment.

    python eval_plan.py --environment DIR --model HF_REPO --repeats N
        --run-name NAME [--base-url URL] --report FILE

DIR is the built Verifiers environment folder (holding `pyproject.toml` and `src/`).
Nothing here calls a model or reaches any network.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
import warnings
from importlib.metadata import version
from pathlib import Path
from typing import Any

PRIME_RL = "v0.12.0"
PRIME_RL_COMMIT = "0c846e03b025a65b3c9a62a439f547a48ecc938a"
TEMPERATURE = 1.0
TOP_P = 0.95
MAX_TOKENS = 4096

PLAN = Path("plan")
SETTINGS = PLAN / "eval.toml"


def package_name(environment: Path) -> str:
    return tomllib.loads((environment / "pyproject.toml").read_text())["project"]["name"]


def toml(package: str, model: str, repeats: int, run_name: str, base_url: str) -> str:
    return (
        f'model = "{model}"\n'
        f"group_size = {repeats}\n"
        f"dashboard = false\n"
        f"\n[client]\n"
        f'base_url = "{base_url}"\n'
        f'api_key_var = "VLLM_API_KEY"\n'
        f"\n[sampling]\n"
        f"max_tokens = {MAX_TOKENS}\n"
        f"temperature = {TEMPERATURE}\n"
        f"top_p = {TOP_P}\n"
        f"\n[[source]]\n"
        f'name = "{package}"\n'
        f"\n[source.env.taskset]\n"
        f'id = "{package}"\n'
        f"\n[source.env.agent]\n"
        f"max_turns = 1\n"
        f"network_notice = false\n"
        f"\n[source.env.agent.harness]\n"
        f'id = "null"\n'
        f"\n[source.env.agent.runtime]\n"
        f'type = "subprocess"\n'
        f"\n[run]\n"
        f'name = "{run_name}"\n'
    )


def check_settings(environment: Path) -> dict[str, Any]:
    from prime_rl.configs.entrypoints.eval import EvalConfig
    from prime_rl.utils.config import cli
    from pydantic_config.cli import ConfigFileError

    sys.dont_write_bytecode = True
    src = str((environment / "src").resolve())
    sys.path.insert(0, src)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            config = cli(EvalConfig, args=["@", str(SETTINGS)])
    except (ConfigFileError, ModuleNotFoundError, ValueError) as refused:
        return {"valid": False, "message": str(refused).strip()}
    finally:
        if src in sys.path:
            sys.path.remove(src)
    return {
        "valid": True,
        "model": config.model,
        "group_size": config.group_size,
        "base_url": config.client.base_url,
        "sources": [s.resolved_name for s in config.source],
        "max_tokens": config.sampling.max_tokens,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--repeats", type=int, required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    package = package_name(args.environment)
    PLAN.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(toml(package, args.model, args.repeats, args.run_name, args.base_url))

    report = {
        "backend": "plan_only",
        "prime_rl": {"release": PRIME_RL, "commit": PRIME_RL_COMMIT, "configs": version("prime-rl-configs")},
        "verifiers": version("verifiers"),
        "package": package,
        "model": args.model,
        "repeats": args.repeats,
        "plan": {"settings": str(SETTINGS)},
        "settings": check_settings(args.environment),
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0 if report["settings"]["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())

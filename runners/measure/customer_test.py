"""Repeat a customer's packaged Eval, Harbor task checks or Models evaluation."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
LOCAL_RUN_ENV = (
    "HOME", "PATH", "LANG", "LC_ALL", "TMPDIR",
    "DOCKER_CONFIG", "DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
)


def run(script: str, args: list[str], *, directory: Path, timeout: int | None = None) -> None:
    env = {key: os.environ[key] for key in LOCAL_RUN_ENV if key in os.environ}
    env["OLLAMA_API_KEY"] = "ollama"
    env["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    subprocess.run(
        [sys.executable, str(HERE / script), *args],
        cwd=directory,
        env=env,
        check=True,
        timeout=timeout,
    )


def match_weights(address: str, model: str, expected: str) -> None:
    # Use only the local Ollama instance. The endpoint is fixed by this command.
    import urllib.request

    with urllib.request.urlopen(f"{address}/api/tags", timeout=10) as response:
        models = json.load(response)["models"]
    if not expected or not any(
        entry["name"] == model and f"sha256:{entry['digest']}" == expected for entry in models
    ):
        raise ValueError(f"{model} does not have the recorded digest {expected}")


def questions(config: dict, address: str) -> None:
    work = PACKAGE / ("eval/source" if config["kind"] == "eval" else "cases/held-out")
    flag = "--environment" if config["kind"] == "eval" else "--tasks"
    settings = config["settings"]
    results = []
    with tempfile.TemporaryDirectory(prefix="techtree-rerun-") as scratch:
        directory = Path(scratch)
        for model in config["models"]:
            match_weights(address, model["name"], model["weights"])
            for case in config["cases"]:
                for repeat in range(1, config["repeats"] + 1):
                    run(
                        "measure.py",
                        [
                            flag, str(work), "--case", case, "--model", model["name"],
                            "--ollama", address, "--temperature", str(settings["temperature"]),
                            "--top-p", str(settings["top_p"]), "--max-tokens", str(settings["max_tokens"]),
                            "--report", "result.json",
                        ],
                        directory=directory,
                        timeout=settings.get("time_limit_seconds", 300),
                    )
                    result = json.loads((directory / "result.json").read_text())
                    if result["weights"] != model["weights"]:
                        raise ValueError(f"{model['name']} changed during the evaluation")
                    results.append({**result, "repeat": repeat})
    counts = {
        model["name"]: sum(result["solved"] for result in results if result["model"] == model["name"])
        for model in config["models"]
    }
    attempts = len(config["cases"]) * config["repeats"]
    summary = {model: {"solved": solved, "attempts": attempts} for model, solved in counts.items()}
    if config["kind"] == "eval":
        score = next(iter(counts.values())) / attempts
        print(f"Pass bar: {'met' if score >= config['pass_bar'] else 'not met'} ({score:.1%}).")
    for model, solved in counts.items():
        print(f"{model}: {solved} of {attempts} passed")
    (HERE / "result.json").write_text(json.dumps({"scores": summary, "results": results}, indent=2) + "\n")


def harbor(config: dict, address: str) -> None:
    if not config["tasks"]:
        print("There are no sound tasks to rerun.")
        return
    with tempfile.TemporaryDirectory(prefix="techtree-harbor-") as scratch:
        directory = Path(scratch)
        tasks = str(PACKAGE / "tasks")
        run(
            "soundness.py",
            ["--tasks", tasks, "--sound-bar", str(config["sound_bar"]), "--report", str(HERE / "soundness.json")],
            directory=directory,
        )
        sound = json.loads((HERE / "soundness.json").read_text())
        if sound["refused"] or not all(task["sound"] for task in sound["tasks"]):
            raise ValueError("A delivered task failed the repeated soundness check")
        if baseline := config["baseline"]:
            match_weights(address, baseline["model"], baseline["weights"])
            mode = ["--mode", baseline["mode"]] if baseline["mode"] != "one_reply" else []
            picks = [arg for task in config["tasks"] for arg in ("--task", task)]
            run(
                "baseline.py",
                [
                    "--tasks", tasks, *picks, "--repeats", str(baseline["repeats"]),
                    "--pass-bar", str(baseline["pass_bar"]), "--model", baseline["model"],
                    "--ollama", address, "--soundness", str(HERE / "soundness.json"),
                    "--report", str(HERE / "baseline.json"), *mode,
                ],
                directory=directory,
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434, help="local Ollama port")
    args = parser.parse_args()
    config = json.loads((HERE / "test.json").read_bytes())
    address = f"http://127.0.0.1:{args.port}"
    try:
        if config["kind"] == "environment":
            harbor(config, address)
        else:
            questions(config, address)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

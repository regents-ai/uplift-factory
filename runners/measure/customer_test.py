"""Repeat a customer's packaged Eval, Harbor task checks or Models evaluation."""

from __future__ import annotations

import argparse
import asyncio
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


def questions(config: dict, address: str, *, concurrency: int = 4) -> None:
    os.environ.setdefault("OLLAMA_API_KEY", "ollama")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import verifiers.v1 as vf
    import measure

    work = PACKAGE / ("eval/source" if config["kind"] == "eval" else "cases/held-out")
    kind = "environment" if config["kind"] == "eval" else "tasks"
    taskset = measure.task_set(work, kind)
    settings = config["settings"]
    sampling = vf.SamplingConfig(
        temperature=settings["temperature"],
        top_p=settings["top_p"],
        max_tokens=settings["max_tokens"],
    )
    rubric = config.get("judge_rubric") if config.get("scorer") == "local_judge" else None
    results = []
    for model in config["models"]:
        match_weights(address, model["name"], model["weights"])
        model_results = asyncio.run(
            measure.ask_many(
                taskset=taskset,
                cases=config["cases"],
                repeats=config["repeats"],
                skill=None,
                ollama=address,
                model=model["name"],
                digest=model["weights"],
                sampling=sampling,
                concurrency=concurrency,
                timeout_seconds=settings.get("time_limit_seconds", 300),
                tries=1,
                judge_rubric=rubric,
            )
        )
        # Re-verify digest after finishing the arm to ensure weights did not swap mid-eval.
        match_weights(address, model["name"], model["weights"])
        results.extend(model_results)
    counts = {
        model["name"]: sum(result["solved"] for result in results if result["model"] == model["name"])
        for model in config["models"]
    }
    attempts = len(config["cases"]) * config["repeats"]
    summary = {model: {"solved": solved, "attempts": attempts} for model, solved in counts.items()}
    if config["kind"] == "eval" and attempts > 0:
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
    parser.add_argument("--concurrency", type=int, default=4, help="concurrent attempts (default 4)")
    args = parser.parse_args()
    config = json.loads((HERE / "test.json").read_bytes())
    address = f"http://127.0.0.1:{args.port}"
    try:
        if config["kind"] == "environment":
            harbor(config, address)
        else:
            questions(config, address, concurrency=args.concurrency)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

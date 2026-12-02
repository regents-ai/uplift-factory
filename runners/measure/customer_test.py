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


def replay_controls(source: Path, case_ids: list[str]) -> None:
    """Check Colab's proposed incorrect answers against the shipped exact scorer."""
    controls = source.parent / "accepted-controls.json"
    if not controls.exists():
        return
    cases = {
        file.stem: json.loads(file.read_bytes())["answer"]
        for file in (source / "src").glob("*/cases/*.json")
    }
    from skill_tasks import reward

    rows = json.loads(controls.read_bytes())
    seen = set()
    for row in rows:
        case_id = row["case_id"]
        answer = cases[case_id]
        if (case_id in seen or case_id not in case_ids or answer != row["answer"]
                or not row["control"].strip() or reward(row["control"], answer)):
            raise ValueError("A proposed incorrect answer failed replay against its case")
        seen.add(case_id)
    print(f"Reproduced rejection of {len(seen)} proposed incorrect answers.")


def questions(config: dict, address: str, *, concurrency: int = 4) -> None:
    os.environ.setdefault("OLLAMA_API_KEY", "ollama")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import verifiers.v1 as vf
    import measure
    import proper_scoring

    diagnostic = config["kind"] == "skills_baseline"
    work = HERE / "qualification" if diagnostic else PACKAGE / ("eval/source" if config["kind"] == "eval" else "cases/held-out")
    if config["kind"] == "eval":
        replay_controls(work, config["cases"])
    kind = "environment" if config["kind"] == "eval" else "tasks"
    taskset = measure.task_set(work, kind)
    settings = config["settings"]
    sampling = vf.SamplingConfig(
        temperature=settings["temperature"],
        top_p=settings["top_p"],
        max_tokens=settings["max_tokens"],
    )
    scorer_name = config.get("scorer", "exact")
    proper_rule = scorer_name if scorer_name in proper_scoring.PROPER_SCORERS else "exact"
    rubric = config.get("judge_rubric") if scorer_name == "local_judge" else None
    results = []
    for model in config["models"]:
        match_weights(address, model["name"], model["weights"])
        model_results = asyncio.run(
            measure.ask_many(
                taskset=taskset,
                cases=config["cases"],
                repeats=config["repeats"],
                skill=PACKAGE / "original" if diagnostic else None,
                ollama=address,
                model=model["name"],
                digest=model["weights"],
                sampling=sampling,
                concurrency=concurrency,
                timeout_seconds=settings.get("time_limit_seconds", 300),
                tries=1,
                judge_rubric=rubric,
                scorer="everystate-conform" if scorer_name == "everystate-conform" else proper_rule,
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
    payload: dict = {"scores": summary, "results": results}
    if config["kind"] == "model" and "held_out_result" in config:
        before, after = [model["name"] for model in config["models"]]
        grouped = {name: {case: [0, 0] for case in config["cases"]} for name in (before, after)}
        for row in results:
            pair = grouped[row["model"]][row["case"]]
            pair[0] += int(row["solved"])
            pair[1] += 1
        p = proper_scoring.cmh_p_value(grouped[before], grouped[after])
        gain = (counts[after] - counts[before]) / attempts
        terms = config["held_out_result"]
        if p >= terms["level"]:
            verdict = "inconclusive"
        elif gain >= terms["training_bar"]:
            verdict = "improved"
        else:
            verdict = "not_improved"
        payload["held_out_result"] = {"gain": gain, "p_value": p, "verdict": verdict}
        print(f"Held-out result: {verdict} (gain {gain:.1%}, p={p:.4g}).")
    if diagnostic:
        solved = counts[config["models"][0]["name"]]
        payload["qualification"] = {**config["qualification"], "solved": solved, "attempts": attempts}
        payload["saturated"] = solved * 10 >= attempts * 9
        print(f"Original Skill on the working split: {solved}/{attempts} attempts correct.")
    if proper_rule in proper_scoring.PROPER_SCORERS:
        by_model_case: dict[str, dict[str, list[float]]] = {}
        cal_pairs: dict[str, list[tuple[float, int]]] = {}
        for model in config["models"]:
            mname = model["name"]
            m_recs = [r for r in results if r["model"] == mname]
            valid_scores = [r["proper_score"] for r in m_recs if r.get("proper_score") is not None]
            mean_reward = sum(r["reward"] for r in m_recs) / len(m_recs) if m_recs else 0.0
            summary[mname]["mean_reward"] = round(mean_reward, 6)
            summary[mname]["mean_proper_score"] = (
                round(sum(valid_scores) / len(valid_scores), 6) if valid_scores else None
            )
            summary[mname]["invalid_forecasts"] = sum(
                1 for r in m_recs if not (r.get("scoring_detail") or {}).get("valid", False)
            )
            by_case: dict[str, list[float]] = {}
            pairs: list[tuple[float, int]] = []
            for r in m_recs:
                val = r["proper_score"] if r.get("proper_score") is not None else None
                if val is not None:
                    by_case.setdefault(r["case"], []).append(float(val))
                detail = r.get("scoring_detail") or {}
                if proper_rule == "brier" and detail.get("valid") and detail.get("probability") is not None:
                    pairs.append((float(detail["probability"]), int(detail["outcome"])))
            by_model_case[mname] = by_case
            cal_pairs[mname] = pairs
        if len(config["models"]) >= 2:
            m0, m1 = config["models"][0]["name"], config["models"][1]["name"]
            if set(by_model_case[m0]) == set(config["cases"]) and set(by_model_case[m1]) == set(config["cases"]):
                payload["scoring"] = proper_scoring.paired_permutation_test(
                    by_model_case[m0],
                    by_model_case[m1],
                    rule=proper_rule,
                    direction="lower_is_better",
                    calibration_pairs=cal_pairs[m1] if proper_rule == "brier" else None,
                )
        elif len(config["models"]) == 1:
            m0 = config["models"][0]["name"]
            payload["scoring"] = {
                "rule": proper_rule,
                "direction": "lower_is_better",
                "candidate_score": summary[m0]["mean_proper_score"],
                "mean_reward": summary[m0]["mean_reward"],
                "calibration_ece": (
                    round(ece, 6)
                    if proper_rule == "brier"
                    and (ece := proper_scoring.calibration_ece(cal_pairs[m0])) is not None
                    else None
                ),
            }
        if config["kind"] == "eval" and attempts > 0:
            m0 = config["models"][0]["name"]
            score_val = summary[m0]["mean_reward"]
            print(
                f"Proper score ({proper_rule}): {summary[m0]['mean_proper_score']} "
                f"(mean reward {score_val:.4f}, bar {config['pass_bar']:.4f})."
            )
    else:
        if config["kind"] == "eval" and attempts > 0:
            score = next(iter(counts.values())) / attempts
            print(f"Pass bar: {'met' if score >= config['pass_bar'] else 'not met'} ({score:.1%}).")
        for model, solved in counts.items():
            print(f"{model}: {solved} of {attempts} passed")
    (HERE / "result.json").write_text(json.dumps(payload, indent=2) + "\n")


def harbor(config: dict, address: str) -> None:
    if diagnostic := config.get("diagnostic_tasks"):
        with tempfile.TemporaryDirectory(prefix="techtree-harbor-diagnostic-") as scratch:
            report = HERE / "diagnostic-soundness.json"
            run("soundness.py", ["--tasks", str(HERE / "diagnostic-tasks"), "--sound-bar",
                str(config["sound_bar"]), "--report", str(report)], directory=Path(scratch))
            result = json.loads(report.read_text())
            expected = {item["task"]: (item["oracle"], item["nop"], item["sound"])
                        for item in config["soundness"] if item["task"] in diagnostic}
            actual = {item["task"]: (item["oracle"], item["nop"], item["sound"])
                      for item in result["tasks"]}
            if result["refused"] or expected.keys() != set(diagnostic) or actual != expected:
                raise ValueError("The repeated diagnostic differed from the recorded controls")
            print(f"Reproduced the recorded oracle and no-op outcomes for {len(actual)} diagnostic tasks.")
    if not config["tasks"]:
        print("There are no accepted tasks to rerun.")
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

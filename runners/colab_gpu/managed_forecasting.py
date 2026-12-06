"""Select a forecaster on earlier history before a separate final walk-forward."""
import csv
import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

FORECASTING = Path(__file__).resolve().parents[1] / "forecasting"
sys.path.insert(0, str(FORECASTING))
import evaluate

import forecast_foundation

BASELINE = "classical/seasonal-naive"
CANDIDATES = {
    "full_history": "classical/ets-damped",
    "recent_history": "classical/ets-damped-recent",
    "standard_penalty": "classical/ar-ridge",
    "strong_penalty": "classical/ar-ridge-strong",
}
FOUNDATION_CANDIDATES = {
    "full_history": "amazon/chronos-3-small",
    "recent_history": "amazon/chronos-3-tiny",
    "standard_penalty": "nixtla/statsforecast-autoets",
    "strong_penalty": "nixtla/statsforecast-autotheta",
}
MODULES = ("intake_check.py", "license_gate.py", "evaluate.py")


def prepare_working(source_dir, out_dir, cutoff_ratio, horizon=7):
    """Write only the training prefix of each series to the outbound directory."""
    by_series, _, _ = evaluate.load_series(Path(source_dir))
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    (target / "description.md").write_text("Working forecast history\n", encoding="utf-8")
    with (target / "series.csv").open("w", newline="", encoding="utf-8") as output:
        rows = csv.writer(output)
        rows.writerow(("series_id", "timestamp", "target"))
        for series, points in sorted(by_series.items()):
            end = evaluate.training_cutoff(len(points), cutoff_ratio, horizon) + 1
            rows.writerows((series, ts, value) for _, ts, value in points[:end])
    return str(target)


def parameters(spec):
    return {
        "baseline_model": BASELINE,
        "horizon": spec.get("horizon", 7),
        "season_length": spec.get("season_length", 7),
        "n_origins": spec.get("n_origins", 20),
        "step_size": spec.get("step_size", 3),
        "cutoff_ratio": spec.get("cutoff_ratio", 0.8),
    }


def observation(model, scoring):
    metrics = scoring["candidate_metrics"]
    if not all(math.isfinite(metrics[key]) for key in ("crps", "coverage_80", "mase", "wql")):
        raise ValueError("Non-finite forecast measurement")
    obs = {key: metrics[key] for key in ("crps", "coverage_80", "mase", "wql")}
    obs["origins"] = scoring["n_origins"]
    return {
        "candidate": {"candidate_model": model},
        "score": -metrics["crps"],
        "metric": "negative_crps",
        "observations": [obs],
    }


def prepare(spec):
    with TemporaryDirectory() as scratch:
        report = evaluate.evaluate_walk_forward(
            dataset_dir=Path(spec["working_dir"]), split_dir=Path(scratch),
            candidate_model=BASELINE, **parameters(spec)
        )
    return observation(BASELINE, report["scoring"])


def _resolve_model(spec, trial):
    overrides = spec.get("candidate_models")
    if isinstance(overrides, dict) and trial["variant"] in overrides:
        return overrides[trial["variant"]]
    if spec.get("foundation_backend") in ("chronos", "statsforecast", "auto"):
        return FOUNDATION_CANDIDATES[trial["variant"]]
    return CANDIDATES[trial["variant"]]


def run_round(spec, best, round_number, execute, trial):
    model = _resolve_model(spec, trial)
    estimator_files = {name: (FORECASTING / name).read_text(encoding="utf-8") for name in MODULES}
    csv_text = (Path(spec["working_dir"]) / "series.csv").read_text(encoding="utf-8")
    if not model.startswith("classical/"):
        code = forecast_foundation.build_remote_forecast_code(
            model_id=model,
            csv_text=csv_text,
            params=parameters(spec),
            estimator_files=estimator_files,
            conformal=bool(spec.get("conformal", True)),
        )
    else:
        # Run the same trusted scorer used by the customer package in an isolated
        # interpreter on Colab. Customer rows enter that process only through CSV.
        code = f"""# FACTORY_FORECAST_ROUND
import json, subprocess, sys, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    for name, contents in {estimator_files!r}.items():
        (root / name).write_text(contents, encoding="utf-8")
    data = root / "working"
    data.mkdir()
    (data / "series.csv").write_text({csv_text!r}, encoding="utf-8")
    (data / "description.md").write_text("Working forecast history")
    args = {parameters(spec)!r}
    command = [sys.executable, "evaluate.py", "--dataset", "working", "--report", "result.json",
               "--baseline", args.pop("baseline_model"), "--candidate", {model!r}]
    for name, value in args.items():
        command.extend(["--" + name.replace("_", "-"), str(value)])
    subprocess.run(command, cwd=root, check=True, capture_output=True)
    print("FACTORY_FORECAST_RESULT " + json.dumps({{"scoring": json.loads((root / "result.json").read_text())["scoring"]}}))
"""
    result = execute(code)
    for line in result.splitlines():
        if line.startswith("FACTORY_FORECAST_RESULT "):
            payload = json.loads(line.removeprefix("FACTORY_FORECAST_RESULT "))
            scoring = payload["scoring"] if "scoring" in payload else payload
            out = observation(model, scoring)
            proposal = {
                "model": model,
                "parameters": parameters(spec),
                "scoring": scoring,
            }
            if "weights_sha256" in payload:
                proposal["weights_sha256"] = payload["weights_sha256"]
            if "conformal_calibrated" in payload:
                proposal["conformal_calibrated"] = payload["conformal_calibrated"]
            out["proposal"] = proposal
            return out
    raise ValueError("Colab did not return a working-window forecast score")

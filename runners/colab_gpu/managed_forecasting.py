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

BASELINE = "classical/seasonal-naive"
CANDIDATES = ("classical/ets-damped", "classical/ar-ridge")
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
    return {
        "candidate": {"candidate_model": model},
        "score": -metrics["crps"],
        "metric": "negative_crps",
        "observations": [dict(metrics, origins=scoring["n_origins"])],
    }


def prepare(spec):
    with TemporaryDirectory() as scratch:
        report = evaluate.evaluate_walk_forward(
            dataset_dir=Path(spec["working_dir"]), split_dir=Path(scratch),
            candidate_model=BASELINE, **parameters(spec)
        )
    return observation(BASELINE, report["scoring"])


def run_round(spec, best, round_number, execute):
    if round_number < 1:
        raise ValueError("Forecast rounds start at one")
    # Re-score the incumbent locally only when no untried family remains.
    if round_number > len(CANDIDATES):
        model = best["candidate_model"]
        with TemporaryDirectory() as scratch:
            report = evaluate.evaluate_walk_forward(
                dataset_dir=Path(spec["working_dir"]), split_dir=Path(scratch),
                candidate_model=model, **parameters(spec)
            )
        return observation(model, report["scoring"])

    model = CANDIDATES[round_number - 1]
    estimator_files = {name: (FORECASTING / name).read_text(encoding="utf-8") for name in MODULES}
    csv_text = (Path(spec["working_dir"]) / "series.csv").read_text(encoding="utf-8")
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
    print("FACTORY_FORECAST_RESULT " + json.dumps(json.loads((root / "result.json").read_text())["scoring"]))
"""
    result = execute(code)
    for line in result.splitlines():
        if line.startswith("FACTORY_FORECAST_RESULT "):
            return observation(model, json.loads(line.removeprefix("FACTORY_FORECAST_RESULT ")))
    raise ValueError("Colab did not return a working-window forecast score")

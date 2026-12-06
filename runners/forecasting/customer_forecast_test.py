"""Repeats a packaged forecasting walk-forward evaluation on your own computer.

    uv run --frozen python customer_forecast_test.py

Verifies the recorded SHA-256 digests of `data/train-series.csv` and `data/held-out.csv`,
enforces the commercial license allowlist, reconstructs the strictly causal series, and
re-runs the walk-forward CRPS / WQL / MASE and Diebold-Mariano HLN/HAC evaluation into
`result.json`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import evaluate
import license_gate

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent


def verify_file_sha256(path: Path, expected: str) -> None:
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name} digest mismatch: expected {expected}, got {actual}")


def reconstruct_dataset(train_csv: Path, held_csv: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    (dest_dir / "description.md").write_text("# Packaged forecasting series\n", encoding="utf-8")
    rows: list[tuple[str, str, str]] = []
    for src in (train_csv, held_csv):
        with src.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                rows.append((row["series_id"], row["timestamp"], row["target"]))
    rows.sort(key=lambda r: (r[0], r[1]))
    with (dest_dir / "series.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["series_id", "timestamp", "target"])
        writer.writerows(rows)


def main() -> int:
    config = json.loads((HERE / "test.json").read_text(encoding="utf-8"))
    signal = config["signal_contract"]
    license_gate.check_model(signal["baseline_model"])
    license_gate.check_model(signal["model"])

    train_csv = PACKAGE / "data" / "train-series.csv"
    held_csv = PACKAGE / "data" / "held-out.csv"
    split_files = config["split"]["files"]
    verify_file_sha256(train_csv, split_files["train-series.csv"])
    verify_file_sha256(held_csv, split_files["held-out.csv"])

    cand_preds_path = None
    requires_external = (
        "candidate-predictions.jsonl" in split_files
        or not str(signal["model"]).startswith("classical/")
    )
    if requires_external:
        if "candidate-predictions.jsonl" not in split_files:
            raise ValueError("Missing candidate-predictions.jsonl digest in split.files")
        cand_preds_path = PACKAGE / "data" / "candidate-predictions.jsonl"
        if not cand_preds_path.is_file():
            raise ValueError("Missing packaged data/candidate-predictions.jsonl")
        verify_file_sha256(cand_preds_path, split_files["candidate-predictions.jsonl"])

    with tempfile.TemporaryDirectory(prefix="techtree-forecast-") as tmp:
        tmp_path = Path(tmp)
        ds_dir = tmp_path / "dataset"
        reconstruct_dataset(train_csv, held_csv, ds_dir)
        result = evaluate.evaluate_walk_forward(
            dataset_dir=ds_dir,
            baseline_model=signal["baseline_model"],
            candidate_model=signal["model"],
            horizon=int(signal["horizon"]),
            season_length=int(signal["season_length"]),
            n_origins=int(config["walk_forward"]["n_origins"]),
            step_size=int(config["walk_forward"]["step_size"]),
            cutoff_ratio=float(config["split"]["cutoff_ratio"]),
            split_dir=tmp_path / "split",
            candidate_predictions=cand_preds_path,
            improvement_bar=float(config["improvement_bar"]),
            level=float(config["level"]),
            weights_sha256=signal.get("weights_sha256"),
        )

    if result["split"]["split_sha256"] != signal["split_sha256"]:
        raise ValueError("Reconstructed temporal split digest does not match recorded split_sha256")

    (HERE / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    sc = result["scoring"]
    print(
        f"Forecasting rerun ({signal['model']} vs {signal['baseline_model']}): "
        f"CRPS {sc['baseline_score']:.4f} -> {sc['candidate_score']:.4f} "
        f"(delta={sc['delta']:+.4f}, DM-HLN p={sc['p_value']:.4g}, verdict={result['verdict']})"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(exc, file=sys.stderr)
        raise SystemExit(1)

"""Checks a forecasting dataset folder for strict temporal integrity and zero lookahead.

    python intake_check.py --dataset DIR --report FILE [--min-points 60]

DIR must hold `description.md` and `series.csv` with required columns `timestamp` and
`target` (plus optional `series_id` and strictly past-only covariates). Refuses duplicate
or non-monotonic timestamps, non-finite target values, and any column whose name indicates
future leakage (`future_*`, `lead_*`, `next_*`, `*_lead`, `*_future`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

LEAKY_COLUMN_RE = re.compile(
    r"(?:^(?:future|lead|next|target_next|target_t_plus|label_next)_|_(?:lead|future)$)",
    re.IGNORECASE,
)


def parse_timestamp(raw: str) -> datetime:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("empty timestamp")
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    return datetime.fromisoformat(cleaned)


def infer_freq(timestamps: list[datetime]) -> str:
    if len(timestamps) < 2:
        return "unknown"
    deltas = sorted((b - a).total_seconds() for a, b in zip(timestamps, timestamps[1:]))
    med = deltas[len(deltas) // 2]
    mapping = [
        (60, "1min"),
        (300, "5min"),
        (900, "15min"),
        (3600, "1h"),
        (14400, "4h"),
        (86400, "1d"),
        (604800, "1w"),
    ]
    for sec, label in mapping:
        if abs(med - sec) <= max(1.0, 0.05 * sec):
            return label
    return f"{int(round(med))}s"


def check_dataset(dataset_dir: Path, *, min_points: int = 60) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    desc_path = dataset_dir / "description.md"
    csv_path = dataset_dir / "series.csv"

    if not desc_path.is_file() or not desc_path.read_text(encoding="utf-8").strip():
        findings.append({"check": "description", "message": "description.md is missing or empty"})
    if not csv_path.is_file():
        findings.append({"check": "series_csv", "message": "series.csv is missing"})
        return {
            "usable": False,
            "rows": 0,
            "series_count": 0,
            "freq": "unknown",
            "min_timestamp": None,
            "max_timestamp": None,
            "columns": [],
            "dataset_sha256": None,
            "findings": findings,
        }

    raw_bytes = csv_path.read_bytes()
    dataset_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8")
    reader = csv.DictReader(text.splitlines())
    columns = list(reader.fieldnames or [])

    for required in ("timestamp", "target"):
        if required not in columns:
            findings.append({"check": "schema", "message": f"series.csv is missing required column '{required}'"})

    leaky_cols = [col for col in columns if LEAKY_COLUMN_RE.search(col.strip())]
    if leaky_cols:
        findings.append(
            {
                "check": "leakage_columns",
                "message": f"future-leaking column names refused: {', '.join(leaky_cols)}",
            }
        )

    if any(f["check"] == "schema" for f in findings):
        return {
            "usable": False,
            "rows": 0,
            "series_count": 0,
            "freq": "unknown",
            "min_timestamp": None,
            "max_timestamp": None,
            "columns": columns,
            "dataset_sha256": dataset_sha256,
            "findings": findings,
        }

    by_series: dict[str, list[tuple[datetime, str, float]]] = {}
    row_count = 0
    bad_ts = 0
    bad_target = 0
    non_monotonic: list[str] = []

    for idx, row in enumerate(reader, start=2):
        row_count += 1
        sid = (row.get("series_id") or "default").strip() or "default"
        ts_raw = (row.get("timestamp") or "").strip()
        tgt_raw = (row.get("target") or "").strip()
        try:
            ts = parse_timestamp(ts_raw)
        except ValueError:
            bad_ts += 1
            continue
        try:
            if tgt_raw.lower() in {"true", "false"}:
                raise ValueError("bool")
            val = float(tgt_raw)
            if not math.isfinite(val):
                raise ValueError("non-finite")
        except ValueError:
            bad_target += 1
            continue
        bucket = by_series.setdefault(sid, [])
        if bucket and ts <= bucket[-1][0]:
            non_monotonic.append(f"{sid}@row{idx} ({ts_raw} <= {bucket[-1][1]})")
        bucket.append((ts, ts_raw, val))

    if bad_ts > 0:
        findings.append({"check": "timestamps", "message": f"{bad_ts} row(s) have invalid ISO-8601 timestamps"})
    if bad_target > 0:
        findings.append({"check": "targets", "message": f"{bad_target} row(s) have missing or non-finite target values"})
    if non_monotonic:
        sample = ", ".join(non_monotonic[:5])
        findings.append(
            {
                "check": "monotonicity",
                "message": f"timestamps must be strictly increasing per series ({len(non_monotonic)} violation(s): {sample})",
            }
        )

    short_series = [sid for sid, rows in by_series.items() if len(rows) < min_points]
    if not by_series:
        findings.append({"check": "rows", "message": "series.csv contains no valid rows"})
    elif short_series:
        findings.append(
            {
                "check": "history_length",
                "message": f"series shorter than minimum {min_points} observations: {', '.join(sorted(short_series)[:5])}",
            }
        )

    all_ts = [ts for rows in by_series.values() for ts, _raw, _v in rows]
    first_series_ts = [ts for ts, _raw, _v in next(iter(by_series.values()), [])]
    return {
        "usable": len(findings) == 0,
        "rows": row_count,
        "series_count": len(by_series),
        "freq": infer_freq(first_series_ts),
        "min_timestamp": min(all_ts).isoformat() if all_ts else None,
        "max_timestamp": max(all_ts).isoformat() if all_ts else None,
        "columns": columns,
        "dataset_sha256": dataset_sha256,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--min-points", type=int, default=60)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    report = check_dataset(args.dataset, min_points=args.min_points)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

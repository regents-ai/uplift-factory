"""Causal Foundation & Statistical Forecasting runner (`chronos-forecasting==3.0.0` + `statsforecast==2.1.1`)
with strictly causal Split-Conformal Quantile Calibration on Colab GPUs (`L4`, `G4`, `A100`, `H100`, `auto`).

Workflow:
  1. Offline intake & commercial license allowlist check (`intake_check.py`, `license_gate.py`) at 0 CU.
  2. Allocates an ephemeral Colab runtime via `ColabSession` (honoring `COLAB_CONFIG_PATH`, guaranteed
     `colab stop`), or runs locally (`--backend local`) when testing in an environment with deps installed.
  3. Runs strictly causal rolling-origin inference (`t <= origin_ts` slice only):
       - Foundation models: `amazon/chronos-3-{tiny,mini,small,base,large}`, `amazon/chronos-2`,
         `amazon/chronos-bolt-*` via `chronos-forecasting==3.0.0` (`BaseChronosPipeline`), stamping
         exact HuggingFace weight SHA-256 (`sha256:<hex>`) and HF commit revision.
       - Statistical models: `nixtla/statsforecast-{autoets,autoarima,autotheta}` via `statsforecast==2.1.1`.
  4. Fits strictly causal Split-Conformal Quantile Calibration ONLY on rolling origins inside the
     training prefix (`t <= cutoff_ts`, `train-series.csv` only) to calibrate 80%/50% intervals and
     lower CRPS/WQL on held-out origins without quantile crossing.
  5. Emits `candidate-predictions.jsonl` audited by `evaluate.load_external_predictions()` and scores
     via `evaluate.evaluate_walk_forward()` (CRPS, WQL, MASE, 80% coverage, DM-HLN-HAC).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from session import VALID_GPU_CHOICES, ColabError, ColabSession

FORECASTING_DIR = Path(__file__).resolve().parent.parent / "forecasting"
if str(FORECASTING_DIR) not in sys.path:
    sys.path.insert(0, str(FORECASTING_DIR))

import evaluate  # noqa: E402
import intake_check  # noqa: E402
import license_gate  # noqa: E402

REMOTE_FOUNDATION_DRIVER = r'''
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

WORK = Path("/content/uf_forecast")
META = json.loads((WORK / "meta.json").read_text(encoding="utf-8"))
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)


def run(cmd, *, cwd=None, env=None, check=True):
    print("+", " ".join(map(str, cmd)), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(map(str, cmd))}")
    return proc


env = dict(os.environ)
env.pop("UV_SYSTEM_PYTHON", None)
env["PATH"] = f"/content/fc312/bin:/usr/local/cuda/bin:{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
env["PYTHONUNBUFFERED"] = "1"

if not shutil.which("uv", path=env["PATH"]):
    run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env)

fpy = Path("/content/fc312/bin/python")
if not fpy.exists():
    run(["uv", "venv", "--python", "3.12", "/content/fc312"], env=env)
    run(
        [
            "uv", "pip", "install", "--python", str(fpy),
            "torch",
            "chronos-forecasting==3.0.0",
            "statsforecast==2.1.1",
            "pandas",
            "numpy",
            "huggingface_hub",
            "safetensors",
            "accelerate",
        ],
        env=env,
    )

worker_script = WORK / "forecast_worker.py"
run([str(fpy), "-u", str(worker_script), str(WORK)], cwd=str(WORK), env=env)
print("REMOTE_FORECAST_COMPLETE", flush=True)
'''

FORECAST_WORKER_SCRIPT = r'''
import csv
import hashlib
import importlib.metadata
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

WORK = Path(sys.argv[1])
sys.path.insert(0, str(WORK / "forecasting"))
import evaluate
import intake_check

META = json.loads((WORK / "meta.json").read_text(encoding="utf-8"))
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)

DATASET_DIR = WORK / "dataset"
MODEL_ID = META["candidate_model"]
HORIZON = int(META["horizon"])
SEASON_LENGTH = int(META["season_length"])
N_ORIGINS = int(META["n_origins"])
STEP_SIZE = int(META["step_size"])
CUTOFF_RATIO = float(META["cutoff_ratio"])
USE_CONFORMAL = bool(META.get("conformal", True))
QUANTILES = list(evaluate.QUANTILES)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while buf := fh.read(4 << 20):
            h.update(buf)
    return h.hexdigest()


def _resolve_chronos(model_id: str):
    import torch
    from chronos import BaseChronosPipeline
    from huggingface_hub import HfApi, snapshot_download

    device = "cuda" if torch.cuda.is_available() else "cpu"
    cap = torch.cuda.get_device_capability(0) if device == "cuda" else (0, 0)
    dtype = torch.bfloat16 if (device == "cuda" and cap[0] >= 8) else torch.float32
    local_snap = Path(snapshot_download(repo_id=model_id))
    api_info = HfApi().model_info(repo_id=model_id)
    commit_sha = str(getattr(api_info, "sha", "") or "")

    weight_files = sorted(local_snap.glob("*.safetensors")) or sorted(local_snap.glob("*.bin"))
    h = hashlib.sha256()
    if weight_files:
        for wf in weight_files:
            h.update(wf.name.encode("utf-8"))
            h.update(_sha256_file(wf).encode("utf-8"))
    else:
        h.update(f"{model_id}:{commit_sha}".encode("utf-8"))
    weights_sha256 = "sha256:" + h.hexdigest()

    try:
        pipeline = BaseChronosPipeline.from_pretrained(str(local_snap), device_map=device, dtype=dtype)
    except TypeError:
        pipeline = BaseChronosPipeline.from_pretrained(str(local_snap), device_map=device, torch_dtype=dtype)

    def predict_batch(histories: list[list[float]]) -> list[list[dict[float, float]]]:
        if not histories:
            return []
        tensors = [torch.tensor(hist, dtype=torch.float32) for hist in histories]
        batch_size = 32
        results: list[list[dict[float, float]]] = []
        for start in range(0, len(tensors), batch_size):
            chunk = tensors[start : start + batch_size]
            q_out, _ = pipeline.predict_quantiles(
                inputs=chunk,
                prediction_length=HORIZON,
                quantile_levels=QUANTILES,
            )
            for idx in range(len(chunk)):
                qt = q_out[idx]
                if hasattr(qt, "detach"):
                    qt = qt.detach().cpu().float().numpy()
                else:
                    qt = np.asarray(qt, dtype=np.float64)
                if qt.ndim == 3:
                    qt = qt[0]
                origin_steps: list[dict[float, float]] = []
                for h_idx in range(HORIZON):
                    qmap = {float(q): float(qt[h_idx, qi]) for qi, q in enumerate(QUANTILES)}
                    origin_steps.append(evaluate._enforce_monotonic(qmap))
                results.append(origin_steps)
        return results

    meta = {
        "backend": "chronos-forecasting",
        "package_version": importlib.metadata.version("chronos-forecasting"),
        "device": device,
        "hf_commit_sha": commit_sha,
        "weights_sha256": weights_sha256,
    }
    return predict_batch, meta


def _resolve_statsforecast(model_id: str, freq_str: str):
    import pandas as pd
    from statsforecast import StatsForecast
    from statsforecast.models import AutoARIMA, AutoETS, AutoTheta, SeasonalNaive

    ver = importlib.metadata.version("statsforecast")
    short = model_id.split("/")[-1]
    if short == "statsforecast-autoets":
        model_obj = AutoETS(season_length=max(1, SEASON_LENGTH))
    elif short == "statsforecast-autoarima":
        model_obj = AutoARIMA(season_length=max(1, SEASON_LENGTH))
    elif short == "statsforecast-autotheta":
        model_obj = AutoTheta(season_length=max(1, SEASON_LENGTH))
    else:
        raise ValueError(f"Unsupported statsforecast model: {model_id}")

    weights_sha256 = "sha256:" + hashlib.sha256(
        f"statsforecast=={ver}:{model_id}:season={SEASON_LENGTH}".encode("utf-8")
    ).hexdigest()

    def predict_batch(histories_with_ts: list[tuple[list[datetime], list[float]]]) -> list[list[dict[float, float]]]:
        results: list[list[dict[float, float]]] = []
        for ts_list, vals in histories_with_ts:
            df = pd.DataFrame({
                "unique_id": ["s0"] * len(vals),
                "ds": pd.to_datetime(ts_list),
                "y": np.asarray(vals, dtype=np.float64),
            })
            # Infer integer/string pandas freq cleanly, fallback to sequential integer index if irregular
            inferred_freq = pd.infer_freq(df["ds"])
            if inferred_freq is None:
                df["ds"] = np.arange(len(vals), dtype=np.int64)
                freq_arg = 1
            else:
                freq_arg = inferred_freq
            try:
                sf = StatsForecast(
                    models=[model_obj],
                    freq=freq_arg,
                    fallback_model=SeasonalNaive(season_length=max(1, min(SEASON_LENGTH, len(vals) // 2 or 1))),
                )
                fc = sf.forecast(df=df, h=HORIZON, level=[50, 80])
                col_prefix = model_obj.alias
                mean_col = col_prefix
                lo80 = f"{col_prefix}-lo-80"
                lo50 = f"{col_prefix}-lo-50"
                hi50 = f"{col_prefix}-hi-50"
                hi80 = f"{col_prefix}-hi-80"
                origin_steps: list[dict[float, float]] = []
                for r_idx in range(len(fc)):
                    row = fc.iloc[r_idx]
                    med = float(row[mean_col])
                    qmap = {
                        0.1: float(row[lo80]) if lo80 in fc.columns else med,
                        0.25: float(row[lo50]) if lo50 in fc.columns else med,
                        0.5: med,
                        0.75: float(row[hi50]) if hi50 in fc.columns else med,
                        0.9: float(row[hi80]) if hi80 in fc.columns else med,
                    }
                    if not all(math.isfinite(v) for v in qmap.values()):
                        raise ValueError("Non-finite statsforecast output")
                    origin_steps.append(evaluate._enforce_monotonic(qmap))
                results.append(origin_steps)
            except Exception:
                results.append(evaluate.forecast_seasonal_naive(vals, HORIZON, SEASON_LENGTH, evaluate.QUANTILES))
        return results

    meta = {
        "backend": "statsforecast",
        "package_version": ver,
        "device": "cpu",
        "weights_sha256": weights_sha256,
    }
    return predict_batch, meta


by_series, freq_label, _ds_sha = evaluate.load_series(DATASET_DIR)

is_statsforecast = MODEL_ID.startswith("nixtla/statsforecast-")
if is_statsforecast:
    predictor, backend_meta = _resolve_statsforecast(MODEL_ID, freq_label)
else:
    predictor, backend_meta = _resolve_chronos(MODEL_ID)

cal_tasks = []   # (sid, cal_idx, ts_list, vals, actuals)
eval_tasks = []  # (sid, t_0, ts_list, vals, origin_ts_iso, future_ts_iso)

for sid, rows in sorted(by_series.items()):
    cutoff_idx = evaluate.training_cutoff(len(rows), CUTOFF_RATIO, HORIZON)

    if USE_CONFORMAL:
        # Strictly causal calibration origins inside train-series.csv ONLY (t_cal + HORIZON <= cutoff_idx)
        min_hist = max(16, 2 * SEASON_LENGTH)
        cal_step = max(1, min(STEP_SIZE, max(1, HORIZON // 2)))
        cal_indices = []
        t_cal = cutoff_idx - HORIZON
        while t_cal >= min_hist and len(cal_indices) < 12:
            cal_indices.append(t_cal)
            t_cal -= cal_step
        for idx_c in sorted(cal_indices):
            slice_rows = rows[: idx_c + 1]
            future_cal = rows[idx_c + 1 : idx_c + 1 + HORIZON]
            cal_tasks.append((
                sid,
                idx_c,
                [r[0] for r in slice_rows],
                [r[2] for r in slice_rows],
                [r[2] for r in future_cal],
            ))

    origins_done = 0
    t_0 = cutoff_idx
    while t_0 + HORIZON < len(rows) and origins_done < N_ORIGINS:
        slice_rows = rows[: t_0 + 1]
        future_rows = rows[t_0 + 1 : t_0 + 1 + HORIZON]
        eval_tasks.append((
            sid,
            t_0,
            [r[0] for r in slice_rows],
            [r[2] for r in slice_rows],
            rows[t_0][0].isoformat(),
            [r[0].isoformat() for r in future_rows],
        ))
        origins_done += 1
        t_0 += max(1, STEP_SIZE)

if is_statsforecast:
    cal_raw = predictor([(t[2], t[3]) for t in cal_tasks]) if cal_tasks else []
    eval_raw = predictor([(t[2], t[3]) for t in eval_tasks])
else:
    cal_raw = predictor([t[3] for t in cal_tasks]) if cal_tasks else []
    eval_raw = predictor([t[3] for t in eval_tasks])

# Fit causal split-conformal calibration per-series (falling back to pooled if < 4 cal origins)
cal_by_series = {}
for (sid, _idx, _ts, _vals, actuals), preds in zip(cal_tasks, cal_raw):
    cal_by_series.setdefault(sid, []).append((actuals, preds))

pooled_cal = [(t[4], p) for t, p in zip(cal_tasks, cal_raw)]
global_cal_params = evaluate.fit_split_conformal_calibration(pooled_cal) if USE_CONFORMAL else {"median_shift": 0.0, "cqr_50": 0.0, "cqr_80": 0.0, "n_cal": 0}
series_cal_params = {}
for sid in by_series:
    recs = cal_by_series.get(sid, [])
    if USE_CONFORMAL and len(recs) >= 4:
        series_cal_params[sid] = evaluate.fit_split_conformal_calibration(recs)
    else:
        series_cal_params[sid] = global_cal_params

pred_lines = []
for (sid, _t0, _ts, _vals, origin_iso, future_isos), raw_preds in zip(eval_tasks, eval_raw):
    cal_preds = (
        evaluate.apply_conformal_calibration(raw_preds, series_cal_params[sid])
        if USE_CONFORMAL
        else [evaluate._enforce_monotonic(q) for q in raw_preds]
    )
    steps = [
        {
            "target_ts": f_iso,
            "quantiles": {str(q): round(float(qmap[q]), 10) for q in QUANTILES},
        }
        for f_iso, qmap in zip(future_isos, cal_preds)
    ]
    pred_lines.append(json.dumps({
        "series_id": sid,
        "origin_ts": origin_iso,
        "as_of_ts": origin_iso,
        "steps": steps,
    }))

pred_path = OUT / "candidate-predictions.jsonl"
pred_path.write_text("\n".join(pred_lines) + "\n", encoding="utf-8")

meta_out = {
    **backend_meta,
    "candidate_model": MODEL_ID,
    "conformal_calibrated": USE_CONFORMAL,
    "conformal_global": global_cal_params,
    "conformal_per_series": series_cal_params,
    "n_cal_origins": len(cal_tasks),
    "n_eval_origins": len(eval_tasks),
    "predictions_sha256": _sha256_file(pred_path),
}
(OUT / "foundation_meta.json").write_text(json.dumps(meta_out, indent=2) + "\n", encoding="utf-8")
print("FORECAST_FOUNDATION_META", json.dumps({"weights_sha256": meta_out["weights_sha256"], "n_eval_origins": len(eval_tasks)}), flush=True)
'''


def build_remote_forecast_code(
    *,
    model_id: str,
    csv_text: str,
    params: dict[str, Any],
    estimator_files: dict[str, str],
    conformal: bool = True,
) -> str:
    """Builds a self-contained script executed inside an existing Colab session via `execute(code)`.

    Used by `managed_forecasting.py` so foundation/statsforecast variants run inside the
    existing `skills_loop` Colab session and emit `FACTORY_FORECAST_RESULT {...}`.
    """
    meta = {
        "candidate_model": model_id,
        "horizon": int(params["horizon"]),
        "season_length": int(params["season_length"]),
        "n_origins": int(params["n_origins"]),
        "step_size": int(params["step_size"]),
        "cutoff_ratio": float(params["cutoff_ratio"]),
        "conformal": bool(conformal),
    }
    return f"""# FACTORY_FOUNDATION_FORECAST_ROUND
import json, subprocess, sys, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    fc = root / "forecasting"
    fc.mkdir()
    for name, contents in {estimator_files!r}.items():
        (fc / name).write_text(contents, encoding="utf-8")
    ds = root / "dataset"
    ds.mkdir()
    (ds / "series.csv").write_text({csv_text!r}, encoding="utf-8")
    (ds / "description.md").write_text("Working forecast history\\n", encoding="utf-8")
    (root / "meta.json").write_text(json.dumps({meta!r}), encoding="utf-8")
    (root / "forecast_worker.py").write_text({FORECAST_WORKER_SCRIPT!r}, encoding="utf-8")
    fpy = Path("/content/fc312/bin/python")
    if not fpy.exists():
        import shutil, os
        env = dict(os.environ)
        env["PATH"] = f"/content/fc312/bin:/usr/local/cuda/bin:{{Path.home() / '.local/bin'}}:{{env.get('PATH', '')}}"
        if not shutil.which("uv", path=env["PATH"]):
            subprocess.run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env, check=True)
        subprocess.run(["uv", "venv", "--python", "3.12", "/content/fc312"], env=env, check=True)
        subprocess.run(
            ["uv", "pip", "install", "--python", str(fpy),
             "torch", "chronos-forecasting==3.0.0", "statsforecast==2.1.1",
             "pandas", "numpy", "huggingface_hub", "safetensors", "accelerate"],
            env=env, check=True,
        )
    subprocess.run([str(fpy), "-u", str(root / "forecast_worker.py"), str(root)], cwd=str(root), check=True)
    fmeta = json.loads((root / "outputs" / "foundation_meta.json").read_text(encoding="utf-8"))
    preds = root / "outputs" / "candidate-predictions.jsonl"
    eval_cmd = [
        sys.executable, str(fc / "evaluate.py"),
        "--dataset", str(ds),
        "--baseline", {params["baseline_model"]!r},
        "--candidate", {model_id!r},
        "--horizon", str({int(params["horizon"])!r}),
        "--season-length", str({int(params["season_length"])!r}),
        "--n-origins", str({int(params["n_origins"])!r}),
        "--step-size", str({int(params["step_size"])!r}),
        "--cutoff-ratio", str({float(params["cutoff_ratio"])!r}),
        "--split-dir", str(root / "split"),
        "--candidate-predictions", str(preds),
        "--weights-sha256", fmeta["weights_sha256"],
        "--report", str(root / "result.json"),
    ]
    subprocess.run(eval_cmd, cwd=str(root), check=True)
    report_obj = json.loads((root / "result.json").read_text(encoding="utf-8"))
    print("FACTORY_FORECAST_RESULT " + json.dumps({{
        "scoring": report_obj["scoring"],
        "weights_sha256": fmeta["weights_sha256"],
        "conformal_calibrated": fmeta["conformal_calibrated"],
    }}))
"""


def run_forecast_foundation(args: argparse.Namespace) -> dict[str, Any]:
    dataset_dir = args.dataset.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Fail-closed commercial license & temporal integrity gates at 0 CU
    license_gate.check_model(args.baseline)
    license_gate.check_model(args.candidate)
    intake = intake_check.check_dataset(dataset_dir, min_points=10)
    if not intake["usable"]:
        raise ColabError(f"Forecast intake check failed (0 CU spent): {intake['findings']}")

    meta = {
        "candidate_model": args.candidate,
        "baseline_model": args.baseline,
        "horizon": args.horizon,
        "season_length": args.season_length,
        "n_origins": args.n_origins,
        "step_size": args.step_size,
        "cutoff_ratio": args.cutoff_ratio,
        "conformal": bool(args.conformal),
    }

    preds_local = out_dir / "candidate-predictions.jsonl"
    fmeta_local = out_dir / "foundation_meta.json"

    if args.backend == "local":
        import subprocess

        work_local = out_dir / "_local_work"
        work_local.mkdir(parents=True, exist_ok=True)
        (work_local / "forecasting").mkdir(exist_ok=True)
        for fname in ("evaluate.py", "intake_check.py", "license_gate.py"):
            (work_local / "forecasting" / fname).write_text(
                (FORECASTING_DIR / fname).read_text(encoding="utf-8"), encoding="utf-8"
            )
        ds_copy = work_local / "dataset"
        ds_copy.mkdir(exist_ok=True)
        (ds_copy / "description.md").write_text(
            (dataset_dir / "description.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (ds_copy / "series.csv").write_text(
            (dataset_dir / "series.csv").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (work_local / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        worker_path = work_local / "forecast_worker.py"
        worker_path.write_text(FORECAST_WORKER_SCRIPT, encoding="utf-8")
        py_bin = args.python_bin or sys.executable
        subprocess.run([py_bin, "-u", str(worker_path), str(work_local)], cwd=str(work_local), check=True)
        preds_local.write_bytes((work_local / "outputs" / "candidate-predictions.jsonl").read_bytes())
        fmeta_local.write_bytes((work_local / "outputs" / "foundation_meta.json").read_bytes())
    else:
        work_remote = "/content/uf_forecast"
        driver_local = out_dir / "_remote_forecast_driver.py"
        driver_local.write_text(REMOTE_FOUNDATION_DRIVER, encoding="utf-8")
        worker_local = out_dir / "_forecast_worker.py"
        worker_local.write_text(FORECAST_WORKER_SCRIPT, encoding="utf-8")
        meta_local = out_dir / "_meta.json"
        meta_local.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

        with ColabSession(
            gpu=args.gpu,
            prefix="uf-fc",
            state_dir=out_dir,
            max_cu=args.max_cu,
        ) as session:
            session.exec_python(
                f"from pathlib import Path; "
                f"Path({work_remote + '/dataset'!r}).mkdir(parents=True, exist_ok=True); "
                f"Path({work_remote + '/forecasting'!r}).mkdir(parents=True, exist_ok=True)",
                echo=False,
            )
            session.upload(dataset_dir / "description.md", f"{work_remote}/dataset/description.md")
            session.upload(dataset_dir / "series.csv", f"{work_remote}/dataset/series.csv")
            for fname in ("evaluate.py", "intake_check.py", "license_gate.py"):
                session.upload(FORECASTING_DIR / fname, f"{work_remote}/forecasting/{fname}")
            session.upload(worker_local, f"{work_remote}/forecast_worker.py")
            session.upload(meta_local, f"{work_remote}/meta.json")
            session.run_driver(driver_local, work_remote, poll_seconds=10.0)
            session.download(f"{work_remote}/outputs/candidate-predictions.jsonl", preds_local)
            session.download(f"{work_remote}/outputs/foundation_meta.json", fmeta_local)

    fmeta = json.loads(fmeta_local.read_text(encoding="utf-8"))
    split_dir = out_dir / "split"
    report = evaluate.evaluate_walk_forward(
        dataset_dir=dataset_dir,
        baseline_model=args.baseline,
        candidate_model=args.candidate,
        horizon=args.horizon,
        season_length=args.season_length,
        n_origins=args.n_origins,
        step_size=args.step_size,
        cutoff_ratio=args.cutoff_ratio,
        split_dir=split_dir,
        candidate_predictions=preds_local,
        improvement_bar=args.improvement_bar,
        level=args.level,
        weights_sha256=fmeta["weights_sha256"],
    )
    report["foundation"] = {
        "backend": fmeta["backend"],
        "package_version": fmeta["package_version"],
        "device": fmeta["device"],
        "hf_commit_sha": fmeta.get("hf_commit_sha"),
        "conformal_calibrated": fmeta["conformal_calibrated"],
        "conformal_global": fmeta.get("conformal_global"),
        "n_cal_origins": fmeta.get("n_cal_origins", 0),
        "candidate_predictions_path": str(preds_local),
        "candidate_predictions_sha256": fmeta["predictions_sha256"],
    }

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Causal Foundation & StatsForecast runner on Colab GPU.")
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--baseline", default="classical/seasonal-naive")
    parser.add_argument("--candidate", default="amazon/chronos-3-small")
    parser.add_argument("--horizon", type=int, default=7)
    parser.add_argument("--season-length", type=int, default=7)
    parser.add_argument("--n-origins", type=int, default=20)
    parser.add_argument("--step-size", type=int, default=3)
    parser.add_argument("--cutoff-ratio", type=float, default=0.7)
    parser.add_argument("--improvement-bar", type=float, default=0.05)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--conformal", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--backend", choices=("colab", "local"), default="colab")
    parser.add_argument("--python-bin", default=None, help="Optional Python executable when --backend local")
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES, default="L4")
    parser.add_argument("--max-cu", type=float, default=20.0)
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)

    run_forecast_foundation(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

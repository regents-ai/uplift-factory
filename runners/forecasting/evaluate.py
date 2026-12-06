"""Strict causal walk-forward forecasting evaluation with proper scoring & DM-HLN-HAC test.

    python evaluate.py --dataset DIR --baseline MODEL --candidate MODEL \
        --horizon H --season-length S --n-origins N --step-size K \
        --cutoff-ratio R --split-dir DIR --report FILE \
        [--candidate-predictions FILE] [--improvement-bar F] [--level 0.05]

Guarantees:
1. Fail-closed commercial weight license allowlist (Apache-2.0 / MIT / BSD-3-Clause).
2. Strict temporal split (`max(train_ts) < min(held_out_ts)`) with zero lookahead.
3. Rolling-origin causal evaluation where every forecaster receives strictly `t <= origin_ts`.
4. Strictly proper probabilistic scoring (CRPS, WQL, MASE, 80% coverage).
5. Diebold-Mariano test with Harvey-Leybourne-Newbold (1997) adjustment and
   Newey-West Bartlett HAC variance (`lag = horizon - 1`) for overlapping horizons.
6. Emits standardized `scoring` + `signal_contract` (`chainagent-signal/1`) JSON.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import intake_check
import license_gate

QUANTILES: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75, 0.9)


class LookaheadError(ValueError):
    """Raised when future information or non-causal timestamps are detected."""


def pinball_loss(q: float, y: float, x_q: float) -> float:
    diff = y - x_q
    return q * diff if diff >= 0.0 else (1.0 - q) * (-diff)


def empirical_quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _enforce_monotonic(qmap: dict[float, float]) -> dict[float, float]:
    keys = sorted(qmap.keys())
    vals = sorted(qmap[k] for k in keys)
    return dict(zip(keys, vals))


def fit_split_conformal_calibration(
    calibration_records: list[tuple[list[float], list[dict[float, float]]]],
) -> dict[str, Any]:
    """Fits strictly causal Split-Conformal Quantile Calibration (CQR) parameters.

    Each record is `(actuals, preds)` from rolling origins strictly inside the
    training prefix (`t <= cutoff_ts`). Computes finite-sample CQR symmetric
    adjustments `cqr_80` for `[0.1, 0.9]` (alpha=0.20) and `cqr_50` for
    `[0.25, 0.75]` (alpha=0.50) while preserving the median point forecast `q_0.5`.
    """
    scores_80: list[float] = []
    scores_50: list[float] = []
    for actuals, preds in calibration_records:
        for y, qmap in zip(actuals, preds):
            if not math.isfinite(y) or not all(math.isfinite(qmap[q]) for q in QUANTILES):
                continue
            scores_80.append(max(qmap[0.1] - y, y - qmap[0.9]))
            scores_50.append(max(qmap[0.25] - y, y - qmap[0.75]))

    if not scores_80:
        return {"median_shift": 0.0, "cqr_50": 0.0, "cqr_80": 0.0, "n_cal": 0}

    def _conformal_q(scores: list[float], target_cov: float) -> float:
        n = len(scores)
        if n == 0:
            return 0.0
        s_sorted = sorted(scores)
        level = min(1.0, math.ceil((n + 1) * target_cov) / n)
        return empirical_quantile(s_sorted, level)

    return {
        "median_shift": 0.0,
        "cqr_50": _conformal_q(scores_50, 0.50),
        "cqr_80": _conformal_q(scores_80, 0.80),
        "n_cal": len(scores_80),
    }


def apply_conformal_calibration(
    preds: list[dict[float, float]],
    calibration: dict[str, Any],
) -> list[dict[float, float]]:
    """Applies fitted causal split-conformal adjustments without quantile crossing."""
    m_shift = float(calibration.get("median_shift", 0.0))
    c50 = float(calibration.get("cqr_50", 0.0))
    c80 = float(calibration.get("cqr_80", 0.0))
    out: list[dict[float, float]] = []
    for qmap in preds:
        adjusted = {
            0.1: qmap[0.1] + m_shift - c80,
            0.25: qmap[0.25] + m_shift - c50,
            0.5: qmap[0.5] + m_shift,
            0.75: qmap[0.75] + m_shift + c50,
            0.9: qmap[0.9] + m_shift + c80,
        }
        out.append(_enforce_monotonic(adjusted))
    return out


def forecast_seasonal_naive(
    history: list[float], horizon: int, season_length: int, quantiles: tuple[float, ...]
) -> list[dict[float, float]]:
    n = len(history)
    m = max(1, min(season_length, n))
    preds: list[dict[float, float]] = []
    for h in range(1, horizon + 1):
        lag = m * math.ceil(h / m)
        src_idx = (n - 1) + h - lag
        point = history[src_idx] if 0 <= src_idx < n else history[-1]
        residuals = [history[i] - history[i - lag] for i in range(lag, n)]
        residuals.sort()
        qmap = {q: point + empirical_quantile(residuals, q) for q in quantiles}
        preds.append(_enforce_monotonic(qmap))
    return preds


def _fit_damped_hw(
    history: list[float], m: int, alpha: float, beta: float, phi: float, gamma: float
) -> tuple[float, float, list[float], list[float]]:
    n = len(history)
    if m <= 1 or n < 2 * m:
        level = history[0]
        trend = (history[min(n - 1, 3)] - history[0]) / max(1, min(n - 1, 3))
        seasonals = [0.0]
        fitted = []
        for t, y in enumerate(history):
            pred = level + phi * trend
            fitted.append(pred)
            prev_l = level
            level = alpha * y + (1.0 - alpha) * pred
            trend = beta * (level - prev_l) + (1.0 - beta) * phi * trend
        return level, trend, seasonals, fitted

    first_mean = sum(history[:m]) / m
    second_mean = sum(history[m : 2 * m]) / m
    level = first_mean
    trend = (second_mean - first_mean) / m
    seasonals = [history[i] - first_mean for i in range(m)]
    fitted = []
    for t, y in enumerate(history):
        s_idx = t % m
        s_prev = seasonals[s_idx]
        pred = level + phi * trend + s_prev
        fitted.append(pred)
        prev_l = level
        level = alpha * (y - s_prev) + (1.0 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_l) + (1.0 - beta) * phi * trend
        seasonals[s_idx] = gamma * (y - level) + (1.0 - gamma) * s_prev
    return level, trend, seasonals, fitted


def _hw_point_forecast(level: float, trend: float, phi: float, seasonals: list[float], t_end: int, horizon: int) -> list[float]:
    m = len(seasonals)
    out = []
    phi_sum = 0.0
    phi_pow = 1.0
    for h in range(1, horizon + 1):
        phi_pow *= phi
        phi_sum += phi_pow
        s = seasonals[(t_end + h - 1) % m] if m > 1 else 0.0
        out.append(level + phi_sum * trend + s)
    return out


def forecast_ets_damped(
    history: list[float], horizon: int, season_length: int, quantiles: tuple[float, ...]
) -> list[dict[float, float]]:
    """Causal additive damped Holt-Winters with in-sample validation and residual quantiles."""
    n = len(history)
    m = max(1, season_length) if n >= 2 * max(1, season_length) else 1
    # Select smoothing parameters strictly causally using the tail of `history` only
    val_len = max(horizon, min(2 * horizon, n // 5))
    fit_end = n - val_len
    grid = [
        (0.20, 0.05, 0.90, 0.15),
        (0.30, 0.08, 0.92, 0.20),
        (0.40, 0.10, 0.95, 0.25),
        (0.15, 0.03, 0.85, 0.10),
        (0.50, 0.12, 0.88, 0.30),
    ]
    best_params = grid[0]
    best_err = float("inf")
    if fit_end >= max(2 * m, 12):
        sub_hist = history[:fit_end]
        for params in grid:
            a, b, p, g = params
            lvl, trd, seas, _fit = _fit_damped_hw(sub_hist, m, a, b, p, g)
            fc = _hw_point_forecast(lvl, trd, p, seas, len(sub_hist), min(horizon, val_len))
            err = sum(abs(history[fit_end + i] - fc[i]) for i in range(len(fc))) / len(fc)
            if err < best_err:
                best_err = err
                best_params = params

    a, b, p, g = best_params
    lvl, trd, seas, fitted = _fit_damped_hw(history, m, a, b, p, g)
    point_fc = _hw_point_forecast(lvl, trd, p, seas, n, horizon)

    # Estimate horizon-scaled empirical residual distribution strictly from in-sample history
    warmup = max(2 * m, 8)
    one_step_res = [history[i] - fitted[i] for i in range(min(warmup, n - 1), n)]
    if not one_step_res:
        one_step_res = [0.0]
    one_step_res.sort()

    preds: list[dict[float, float]] = []
    for h in range(1, horizon + 1):
        scale = math.sqrt(1.0 + 0.15 * (h - 1))
        pt = point_fc[h - 1]
        qmap = {q: pt + scale * empirical_quantile(one_step_res, q) for q in quantiles}
        preds.append(_enforce_monotonic(qmap))
    return preds


def _solve_linear_system(a_mat: list[list[float]], b_vec: list[float]) -> list[float]:
    n = len(b_vec)
    aug = [row[:] + [b_vec[i]] for i, row in enumerate(a_mat)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            return [0.0] * n
        aug[col], aug[pivot] = aug[pivot], aug[col]
        div = aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] /= div
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            for j in range(col, n + 1):
                aug[r][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


def forecast_ar_ridge(
    history: list[float], horizon: int, season_length: int, quantiles: tuple[float, ...], *, penalty: float = 1.0
) -> list[dict[float, float]]:
    """Causal ridge-regularized seasonal AR forecaster fit strictly on `history`."""
    n = len(history)
    m = max(1, season_length)
    lags = sorted({lag for lag in (1, 2, 3, m, m + 1) if lag < n - 4})
    if not lags:
        return forecast_seasonal_naive(history, horizon, season_length, quantiles)
    max_lag = max(lags)
    k = len(lags) + 1  # + intercept
    xtx = [[0.0] * k for _ in range(k)]
    xty = [0.0] * k
    rows_xy: list[tuple[list[float], float]] = []
    for t in range(max_lag, n):
        feats = [1.0] + [history[t - lag] for lag in lags]
        y = history[t]
        rows_xy.append((feats, y))
        for i in range(k):
            xty[i] += feats[i] * y
            for j in range(k):
                xtx[i][j] += feats[i] * feats[j]
    for i in range(1, k):
        xtx[i][i] += penalty  # L2 ridge regularization on lag weights
    weights = _solve_linear_system(xtx, xty)
    residuals = [y - sum(w * f for w, f in zip(weights, feats)) for feats, y in rows_xy]
    residuals.sort()

    buf = list(history)
    preds: list[dict[float, float]] = []
    for h in range(1, horizon + 1):
        feats = [1.0] + [buf[-lag] for lag in lags]
        pt = sum(w * f for w, f in zip(weights, feats))
        buf.append(pt)
        scale = math.sqrt(1.0 + 0.18 * (h - 1))
        qmap = {q: pt + scale * empirical_quantile(residuals, q) for q in quantiles}
        preds.append(_enforce_monotonic(qmap))
    return preds


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t_stat: float, df: int) -> float:
    if df <= 0 or not math.isfinite(t_stat):
        return 1.0
    if abs(t_stat) <= 1e-15:
        return 1.0
    x = df / (df + t_stat * t_stat)
    return min(1.0, max(0.0, regularized_incomplete_beta(0.5 * df, 0.5, x)))


def diebold_mariano_hln_hac(
    loss_diffs: list[float],
    *,
    horizon: int,
    seed: int = 20261130,
    n_boot: int = 3000,
) -> dict[str, Any]:
    """Diebold-Mariano test with Harvey-Leybourne-Newbold (1997) adjustment and
    Newey-West Bartlett HAC long-run variance (`lag = horizon - 1`) for overlapping horizons.
    """
    t_len = len(loss_diffs)
    if t_len < 2:
        mean_d = loss_diffs[0] if loss_diffs else 0.0
        return {
            "dm_stat": 0.0,
            "p_value": 1.0,
            "mean_diff": round(mean_d, 6),
            "hac_se": None,
            "lag": 0,
            "df": max(0, t_len - 1),
            "ci_95": [round(mean_d, 6), round(mean_d, 6)],
        }

    d_bar = sum(loss_diffs) / t_len
    centered = [d - d_bar for d in loss_diffs]
    lag = min(max(0, horizon - 1), t_len - 1)

    gamma_0 = sum(c * c for c in centered) / t_len
    s_hat = gamma_0
    for k in range(1, lag + 1):
        weight = 1.0 - k / (lag + 1.0)
        gamma_k = sum(centered[t] * centered[t - k] for t in range(k, t_len)) / t_len
        s_hat += 2.0 * weight * gamma_k

    # Bartlett kernel is theoretically PSD; guard numerical noise near zero.
    s_hat = max(s_hat, 0.0)
    var_dbar = s_hat / t_len
    if var_dbar <= 1e-24:
        dm_hln = 0.0
        p_val = 1.0
        hac_se = 0.0
    else:
        hac_se = math.sqrt(var_dbar)
        dm_raw = d_bar / hac_se
        h_eff = min(horizon, max(1, (t_len - 1) // 2))
        radicand = (t_len + 1.0 - 2.0 * h_eff + (h_eff * (h_eff - 1.0)) / t_len) / t_len
        hln_mult = math.sqrt(max(radicand, 1.0 / t_len))
        dm_hln = hln_mult * dm_raw
        p_val = student_t_two_sided_p(dm_hln, df=t_len - 1)

    # Moving-block bootstrap 95% CI preserving overlapping-horizon autocorrelation
    block_len = max(1, min(horizon, t_len))
    n_blocks = max(1, math.ceil(t_len / block_len))
    rng = random.Random(seed)
    boot_means: list[float] = []
    max_start = max(0, t_len - block_len)
    for _ in range(n_boot):
        sample: list[float] = []
        for _b in range(n_blocks):
            start = rng.randint(0, max_start)
            sample.extend(loss_diffs[start : start + block_len])
        sample = sample[:t_len]
        boot_means.append(sum(sample) / t_len)
    boot_means.sort()
    lo_idx = max(0, int(0.025 * (n_boot - 1)))
    hi_idx = min(n_boot - 1, int(0.975 * (n_boot - 1)))

    return {
        "dm_stat": round(dm_hln, 6),
        "p_value": p_val,
        "mean_diff": round(d_bar, 6),
        "hac_se": round(hac_se, 6),
        "lag": lag,
        "df": t_len - 1,
        "ci_95": [round(boot_means[lo_idx], 6), round(boot_means[hi_idx], 6)],
    }


def load_series(dataset_dir: Path) -> tuple[dict[str, list[tuple[datetime, str, float]]], str, str]:
    check = intake_check.check_dataset(dataset_dir, min_points=10)
    if not check["usable"]:
        msgs = "; ".join(f["message"] for f in check["findings"])
        raise LookaheadError(f"Dataset failed intake integrity check: {msgs}")

    csv_path = dataset_dir / "series.csv"
    by_series: dict[str, list[tuple[datetime, str, float]]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            sid = (row.get("series_id") or "default").strip() or "default"
            ts_raw = row["timestamp"].strip()
            ts = intake_check.parse_timestamp(ts_raw)
            val = float(row["target"].strip())
            by_series.setdefault(sid, []).append((ts, ts_raw, val))
    return by_series, check["freq"], check["dataset_sha256"]


def training_cutoff(length: int, cutoff_ratio: float, horizon: int) -> int:
    """Last training index shared by the search and final walk-forward split."""
    if not 0.2 <= cutoff_ratio <= 0.9 or horizon < 1:
        raise ValueError("Invalid forecast cutoff or horizon")
    index = max(10, min(length - horizon - 1, int(length * cutoff_ratio) - 1))
    if index + horizon >= length:
        raise ValueError(f"Series of {length} points is too short for horizon {horizon}")
    return index


def write_temporal_split(
    by_series: dict[str, list[tuple[datetime, str, float]]],
    cutoff_ratio: float,
    horizon: int,
    split_dir: Path,
) -> tuple[dict[str, int], str, str, dict[str, str]]:
    """Writes strictly causal `train-series.csv` (t <= cutoff) and `held-out.csv` (t > cutoff)."""
    if not (0.2 <= cutoff_ratio <= 0.9):
        raise ValueError(f"cutoff_ratio must be in [0.2, 0.9], got {cutoff_ratio}")
    split_dir.mkdir(parents=True, exist_ok=True)
    train_path = split_dir / "train-series.csv"
    held_path = split_dir / "held-out.csv"

    cutoffs: dict[str, int] = {}
    train_rows: list[tuple[str, str, float]] = []
    held_rows: list[tuple[str, str, float]] = []
    cutoff_timestamps: list[datetime] = []

    for sid, rows in sorted(by_series.items()):
        n = len(rows)
        cutoff_idx = training_cutoff(n, cutoff_ratio, horizon)
        max_train_ts = rows[cutoff_idx][0]
        min_held_ts = rows[cutoff_idx + 1][0]
        if max_train_ts >= min_held_ts:
            raise LookaheadError(f"Temporal split overlap on {sid!r}: {max_train_ts} >= {min_held_ts}")
        cutoffs[sid] = cutoff_idx
        cutoff_timestamps.append(max_train_ts)
        for _ts, ts_raw, val in rows[: cutoff_idx + 1]:
            train_rows.append((sid, ts_raw, val))
        for _ts, ts_raw, val in rows[cutoff_idx + 1 :]:
            held_rows.append((sid, ts_raw, val))

    for out_path, rows in ((train_path, train_rows), (held_path, held_rows)):
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["series_id", "timestamp", "target"])
            for sid, ts_raw, val in rows:
                writer.writerow([sid, ts_raw, f"{val:.10g}"])

    train_sha = hashlib.sha256(train_path.read_bytes()).hexdigest()
    held_sha = hashlib.sha256(held_path.read_bytes()).hexdigest()
    split_sha = hashlib.sha256(f"{train_sha}:{held_sha}".encode("utf-8")).hexdigest()
    cutoff_iso = max(cutoff_timestamps).isoformat()
    return cutoffs, cutoff_iso, split_sha, {"train-series.csv": train_sha, "held-out.csv": held_sha}


def load_external_predictions(
    pred_path: Path,
    quantiles: tuple[float, ...],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Loads & strictly audits causal walk-forward predictions from a JSONL file.

    Every row MUST carry `series_id`, `origin_ts`, `as_of_ts`, and `steps` (list of
    `{"target_ts": ..., "quantiles": {"0.1": ..., ...}}`) with `as_of_ts <= origin_ts`
    and non-crossing finite quantiles.
    """
    loaded: dict[tuple[str, str], dict[str, Any]] = {}
    for lineno, line in enumerate(pred_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        rec = json.loads(line)
        sid = str(rec.get("series_id", "default"))
        origin_raw = str(rec["origin_ts"])
        as_of_raw = str(rec["as_of_ts"])
        origin_dt = intake_check.parse_timestamp(origin_raw)
        as_of_dt = intake_check.parse_timestamp(as_of_raw)
        if as_of_dt > origin_dt:
            raise LookaheadError(
                f"External prediction line {lineno} violates causality: as_of_ts ({as_of_raw}) > origin_ts ({origin_raw})"
            )
        steps = rec["steps"]
        parsed_steps: list[tuple[datetime, dict[float, float]]] = []
        for step in steps:
            tgt_dt = intake_check.parse_timestamp(str(step["target_ts"]))
            if tgt_dt <= origin_dt:
                raise LookaheadError(
                    f"External prediction line {lineno} forecasts past/origin timestamp {step['target_ts']} <= {origin_raw}"
                )
            q_raw = step["quantiles"]
            qmap: dict[float, float] = {}
            for q in quantiles:
                val = float(q_raw[str(q)])
                if not math.isfinite(val):
                    raise ValueError(f"Non-finite quantile prediction on line {lineno}")
                qmap[q] = val
            ordered_vals = [qmap[q] for q in quantiles]
            if any(a > b for a, b in zip(ordered_vals, ordered_vals[1:])):
                raise ValueError(f"Quantile crossing in external prediction on line {lineno}")
            parsed_steps.append((tgt_dt, qmap))
        loaded[(sid, origin_dt.isoformat())] = {"as_of_ts": as_of_dt.isoformat(), "steps": parsed_steps}
    return loaded


def predict_builtin(model_id: str, history: list[float], horizon: int, season_length: int) -> list[dict[float, float]]:
    if model_id == "classical/seasonal-naive":
        return forecast_seasonal_naive(history, horizon, season_length, QUANTILES)
    if model_id == "classical/ets-damped":
        return forecast_ets_damped(history, horizon, season_length, QUANTILES)
    if model_id == "classical/ets-damped-recent":
        recent = history[-max(32, 6 * season_length, 4 * horizon) :]
        return forecast_ets_damped(recent, horizon, season_length, QUANTILES)
    if model_id == "classical/ar-ridge-strong":
        return forecast_ar_ridge(history, horizon, season_length, QUANTILES, penalty=10.0)
    if model_id == "classical/ar-ridge":
        return forecast_ar_ridge(history, horizon, season_length, QUANTILES)
    raise ValueError(
        f"Model {model_id!r} requires --candidate-predictions JSONL (produced externally with verified weights)"
    )


def score_origin(
    actuals: list[float],
    preds: list[dict[float, float]],
    mase_scale: float,
) -> dict[str, float]:
    total_pinball = 0.0
    total_abs_y = 0.0
    abs_err_med = 0.0
    in_80 = 0
    n_h = len(actuals)
    for y, qmap in zip(actuals, preds):
        total_abs_y += abs(y)
        abs_err_med += abs(y - qmap[0.5])
        if qmap[0.1] <= y <= qmap[0.9]:
            in_80 += 1
        for q in QUANTILES:
            total_pinball += pinball_loss(q, y, qmap[q])
    crps = 2.0 * total_pinball / (n_h * len(QUANTILES))
    wql = 2.0 * total_pinball / max(total_abs_y * len(QUANTILES), 1e-12)
    mase = (abs_err_med / n_h) / max(mase_scale, 1e-12)
    cov80 = in_80 / n_h
    return {"crps": crps, "wql": wql, "mase": mase, "coverage_80": cov80}


def evaluate_walk_forward(
    *,
    dataset_dir: Path,
    baseline_model: str,
    candidate_model: str,
    horizon: int,
    season_length: int,
    n_origins: int,
    step_size: int,
    cutoff_ratio: float,
    split_dir: Path,
    candidate_predictions: Path | None = None,
    improvement_bar: float = 0.0,
    level: float = 0.05,
    weights_sha256: str | None = None,
) -> dict[str, Any]:
    base_lic = license_gate.check_model(baseline_model)
    cand_lic = license_gate.check_model(candidate_model)

    if not candidate_model.startswith("classical/") and candidate_predictions is None:
        raise ValueError(
            f"Non-classical model {candidate_model!r} requires --candidate-predictions JSONL"
        )

    by_series, freq, dataset_sha256 = load_series(dataset_dir)
    cutoffs, cutoff_iso, split_sha256, split_hashes = write_temporal_split(
        by_series, cutoff_ratio, horizon, split_dir
    )
    external = load_external_predictions(candidate_predictions, QUANTILES) if candidate_predictions else None
    if candidate_predictions is not None:
        pred_bytes = candidate_predictions.read_bytes()
        pred_sha = hashlib.sha256(pred_bytes).hexdigest()
        dest_pred = split_dir / "candidate-predictions.jsonl"
        if candidate_predictions.resolve() != dest_pred.resolve():
            dest_pred.write_bytes(pred_bytes)
        if hashlib.sha256(dest_pred.read_bytes()).hexdigest() != pred_sha:
            raise ValueError("Copied split/candidate-predictions.jsonl SHA-256 mismatch")
        split_hashes["candidate-predictions.jsonl"] = pred_sha

    origin_records: list[dict[str, Any]] = []
    loss_diffs: list[float] = []
    base_metrics_all: list[dict[str, float]] = []
    cand_metrics_all: list[dict[str, float]] = []

    for sid, rows in sorted(by_series.items()):
        cutoff_idx = cutoffs[sid]
        train_vals = [v for _ts, _raw, v in rows[: cutoff_idx + 1]]
        m_scale = max(1, min(season_length, len(train_vals) - 1))
        naive_diffs = [abs(train_vals[i] - train_vals[i - m_scale]) for i in range(m_scale, len(train_vals))]
        mase_scale = sum(naive_diffs) / len(naive_diffs) if naive_diffs else 1.0

        origins_done = 0
        t_0 = cutoff_idx
        while t_0 + horizon < len(rows) and origins_done < n_origins:
            origin_ts = rows[t_0][0]
            # Strict causal slice: ONLY rows with index <= t_0 are passed to forecasters
            causal_history = [v for _ts, _raw, v in rows[: t_0 + 1]]
            future_rows = rows[t_0 + 1 : t_0 + 1 + horizon]
            future_ts = [ts for ts, _raw, _v in future_rows]
            actuals = [v for _ts, _raw, v in future_rows]
            if any(fts <= origin_ts for fts in future_ts):
                raise LookaheadError(f"Non-causal future timestamp at origin {origin_ts.isoformat()}")

            base_preds = predict_builtin(baseline_model, causal_history, horizon, season_length)
            if external is not None:
                key = (sid, origin_ts.isoformat())
                if key not in external:
                    raise ValueError(f"Missing external candidate prediction for {key}")
                ext_steps = external[key]["steps"]
                if len(ext_steps) != horizon or any(et != ft for (et, _q), ft in zip(ext_steps, future_ts)):
                    raise LookaheadError(f"External prediction horizon/timestamps mismatch at {key}")
                cand_preds = [qmap for _et, qmap in ext_steps]
            else:
                cand_preds = predict_builtin(candidate_model, causal_history, horizon, season_length)

            bm = score_origin(actuals, base_preds, mase_scale)
            cm = score_origin(actuals, cand_preds, mase_scale)
            base_metrics_all.append(bm)
            cand_metrics_all.append(cm)
            loss_diffs.append(cm["crps"] - bm["crps"])
            origin_records.append(
                {
                    "series_id": sid,
                    "origin_ts": origin_ts.isoformat(),
                    "target_end_ts": future_ts[-1].isoformat(),
                    "baseline_crps": round(bm["crps"], 6),
                    "candidate_crps": round(cm["crps"], 6),
                    "delta_crps": round(cm["crps"] - bm["crps"], 6),
                    "baseline_mase": round(bm["mase"], 6),
                    "candidate_mase": round(cm["mase"], 6),
                    "candidate_coverage_80": round(cm["coverage_80"], 4),
                }
            )
            origins_done += 1
            t_0 += max(1, step_size)

    if not origin_records:
        raise ValueError("No valid walk-forward origins could be formed")

    mean_m = lambda recs, k: round(sum(r[k] for r in recs) / len(recs), 6)
    base_crps = mean_m(base_metrics_all, "crps")
    cand_crps = mean_m(cand_metrics_all, "crps")
    delta_crps = round(cand_crps - base_crps, 6)
    rel_improvement = (base_crps - cand_crps) / max(base_crps, 1e-12)

    dm = diebold_mariano_hln_hac(loss_diffs, horizon=horizon)
    within_chance = dm["p_value"] >= level
    if within_chance:
        verdict = "inconclusive"
    elif delta_crps < 0.0 and rel_improvement >= improvement_bar:
        verdict = "improved"
    else:
        verdict = "not_improved"

    resolved_weights_sha = weights_sha256 or cand_lic.get("weights_sha256") or f"unverified:{candidate_model}"

    scoring = {
        "rule": "crps",
        "direction": "lower_is_better",
        "baseline_score": base_crps,
        "candidate_score": cand_crps,
        "delta": delta_crps,
        "relative_improvement": round(rel_improvement, 6),
        "paired_test": "diebold_mariano_hln_hac",
        "dm_stat": dm["dm_stat"],
        "p_value": dm["p_value"],
        "ci_95": dm["ci_95"],
        "hac_lag": dm["lag"],
        "within_chance": within_chance,
        "n_origins": len(origin_records),
        "baseline_metrics": {
            "crps": base_crps,
            "wql": mean_m(base_metrics_all, "wql"),
            "mase": mean_m(base_metrics_all, "mase"),
            "coverage_80": mean_m(base_metrics_all, "coverage_80"),
        },
        "candidate_metrics": {
            "crps": cand_crps,
            "wql": mean_m(cand_metrics_all, "wql"),
            "mase": mean_m(cand_metrics_all, "mase"),
            "coverage_80": mean_m(cand_metrics_all, "coverage_80"),
        },
    }

    signal_contract = {
        "schema": "chainagent-signal/1",
        "as_of_semantics": "strict_causal",
        "model": candidate_model,
        "baseline_model": baseline_model,
        "license": cand_lic["license"],
        "weights_sha256": resolved_weights_sha,
        "freq": freq,
        "horizon": horizon,
        "season_length": season_length,
        "quantiles": list(QUANTILES),
        "cutoff_ts": cutoff_iso,
        "split_sha256": split_sha256,
        "metric": "crps",
    }

    return {
        "verdict": verdict,
        "improvement_bar": improvement_bar,
        "improvement_bar_met": verdict == "improved",
        "level": level,
        "dataset_sha256": dataset_sha256,
        "split": {
            "cutoff_ts": cutoff_iso,
            "cutoff_ratio": cutoff_ratio,
            "split_sha256": split_sha256,
            "files": split_hashes,
        },
        "licenses": {
            "baseline": base_lic,
            "candidate": cand_lic,
        },
        "scoring": scoring,
        "signal_contract": signal_contract,
        "origins": origin_records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--baseline", default="classical/seasonal-naive")
    parser.add_argument("--candidate", default="classical/ets-damped")
    parser.add_argument("--horizon", type=int, default=7)
    parser.add_argument("--season-length", type=int, default=7)
    parser.add_argument("--n-origins", type=int, default=20)
    parser.add_argument("--step-size", type=int, default=3)
    parser.add_argument("--cutoff-ratio", type=float, default=0.7)
    parser.add_argument("--improvement-bar", type=float, default=0.05)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--split-dir", type=Path, default=Path("split"))
    parser.add_argument("--candidate-predictions", type=Path)
    parser.add_argument("--weights-sha256")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    try:
        result = evaluate_walk_forward(
            dataset_dir=args.dataset,
            baseline_model=args.baseline,
            candidate_model=args.candidate,
            horizon=args.horizon,
            season_length=args.season_length,
            n_origins=args.n_origins,
            step_size=args.step_size,
            cutoff_ratio=args.cutoff_ratio,
            split_dir=args.split_dir,
            candidate_predictions=args.candidate_predictions,
            improvement_bar=args.improvement_bar,
            level=args.level,
            weights_sha256=args.weights_sha256,
        )
    except (license_gate.LicenseGateError, LookaheadError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2

    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Strictly proper scoring rules (Brier score, quantile CRPS) and paired permutation tests.

Pure standard-library Python so this module ships verbatim in customer rerun packages
without additional third-party dependencies.
"""

from __future__ import annotations

import json
import math
import random
from typing import Any

PROPER_SCORERS = ("brier", "crps")


def cmh_p_value(a: dict[str, tuple[int, int]], b: dict[str, tuple[int, int]]) -> float:
    """The Cochran-Mantel-Haenszel test of `a` against `b`, each case's solved attempts
    and attempts by case: how likely a difference at least this large is when asking
    again alone makes it. The same test as ours, line for line."""
    deviation = variance = 0.0
    for case, (solved_a, n_a) in a.items():
        solved_b, n_b = b[case]
        total = n_a + n_b
        solved = solved_a + solved_b
        deviation += solved_b - n_b * solved / total
        variance += n_a * n_b * solved * (total - solved) / (total * total * (total - 1))
    if variance == 0:
        return 1.0
    z = max(abs(deviation) - 0.5, 0.0) / math.sqrt(variance)
    return math.erfc(z / math.sqrt(2))


def exact_mcnemar_p_value(improved_cases: int, regressed_cases: int) -> float:
    """Exact two-sided binomial (McNemar) p-value on discordant independent cases."""
    n = improved_cases + regressed_cases
    if n <= 0:
        return 1.0
    k = min(improved_cases, regressed_cases)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def case_level_paired_test(
    a: dict[str, tuple[int, int]],
    b: dict[str, tuple[int, int]],
    *,
    level: float = 0.05,
    seed: int = 20261130,
    n_perm: int = 10_000,
    n_boot: int = 5_000,
) -> dict[str, Any]:
    """Case-clustered paired inference over independent task cases.

    Collapses repeats within each case to a single case pass rate `r_i = solved_i / n_i`
    before running a two-sided paired sign-flip permutation test, exact McNemar test on
    discordant cases, and a case-clustered 95% bootstrap CI. Prevents repeated askings
    of the same question from inflating the independent case count.
    """
    shared = sorted(set(a) & set(b))
    if not shared:
        raise ValueError("No shared cases between arm A and arm B")

    base_rates: dict[str, list[float]] = {}
    cand_rates: dict[str, list[float]] = {}
    improved_cases = 0
    regressed_cases = 0
    tied_cases = 0
    for cid in shared:
        sa, na = a[cid]
        sb, nb = b[cid]
        ra = (sa / na) if na > 0 else 0.0
        rb = (sb / nb) if nb > 0 else 0.0
        base_rates[cid] = [ra]
        cand_rates[cid] = [rb]
        if rb > ra + 1e-12:
            improved_cases += 1
        elif rb < ra - 1e-12:
            regressed_cases += 1
        else:
            tied_cases += 1

    perm = paired_permutation_test(
        base_rates,
        cand_rates,
        rule="pass_rate",
        direction="higher_is_better",
        seed=seed,
        n_perm=n_perm,
        n_boot=n_boot,
    )
    mcnemar_p = exact_mcnemar_p_value(improved_cases, regressed_cases)
    n_cases = len(shared)
    return {
        "n_cases": n_cases,
        "improved_cases": improved_cases,
        "regressed_cases": regressed_cases,
        "tied_cases": tied_cases,
        "baseline_rate": perm["baseline_score"],
        "candidate_rate": perm["candidate_score"],
        "delta_rate": perm["delta"],
        "paired_test": perm["paired_test"],
        "p_value": perm["p_value"],
        "mcnemar_p_value": mcnemar_p,
        "ci_95": perm["ci_95"],
        "within_chance": perm["p_value"] >= level,
        "underpowered_for_005": n_cases < 6,
    }


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
        return "\n".join(lines[1:]).strip()
    return cleaned


def _parse_finite_float(value: Any, *, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a finite number, not boolean")
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not raw or raw.lower() in {"true", "false"}:
            raise ValueError(f"{label} must be a finite number, got {value!r}")
        try:
            num = float(raw)
        except ValueError as exc:
            raise ValueError(f"{label} is not a valid number: {value!r}") from exc
    else:
        raise ValueError(f"{label} must be a finite number, got {type(value).__name__}")
    if not math.isfinite(num):
        raise ValueError(f"{label} must be finite, got {value!r}")
    return num


def parse_binary_outcome(answer: Any) -> int:
    """Parses a resolved binary outcome in {0, 1}."""
    if isinstance(answer, bool):
        return int(answer)
    if isinstance(answer, int) and answer in (0, 1):
        return answer
    if isinstance(answer, float) and answer in (0.0, 1.0):
        return int(answer)
    if isinstance(answer, str):
        raw = _strip_code_fence(answer)
        low = raw.lower()
        if low in {"0", "0.0", "false", "no"}:
            return 0
        if low in {"1", "1.0", "true", "yes"}:
            return 1
        if raw.startswith("{"):
            obj = json.loads(raw)
            if isinstance(obj, dict) and "outcome" in obj:
                return parse_binary_outcome(obj["outcome"])
    raise ValueError(f"Binary outcome must be 0 or 1, got {answer!r}")


def parse_probability(reply: str | None) -> float:
    """Parses a forecast probability strictly within [0.0, 1.0]."""
    if reply is None:
        raise ValueError("Empty forecast reply")
    raw = _strip_code_fence(str(reply))
    if not raw:
        raise ValueError("Empty forecast reply")
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid forecast JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError("Forecast JSON must be an object")
        if "probability" in obj:
            val = obj["probability"]
        elif "p" in obj:
            val = obj["p"]
        else:
            raise ValueError("Forecast JSON must contain 'probability' or 'p'")
        prob = _parse_finite_float(val, label="probability")
    else:
        prob = _parse_finite_float(raw, label="probability")
    if prob < 0.0 or prob > 1.0:
        raise ValueError(f"Probability must be within [0.0, 1.0], got {prob}")
    return prob


def score_brier(reply: str | None, answer: Any) -> dict[str, Any]:
    """Computes the strictly proper Brier score `(p - y)^2` (lower is better)
    and its monotonic reward `1 - (p - y)^2` in `[0.0, 1.0]`.

    An invalid, empty, boolean, non-finite, or out-of-range forecast fails closed
    with the worst possible Brier score (`1.0`) and `reward = 0.0`.
    """
    outcome = parse_binary_outcome(answer)
    try:
        prob = parse_probability(reply)
    except ValueError as exc:
        return {
            "rule": "brier",
            "valid": False,
            "score": 1.0,
            "reward": 0.0,
            "probability": None,
            "outcome": outcome,
            "error": str(exc),
        }
    brier = (prob - outcome) ** 2
    return {
        "rule": "brier",
        "valid": True,
        "score": brier,
        "reward": 1.0 - brier,
        "probability": prob,
        "outcome": outcome,
        "error": None,
    }


def parse_realized_value(answer: Any) -> float:
    """Parses a finite continuous realized outcome."""
    if isinstance(answer, str):
        raw = _strip_code_fence(answer)
        if raw.startswith("{"):
            obj = json.loads(raw)
            if isinstance(obj, dict):
                for key in ("value", "actual", "outcome", "target"):
                    if key in obj:
                        return _parse_finite_float(obj[key], label=f"answer.{key}")
        return _parse_finite_float(raw, label="answer")
    return _parse_finite_float(answer, label="answer")


def parse_quantiles(reply: str | None) -> dict[float, float]:
    """Parses a monotonic quantile forecast mapping `q in (0, 1)` to finite values.

    Rejects empty payloads, out-of-range quantile levels, non-finite values,
    booleans, and quantile crossings (`x_{q_i} > x_{q_{i+1}}`).
    """
    if reply is None:
        raise ValueError("Empty quantile forecast reply")
    raw = _strip_code_fence(str(reply))
    if not raw:
        raise ValueError("Empty quantile forecast reply")
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid quantile forecast JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("Quantile forecast must be a JSON object")
    table = obj.get("quantiles", obj)
    if not isinstance(table, dict) or not table:
        raise ValueError("Quantile forecast must map at least one quantile level in (0, 1)")

    parsed: dict[float, float] = {}
    for k, v in table.items():
        q = _parse_finite_float(k, label=f"quantile key {k!r}")
        if not (0.0 < q < 1.0):
            raise ValueError(f"Quantile level must be strictly inside (0, 1), got {q}")
        q_norm = round(q, 6)
        if q_norm in parsed:
            raise ValueError(f"Duplicate quantile level {q_norm}")
        parsed[q_norm] = _parse_finite_float(v, label=f"quantile[{q_norm}]")

    ordered = sorted(parsed.items())
    for (q_prev, v_prev), (q_next, v_next) in zip(ordered, ordered[1:]):
        if v_prev > v_next:
            raise ValueError(
                f"Quantile crossing detected: q={q_prev} ({v_prev}) > q={q_next} ({v_next})"
            )
    return dict(ordered)


def pinball_loss(q: float, y: float, x_q: float) -> float:
    diff = y - x_q
    return q * diff if diff >= 0.0 else (1.0 - q) * (-diff)


def score_crps(reply: str | None, answer: Any) -> dict[str, Any]:
    """Computes proper quantile CRPS `2 * mean_q(pinball_loss(q, y, x_q))` (lower is better)
    and its strictly monotonic bounded reward `1 / (1 + crps)` in `(0, 1]`.

    Invalid, unparseable, or quantile-crossing forecasts fail closed with
    `valid = False`, `score = None`, and `reward = 0.0`.
    """
    outcome = parse_realized_value(answer)
    try:
        quantiles = parse_quantiles(reply)
    except ValueError as exc:
        return {
            "rule": "crps",
            "valid": False,
            "score": None,
            "reward": 0.0,
            "quantiles": None,
            "outcome": outcome,
            "error": str(exc),
        }
    crps = 2.0 * sum(pinball_loss(q, outcome, x_q) for q, x_q in quantiles.items()) / len(quantiles)
    return {
        "rule": "crps",
        "valid": True,
        "score": crps,
        "reward": 1.0 / (1.0 + crps),
        "quantiles": {str(q): v for q, v in quantiles.items()},
        "outcome": outcome,
        "error": None,
    }


def score_attempt(scorer: str, reply: str | None, answer: Any) -> dict[str, Any]:
    if scorer == "brier":
        return score_brier(reply, answer)
    if scorer == "crps":
        return score_crps(reply, answer)
    raise ValueError(f"Unknown proper scorer: {scorer!r}")


def calibration_ece(pairs: list[tuple[float, int]], *, bins: int = 10) -> float | None:
    """Equal-width Expected Calibration Error over `(probability, outcome)` pairs."""
    if not pairs:
        return None
    if bins <= 0:
        raise ValueError("bins must be positive")
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for prob, outcome in pairs:
        idx = min(bins - 1, max(0, int(prob * bins)))
        buckets[idx].append((prob, outcome))
    total = len(pairs)
    ece = 0.0
    for bucket in buckets:
        if not bucket:
            continue
        avg_p = sum(p for p, _y in bucket) / len(bucket)
        avg_y = sum(y for _p, y in bucket) / len(bucket)
        ece += (len(bucket) / total) * abs(avg_p - avg_y)
    return ece


def paired_permutation_test(
    baseline_by_case: dict[str, list[float]],
    candidate_by_case: dict[str, list[float]],
    *,
    rule: str = "brier",
    direction: str = "lower_is_better",
    seed: int = 20261130,
    n_perm: int = 10_000,
    n_boot: int = 5_000,
    calibration_pairs: list[tuple[float, int]] | None = None,
) -> dict[str, Any]:
    """Two-sided paired sign-flip permutation test on case-averaged repeat scores.

    Repeats within each case are averaged first (`d_i = mean(cand_i) - mean(base_i)`)
    so repeated samples of the same question never inflate effective sample size.
    Uses exact enumeration over all `2^n` sign flips when `n <= 14`, and deterministic
    seeded Monte Carlo sign flips with Phipson-Smyth `(k + 1) / (B + 1)` validity
    when `n > 14`.
    """
    shared = sorted(set(baseline_by_case) & set(candidate_by_case))
    if not shared:
        raise ValueError("No shared cases between baseline and candidate")

    base_means: list[float] = []
    cand_means: list[float] = []
    diffs: list[float] = []
    for cid in shared:
        a_vals = baseline_by_case[cid]
        b_vals = candidate_by_case[cid]
        if not a_vals or not b_vals:
            raise ValueError(f"Case {cid!r} has empty repeat scores")
        ma = sum(a_vals) / len(a_vals)
        mb = sum(b_vals) / len(b_vals)
        base_means.append(ma)
        cand_means.append(mb)
        diffs.append(mb - ma)

    n = len(diffs)
    base_avg = sum(base_means) / n
    cand_avg = sum(cand_means) / n
    obs_delta = sum(diffs) / n
    obs_abs = abs(obs_delta)
    eps = 1e-12

    if obs_abs <= eps:
        p_val = 1.0
        test_name = "exact_sign_flip" if n <= 14 else "seeded_sign_flip_permutation"
    elif n <= 14:
        test_name = "exact_sign_flip"
        total_flips = 1 << n
        extreme = 0
        for mask in range(total_flips):
            s = 0.0
            for i, d in enumerate(diffs):
                s += d if (mask & (1 << i)) else -d
            if abs(s / n) >= obs_abs - eps:
                extreme += 1
        p_val = extreme / total_flips
    else:
        test_name = "seeded_sign_flip_permutation"
        rng = random.Random(seed)
        extreme = 0
        for _ in range(n_perm):
            s = sum(d if rng.getrandbits(1) else -d for d in diffs)
            if abs(s / n) >= obs_abs - eps:
                extreme += 1
        p_val = (extreme + 1) / (n_perm + 1)

    boot_rng = random.Random(seed + 17)
    boot_means: list[float] = []
    for _ in range(n_boot):
        boot_means.append(sum(diffs[boot_rng.randrange(n)] for _ in range(n)) / n)
    boot_means.sort()
    lo_idx = max(0, int(0.025 * (n_boot - 1)))
    hi_idx = min(n_boot - 1, int(0.975 * (n_boot - 1)))

    return {
        "rule": rule,
        "direction": direction,
        "baseline_score": round(base_avg, 6),
        "candidate_score": round(cand_avg, 6),
        "delta": round(obs_delta, 6),
        "paired_test": test_name,
        "p_value": p_val,
        "ci_95": [round(boot_means[lo_idx], 6), round(boot_means[hi_idx], 6)],
        "n_cases": n,
        "calibration_ece": (
            round(ece, 6)
            if calibration_pairs is not None and (ece := calibration_ece(calibration_pairs)) is not None
            else None
        ),
    }

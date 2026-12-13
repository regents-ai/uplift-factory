"""Statistical reliability, per-slice regression detection, prompt-repetition audit,
and train/held-out leakage firewall for Techtree & Uplift Factory evaluations.

Pure Python 3 standard library (`uplift.eval_rigor.v1`) so this module runs
completely offline and can ship verbatim inside customer rerun bundles or
research artifact packages.

Covers Pillar 4 ("Make evaluation reliable"):
  1. Exact Wilson 95% confidence intervals per arm.
  2. Paired cluster-bootstrap 95% confidence intervals (default 10,000 resamples;
     resampling task/case clusters rather than repeats so within-case correlation
     is preserved).
  3. Exact two-sided McNemar binomial test on independent case units (with full
     edge-case handling for zero/symmetric/large discordant counts and explicit
     non-unanimous repeat refusal instead of lossy >= 0.5 dichotomization) plus
     case-clustered paired sign-flip permutation test (exact 2^k enumeration for
     <= 14 non-zero clusters, seeded Phipson-Smyth Monte Carlo above).
  4. Transparent ABBA / paired trial exclusion accounting (per-pair reasons,
     missing-arm unmatched pairs, and forward/reverse order-balance audit).
  5. Per-condition / per-slice breakdowns with Simpson's-paradox & subgroup
     regression detection.
  6. Held-out prompt self-repetition / low-entropy audit (unique 3-gram and
     4-gram ratios within each prompt — catches synthetic-repetition illusions
     such as prompt-lookup benchmark artifacts).
  7. Multi-level split leakage & contamination firewall (exact SHA-256,
     NFKC/whitespace-normalized match, word 6-gram containment/Jaccard, and
     revised candidate/SKILL.md answer-leakage checks).
  8. Strict zero-cost-key hygiene (`assert_no_forbidden_keys`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import unicodedata
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from typing import Any

from proper_scoring import cmh_p_value

SCHEMA_VERSION = "uplift.eval_rigor.v1"
Z_95 = 1.959963984540054
DEFAULT_BOOTSTRAP_RESAMPLES = 10_000
EXACT_SIGN_FLIP_MAX_NONZERO = 14

FORBIDDEN_COST_KEYS = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "max_cents_per_hour",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    """Fail closed if any internal compute-unit or cost-accounting key appears."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            ks = str(key)
            if ks in FORBIDDEN_COST_KEYS:
                raise ValueError(f"Forbidden internal cost/CU key {ks!r} at {path}.{ks}")
            assert_no_forbidden_keys(value, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, f"{path}[{idx}]")


def normalize_text(text: str) -> str:
    """NFKC-normalize, lowercase, and collapse whitespace."""
    nfkc = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"\s+", " ", nfkc).strip().lower()


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize_text(text))


def word_ngrams(tokens: list[str], n: int) -> list[tuple[str, ...]]:
    if n <= 0 or len(tokens) < n:
        return []
    return [tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def wilson_ci(solved: int, total: int, *, z: float = Z_95) -> tuple[float, float]:
    """Exact Wilson score confidence interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 0.0)
    p = solved / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return (round(max(0.0, center - half), 6), round(min(1.0, center + half), 6))


def _require_positive_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


def _require_non_negative_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
    return value


def _case_mean(values: list[float], *, label: str = "values") -> float:
    if not values:
        raise ValueError(f"{label} must be non-empty")
    total = 0.0
    for val in values:
        if not _is_finite_number(val):
            raise ValueError(f"{label} must contain only finite numbers, got {val!r}")
        total += float(val)
    return total / len(values)


def exact_mcnemar_p_value(candidate_wins: int, baseline_wins: int) -> float:
    """Exact two-sided McNemar binomial p-value under H0: P(candidate_win) = 0.5.

    Handles all boundary conditions without float overflow or underflow:
      - `candidate_wins == 0 and baseline_wins == 0` -> `1.0`
      - `abs(candidate_wins - baseline_wins) <= 1` (exact symmetry / odd-n tie) -> `1.0`
      - `n = b + c <= 2000`: exact integer recurrence + IEEE-754 rounded `Fraction`
      - `n > 2000`: backward log-space recurrence from the mode-adjacent `i = min(b, c)`
    """
    b = _require_non_negative_int(candidate_wins, name="candidate_wins")
    c = _require_non_negative_int(baseline_wins, name="baseline_wins")
    n = b + c
    if n == 0 or abs(b - c) <= 1:
        return 1.0

    k = min(b, c)
    if n <= 2000:
        term = 1
        tail_sum = 1
        for i in range(k):
            term = (term * (n - i)) // (i + 1)
            tail_sum += term
        return min(1.0, float(Fraction(tail_sum, 1 << (n - 1))))

    log_pk = (
        math.lgamma(n + 1)
        - math.lgamma(k + 1)
        - math.lgamma(n - k + 1)
        - n * math.log(2.0)
    )
    rel_sum = 1.0
    ratio = 1.0
    for i in range(k, 0, -1):
        ratio *= i / (n - i + 1)
        rel_sum += ratio
        if ratio < 1e-17 * rel_sum:
            break
    log_p = math.log(2.0) + log_pk + math.log(rel_sum)
    if log_p >= 0.0:
        return 1.0
    if log_p < -745.0:
        return 0.0
    return min(1.0, math.exp(log_p))


def exact_mcnemar_test(
    candidate_wins: int,
    baseline_wins: int,
    *,
    both_solved: int = 0,
    both_failed: int = 0,
) -> dict[str, Any]:
    """Structured exact two-sided McNemar test on independent binary paired cases."""
    b = _require_non_negative_int(candidate_wins, name="candidate_wins")
    c = _require_non_negative_int(baseline_wins, name="baseline_wins")
    bs = _require_non_negative_int(both_solved, name="both_solved")
    bf = _require_non_negative_int(both_failed, name="both_failed")
    n_cases = b + c + bs + bf
    n_discordant = b + c
    p_val = exact_mcnemar_p_value(b, c)
    min_achievable = exact_mcnemar_p_value(n_cases, 0) if n_cases > 0 else None
    direction = "candidate" if b > c else ("baseline" if c > b else "tie")
    return {
        "unit": "case",
        "applicable": n_cases > 0,
        "reason": None if n_cases > 0 else "no_shared_cases",
        "n_cases": n_cases,
        "both_solved": bs,
        "both_failed": bf,
        "candidate_wins": b,
        "baseline_wins": c,
        "n_discordant": n_discordant,
        "non_unanimous_cases": 0,
        "non_unanimous_case_ids": [],
        "direction": direction,
        "p_value": p_val if n_cases > 0 else None,
        "min_achievable_p_value": min_achievable,
    }


def paired_sign_flip_test(
    paired_cases: dict[str, tuple[list[float], list[float]]],
    *,
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = 20261208,
) -> dict[str, Any]:
    """Two-sided paired sign-flip permutation test on independent case-cluster deltas.

    Within-case repeats are averaged first so repeated trials never inflate sample
    size. Uses exact `2^m` enumeration over the `m` non-zero cluster deltas when
    `m <= 14` (mathematically identical to `2^k` enumeration over all `k` clusters),
    and deterministic seeded Monte Carlo with Phipson-Smyth `(extreme + 1)/(B + 1)`
    when `m > 14`.
    """
    n_resamples = _require_positive_int(n_resamples, name="n_resamples")
    case_ids = sorted(paired_cases.keys())
    k = len(case_ids)
    if k == 0:
        return {
            "unit": "case",
            "n_clusters": 0,
            "n_nonzero": 0,
            "n_positive": 0,
            "n_negative": 0,
            "n_zero": 0,
            "n_resamples": n_resamples,
            "seed": seed,
            "method": "none",
            "mean_delta": 0.0,
            "p_value": 1.0,
        }

    deltas = [
        _case_mean(paired_cases[cid][1], label=f"paired_cases[{cid!r}][1]")
        - _case_mean(paired_cases[cid][0], label=f"paired_cases[{cid!r}][0]")
        for cid in case_ids
    ]
    raw_scale = max(
        (abs(float(val)) for cid in case_ids for side in paired_cases[cid] for val in side),
        default=0.0,
    )
    abs_scale = sum(abs(d) for d in deltas)
    zero_tol = 1e-14 * max(raw_scale, abs_scale)
    nonzero = [d for d in deltas if abs(d) > zero_tol]
    n_pos = sum(1 for d in nonzero if d > 0.0)
    n_neg = sum(1 for d in nonzero if d < 0.0)
    n_zero = k - len(nonzero)
    obs_sum = sum(nonzero)
    obs_abs = abs(obs_sum)
    obs_mean = obs_sum / k
    cmp_tol = 1e-12 * obs_abs
    m = len(nonzero)

    if m == 0 or obs_abs <= zero_tol:
        method = "exact_sign_flip" if m <= EXACT_SIGN_FLIP_MAX_NONZERO else "seeded_sign_flip_permutation"
        p_val = 1.0
    elif m <= EXACT_SIGN_FLIP_MAX_NONZERO:
        method = "exact_sign_flip"
        # Symmetry: |S(-sigma)| == |S(sigma)|, so fix sigma_0 = +1 and halve work.
        half_total = 1 << (m - 1)
        first = nonzero[0]
        rest = nonzero[1:]
        extreme_half = 0
        for mask in range(half_total):
            s = first
            for bit_idx, d in enumerate(rest):
                s += d if (mask & (1 << bit_idx)) else -d
            if abs(s) >= obs_abs - cmp_tol:
                extreme_half += 1
        p_val = extreme_half / half_total
    else:
        method = "seeded_sign_flip_permutation"
        rng = random.Random(seed)
        extreme = 0
        for _ in range(n_resamples):
            s = sum(d if rng.getrandbits(1) else -d for d in nonzero)
            if abs(s) >= obs_abs - cmp_tol:
                extreme += 1
        p_val = (extreme + 1) / (n_resamples + 1)

    return {
        "unit": "case",
        "n_clusters": k,
        "n_nonzero": m,
        "n_positive": n_pos,
        "n_negative": n_neg,
        "n_zero": n_zero,
        "n_resamples": n_resamples,
        "seed": seed,
        "method": method,
        "mean_delta": round(obs_mean, 6),
        "p_value": p_val,
    }


def cluster_bootstrap_paired_ci(
    paired_cases: dict[str, tuple[list[float], list[float]]],
    *,
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = 20261208,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Paired cluster-bootstrap CI over task/case clusters.

    `paired_cases` maps `case_id -> (baseline_scores, candidate_scores)`.
    Each cluster contributes `mean(candidate) - mean(baseline)`, preserving
    within-case repeat correlation instead of treating repeats as i.i.d.
    """
    n_resamples = _require_positive_int(n_resamples, name="n_resamples")
    if not _is_finite_number(alpha) or not (0.0 < float(alpha) < 1.0):
        raise ValueError(f"alpha must be finite and strictly in (0, 1), got {alpha!r}")
    alpha_f = float(alpha)

    case_ids = sorted(paired_cases.keys())
    k = len(case_ids)
    if k == 0:
        return {
            "n_clusters": 0,
            "n_resamples": n_resamples,
            "seed": seed,
            "mean_delta": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "prob_positive": 0.0,
            "ci_degenerate": True,
        }

    deltas = [
        _case_mean(paired_cases[cid][1], label=f"paired_cases[{cid!r}][1]")
        - _case_mean(paired_cases[cid][0], label=f"paired_cases[{cid!r}][0]")
        for cid in case_ids
    ]
    observed = sum(deltas) / k
    if k == 1:
        val = round(observed, 6)
        return {
            "n_clusters": 1,
            "n_resamples": n_resamples,
            "seed": seed,
            "mean_delta": val,
            "ci_low": val,
            "ci_high": val,
            "prob_positive": 1.0 if observed > 0 else 0.0,
            "ci_degenerate": True,
        }

    rng = random.Random(seed)
    boot_means: list[float] = []
    positive = 0
    for _ in range(n_resamples):
        sample_sum = 0.0
        for _ in range(k):
            sample_sum += deltas[rng.randrange(k)]
        mean_val = sample_sum / k
        boot_means.append(mean_val)
        if mean_val > 0.0:
            positive += 1

    boot_means.sort()
    lo_idx = max(0, min(n_resamples - 1, int(math.floor((alpha_f / 2.0) * (n_resamples - 1)))))
    hi_idx = max(0, min(n_resamples - 1, int(math.ceil((1.0 - alpha_f / 2.0) * (n_resamples - 1)))))
    return {
        "n_clusters": k,
        "n_resamples": n_resamples,
        "seed": seed,
        "mean_delta": round(observed, 6),
        "ci_low": round(boot_means[lo_idx], 6),
        "ci_high": round(boot_means[hi_idx], 6),
        "prob_positive": round(positive / n_resamples, 6),
        "ci_degenerate": False,
    }


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_errored_attempt(record: dict[str, Any]) -> bool:
    """Return True when an attempt failed due to infra/runtime error or lacks a valid score."""
    if record.get("error"):
        return True
    if "reward" in record:
        return not _is_finite_number(record["reward"])
    return record.get("solved") is None


def _attempt_score(record: dict[str, Any]) -> tuple[int, float]:
    """Return `(solved_int, numeric_reward)` from a valid standardized attempt record."""
    if "solved" in record and record["solved"] is not None:
        solved = 1 if bool(record["solved"]) else 0
    elif "reward" in record and _is_finite_number(record["reward"]):
        solved = 1 if float(record["reward"]) >= 1.0 else 0
    else:
        solved = 0
    reward = float(record["reward"]) if _is_finite_number(record.get("reward")) else float(solved)
    return solved, reward


def _extract_order_direction(records: list[dict[str, Any]]) -> str | None:
    dirs = {
        str(r["order_direction"]).strip().lower()
        for r in records
        if r.get("order_direction") is not None and str(r["order_direction"]).strip()
    }
    if not dirs:
        return None
    if len(dirs) == 1:
        return next(iter(dirs))
    return "mixed"


def _direction_bucket(direction: str | None) -> str:
    if direction in ("forward", "reverse"):
        return direction
    return "unlabeled_or_other"


def _extract_error_summary(records: list[dict[str, Any]]) -> str | None:
    errored = [r for r in records if _is_errored_attempt(r)]
    if not errored:
        return None
    messages: list[str] = []
    for rec in errored:
        err = rec.get("error")
        if err:
            msg = str(err).strip()
            if msg and msg not in messages:
                messages.append(msg)
        elif "reward" in rec and not _is_finite_number(rec["reward"]):
            if "non_finite_or_missing_reward" not in messages:
                messages.append("non_finite_or_missing_reward")
        elif rec.get("solved") is None:
            if "missing_score" not in messages:
                messages.append("missing_score")
    return "; ".join(messages) if messages else "attempt_error"


def _repeat_sort_key(rep: Any) -> tuple[int, int | str]:
    if isinstance(rep, int) and not isinstance(rep, bool):
        return (0, rep)
    return (1, str(rep))


def _summarize_subset(
    records: list[dict[str, Any]],
    *,
    baseline_arm: str,
    candidate_arm: str | None,
    n_resamples: int,
    seed: int,
) -> dict[str, Any]:
    raw_base_by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    raw_cand_by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    base_error_trials = 0
    cand_error_trials = 0
    errored_base_cases: set[str] = set()
    errored_cand_cases: set[str] = set()

    for rec in records:
        cid = str(rec.get("case_id") or rec.get("case") or rec.get("task_id") or "")
        arm = str(rec.get("arm") or "")
        if not cid:
            continue
        errored = _is_errored_attempt(rec)
        if arm == baseline_arm:
            raw_base_by_case[cid].append(rec)
            if errored:
                base_error_trials += 1
                errored_base_cases.add(cid)
        elif candidate_arm is not None and arm == candidate_arm:
            raw_cand_by_case[cid].append(rec)
            if errored:
                cand_error_trials += 1
                errored_cand_cases.add(cid)

    all_observed_cases = sorted(set(raw_base_by_case.keys()) | set(raw_cand_by_case.keys()))
    all_shared_raw_cases = sorted(set(raw_base_by_case.keys()) & set(raw_cand_by_case.keys()))
    baseline_only_cases = sorted(set(raw_base_by_case.keys()) - set(raw_cand_by_case.keys()))
    candidate_only_cases = sorted(set(raw_cand_by_case.keys()) - set(raw_base_by_case.keys()))

    by_case_base: dict[str, list[tuple[int, float]]] = {}
    by_case_cand: dict[str, list[tuple[int, float]]] = {}
    excluded_errored_pairs = 0
    excluded_errored_cases = 0
    excluded_unmatched_pairs = 0
    excluded_unmatched_cases = 0
    included_pairs = 0
    included_by_direction = {"forward": 0, "reverse": 0, "unlabeled_or_other": 0}
    excluded_by_direction = {"forward": 0, "reverse": 0, "unlabeled_or_other": 0}
    excluded_pairs_detail: list[dict[str, Any]] = []
    pairing_modes_seen: set[str] = set()

    for cid in all_shared_raw_cases:
        b_recs = raw_base_by_case[cid]
        c_recs = raw_cand_by_case[cid]
        has_repeats = all(r.get("repeat") is not None for r in b_recs) and all(
            r.get("repeat") is not None for r in c_recs
        )
        if has_repeats:
            pairing_modes_seen.add("by_repeat")
            b_by_rep: dict[Any, list[dict[str, Any]]] = defaultdict(list)
            c_by_rep: dict[Any, list[dict[str, Any]]] = defaultdict(list)
            for r in b_recs:
                b_by_rep[r["repeat"]].append(r)
            for r in c_recs:
                c_by_rep[r["repeat"]].append(r)
            all_reps = sorted(
                set(b_by_rep.keys()) | set(c_by_rep.keys()),
                key=_repeat_sort_key,
            )
            valid_b: list[tuple[int, float]] = []
            valid_c: list[tuple[int, float]] = []
            for rep in all_reps:
                br = b_by_rep.get(rep, [])
                cr = c_by_rep.get(rep, [])
                order_dir = _extract_order_direction(br + cr)
                dir_bucket = _direction_bucket(order_dir)
                base_err_msg = _extract_error_summary(br)
                cand_err_msg = _extract_error_summary(cr)
                base_has_err = base_err_msg is not None
                cand_has_err = cand_err_msg is not None
                missing_arms: list[str] = []
                if not br:
                    missing_arms.append("baseline")
                if not cr:
                    missing_arms.append("candidate")
                errored_arms: list[str] = []
                if base_has_err:
                    errored_arms.append("baseline")
                if cand_has_err:
                    errored_arms.append("candidate")

                if base_has_err or cand_has_err:
                    excluded_errored_pairs += 1
                    excluded_by_direction[dir_bucket] += 1
                    if base_has_err and cand_has_err:
                        reason = "both_arms_errored"
                    elif base_has_err:
                        reason = (
                            "baseline_errored_and_candidate_missing"
                            if not cr
                            else "baseline_errored"
                        )
                    else:
                        reason = (
                            "candidate_errored_and_baseline_missing"
                            if not br
                            else "candidate_errored"
                        )
                    excluded_pairs_detail.append(
                        {
                            "case_id": cid,
                            "repeat": rep,
                            "order_direction": order_dir,
                            "reason": reason,
                            "errored_arms": errored_arms,
                            "missing_arms": missing_arms,
                            "baseline_error": base_err_msg,
                            "candidate_error": cand_err_msg,
                        }
                    )
                    continue
                if not br or not cr:
                    excluded_unmatched_pairs += 1
                    excluded_by_direction[dir_bucket] += 1
                    excluded_pairs_detail.append(
                        {
                            "case_id": cid,
                            "repeat": rep,
                            "order_direction": order_dir,
                            "reason": (
                                "missing_candidate_trial"
                                if not cr
                                else "missing_baseline_trial"
                            ),
                            "errored_arms": [],
                            "missing_arms": missing_arms,
                            "baseline_error": None,
                            "candidate_error": None,
                        }
                    )
                    continue
                included_pairs += 1
                included_by_direction[dir_bucket] += 1
                valid_b.extend(_attempt_score(r) for r in br)
                valid_c.extend(_attempt_score(r) for r in cr)
            if valid_b and valid_c:
                by_case_base[cid] = valid_b
                by_case_cand[cid] = valid_c
            elif cid in errored_base_cases or cid in errored_cand_cases:
                excluded_errored_cases += 1
            else:
                excluded_unmatched_cases += 1
        else:
            pairing_modes_seen.add("unkeyed_by_case")
            valid_b = [_attempt_score(r) for r in b_recs if not _is_errored_attempt(r)]
            valid_c = [_attempt_score(r) for r in c_recs if not _is_errored_attempt(r)]
            b_errs = len(b_recs) - len(valid_b)
            c_errs = len(c_recs) - len(valid_c)
            n_inc = min(len(valid_b), len(valid_c)) if (valid_b and valid_c) else 0
            n_err = max(b_errs, c_errs)
            n_unm = max(0, max(len(b_recs), len(c_recs)) - n_inc - n_err)
            if n_inc:
                included_pairs += n_inc
                included_by_direction["unlabeled_or_other"] += n_inc
            if n_err:
                excluded_errored_pairs += n_err
                excluded_by_direction["unlabeled_or_other"] += n_err
                errored_arms = []
                if b_errs:
                    errored_arms.append("baseline")
                if c_errs:
                    errored_arms.append("candidate")
                reason = (
                    "both_arms_errored"
                    if (b_errs and c_errs)
                    else ("baseline_errored" if b_errs else "candidate_errored")
                )
                excluded_pairs_detail.append(
                    {
                        "case_id": cid,
                        "repeat": None,
                        "order_direction": _extract_order_direction(b_recs + c_recs),
                        "reason": reason,
                        "excluded_count": n_err,
                        "errored_arms": errored_arms,
                        "missing_arms": [],
                        "baseline_error": _extract_error_summary(b_recs),
                        "candidate_error": _extract_error_summary(c_recs),
                    }
                )
            if n_unm:
                excluded_unmatched_pairs += n_unm
                excluded_by_direction["unlabeled_or_other"] += n_unm
                missing_arm = "candidate" if len(b_recs) > len(c_recs) else "baseline"
                excluded_pairs_detail.append(
                    {
                        "case_id": cid,
                        "repeat": None,
                        "order_direction": _extract_order_direction(b_recs + c_recs),
                        "reason": f"missing_{missing_arm}_trial",
                        "excluded_count": n_unm,
                        "errored_arms": [],
                        "missing_arms": [missing_arm],
                        "baseline_error": None,
                        "candidate_error": None,
                    }
                )
            if valid_b and valid_c:
                by_case_base[cid] = valid_b
                by_case_cand[cid] = valid_c
            elif cid in errored_base_cases or cid in errored_cand_cases:
                excluded_errored_cases += 1
            else:
                excluded_unmatched_cases += 1

    # Explicitly account for cases present in only one arm when comparing two arms.
    if candidate_arm is not None:
        for arm_only_cid in baseline_only_cases:
            b_recs = raw_base_by_case[arm_only_cid]
            has_rep = all(r.get("repeat") is not None for r in b_recs)
            if has_rep:
                b_by_rep_only: dict[Any, list[dict[str, Any]]] = defaultdict(list)
                for r in b_recs:
                    b_by_rep_only[r["repeat"]].append(r)
                for rep in sorted(b_by_rep_only.keys(), key=_repeat_sort_key):
                    br = b_by_rep_only[rep]
                    order_dir = _extract_order_direction(br)
                    dir_bucket = _direction_bucket(order_dir)
                    base_err_msg = _extract_error_summary(br)
                    excluded_unmatched_pairs += 1
                    excluded_by_direction[dir_bucket] += 1
                    excluded_pairs_detail.append(
                        {
                            "case_id": arm_only_cid,
                            "repeat": rep,
                            "order_direction": order_dir,
                            "reason": (
                                "baseline_errored_and_candidate_missing"
                                if base_err_msg is not None
                                else "missing_candidate_case"
                            ),
                            "errored_arms": ["baseline"] if base_err_msg is not None else [],
                            "missing_arms": ["candidate"],
                            "baseline_error": base_err_msg,
                            "candidate_error": None,
                        }
                    )
            else:
                n_unm_case = len(b_recs)
                base_err_msg = _extract_error_summary(b_recs)
                excluded_unmatched_pairs += n_unm_case
                excluded_by_direction["unlabeled_or_other"] += n_unm_case
                excluded_pairs_detail.append(
                    {
                        "case_id": arm_only_cid,
                        "repeat": None,
                        "order_direction": _extract_order_direction(b_recs),
                        "reason": (
                            "baseline_errored_and_candidate_missing"
                            if base_err_msg is not None
                            else "missing_candidate_case"
                        ),
                        "excluded_count": n_unm_case,
                        "errored_arms": ["baseline"] if base_err_msg is not None else [],
                        "missing_arms": ["candidate"],
                        "baseline_error": base_err_msg,
                        "candidate_error": None,
                    }
                )
        for arm_only_cid in candidate_only_cases:
            c_recs = raw_cand_by_case[arm_only_cid]
            has_rep = all(r.get("repeat") is not None for r in c_recs)
            if has_rep:
                c_by_rep_only: dict[Any, list[dict[str, Any]]] = defaultdict(list)
                for r in c_recs:
                    c_by_rep_only[r["repeat"]].append(r)
                for rep in sorted(c_by_rep_only.keys(), key=_repeat_sort_key):
                    cr = c_by_rep_only[rep]
                    order_dir = _extract_order_direction(cr)
                    dir_bucket = _direction_bucket(order_dir)
                    cand_err_msg = _extract_error_summary(cr)
                    excluded_unmatched_pairs += 1
                    excluded_by_direction[dir_bucket] += 1
                    excluded_pairs_detail.append(
                        {
                            "case_id": arm_only_cid,
                            "repeat": rep,
                            "order_direction": order_dir,
                            "reason": (
                                "candidate_errored_and_baseline_missing"
                                if cand_err_msg is not None
                                else "missing_baseline_case"
                            ),
                            "errored_arms": ["candidate"] if cand_err_msg is not None else [],
                            "missing_arms": ["baseline"],
                            "baseline_error": None,
                            "candidate_error": cand_err_msg,
                        }
                    )
            else:
                n_unm_case = len(c_recs)
                cand_err_msg = _extract_error_summary(c_recs)
                excluded_unmatched_pairs += n_unm_case
                excluded_by_direction["unlabeled_or_other"] += n_unm_case
                excluded_pairs_detail.append(
                    {
                        "case_id": arm_only_cid,
                        "repeat": None,
                        "order_direction": _extract_order_direction(c_recs),
                        "reason": (
                            "candidate_errored_and_baseline_missing"
                            if cand_err_msg is not None
                            else "missing_baseline_case"
                        ),
                        "excluded_count": n_unm_case,
                        "errored_arms": ["candidate"] if cand_err_msg is not None else [],
                        "missing_arms": ["baseline"],
                        "baseline_error": None,
                        "candidate_error": cand_err_msg,
                    }
                )

    if not pairing_modes_seen:
        pairing_mode = "none"
    elif len(pairing_modes_seen) == 1:
        pairing_mode = next(iter(pairing_modes_seen))
    else:
        pairing_mode = "mixed"

    shared_cases = sorted(set(by_case_base.keys()) & set(by_case_cand.keys()))
    base_solved = sum(s for cid in shared_cases for s, _ in by_case_base[cid])
    base_n = sum(len(by_case_base[cid]) for cid in shared_cases)
    cand_solved = sum(s for cid in shared_cases for s, _ in by_case_cand[cid])
    cand_n = sum(len(by_case_cand[cid]) for cid in shared_cases)

    base_rate = (base_solved / base_n) if base_n else 0.0
    cand_rate = (cand_solved / cand_n) if cand_n else 0.0
    cmh_a = {cid: (sum(s for s, _ in by_case_base[cid]), len(by_case_base[cid])) for cid in shared_cases}
    cmh_b = {cid: (sum(s for s, _ in by_case_cand[cid]), len(by_case_cand[cid])) for cid in shared_cases}
    p_val = cmh_p_value(cmh_a, cmh_b) if shared_cases else 1.0

    # Independent case-unit exact two-sided McNemar test (never flattening repeats or
    # silently dichotomizing fractional repeat solve rates via >= 0.5).
    mc_both_solved = 0
    mc_both_failed = 0
    mc_cand_wins = 0
    mc_base_wins = 0
    mc_non_unanimous: list[str] = []
    for cid in shared_cases:
        b_case_rate = sum(s for s, _ in by_case_base[cid]) / len(by_case_base[cid])
        c_case_rate = sum(s for s, _ in by_case_cand[cid]) / len(by_case_cand[cid])
        if b_case_rate in (0.0, 1.0) and c_case_rate in (0.0, 1.0):
            bs = int(b_case_rate)
            cs = int(c_case_rate)
            if bs == 1 and cs == 1:
                mc_both_solved += 1
            elif bs == 0 and cs == 0:
                mc_both_failed += 1
            elif bs == 0 and cs == 1:
                mc_cand_wins += 1
            else:
                mc_base_wins += 1
        else:
            mc_non_unanimous.append(cid)

    if not shared_cases:
        exact_mcnemar = exact_mcnemar_test(0, 0)
    elif mc_non_unanimous:
        exact_mcnemar = {
            "unit": "case",
            "applicable": False,
            "reason": "non_unanimous_repeat_solve_rates",
            "n_cases": len(shared_cases),
            "both_solved": mc_both_solved,
            "both_failed": mc_both_failed,
            "candidate_wins": mc_cand_wins,
            "baseline_wins": mc_base_wins,
            "n_discordant": mc_cand_wins + mc_base_wins,
            "non_unanimous_cases": len(mc_non_unanimous),
            "non_unanimous_case_ids": mc_non_unanimous,
            "direction": (
                "candidate"
                if mc_cand_wins > mc_base_wins
                else ("baseline" if mc_base_wins > mc_cand_wins else "tie")
            ),
            "p_value": None,
            "min_achievable_p_value": exact_mcnemar_p_value(len(shared_cases), 0),
        }
    else:
        exact_mcnemar = exact_mcnemar_test(
            mc_cand_wins,
            mc_base_wins,
            both_solved=mc_both_solved,
            both_failed=mc_both_failed,
        )

    paired_rewards = {
        cid: ([r for _, r in by_case_base[cid]], [r for _, r in by_case_cand[cid]])
        for cid in shared_cases
    }
    boot = cluster_bootstrap_paired_ci(paired_rewards, n_resamples=n_resamples, seed=seed)
    sign_flip = paired_sign_flip_test(paired_rewards, n_resamples=n_resamples, seed=seed)

    base_lo, base_hi = wilson_ci(base_solved, base_n)
    cand_lo, cand_hi = wilson_ci(cand_solved, cand_n)

    # Sensitivity view: binary solve rate counting errored trials as unsolved (never fabricating 0.0 rewards).
    sens_base_solved = 0
    sens_base_n = 0
    sens_cand_solved = 0
    sens_cand_n = 0
    sens_cmh_a: dict[str, tuple[int, int]] = {}
    sens_cmh_b: dict[str, tuple[int, int]] = {}
    for cid in all_shared_raw_cases:
        b_s = [0 if _is_errored_attempt(r) else _attempt_score(r)[0] for r in raw_base_by_case[cid]]
        c_s = [0 if _is_errored_attempt(r) else _attempt_score(r)[0] for r in raw_cand_by_case[cid]]
        sens_base_solved += sum(b_s)
        sens_base_n += len(b_s)
        sens_cand_solved += sum(c_s)
        sens_cand_n += len(c_s)
        sens_cmh_a[cid] = (sum(b_s), len(b_s))
        sens_cmh_b[cid] = (sum(c_s), len(c_s))
    sens_base_rate = (sens_base_solved / sens_base_n) if sens_base_n else 0.0
    sens_cand_rate = (sens_cand_solved / sens_cand_n) if sens_cand_n else 0.0
    sens_p_val = cmh_p_value(sens_cmh_a, sens_cmh_b) if all_shared_raw_cases else 1.0

    excluded_pairs_detail.sort(
        key=lambda row: (
            str(row["case_id"]),
            (0, -1) if row["repeat"] is None else _repeat_sort_key(row["repeat"]),
            str(row["reason"]),
        )
    )
    excluded_pairs_total = excluded_errored_pairs + excluded_unmatched_pairs
    total_pairs = included_pairs + excluded_pairs_total
    inc_fwd = included_by_direction["forward"]
    inc_rev = included_by_direction["reverse"]
    order_balanced: bool | None = (
        None if (inc_fwd + inc_rev) == 0 else (inc_fwd == inc_rev)
    )

    return {
        "n_cases": len(shared_cases),
        "errored_baseline_cases": len(errored_base_cases),
        "errored_candidate_cases": len(errored_cand_cases),
        "excluded_errored_cases": excluded_errored_cases,
        "excluded_errored_pairs": excluded_errored_pairs,
        "excluded_unmatched_cases": excluded_unmatched_cases,
        "excluded_unmatched_pairs": excluded_unmatched_pairs,
        "baseline": {
            "arm": baseline_arm,
            "solved": base_solved,
            "attempts": base_n,
            "error_trials": base_error_trials,
            "rate": round(base_rate, 6),
            "wilson_ci_95": [base_lo, base_hi],
        },
        "candidate": {
            "arm": candidate_arm,
            "solved": cand_solved,
            "attempts": cand_n,
            "error_trials": cand_error_trials,
            "rate": round(cand_rate, 6),
            "wilson_ci_95": [cand_lo, cand_hi],
        },
        "delta_rate": round(cand_rate - base_rate, 6),
        "cluster_bootstrap_95": boot,
        "paired_sign_flip": sign_flip,
        "exact_mcnemar": exact_mcnemar,
        "cmh_p_value": round(p_val, 8),
        "pair_accounting": {
            "pairing_mode": pairing_mode,
            "total_cases_observed": len(all_observed_cases),
            "shared_raw_cases": len(all_shared_raw_cases),
            "included_cases": len(shared_cases),
            "excluded_errored_cases": excluded_errored_cases,
            "excluded_unmatched_cases": excluded_unmatched_cases,
            "baseline_only_cases": baseline_only_cases,
            "candidate_only_cases": candidate_only_cases,
            "total_pairs": total_pairs,
            "included_pairs": included_pairs,
            "excluded_pairs_total": excluded_pairs_total,
            "excluded_errored_pairs": excluded_errored_pairs,
            "excluded_unmatched_pairs": excluded_unmatched_pairs,
            "pair_retention_rate": round(included_pairs / total_pairs, 6) if total_pairs else 0.0,
            "order_balance": {
                "included_forward": inc_fwd,
                "included_reverse": inc_rev,
                "included_unlabeled_or_other": included_by_direction["unlabeled_or_other"],
                "excluded_forward": excluded_by_direction["forward"],
                "excluded_reverse": excluded_by_direction["reverse"],
                "excluded_unlabeled_or_other": excluded_by_direction["unlabeled_or_other"],
                "balanced": order_balanced,
            },
            "excluded_pairs": excluded_pairs_detail,
        },
        "errors_as_zero_sensitivity": {
            "n_cases": len(all_shared_raw_cases),
            "baseline": {
                "solved": sens_base_solved,
                "attempts": sens_base_n,
                "rate": round(sens_base_rate, 6),
            },
            "candidate": {
                "solved": sens_cand_solved,
                "attempts": sens_cand_n,
                "rate": round(sens_cand_rate, 6),
            },
            "delta_rate": round(sens_cand_rate - sens_base_rate, 6),
            "cmh_p_value": round(sens_p_val, 8),
        },
    }


def evaluate_arms_with_slices(
    attempts: list[dict[str, Any]],
    *,
    baseline_arm: str = "baseline",
    candidate_arm: str | None = "candidate",
    slice_keys: tuple[str, ...] = ("category", "difficulty", "domain", "condition", "repo"),
    n_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = 20261208,
    regression_threshold: float = -0.05,
) -> dict[str, Any]:
    """Compute aggregate + per-slice metrics with uncertainty and Simpson's-paradox checks."""
    assert_no_forbidden_keys(attempts, "attempts")
    n_resamples = _require_positive_int(n_resamples, name="n_resamples")
    overall = _summarize_subset(
        attempts,
        baseline_arm=baseline_arm,
        candidate_arm=candidate_arm,
        n_resamples=n_resamples,
        seed=seed,
    )

    slices: dict[str, dict[str, Any]] = {}
    subgroup_regressions: list[dict[str, Any]] = []
    for key in slice_keys:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in attempts:
            meta = rec.get("metadata") if isinstance(rec.get("metadata"), dict) else {}
            val = rec.get(key) if key in rec else meta.get(key)
            if val is not None and str(val).strip():
                grouped[str(val).strip()].append(rec)
        if not grouped:
            continue

        slice_summary: dict[str, Any] = {}
        for slice_val in sorted(grouped.keys()):
            sub = _summarize_subset(
                grouped[slice_val],
                baseline_arm=baseline_arm,
                candidate_arm=candidate_arm,
                n_resamples=n_resamples,
                seed=seed,
            )
            slice_summary[slice_val] = sub
            ci_hi = sub["cluster_bootstrap_95"]["ci_high"]
            stat_negative = bool(sub["n_cases"] >= 2 and ci_hi < 0.0)
            if sub["n_cases"] > 0 and (sub["delta_rate"] <= regression_threshold or stat_negative):
                subgroup_regressions.append(
                    {
                        "slice_key": key,
                        "slice_value": slice_val,
                        "n_cases": sub["n_cases"],
                        "baseline_rate": sub["baseline"]["rate"],
                        "candidate_rate": sub["candidate"]["rate"],
                        "delta_rate": sub["delta_rate"],
                        "ci_95": [
                            sub["cluster_bootstrap_95"]["ci_low"],
                            sub["cluster_bootstrap_95"]["ci_high"],
                        ],
                        "cmh_p_value": sub["cmh_p_value"],
                        "exact_mcnemar_p_value": sub["exact_mcnemar"]["p_value"],
                        "paired_sign_flip_p_value": sub["paired_sign_flip"]["p_value"],
                        "statistically_negative": stat_negative,
                    }
                )
        slices[key] = slice_summary

    simpson_paradox_risk = bool(overall["delta_rate"] > 0.0 and subgroup_regressions)
    report = {
        "schema": SCHEMA_VERSION,
        "overall": overall,
        "slices": slices,
        "subgroup_regressions": subgroup_regressions,
        "simpson_paradox_risk": simpson_paradox_risk,
    }
    assert_no_forbidden_keys(report, "report")
    return report


def audit_prompt_self_repetition(
    items: list[dict[str, Any]],
    *,
    min_tokens: int = 24,
    min_unique_3gram_ratio: float = 0.75,
    min_unique_4gram_ratio: float = 0.85,
) -> dict[str, Any]:
    """Flag low-entropy synthetic repetition inside held-out prompts.

    Inspired by live failure autopsy on `mlxfast-inkling2-mini`, where repeated
    paragraphs inside local prompts created a fake `-17%` prompt-lookup speedup
    that regressed on true non-repeating held-out prompts.
    """
    flagged: list[dict[str, Any]] = []
    ratios_3: list[float] = []
    ratios_4: list[float] = []
    checked = 0

    for idx, item in enumerate(items):
        cid = str(item.get("id") or item.get("case_id") or f"item_{idx}")
        prompt = str(item.get("prompt") or item.get("instruction") or "")
        toks = tokenize(prompt)
        if len(toks) < min_tokens:
            continue
        checked += 1
        g3 = word_ngrams(toks, 3)
        g4 = word_ngrams(toks, 4)
        r3 = len(set(g3)) / len(g3) if g3 else 1.0
        r4 = len(set(g4)) / len(g4) if g4 else 1.0
        ratios_3.append(r3)
        ratios_4.append(r4)
        if r3 < min_unique_3gram_ratio or r4 < min_unique_4gram_ratio:
            flagged.append(
                {
                    "id": cid,
                    "token_count": len(toks),
                    "unique_3gram_ratio": round(r3, 4),
                    "unique_4gram_ratio": round(r4, 4),
                    "reason": "low_entropy_synthetic_repetition",
                }
            )

    return {
        "clean": len(flagged) == 0,
        "checked_count": checked,
        "flagged_count": len(flagged),
        "min_unique_3gram_ratio": round(min(ratios_3), 4) if ratios_3 else 1.0,
        "min_unique_4gram_ratio": round(min(ratios_4), 4) if ratios_4 else 1.0,
        "thresholds": {
            "min_tokens": min_tokens,
            "min_unique_3gram_ratio": min_unique_3gram_ratio,
            "min_unique_4gram_ratio": min_unique_4gram_ratio,
        },
        "flagged": flagged,
    }


def _sha256_str(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _explicit_item_id(item: dict[str, Any]) -> str:
    for key in ("id", "case_id", "task_id", "track_id"):
        val = item.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def audit_split_leakage(
    train_items: list[dict[str, Any]],
    held_out_items: list[dict[str, Any]],
    *,
    candidate_artifacts: dict[str, str] | None = None,
    ngram_n: int = 6,
    containment_threshold: float = 0.50,
    jaccard_threshold: float = 0.35,
    min_answer_leak_chars: int = 12,
) -> dict[str, Any]:
    """Audit train/working vs. held-out/final splits for contamination & leakage.

    Detects:
      1. Cross-split duplicate item IDs (`id` / `case_id` / `task_id` / `track_id`).
      2. Exact SHA-256 prompt matches across splits (for non-empty prompts).
      3. NFKC + whitespace-normalized prompt matches across splits.
      4. Word 6-gram containment / Jaccard near-duplicate prompt leakage.
      5. Verbatim held-out prompt or answer strings embedded in candidate Skill/artifact text.
      6. Within-prompt synthetic repetition inside held-out prompts.
    """
    assert_no_forbidden_keys(train_items, "train_items")
    assert_no_forbidden_keys(held_out_items, "held_out_items")

    train_ids: dict[str, str] = {}
    train_exact: dict[str, str] = {}
    train_norm: dict[str, str] = {}
    train_grams: list[tuple[str, set[tuple[str, ...]]]] = []
    for idx, item in enumerate(train_items):
        explicit_tid = _explicit_item_id(item)
        tid = explicit_tid or f"train_{idx}"
        if explicit_tid:
            train_ids[explicit_tid] = tid
        prompt = str(item.get("prompt") or item.get("instruction") or "")
        if prompt.strip():
            train_exact[_sha256_str(prompt)] = tid
        norm = normalize_text(prompt)
        if norm:
            train_norm[norm] = tid
        grams = set(word_ngrams(tokenize(prompt), ngram_n))
        if grams:
            train_grams.append((tid, grams))

    id_overlaps: list[dict[str, Any]] = []
    exact_matches: list[dict[str, Any]] = []
    normalized_matches: list[dict[str, Any]] = []
    ngram_overlaps: list[dict[str, Any]] = []
    candidate_leaks: list[dict[str, Any]] = []

    norm_candidates = {
        name: normalize_text(body)
        for name, body in (candidate_artifacts or {}).items()
        if isinstance(body, str) and body.strip()
    }

    for idx, item in enumerate(held_out_items):
        explicit_hid = _explicit_item_id(item)
        hid = explicit_hid or f"held_out_{idx}"
        if explicit_hid and explicit_hid in train_ids:
            id_overlaps.append({"held_out_id": hid, "train_id": train_ids[explicit_hid]})
        prompt = str(item.get("prompt") or item.get("instruction") or "")
        answer = str(item.get("answer") or "")
        norm_p = normalize_text(prompt)
        norm_a = normalize_text(answer)

        if prompt.strip() and _sha256_str(prompt) in train_exact:
            exact_matches.append({"held_out_id": hid, "train_id": train_exact[_sha256_str(prompt)]})
        elif norm_p and norm_p in train_norm:
            normalized_matches.append({"held_out_id": hid, "train_id": train_norm[norm_p]})
        else:
            h_grams = set(word_ngrams(tokenize(prompt), ngram_n))
            if h_grams:
                for tid, t_grams in train_grams:
                    inter = len(h_grams & t_grams)
                    if inter == 0:
                        continue
                    containment = inter / min(len(h_grams), len(t_grams))
                    jaccard = inter / len(h_grams | t_grams)
                    if containment >= containment_threshold or jaccard >= jaccard_threshold:
                        ngram_overlaps.append(
                            {
                                "held_out_id": hid,
                                "train_id": tid,
                                "ngram_n": ngram_n,
                                "containment": round(containment, 4),
                                "jaccard": round(jaccard, 4),
                            }
                        )

        for art_name, art_norm in norm_candidates.items():
            if norm_p and len(norm_p) >= min_answer_leak_chars and norm_p in art_norm:
                candidate_leaks.append(
                    {"artifact": art_name, "held_out_id": hid, "field": "prompt"}
                )
            if norm_a and len(norm_a) >= min_answer_leak_chars and norm_a in art_norm:
                candidate_leaks.append(
                    {"artifact": art_name, "held_out_id": hid, "field": "answer"}
                )

    prompt_rep = audit_prompt_self_repetition(held_out_items)
    clean = (
        len(id_overlaps) == 0
        and len(exact_matches) == 0
        and len(normalized_matches) == 0
        and len(ngram_overlaps) == 0
        and len(candidate_leaks) == 0
        and prompt_rep["clean"]
    )
    report = {
        "schema": SCHEMA_VERSION,
        "clean": clean,
        "train_count": len(train_items),
        "held_out_count": len(held_out_items),
        "id_overlaps": id_overlaps,
        "exact_matches": exact_matches,
        "normalized_matches": normalized_matches,
        "ngram_overlaps": ngram_overlaps,
        "candidate_leaks": candidate_leaks,
        "prompt_repetition": prompt_rep,
    }
    assert_no_forbidden_keys(report, "leakage_report")
    return report


def _load_cases_dir(folder: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("id", path.stem)
            items.append(data)
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run statistical reliability & split leakage audit.")
    parser.add_argument("--attempts", type=Path, help="JSON file containing a list of attempt records")
    parser.add_argument("--baseline-arm", default="baseline")
    parser.add_argument("--candidate-arm", default="candidate")
    parser.add_argument("--train-dir", type=Path, help="Folder of training/working JSON cases")
    parser.add_argument("--held-out-dir", type=Path, help="Folder of held-out/final JSON cases")
    parser.add_argument("--resamples", type=int, default=DEFAULT_BOOTSTRAP_RESAMPLES)
    parser.add_argument("--seed", type=int, default=20261208)
    parser.add_argument("--out", type=Path, help="Optional output JSON report path")
    args = parser.parse_args(argv)

    result: dict[str, Any] = {"schema": SCHEMA_VERSION}
    if args.attempts:
        attempts = json.loads(args.attempts.read_text(encoding="utf-8"))
        result["evaluation"] = evaluate_arms_with_slices(
            attempts,
            baseline_arm=args.baseline_arm,
            candidate_arm=args.candidate_arm,
            n_resamples=args.resamples,
            seed=args.seed,
        )
    if args.train_dir and args.held_out_dir:
        result["leakage"] = audit_split_leakage(
            _load_cases_dir(args.train_dir),
            _load_cases_dir(args.held_out_dir),
        )

    payload = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

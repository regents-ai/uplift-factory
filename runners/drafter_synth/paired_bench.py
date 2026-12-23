"""Pre-registered paired lossless benchmark statistics and verification emitter.

Evaluates speculative decoding arms against a stock baseline measured on the
same GPU, same process, alternating arm order, and single outer CUDA-synced
timer. Enforces strict lossless parity auditing (exact token match + optional
bf16 near-tie margin verification) and computes family-stratified paired
bootstrap 95% CIs + exact McNemar + sign-flip permutation p-values.

Pure Python 3 standard library; zero internal COGS/CU keys.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from fractions import Fraction
from typing import Any

BENCHMARK_SCHEMA_VERSION = "techtree.drafter-benchmark.v1"

FORBIDDEN_COST_KEYS = frozenset({
    "compute_units_used",
    "compute_units",
    "colab_cu",
    "cu_spent",
    "cost_cents",
    "cost_usd",
    "internal_cogs",
    "api_cost_usd",
    "margin_usd",
})


def assert_no_cost_keys(obj: Any, path: str = "root") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_COST_KEYS:
                raise ValueError(f"Forbidden internal cost key {k!r} found at {path}.{k}")
            assert_no_cost_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            assert_no_cost_keys(item, f"{path}[{idx}]")


def canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def exact_mcnemar_p(wins_a: int, wins_b: int) -> float:
    n = wins_a + wins_b
    if n == 0 or abs(wins_a - wins_b) <= 1:
        return 1.0
    k = min(wins_a, wins_b)
    if n <= 2000:
        term = 1
        tail = 1
        for i in range(k):
            term = (term * (n - i)) // (i + 1)
            tail += term
        return round(min(1.0, float(Fraction(tail, 1 << (n - 1)))), 6)
    log_pk = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) - n * math.log(2.0)
    total = math.exp(log_pk)
    cur = total
    for i in range(k, 0, -1):
        cur *= i / (n - i + 1)
        total += cur
    return round(min(1.0, 2.0 * total), 6)


def paired_sign_flip_p(diffs: list[float], *, seed: int = 20261222, n_perm: int = 10000) -> float:
    nonzero = [float(d) for d in diffs if abs(float(d)) > 1e-12]
    n = len(nonzero)
    if n == 0:
        return 1.0
    obs = abs(sum(nonzero))
    if n <= 14:
        total = 1 << n
        ge = 0
        for mask in range(total):
            s = 0.0
            for i, d in enumerate(nonzero):
                s += d if ((mask >> i) & 1) else -d
            if abs(s) >= obs - 1e-12:
                ge += 1
        return round(ge / total, 6)
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        s = sum(d if rng.getrandbits(1) else -d for d in nonzero)
        if abs(s) >= obs - 1e-12:
            ge += 1
    return round((ge + 1) / (n_perm + 1), 6)


def stratified_speedup_bootstrap_ci(
    by_family: dict[str, list[tuple[float, float]]],
    *,
    resamples: int = 4000,
    seed: int = 20261222,
) -> tuple[float, float]:
    """Stratified paired bootstrap 95% CI on total-wall-time speedup `sum(base_s)/sum(cand_s)`."""
    rng = random.Random(seed)
    families = sorted(k for k, rows in by_family.items() if rows)
    if not families:
        return 1.0, 1.0
    ratios: list[float] = []
    for _ in range(resamples):
        b_tot = 0.0
        c_tot = 0.0
        for fam in families:
            rows = by_family[fam]
            k = len(rows)
            for _j in range(k):
                b_s, c_s = rows[rng.randrange(k)]
                b_tot += b_s
                c_tot += c_s
        ratios.append(b_tot / max(c_tot, 1e-12))
    ratios.sort()
    lo = ratios[int(0.025 * resamples)]
    hi = ratios[min(resamples - 1, int(0.975 * resamples))]
    return round(lo, 4), round(hi, 4)


def audit_lossless_parity(
    stock_tokens: list[int],
    cand_tokens: list[int],
    *,
    near_tie_margin_threshold: float = 0.08,
    divergence_margin: float | None = None,
) -> dict[str, Any]:
    """Classify greedy token identity between stock and speculative arm.

    Distinguishes:
      - `exact_match`: 100% identical token IDs across the entire generation.
      - `bf16_near_tie`: first divergence occurred at a position where the
        stock target's own top-1 vs top-2 logit margin was `< near_tie_margin_threshold`
        (the well-known batched-vs-serial GEMM rounding effect in bf16).
      - `non_lossless_divergence`: genuine mismatch (fail hard!).
    """
    n_min = min(len(stock_tokens), len(cand_tokens))
    first_diff = None
    for idx in range(n_min):
        if stock_tokens[idx] != cand_tokens[idx]:
            first_diff = idx
            break
    if first_diff is None and len(stock_tokens) == len(cand_tokens):
        return {
            "status": "exact_match",
            "exact_match": True,
            "lossless_verified": True,
            "first_diff_pos": None,
            "stock_len": len(stock_tokens),
            "cand_len": len(cand_tokens),
        }
    if first_diff is None:
        first_diff = n_min
    is_near_tie = (
        divergence_margin is not None
        and math.isfinite(divergence_margin)
        and divergence_margin < near_tie_margin_threshold
    )
    return {
        "status": "bf16_near_tie" if is_near_tie else "non_lossless_divergence",
        "exact_match": False,
        "lossless_verified": is_near_tie,
        "first_diff_pos": first_diff,
        "divergence_margin": None if divergence_margin is None else round(float(divergence_margin), 6),
        "stock_len": len(stock_tokens),
        "cand_len": len(cand_tokens),
    }


def summarize_paired_benchmark(
    records: list[dict[str, Any]],
    *,
    model_id: str,
    hardware_label: str,
    stock_arm_id: str = "stock",
    ngram_arm_id: str = "ngram_lookup",
    arm_metadata: dict[str, dict[str, Any]] | None = None,
    min_speedup_bar: float = 1.10,
) -> dict[str, Any]:
    """Aggregate per-prompt multi-arm paired records into a certified benchmark report.

    Each record must contain:
      - `prompt_id`: str
      - `family`: str
      - `arm_id`: str
      - `wall_s`: float (> 0)
      - `generated_tokens`: int (>= 0)
      - `rounds`: int (>= 1)
      - `mean_accepted_per_round`: float
      - `exact_match`: bool (relative to stock on same prompt_id)
      - `lossless_verified`: bool
      - optional `ngram_accepted_tokens`: int
      - optional `model_accepted_tokens`: int
    """
    by_prompt: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    arm_ids: list[str] = []
    for rec in records:
        pid = str(rec["prompt_id"])
        aid = str(rec["arm_id"])
        by_prompt[pid][aid] = rec
        if aid not in arm_ids:
            arm_ids.append(aid)

    if stock_arm_id not in arm_ids:
        raise ValueError(f"Stock baseline arm {stock_arm_id!r} missing from benchmark records")

    prompt_ids = sorted(by_prompt.keys())
    stock_rows = [by_prompt[p][stock_arm_id] for p in prompt_ids if stock_arm_id in by_prompt[p]]
    stock_total_s = sum(float(r["wall_s"]) for r in stock_rows)
    stock_total_toks = sum(int(r["generated_tokens"]) for r in stock_rows)
    stock_tps = stock_total_toks / max(stock_total_s, 1e-12)

    ngram_speedup_bar = 1.0
    if ngram_arm_id in arm_ids:
        ng_pids = [p for p in prompt_ids if stock_arm_id in by_prompt[p] and ngram_arm_id in by_prompt[p]]
        if ng_pids:
            ng_b = sum(float(by_prompt[p][stock_arm_id]["wall_s"]) for p in ng_pids)
            ng_c = sum(float(by_prompt[p][ngram_arm_id]["wall_s"]) for p in ng_pids)
            ngram_speedup_bar = ng_b / max(ng_c, 1e-12)

    meta_map = arm_metadata or {}
    arm_summaries: dict[str, dict[str, Any]] = {}

    for aid in arm_ids:
        paired_pids = [p for p in prompt_ids if stock_arm_id in by_prompt[p] and aid in by_prompt[p]]
        by_fam_wall: dict[str, list[tuple[float, float]]] = defaultdict(list)
        per_prompt_speedups: list[float] = []
        wall_diffs: list[float] = []
        cand_faster = 0
        stock_faster = 0
        tot_cand_s = 0.0
        tot_base_s = 0.0
        tot_cand_toks = 0
        tot_rounds = 0
        tot_ngram_acc = 0
        tot_model_acc = 0
        exact_matches = 0
        lossless_ok = 0
        non_lossless = 0
        by_family_stats: dict[str, dict[str, float]] = defaultdict(
            lambda: {"prompts": 0, "base_s": 0.0, "cand_s": 0.0, "toks": 0, "rounds": 0}
        )

        for pid in paired_pids:
            b = by_prompt[pid][stock_arm_id]
            c = by_prompt[pid][aid]
            fam = str(c.get("family") or b.get("family") or "general")
            bs = float(b["wall_s"])
            cs = float(c["wall_s"])
            ctoks = int(c["generated_tokens"])
            rounds = max(1, int(c.get("rounds", max(1, ctoks))))

            tot_base_s += bs
            tot_cand_s += cs
            tot_cand_toks += ctoks
            tot_rounds += rounds
            tot_ngram_acc += int(c.get("ngram_accepted_tokens", 0))
            tot_model_acc += int(c.get("model_accepted_tokens", 0))

            by_fam_wall[fam].append((bs, cs))
            per_prompt_speedups.append(bs / max(cs, 1e-12))
            wall_diffs.append(bs - cs)
            if aid != stock_arm_id:
                if cs < bs:
                    cand_faster += 1
                elif bs < cs:
                    stock_faster += 1

            is_exact = True if aid == stock_arm_id else bool(c.get("exact_match", False))
            is_lossless = True if aid == stock_arm_id else bool(c.get("lossless_verified", is_exact))
            if is_exact:
                exact_matches += 1
            if is_lossless:
                lossless_ok += 1
            else:
                non_lossless += 1

            fs = by_family_stats[fam]
            fs["prompts"] += 1
            fs["base_s"] += bs
            fs["cand_s"] += cs
            fs["toks"] += ctoks
            fs["rounds"] += rounds

        overall_speedup = tot_base_s / max(tot_cand_s, 1e-12)
        cand_tps = tot_cand_toks / max(tot_cand_s, 1e-12)
        ci_lo, ci_hi = (
            (1.0, 1.0)
            if aid == stock_arm_id
            else stratified_speedup_bootstrap_ci(by_fam_wall)
        )
        p_sign = 1.0 if aid == stock_arm_id else paired_sign_flip_p(wall_diffs)
        p_mcnemar = 1.0 if aid == stock_arm_id else exact_mcnemar_p(cand_faster, stock_faster)

        family_breakdown = {}
        for fam, fs in sorted(by_family_stats.items()):
            family_breakdown[fam] = {
                "prompts": int(fs["prompts"]),
                "speedup": round(fs["base_s"] / max(fs["cand_s"], 1e-12), 4),
                "tok_per_s": round(fs["toks"] / max(fs["cand_s"], 1e-12), 2),
                "tokens_per_round": round(fs["toks"] / max(fs["rounds"], 1), 3),
            }

        beats_ngram_control = (
            True
            if aid in (stock_arm_id, ngram_arm_id)
            else overall_speedup > ngram_speedup_bar
        )
        promoted = (
            aid != stock_arm_id
            and non_lossless == 0
            and ci_lo >= min_speedup_bar
            and p_sign < 0.05
            and beats_ngram_control
        )
        arm_meta = dict(meta_map.get(aid) or {})
        arm_summaries[aid] = {
            "arm_id": aid,
            "metadata": arm_meta,
            "paired_prompts": len(paired_pids),
            "total_wall_s": round(tot_cand_s, 3),
            "stock_wall_s": round(tot_base_s, 3),
            "total_tokens": tot_cand_toks,
            "tok_per_s": round(cand_tps, 2),
            "speedup": round(overall_speedup, 4),
            "speedup_ci_95": [ci_lo, ci_hi],
            "median_prompt_speedup": round(statistics.median(per_prompt_speedups), 4) if per_prompt_speedups else 1.0,
            "tokens_per_round": round(tot_cand_toks / max(tot_rounds, 1), 3),
            "ngram_accepted_tokens": tot_ngram_acc,
            "model_accepted_tokens": tot_model_acc,
            "faster_prompts": cand_faster,
            "slower_prompts": stock_faster,
            "sign_flip_p_value": p_sign,
            "mcnemar_win_p_value": p_mcnemar,
            "exact_match_prompts": exact_matches,
            "lossless_verified_prompts": lossless_ok,
            "non_lossless_divergences": non_lossless,
            "lossless_gate_passed": non_lossless == 0,
            "beats_ngram_control": beats_ngram_control,
            "promoted": promoted,
            "by_family": family_breakdown,
        }

    report = {
        "schema_version": BENCHMARK_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "model_id": model_id,
        "hardware_label": hardware_label,
        "stock_arm_id": stock_arm_id,
        "stock_tok_per_s": round(stock_tps, 2),
        "min_speedup_bar": min_speedup_bar,
        "prompt_count": len(prompt_ids),
        "arms": arm_summaries,
        "records_sha256": canonical_sha256(records),
    }
    assert_no_cost_keys(report)
    return report

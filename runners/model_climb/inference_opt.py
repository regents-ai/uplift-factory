"""Inference-time model optimization math, SGLang hook generation, Rapid-MLX
adaptive recurrence convergence, footprint accounting, and efficiency telemetry.

Zero third-party Python dependencies so it runs offline inside
`runners/model_climb` (`uv run --frozen --offline`).
"""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from typing import Any


VALID_INTERVENTION_KINDS = frozenset({
    "stock",
    "moe_norm_topk",
    "moe_gain_only",
    "moe_partial_expansion",
    "moe_router_temperature",
    "moe_contraction",
    "moe_confidence_routing",
    "moe_prob_mass_routing",
    "layer_specific_routing",
    "adaptive_recurrence",
    "speculative_mtp",
    "self_spec_loop_pass",
    "self_spec_early_exit",
    "self_spec_layer_skip",
    "self_spec_block_adapter",
    "dflash2_block_draft",
    "moe_reduced_topk_selfspec",
    "ngram_prompt_lookup",
    "placebo_identity_router_hook",
    "placebo_identical_weights_alias",
    "placebo_disabled_adapter_overhead",
    "placebo_shuffled_presentation_order",
})


@dataclass(frozen=True)
class MoeRoutingSpec:
    """Parameterized MoE routing intervention covering Experiments #1-#9 + A/B/C/D."""

    kind: str = "moe_norm_topk"
    k_train: int = 8
    k_exec: int = 16
    k_norm: int = 8
    gain_only: bool = False
    gain_k: int = 16
    extra_lambda: float = 1.0
    router_temp: float = 1.0
    mass_threshold: float | None = None
    entropy_threshold: float | None = None
    k_max: int = 16
    eps: float = 1e-12

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.kind not in VALID_INTERVENTION_KINDS:
            errs.append(f"unsupported intervention kind: {self.kind!r}")
        if self.k_train < 1:
            errs.append("k_train must be >= 1")
        if self.k_exec < 1:
            errs.append("k_exec must be >= 1")
        if self.k_norm < 1:
            errs.append("k_norm must be >= 1")
        if self.gain_only and self.gain_k < self.k_norm:
            errs.append("gain_k must be >= k_norm when gain_only is true")
        if not math.isfinite(self.extra_lambda) or self.extra_lambda < 0.0:
            errs.append("extra_lambda must be finite and >= 0.0")
        if not math.isfinite(self.router_temp) or self.router_temp <= 0.0:
            errs.append("router_temp must be finite and > 0.0")
        if self.mass_threshold is not None and not (0.0 < self.mass_threshold <= 1.0):
            errs.append("mass_threshold must be in (0, 1]")
        if self.entropy_threshold is not None and self.entropy_threshold < 0.0:
            errs.append("entropy_threshold must be >= 0")
        if self.k_max < self.k_exec:
            errs.append("k_max must be >= k_exec")
        return errs

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_finite_number(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val)


def softmax(logits: list[float], *, temperature: float = 1.0) -> list[float]:
    if not logits:
        raise ValueError("logits must be non-empty")
    if not _is_finite_number(temperature) or temperature <= 0.0:
        raise ValueError(f"temperature must be finite and > 0, got {temperature!r}")
    if any(not _is_finite_number(z) for z in logits):
        raise ValueError("logits must contain only finite numbers")
    scaled = [float(z) / temperature for z in logits]
    m = max(scaled)
    exps = [math.exp(v - m) for v in scaled]
    denom = sum(exps)
    return [e / denom for e in exps]


def router_entropy(probs: list[float], *, eps: float = 1e-12) -> float:
    return -sum(p * math.log(max(p, eps)) for p in probs if p > 0.0)


def adaptive_expert_count(
    probs: list[float],
    *,
    k_min: int = 8,
    k_max: int = 16,
    mass_threshold: float | None = None,
    entropy_threshold: float | None = None,
) -> int:
    """Compute per-token expert count for Experiments #8 (confidence) and #9 (prob-mass)."""
    n = len(probs)
    lo = max(1, min(k_min, n))
    hi = max(lo, min(k_max, n))
    ordered = sorted(probs, reverse=True)
    chosen = lo

    if mass_threshold is not None:
        cum = 0.0
        for idx, p in enumerate(ordered, 1):
            cum += p
            if cum >= mass_threshold:
                chosen = max(chosen, min(hi, idx))
                break
        else:
            chosen = hi

    if entropy_threshold is not None and router_entropy(probs) > entropy_threshold:
        chosen = hi

    return max(lo, min(hi, chosen))


def norm_topk_weights(
    values: list[float],
    spec: MoeRoutingSpec,
    *,
    from_logits: bool = True,
) -> dict[str, Any]:
    """Exact Watch-Your-Norms / Alexandria / Training-Free Halving MoE routing math.

    Given router logits (or probabilities) for one token across all N experts:
      - Stock (A):              k_exec=8,  k_norm=8   -> w_i = p_i / S_8  (i in Top-8)
      - Gain-Only (B):          k_exec=8,  gain_k=16  -> w_i = (S_16/S_8) * (p_i / S_8) (i in Top-8)
      - Ordinary Expanded (C):  k_exec=16, k_norm=16  -> w_i = p_i / S_16 (i in Top-16)
      - Dynamic Expanded (D):   k_exec=16, k_norm=8   -> w_i = p_i / S_8  (i in Top-16)
      - Partial Expansion (#5): k_exec=16, k_norm=8, lambda in [0,1]
            -> w_i = p_i / S_8 for i <= 8, and lambda * (p_i / S_8) for 9 <= i <= 16
      - Contraction (#4/#7):    k_exec=4,  k_norm=8   -> w_i = p_i / S_8  (i in Top-4)
      - Identity Placebo:       exact stock Top-k_train normalization (alpha = 1.0)
    """
    errs = spec.validate()
    if errs:
        raise ValueError("; ".join(errs))
    n = len(values)
    if n == 0:
        raise ValueError("values must be non-empty")

    if not from_logits and any(not _is_finite_number(x) for x in values):
        raise ValueError("values must contain only finite numbers")
    probs = softmax(values, temperature=spec.router_temp) if from_logits else [float(x) for x in values]
    ranked = sorted(enumerate(probs), key=lambda pair: (-pair[1], pair[0]))

    if spec.kind in ("stock", "placebo_identity_router_hook"):
        k_exec = min(spec.k_train, n)
        k_norm = k_exec
        gain_only = False
        extra_lambda = 1.0
        gain_k = k_exec
    else:
        k_exec = min(spec.k_exec, n)
        if spec.mass_threshold is not None or spec.entropy_threshold is not None:
            k_exec = adaptive_expert_count(
                probs,
                k_min=k_exec,
                k_max=min(spec.k_max, n),
                mass_threshold=spec.mass_threshold,
                entropy_threshold=spec.entropy_threshold,
            )
        k_norm = min(spec.k_norm, n)
        gain_only = spec.gain_only or spec.kind == "moe_gain_only"
        gain_k = min(max(spec.gain_k, k_norm), n)
        extra_lambda = spec.extra_lambda

    s_norm = sum(p for _, p in ranked[:k_norm])
    denom = max(s_norm, spec.eps)

    if gain_only:
        s_gain = sum(p for _, p in ranked[:gain_k])
        alpha = s_gain / denom
        chosen = ranked[:k_norm]
        indices = [idx for idx, _ in chosen]
        weights = [alpha * (p / denom) for _, p in chosen]
        s_exec = s_gain
    else:
        chosen = ranked[:k_exec]
        s_exec = sum(p for _, p in chosen)
        alpha = s_exec / denom
        indices = [idx for idx, _ in chosen]
        weights = []
        for rank_idx, (_, p) in enumerate(chosen):
            base_w = p / denom
            if rank_idx >= k_norm:
                weights.append(extra_lambda * base_w)
            else:
                weights.append(base_w)

    return {
        "indices": indices,
        "weights": weights,
        "k_exec": len(indices),
        "k_norm": k_norm,
        "s_norm": s_norm,
        "s_exec": s_exec,
        "alpha": alpha,
        "weight_sum": sum(weights),
        "router_entropy": router_entropy(probs, eps=spec.eps),
    }


def generate_sglang_norm_topk_hook(
    spec: MoeRoutingSpec,
    *,
    blind_id: str | None = None,
) -> str:
    """Emit a self-contained SGLang MoE top-k hook module (matching automagik-si/alexandria).

    Supports stock, Alexandria dynamic norm scaling (D), Gain-Only (B),
    ordinary expanded (C), lambda-weighted partial expansion (#5), contraction (#4/#7),
    router temperature (#6), adaptive confidence/prob-mass gating (#8/#9), and
    strictly blinded identity hooks (`blind_id` scrubs all `"placebo"` markers).
    """
    errs = spec.validate()
    if errs:
        raise ValueError("; ".join(errs))

    is_identity = spec.kind in ("stock", "placebo_identity_router_hook")
    emitted_spec = spec.to_dict()
    if blind_id is not None:
        # Never leak "placebo" markers inside blinded runtime hook files.
        if is_identity:
            emitted_spec = MoeRoutingSpec(
                kind="stock",
                k_train=spec.k_train,
                k_exec=spec.k_train,
                k_norm=spec.k_train,
                k_max=max(spec.k_max, spec.k_train),
            ).to_dict()
        emitted_spec["blind_id"] = blind_id
        header = f'"""Auto-generated Uplift Factory SGLang MoE routing hook ({blind_id})."""'
    else:
        header = f'"""Auto-generated Uplift Factory SGLang MoE routing hook ({spec.kind})."""'

    return f'''{header}
from __future__ import annotations

import torch

HOOK_SPEC = {emitted_spec!r}


def apply_norm_topk_routing(router_logits: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """Return `(topk_weights, topk_ids)` for one MoE layer under HOOK_SPEC."""
    temp = float(HOOK_SPEC["router_temp"])
    logits = router_logits.float() if temp == 1.0 else (router_logits.float() / temp)
    probs = torch.softmax(logits, dim=-1)
    n_experts = probs.shape[-1]
    is_identity = {is_identity!r}
    k_train = min(int(HOOK_SPEC["k_train"]), n_experts)

    if is_identity:
        topk_probs, topk_ids = torch.topk(probs, k=k_train, dim=-1, sorted=True)
        s_norm = topk_probs.sum(dim=-1, keepdim=True).clamp_min(1e-12)
        return (topk_probs / s_norm).to(router_logits.dtype), topk_ids

    k_exec = min(int(HOOK_SPEC["k_exec"]), n_experts)
    k_norm = min(int(HOOK_SPEC["k_norm"]), n_experts)
    k_max = min(max(int(HOOK_SPEC.get("k_max", k_exec)), k_exec), n_experts)
    gain_only = bool(HOOK_SPEC["gain_only"]) or HOOK_SPEC["kind"] == "moe_gain_only"
    gain_k = min(max(int(HOOK_SPEC["gain_k"]), k_norm), n_experts)
    extra_lambda = float(HOOK_SPEC["extra_lambda"])
    mass_threshold = HOOK_SPEC.get("mass_threshold")
    entropy_threshold = HOOK_SPEC.get("entropy_threshold")

    k_select = max(k_exec, k_norm, gain_k if gain_only else k_exec, k_max if (mass_threshold is not None or entropy_threshold is not None) else k_exec)
    sel_probs, sel_ids = torch.topk(probs, k=k_select, dim=-1, sorted=True)
    s_norm = sel_probs[..., :k_norm].sum(dim=-1, keepdim=True).clamp_min(1e-12)

    if gain_only:
        s_gain = sel_probs[..., :gain_k].sum(dim=-1, keepdim=True)
        alpha = s_gain / s_norm
        weights = alpha * (sel_probs[..., :k_norm] / s_norm)
        return weights.to(router_logits.dtype), sel_ids[..., :k_norm]

    if mass_threshold is not None or entropy_threshold is not None:
        weights = sel_probs[..., :k_max] / s_norm
        if extra_lambda != 1.0 and k_max > k_norm:
            weights = weights.clone()
            weights[..., k_norm:] = weights[..., k_norm:] * extra_lambda
        ranks = torch.arange(k_max, device=probs.device).view(*([1] * (probs.ndim - 1)), k_max)
        keep_mask = ranks < k_exec
        if mass_threshold is not None:
            cum_prev = torch.cumsum(sel_probs[..., :k_max], dim=-1) - sel_probs[..., :k_max]
            keep_mask = keep_mask | (cum_prev < float(mass_threshold))
        if entropy_threshold is not None:
            entropy = -(probs * probs.clamp_min(1e-12).log()).sum(dim=-1, keepdim=True)
            keep_mask = keep_mask | (entropy > float(entropy_threshold))
        weights = weights * keep_mask.to(weights.dtype)
        return weights.to(router_logits.dtype), sel_ids[..., :k_max]

    weights = sel_probs[..., :k_exec] / s_norm
    if extra_lambda != 1.0 and k_exec > k_norm:
        weights = weights.clone()
        weights[..., k_norm:] = weights[..., k_norm:] * extra_lambda
    return weights.to(router_logits.dtype), sel_ids[..., :k_exec]
'''


def harmonic_loop_delta(h_prev: list[float], h_curr: list[float], *, eps: float = 1e-6) -> float:
    """Rapid-MLX / Inkling adaptive recurrence convergence signal:
    delta = ||h^(t) - h^(t-1)||_2 / (||h^(t-1)||_2 + eps).
    """
    if len(h_prev) != len(h_curr) or not h_prev:
        raise ValueError("h_prev and h_curr must be non-empty vectors of equal length")
    diff_sq = sum((b - a) * (b - a) for a, b in zip(h_prev, h_curr))
    prev_sq = sum(a * a for a in h_prev)
    return math.sqrt(diff_sq) / (math.sqrt(prev_sq) + eps)


def should_continue_loop(delta: float, *, threshold: float = 0.05, pass_index: int = 3, max_passes: int = 6) -> bool:
    if pass_index >= max_passes:
        return False
    return delta > threshold


def validate_footprint_accounting(footprint: dict[str, Any]) -> dict[str, Any]:
    """Enforce honest storage/VRAM/RAM/active-param accounting (catches hidden PLE shards)."""
    findings: list[str] = []
    req_nonneg = (
        "total_storage_bytes",
        "backbone_storage_bytes",
        "embedding_table_bytes",
        "gpu_vram_bytes",
        "cpu_ram_bytes",
        "active_params",
        "total_params",
    )
    parsed: dict[str, int] = {}
    for key in req_nonneg:
        val = footprint.get(key)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            findings.append(f"footprint.{key} must be a non-negative integer")
        else:
            parsed[key] = val

    if not findings:
        sum_parts = parsed["backbone_storage_bytes"] + parsed["embedding_table_bytes"]
        if parsed["total_storage_bytes"] < sum_parts:
            findings.append(
                f"total_storage_bytes ({parsed['total_storage_bytes']}) is less than "
                f"backbone_storage_bytes + embedding_table_bytes ({sum_parts}); "
                "all lookup-table/PLE shards must be included in total storage"
            )
        if parsed["active_params"] > parsed["total_params"] and parsed["total_params"] > 0:
            findings.append(
                f"active_params ({parsed['active_params']}) exceeds total_params ({parsed['total_params']})"
            )

    return {
        "valid": len(findings) == 0,
        "findings": findings,
        "accounting": parsed,
    }


def _pct_delta(cand: float | None, base: float | None) -> float | None:
    if cand is None or base is None or base == 0.0:
        return None
    return round(((cand - base) / base) * 100.0, 4)


def compute_efficiency_metrics(
    rows: list[dict[str, Any]],
    *,
    lower_is_better: bool = False,
    non_inferiority_pp: float = 1.0,
    severe_regression_pp: float = 5.0,
) -> dict[str, Any]:
    """Compute Section 8 required quality + efficiency telemetry from paired trials.

    Separately reports mean output tokens, median thinking tokens, truncations,
    raw throughput (tok/s), time to first token (TTFT), completion wall time,
    and wall time per successfully solved task.
    """
    b_out: list[float] = []
    c_out: list[float] = []
    b_think: list[float] = []
    c_think: list[float] = []
    b_wall: list[float] = []
    c_wall: list[float] = []
    b_tps: list[float] = []
    c_tps: list[float] = []
    b_ttft: list[float] = []
    c_ttft: list[float] = []
    b_trunc = 0
    c_trunc = 0
    b_solved = 0
    c_solved = 0
    b_errored = 0
    c_errored = 0
    valid_rows = 0

    by_domain: dict[str, tuple[list[float], list[float]]] = {}
    for row in rows:
        b_err = bool(row.get("baseline_error")) or str(row.get("baseline_status", "")).lower() in (
            "error",
            "timeout",
            "invalid",
        )
        c_err = bool(row.get("candidate_error")) or str(row.get("candidate_status", "")).lower() in (
            "error",
            "timeout",
            "invalid",
        )
        if b_err:
            b_errored += 1
        if c_err:
            c_errored += 1
        if b_err or c_err:
            continue

        raw_b = row.get("baseline")
        raw_c = row.get("candidate")
        if not (_is_finite_number(raw_b) and _is_finite_number(raw_c)):
            continue
        valid_rows += 1
        dom = str(row["domain"])
        b_val = float(raw_b)
        c_val = float(raw_c)
        pair = by_domain.setdefault(dom, ([], []))
        pair[0].append(b_val)
        pair[1].append(c_val)

        if not lower_is_better:
            if b_val >= 0.5:
                b_solved += 1
            if c_val >= 0.5:
                c_solved += 1

        if _is_finite_number(row.get("baseline_output_tokens")):
            b_out.append(float(row["baseline_output_tokens"]))
        if _is_finite_number(row.get("candidate_output_tokens")):
            c_out.append(float(row["candidate_output_tokens"]))
        if _is_finite_number(row.get("baseline_thinking_tokens")):
            b_think.append(float(row["baseline_thinking_tokens"]))
        if _is_finite_number(row.get("candidate_thinking_tokens")):
            c_think.append(float(row["candidate_thinking_tokens"]))
        if _is_finite_number(row.get("baseline_wall_seconds")):
            b_wall.append(float(row["baseline_wall_seconds"]))
        if _is_finite_number(row.get("candidate_wall_seconds")):
            c_wall.append(float(row["candidate_wall_seconds"]))
        if _is_finite_number(row.get("baseline_tok_per_s")):
            b_tps.append(float(row["baseline_tok_per_s"]))
        if _is_finite_number(row.get("candidate_tok_per_s")):
            c_tps.append(float(row["candidate_tok_per_s"]))
        if _is_finite_number(row.get("baseline_ttft_ms")):
            b_ttft.append(float(row["baseline_ttft_ms"]))
        if _is_finite_number(row.get("candidate_ttft_ms")):
            c_ttft.append(float(row["candidate_ttft_ms"]))
        if row.get("baseline_truncated") is True:
            b_trunc += 1
        if row.get("candidate_truncated") is True:
            c_trunc += 1

    def _mean(xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 4) if xs else None

    def _median(xs: list[float]) -> float | None:
        return round(float(statistics.median(xs)), 4) if xs else None

    b_wall_total = sum(b_wall) if b_wall else None
    c_wall_total = sum(c_wall) if c_wall else None
    b_time_per_solve = round(b_wall_total / b_solved, 4) if (b_wall_total is not None and b_solved > 0) else None
    c_time_per_solve = round(c_wall_total / c_solved, 4) if (c_wall_total is not None and c_solved > 0) else None

    severe_regressions: list[dict[str, Any]] = []
    if not lower_is_better:
        for dom, (bs, cs) in sorted(by_domain.items()):
            delta_pp = ((sum(cs) / len(cs)) - (sum(bs) / len(bs))) * 100.0
            if delta_pp <= -abs(severe_regression_pp):
                severe_regressions.append({"domain": dom, "delta_pp": round(delta_pp, 4)})

    mean_b_out = _mean(b_out)
    mean_c_out = _mean(c_out)
    mean_b_tps = _mean(b_tps)
    mean_c_tps = _mean(c_tps)
    mean_b_wall = _mean(b_wall)
    mean_c_wall = _mean(c_wall)

    has_telemetry = any([b_out, c_out, b_wall, c_wall, b_tps, c_tps, b_ttft, c_ttft, b_think, c_think])

    return {
        "has_telemetry": has_telemetry,
        "cases": valid_rows,
        "total_rows": len(rows),
        "baseline_errored": b_errored,
        "candidate_errored": c_errored,
        "baseline": {
            "solved": b_solved if not lower_is_better else None,
            "mean_output_tokens": mean_b_out,
            "median_thinking_tokens": _median(b_think),
            "truncations": b_trunc,
            "raw_tok_per_s": mean_b_tps,
            "mean_ttft_ms": _mean(b_ttft),
            "mean_wall_seconds": mean_b_wall,
            "total_wall_seconds": round(b_wall_total, 4) if b_wall_total is not None else None,
            "wall_seconds_per_solved": b_time_per_solve,
        },
        "candidate": {
            "solved": c_solved if not lower_is_better else None,
            "mean_output_tokens": mean_c_out,
            "median_thinking_tokens": _median(c_think),
            "truncations": c_trunc,
            "raw_tok_per_s": mean_c_tps,
            "mean_ttft_ms": _mean(c_ttft),
            "mean_wall_seconds": mean_c_wall,
            "total_wall_seconds": round(c_wall_total, 4) if c_wall_total is not None else None,
            "wall_seconds_per_solved": c_time_per_solve,
        },
        "deltas": {
            "output_tokens_pct": _pct_delta(mean_c_out, mean_b_out),
            "raw_tok_per_s_pct": _pct_delta(mean_c_tps, mean_b_tps),
            "total_wall_seconds_pct": _pct_delta(c_wall_total, b_wall_total),
            "wall_seconds_per_solved_pct": _pct_delta(c_time_per_solve, b_time_per_solve),
        },
        "guards": {
            "non_inferiority_margin_pp": non_inferiority_pp,
            "severe_regression_threshold_pp": severe_regression_pp,
            "severe_domain_regressions": severe_regressions,
            "zero_severe_regressions": len(severe_regressions) == 0,
        },
    }

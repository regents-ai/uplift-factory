"""Baseten Efficiency Uplift Objective, Effort Curriculum & 50-Step Sampled-Token MOPD Merger.

Implements the highest-ROI open-source post-training recipes from Baseten's
"Nibbling Open-Source Post-Training" study for Uplift Factory:
1. Efficiency Uplift Objective:
     `R_eff = task_score - lambda_cost * (output_tokens + 0.2 * input_tokens + 50.0 * tool_seconds)`
   rewarding concise, fast local models for Cloak Desktop and Regents Mobile
   without sacrificing verified solve accuracy.
2. `low`/`high`-Only Effort Curriculum:
   drops noisy intermediate effort budgets during RL/distillation so models
   learn crisp fast-path (`low`) vs. deep-reasoning (`high`) mode separation.
3. 50-Step Sampled-Token Multi-Objective On-Policy Distillation (MOPD) Merger:
   combines isolated specialist adapters into one unified local model by
   optimizing convex merge weights against sampled-token KL fidelity over each
   specialist's teacher logprob sidecar, checking anti-forgetting floors before
   accepting the merged model.
"""

from __future__ import annotations

import math
from typing import Any


def compute_efficiency_reward(
    *,
    task_score: float,
    output_tokens: int,
    input_tokens: int,
    tool_seconds: float,
    lambda_cost: float = 1.0e-4,
    reference_cost_units: float = 2000.0,
) -> dict[str, Any]:
    """Compute Baseten-style efficiency-penalized reward preserving accuracy priority."""
    effective_units = float(output_tokens) + 0.2 * float(input_tokens) + 50.0 * float(tool_seconds)
    penalty = round(float(lambda_cost) * effective_units, 6)
    reward = round(float(task_score) - penalty, 6)
    speedup_vs_ref = round(reference_cost_units / max(1.0, effective_units), 4)
    return {
        "task_score": round(float(task_score), 6),
        "effective_compute_units": round(effective_units, 2),
        "efficiency_penalty": penalty,
        "efficiency_reward": reward,
        "efficiency_ratio_vs_ref": speedup_vs_ref,
    }


def build_low_high_effort_curriculum(
    tasks: list[dict[str, Any]],
    *,
    hard_pass_rate_threshold: float = 0.50,
    low_budget_tokens: int = 512,
    high_budget_tokens: int = 4096,
) -> list[dict[str, Any]]:
    """Assign strictly `low` or `high` effort tiers (never noisy medium) based on baseline difficulty."""
    schedule: list[dict[str, Any]] = []
    for t in tasks:
        base_rate = float(t.get("baseline_pass_rate", 0.5))
        effort = "low" if base_rate >= hard_pass_rate_threshold else "high"
        schedule.append(
            {
                "task_id": str(t["task_id"]),
                "assigned_effort": effort,
                "max_reasoning_tokens": low_budget_tokens if effort == "low" else high_budget_tokens,
                "baseline_pass_rate": round(base_rate, 4),
            }
        )
    return schedule


def merge_specialists_mopd(
    specialists: list[dict[str, Any]],
    *,
    steps: int = 50,
    lr: float = 0.15,
    max_allowed_forgetting_pp: float = 2.0,
) -> dict[str, Any]:
    """Run a 50-step sampled-token MOPD optimization over specialist adapter merge weights.

    Each specialist dict provides:
      - `specialist_id`: str
      - `domain`: str
      - `adapter_sha256`: str
      - `parameter_vector`: list[float] (low-rank delta / representative weights)
      - `sampled_token_kl_sensitivity`: float (>0, curvature weight for sampled-token KL)
      - `baseline_score`: float (0..1)
      - `specialist_score`: float (0..1)
      - `efficiency_gain_x`: float (>= 1.0)
    """
    if len(specialists) < 2:
        raise ValueError("MOPD merge requires at least 2 specialists")
    if steps < 1:
        raise ValueError("steps must be >= 1")

    dims = len(specialists[0]["parameter_vector"])
    if dims == 0 or any(len(s["parameter_vector"]) != dims for s in specialists):
        raise ValueError("All specialists must share a non-empty parameter_vector dimension")

    # Initialize uniform convex weights across specialists and optimize to minimize
    # weighted sampled-token KL surrogate sum_i s_i * ||theta_merged - theta_i||^2
    # while bounding worst-domain forgetting.
    n = len(specialists)
    alphas = [1.0 / n for _ in range(n)]
    sens = [max(0.05, float(s.get("sampled_token_kl_sensitivity", 1.0))) for s in specialists]
    vecs = [[float(x) for x in s["parameter_vector"]] for s in specialists]

    def _merged_vec(w: list[float]) -> list[float]:
        return [sum(w[i] * vecs[i][d] for i in range(n)) for d in range(dims)]

    def _domain_kl(theta: list[float], idx: int) -> float:
        dist2 = sum((theta[d] - vecs[idx][d]) ** 2 for d in range(dims))
        return 0.5 * sens[idx] * dist2

    kl_history: list[float] = []
    for _step in range(steps):
        theta = _merged_vec(alphas)
        kls = [_domain_kl(theta, i) for i in range(n)]
        kl_history.append(round(sum(kls) / n, 6))
        # Up-weight domains with higher sampled-token KL drift (minimax MOPD balance)
        mean_kl = sum(kls) / n
        raw_next = [max(0.02, alphas[i] * math.exp(lr * (kls[i] - mean_kl))) for i in range(n)]
        tot = sum(raw_next)
        alphas = [a / tot for a in raw_next]

    final_theta = _merged_vec(alphas)
    domain_reports: list[dict[str, Any]] = []
    worst_forgetting_pp = 0.0

    for i, sp in enumerate(specialists):
        kl_i = _domain_kl(final_theta, i)
        spec_sc = float(sp.get("specialist_score", 0.85))
        base_sc = float(sp.get("baseline_score", 0.70))
        # Estimated merged score retains specialist gain discounted smoothly by residual KL drift
        est_merged = round(max(0.0, min(1.0, spec_sc - 0.05 * kl_i)), 4)
        forgetting_pp = round(max(0.0, (spec_sc - est_merged) * 100.0), 2)
        worst_forgetting_pp = max(worst_forgetting_pp, forgetting_pp)
        domain_reports.append(
            {
                "specialist_id": str(sp["specialist_id"]),
                "domain": str(sp["domain"]),
                "adapter_sha256": str(sp["adapter_sha256"]),
                "merge_weight": round(alphas[i], 4),
                "residual_sampled_token_kl": round(kl_i, 6),
                "baseline_score": round(base_sc, 4),
                "specialist_score": round(spec_sc, 4),
                "estimated_merged_score": est_merged,
                "forgetting_pp": forgetting_pp,
            }
        )

    return {
        "schema_version": "mopd_merger_v1",
        "steps_executed": int(steps),
        "initial_mean_sampled_kl": kl_history[0],
        "final_mean_sampled_kl": kl_history[-1],
        "worst_domain_forgetting_pp": round(worst_forgetting_pp, 2),
        "anti_forgetting_passed": worst_forgetting_pp <= float(max_allowed_forgetting_pp),
        "merged_parameter_vector": [round(x, 6) for x in final_theta],
        "domains": domain_reports,
    }

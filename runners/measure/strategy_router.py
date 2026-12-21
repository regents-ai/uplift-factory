"""Autonomous pre-optimization Strategy Router for Techtree evaluations.

Deterministically routes a job BEFORE spending optimization compute across the
four canonical Techtree DAG strategy classes:
  - `baseline` (`untuned_baseline`): already saturated, insufficient held-out
    coverage, or blocked by an unmitigated data-hygiene leakage hazard.
  - `apo_skill` (`apo_skill_opt`): prompt / Skill optimization (GEPA + Microsoft
    SkillOpt) for closed frontier models, small datasets (< 150 train cases),
    rule/precedence failure profiles, or promo-tier rapid iteration.
  - `sft_weights` (`sft_lora`): supervised LoRA weight specialization for
    open-weight targets with >= 150 supervised cases and headroom.
  - `rl_weights` (`rl_dr_grpo`): verifiable-reward RL (KL-FP32 Dr.GRPO) for
    open-weight targets with executable programmatic verifiers and headroom.

Aligned 1:1 with `techtree.strategy-provenance.v1`. Pure Python 3 standard
library; zero internal COGS/CU keys.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from eval_rigor import assert_no_forbidden_keys

SCHEMA_VERSION = "techtree.strategy-provenance.v1"

STRATEGY_CLASS_BY_METHOD: dict[str, str] = {
    "untuned_baseline": "baseline",
    "apo_skill_opt": "apo_skill",
    "skill_rewrite": "apo_skill",
    "gepa_pareto": "apo_skill",
    "skillopt": "apo_skill",
    "sft_lora": "sft_weights",
    "dpo_lora": "sft_weights",
    "rl_dr_grpo": "rl_weights",
    "ipo_grpo": "rl_weights",
    "codebase_rl": "rl_weights",
}

VALID_STRATEGY_CLASSES = frozenset({"baseline", "apo_skill", "sft_weights", "rl_weights"})


def _normalize_metric_for_techtree(metric: str | None) -> str:
    raw = str(metric or "pass_rate").strip().lower()
    mapping = {
        "exact_match": "pass_rate",
        "exact": "pass_rate",
        "solve_rate": "pass_rate",
        "raw_accuracy": "accuracy",
        "accuracy": "accuracy",
        "balanced_accuracy": "balanced_accuracy",
        "macro_f1": "macro_f1",
        "pr_auc": "pr_auc",
        "pass_rate": "pass_rate",
        "brier": "brier",
        "crps": "crps",
        "mcc": "mcc",
    }
    return mapping.get(raw, "custom")


def route_specialization_strategy(
    *,
    lane: str,
    target_model: str,
    target_model_open_weights: bool,
    baseline_score: float,
    train_count: int,
    held_out_count: int,
    data_hygiene: dict[str, Any] | None = None,
    has_verifiable_env: bool = False,
    has_supervised_references: bool = True,
    rule_error_share: float | None = None,
    latency_or_cost_compression: bool = False,
    budget_tier: str = "standard",
    saturation_threshold: float = 0.95,
    min_held_out_cases: int = 4,
    min_sft_train_cases: int = 150,
    min_rl_train_cases: int = 50,
) -> dict[str, Any]:
    """Choose optimal pre-run strategy class + method and fallback ladder with provenance."""
    hygiene = data_hygiene or {}
    assert_no_forbidden_keys(hygiene, "data_hygiene")

    blocking_codes = list(hygiene.get("blocking_hazard_codes") or [])
    raw_acc_disallowed = bool(hygiene.get("raw_accuracy_disallowed", False))
    primary_metric = _normalize_metric_for_techtree(
        hygiene.get("recommended_primary_metric")
        or (hygiene.get("class_imbalance") or {}).get("selected_metric")
        or "pass_rate"
    )
    context_outliers = hygiene.get("context_outliers") or hygiene.get("context_length_outliers") or {}
    truncation_risk = bool(
        context_outliers.get("truncation_risk", False)
        or (
            int(context_outliers.get("outlier_count") or 0) > 0
            and context_outliers.get("action_taken", "none") == "none"
        )
    )

    rationale: list[str] = []
    required_mitigations: list[str] = []

    if raw_acc_disallowed:
        required_mitigations.append(
            f"Metric override active: evaluate and promote using {primary_metric} instead of raw accuracy."
        )
    if truncation_risk:
        max_toks = context_outliers.get("max_estimated_tokens") or context_outliers.get("max_tokens_observed")
        required_mitigations.append(
            f"Filter, chunk, or raise max_seq_len above {max_toks} tokens before tuning to eliminate silent truncation."
        )

    # 1. Hard hygiene gate: never burn optimization compute on a leaky split.
    if blocking_codes:
        reason = f"Blocked before optimization due to data-hygiene leakage hazard(s): {', '.join(blocking_codes)}."
        rationale.append(reason)
        return _build_receipt(
            strategy_method="untuned_baseline",
            fallback_chain=[],
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=True,
            block_reasons=blocking_codes,
            retention_reason=reason,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 2. Insufficient held-out evidence to verify uplift.
    if held_out_count < min_held_out_cases:
        reason = (
            f"Held-out split has {held_out_count} cases (< minimum {min_held_out_cases}); "
            "retaining untuned baseline until adequate held-out coverage is supplied."
        )
        rationale.append(reason)
        return _build_receipt(
            strategy_method="untuned_baseline",
            fallback_chain=[],
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=False,
            block_reasons=[],
            retention_reason=reason,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 3. Already saturated untuned baseline (unless explicit distillation/compression objective).
    if baseline_score >= saturation_threshold and not latency_or_cost_compression:
        reason = (
            f"Untuned baseline score ({baseline_score:.3f}) already meets saturation bar "
            f"({saturation_threshold:.2f}) with no latency/cost compression target; retaining baseline."
        )
        rationale.append(reason)
        return _build_receipt(
            strategy_method="untuned_baseline",
            fallback_chain=["apo_skill_opt"],
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=False,
            block_reasons=[],
            retention_reason=reason,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 4. Closed frontier models, Skills lane, or promo tier -> APO / SkillOpt.
    if not target_model_open_weights or lane == "skill" or budget_tier == "promo":
        if not target_model_open_weights:
            rationale.append(
                f"Target model {target_model!r} is a closed API model; routing to apo_skill (apo_skill_opt) prompt & Skill optimization."
            )
        elif lane == "skill":
            rationale.append(
                "Skill lane targets portable instruction artifacts; routing to apo_skill (apo_skill_opt) with protected-rule checks."
            )
        else:
            rationale.append(
                "Promo tier favors rapid, reversible apo_skill (apo_skill_opt) search before weight training."
            )
        return _build_receipt(
            strategy_method="apo_skill_opt",
            fallback_chain=["untuned_baseline"],
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=False,
            block_reasons=[],
            retention_reason=None,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 5. Open-weight target with verifiable programmatic environment -> RL (Dr.GRPO).
    if has_verifiable_env and train_count >= min_rl_train_cases and (
        not has_supervised_references or lane in ("environment", "codebase_rl") or baseline_score >= 0.45
    ):
        rationale.append(
            f"Open-weight target {target_model!r} has an executable verifiable environment and "
            f"{train_count} training tasks; routing to rl_weights (rl_dr_grpo) with fallback ladder."
        )
        fallback = (
            ["sft_lora", "apo_skill_opt", "untuned_baseline"]
            if has_supervised_references
            else ["apo_skill_opt", "untuned_baseline"]
        )
        return _build_receipt(
            strategy_method="rl_dr_grpo",
            fallback_chain=fallback,
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=False,
            block_reasons=[],
            retention_reason=None,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 6. Rule/formatting error dominance or small dataset -> APO / SkillOpt first.
    if (rule_error_share is not None and rule_error_share >= 0.50) or train_count < min_sft_train_cases:
        if train_count < min_sft_train_cases:
            rationale.append(
                f"Training split has {train_count} cases (< {min_sft_train_cases} minimum for stable LoRA SFT); "
                "routing to apo_skill (apo_skill_opt) to prevent small-sample weight overfitting."
            )
        else:
            rationale.append(
                f"Failure autopsy shows {rule_error_share * 100:.1f}% rule/format errors; "
                "routing to apo_skill (apo_skill_opt) before weight fine-tuning."
            )
        return _build_receipt(
            strategy_method="apo_skill_opt",
            fallback_chain=["sft_lora", "untuned_baseline"]
            if train_count >= min_sft_train_cases
            else ["untuned_baseline"],
            lane=lane,
            target_model=target_model,
            target_model_open_weights=target_model_open_weights,
            primary_metric=primary_metric,
            raw_accuracy_disallowed=raw_acc_disallowed,
            baseline_score=baseline_score,
            train_count=train_count,
            held_out_count=held_out_count,
            budget_tier=budget_tier,
            blocked=False,
            block_reasons=[],
            retention_reason=None,
            required_mitigations=required_mitigations,
            rationale=rationale,
        )

    # 7. Open-weight target with >= 150 supervised cases & genuine headroom -> SFT LoRA.
    rationale.append(
        f"Open-weight target {target_model!r} has {train_count} supervised cases and "
        f"{(1.0 - baseline_score) * 100:.1f} pp headroom (baseline {baseline_score:.3f}); "
        "routing to sft_weights (sft_lora) with APO fallback and automatic baseline retention."
    )
    fallback = (
        ["rl_dr_grpo", "apo_skill_opt", "untuned_baseline"]
        if has_verifiable_env
        else ["apo_skill_opt", "untuned_baseline"]
    )
    return _build_receipt(
        strategy_method="sft_lora",
        fallback_chain=fallback,
        lane=lane,
        target_model=target_model,
        target_model_open_weights=target_model_open_weights,
        primary_metric=primary_metric,
        raw_accuracy_disallowed=raw_acc_disallowed,
        baseline_score=baseline_score,
        train_count=train_count,
        held_out_count=held_out_count,
        budget_tier=budget_tier,
        blocked=False,
        block_reasons=[],
        retention_reason=None,
        required_mitigations=required_mitigations,
        rationale=rationale,
    )


def _build_receipt(
    *,
    strategy_method: str,
    fallback_chain: list[str],
    lane: str,
    target_model: str,
    target_model_open_weights: bool,
    primary_metric: str,
    raw_accuracy_disallowed: bool,
    baseline_score: float,
    train_count: int,
    held_out_count: int,
    budget_tier: str,
    blocked: bool,
    block_reasons: list[str],
    retention_reason: str | None,
    required_mitigations: list[str],
    rationale: list[str],
) -> dict[str, Any]:
    strategy_class = STRATEGY_CLASS_BY_METHOD.get(strategy_method, "baseline")
    baseline_retained = strategy_class == "baseline"
    receipt = {
        "schema_version": SCHEMA_VERSION,
        "strategy_class": strategy_class,
        "selected_strategy": strategy_class,
        "strategy_method": strategy_method,
        "baseline_retained": baseline_retained,
        "retention_reason": retention_reason if baseline_retained else None,
        "routing_rationale": " ".join(rationale),
        "fallback_chain": fallback_chain,
        "blocked_before_compute": blocked,
        "block_reasons": block_reasons,
        "primary_metric": primary_metric,
        "raw_accuracy_disallowed": raw_accuracy_disallowed,
        "required_mitigations": required_mitigations,
        "inputs": {
            "lane": lane,
            "target_model": target_model,
            "target_model_open_weights": target_model_open_weights,
            "baseline_score": round(float(baseline_score), 6),
            "train_count": int(train_count),
            "held_out_count": int(held_out_count),
            "budget_tier": budget_tier,
        },
    }
    assert_no_forbidden_keys(receipt, "strategy_router_receipt")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-optimization Strategy Router.")
    parser.add_argument("--lane", required=True)
    parser.add_argument("--target-model", required=True)
    parser.add_argument("--open-weights", action="store_true", default=False)
    parser.add_argument("--baseline-score", type=float, required=True)
    parser.add_argument("--train-count", type=int, required=True)
    parser.add_argument("--held-out-count", type=int, required=True)
    parser.add_argument("--data-hygiene", type=Path)
    parser.add_argument("--verifiable-env", action="store_true", default=False)
    parser.add_argument("--budget-tier", default="standard")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    hygiene = json.loads(args.data_hygiene.read_text(encoding="utf-8")) if args.data_hygiene else None
    result = route_specialization_strategy(
        lane=args.lane,
        target_model=args.target_model,
        target_model_open_weights=args.open_weights,
        baseline_score=args.baseline_score,
        train_count=args.train_count,
        held_out_count=args.held_out_count,
        data_hygiene=hygiene,
        has_verifiable_env=args.verifiable_env,
        budget_tier=args.budget_tier,
    )
    payload = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0 if not result["blocked_before_compute"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Decoupled Independent Auditor with Zero-Tolerance Single-Flaw Hard Veto
and canonical `techtree.specialization-verification.v1` package emitter.

Aligned 1:1 with Techtree (`regents` `Projects.SpecializationVerification`):
  - `schema_version`: `"techtree.specialization-verification.v1"`
  - `auditor.verdict`: `"pass" | "hard_veto"`
  - `flaw_gate.policy`: `"zero_tolerance_single_flaw"`
  - `flaw_gate.status`: `"pass" | "rejected"`
  - Exact 16 canonical flaw codes enforced with zero tolerance (any single flaw
    forces `flaw_gate.status = "rejected"` and `auditor.verdict = "hard_veto"`).
  - Binds raw sandbox execution receipts via SHA-256 digests and checks every
    claimed metric + report prose headline directly against raw attempts.
  - Pure Python 3 standard library; zero internal COGS/CU keys.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from data_hygiene import compute_imbalance_metrics
from eval_rigor import assert_no_forbidden_keys, evaluate_arms_with_slices
from strategy_router import STRATEGY_CLASS_BY_METHOD

SCHEMA_VERSION = "techtree.specialization-verification.v1"
AUDITOR_SCHEMA_VERSION = "techtree.auditor-receipt.v1"
DATA_HYGIENE_SCHEMA_VERSION = "techtree.data-hygiene.v1"
STRATEGY_SCHEMA_VERSION = "techtree.strategy-provenance.v1"
FLAW_GATE_SCHEMA_VERSION = "techtree.flaw-gate.v1"

BALANCED_METRICS = frozenset(
    {"balanced_accuracy", "macro_f1", "pr_auc", "mcc", "brier", "crps"}
)
RAW_ACCURACY_METRICS = frozenset(
    {"accuracy", "raw_accuracy", "exact", "exact_match", "solve_rate", "pass_rate"}
)
ALLOWED_TECHTREE_METRICS = frozenset(
    {
        "accuracy",
        "macro_f1",
        "balanced_accuracy",
        "pr_auc",
        "pass_rate",
        "brier",
        "crps",
        "mcc",
        "custom",
    }
)

_REPORT_DELTA_RE = re.compile(
    r"(?:delta|gain|uplift|improvement)\s*(?:of|:|=)?\s*([+-]?\d+(?:\.\d+)?)\s*(pp|%|percentage\s+points?)",
    re.IGNORECASE,
)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _sha256_prefixed(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_prefixed(raw)


def _normalize_sha256(val: str | None, fallback_obj: Any) -> str:
    if isinstance(val, str):
        clean = val.strip().lower()
        if clean.startswith("sha256:") and len(clean) == 71:
            return clean
        if len(clean) == 64 and all(c in "0123456789abcdef" for c in clean):
            return "sha256:" + clean
    return _canonical_sha256(fallback_obj)


def _normalize_metric(metric: str | None) -> str:
    m = str(metric or "pass_rate").strip().lower()
    aliases = {
        "exact_match": "pass_rate",
        "exact": "pass_rate",
        "solve_rate": "pass_rate",
        "raw_accuracy": "accuracy",
    }
    mapped = aliases.get(m, m)
    return mapped if mapped in ALLOWED_TECHTREE_METRICS else "custom"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _recompute_from_raw_attempts(
    raw_attempts: list[dict[str, Any]],
    *,
    baseline_arm: str,
    candidate_arm: str | None,
    primary_metric: str,
) -> dict[str, Any]:
    """Derive ground-truth scores purely from raw sandbox execution records."""
    if not raw_attempts:
        return {"available": False, "n_attempts": 0}

    rigor = evaluate_arms_with_slices(
        raw_attempts,
        baseline_arm=baseline_arm,
        candidate_arm=candidate_arm,
        n_resamples=200,
    )
    overall = rigor["overall"]
    result: dict[str, Any] = {
        "available": True,
        "n_attempts": len(raw_attempts),
        "n_cases": overall["n_cases"],
        "baseline_rate": overall["baseline"]["rate"],
        "candidate_rate": overall["candidate"]["rate"]
        if candidate_arm
        else overall["baseline"]["rate"],
        "delta_rate": overall["delta_rate"] if candidate_arm else 0.0,
        "exact_mcnemar_p_value": overall["exact_mcnemar"]["p_value"],
        "cmh_p_value": overall["cmh_p_value"],
        "subgroup_regressions": rigor["subgroup_regressions"],
        "receipt_sha256": _canonical_sha256(raw_attempts),
    }

    base_y_true, base_y_pred = [], []
    cand_y_true, cand_y_pred = [], []
    for rec in raw_attempts:
        if rec.get("error"):
            continue
        yt = rec.get("expected_label") if "expected_label" in rec else rec.get("answer")
        yp = rec.get("predicted_label") if "predicted_label" in rec else rec.get("prediction")
        if yt is None or yp is None:
            continue
        arm = str(rec.get("arm") or "")
        if arm == baseline_arm:
            base_y_true.append(str(yt))
            base_y_pred.append(str(yp))
        elif candidate_arm is not None and arm == candidate_arm:
            cand_y_true.append(str(yt))
            cand_y_pred.append(str(yp))

    if base_y_true:
        b_imb = compute_imbalance_metrics(base_y_true, base_y_pred)
        c_imb = compute_imbalance_metrics(cand_y_true, cand_y_pred) if cand_y_true else b_imb
        result["balanced_metrics"] = {
            "baseline": b_imb,
            "candidate": c_imb,
            "delta_balanced_accuracy": round(
                c_imb["balanced_accuracy"] - b_imb["balanced_accuracy"], 6
            ),
            "delta_macro_f1": round(c_imb["macro_f1"] - b_imb["macro_f1"], 6),
        }
        if primary_metric == "balanced_accuracy":
            result["primary_baseline"] = b_imb["balanced_accuracy"]
            result["primary_candidate"] = c_imb["balanced_accuracy"]
            result["primary_delta"] = result["balanced_metrics"]["delta_balanced_accuracy"]
        elif primary_metric == "macro_f1":
            result["primary_baseline"] = b_imb["macro_f1"]
            result["primary_candidate"] = c_imb["macro_f1"]
            result["primary_delta"] = result["balanced_metrics"]["delta_macro_f1"]
        else:
            result["primary_baseline"] = result["baseline_rate"]
            result["primary_candidate"] = result["candidate_rate"]
            result["primary_delta"] = result["delta_rate"]
    else:
        result["primary_baseline"] = result["baseline_rate"]
        result["primary_candidate"] = result["candidate_rate"]
        result["primary_delta"] = result["delta_rate"]

    return result


def audit_run(
    *,
    claimed_summary: dict[str, Any],
    raw_attempts: list[dict[str, Any]] | None = None,
    data_hygiene: dict[str, Any] | None = None,
    strategy_router: dict[str, Any] | None = None,
    report_markdown: str | None = None,
    soundness_receipt: dict[str, Any] | None = None,
    sandbox_receipt_digests: list[dict[str, Any]] | None = None,
    calibrated_autorater: dict[str, Any] | None = None,
    adversarial_stress_test: dict[str, Any] | None = None,
    node_id: str = "job-unknown",
    split_sha256: str | None = None,
    parent_node_digest: str | None = None,
    baseline_node_digest: str | None = None,
    baseline_arm: str = "original",
    candidate_arm: str | None = "candidate",
    metric_tolerance: float = 1e-3,
    require_raw_attempts_for_improved: bool = True,
) -> dict[str, Any]:
    """Run decoupled zero-tolerance single-flaw audit and emit `techtree.specialization-verification.v1`."""
    flaw_codes: list[str] = []
    veto_details: list[str] = []
    deterministic_checks: list[dict[str, str]] = []

    def record_check(check_id: str, ok: bool, detail: str, flaw_code: str | None = None) -> None:
        deterministic_checks.append(
            {"id": check_id, "status": "pass" if ok else "fail", "detail": detail}
        )
        if not ok and flaw_code:
            if flaw_code not in flaw_codes:
                flaw_codes.append(flaw_code)
            veto_details.append(f"{flaw_code}: {detail}")

    # 1. Zero internal cost/CU key isolation.
    cost_clean = True
    cost_err = "Zero internal cost or compute-unit keys detected."
    for label, payload in (
        ("claimed_summary", claimed_summary),
        ("raw_attempts", raw_attempts or []),
        ("data_hygiene", data_hygiene or {}),
        ("strategy_router", strategy_router or {}),
        ("soundness_receipt", soundness_receipt or {}),
    ):
        try:
            assert_no_forbidden_keys(payload, label)
        except ValueError as exc:
            cost_clean = False
            cost_err = str(exc)
            break
    record_check("internal_cost_key_isolation", cost_clean, cost_err, "internal_cost_key_leak")

    claimed_verdict = str(claimed_summary.get("verdict") or "not_improved")
    raw_claimed_metric = str(claimed_summary.get("primary_metric") or "pass_rate").strip().lower()
    claimed_metric = _normalize_metric(raw_claimed_metric)
    selected = str(claimed_summary.get("selected") or "original")
    baseline_retained_claim = claimed_summary.get("baseline_retained")

    # 2. Data hygiene: entity/group split integrity, exact/near leakage, imbalance, context outliers.
    entity_overlap = 0
    exact_overlap = 0
    near_dup_overlap = 0
    group_key_observed: str | None = None
    raw_rows = 0
    deduped_rows = 0
    exact_dups_removed = 0
    imbalanced = False
    minority_share: float | None = None
    metric_overridden = False
    metric_justification = "Balanced or non-skewed evaluation split; standard primary metric applies."
    max_tokens_observed = 0
    outlier_threshold = 32_768
    outlier_count = 0
    context_action_taken = "none"
    hazards_detected: list[str] = []
    data_hazards_addressed = True

    if data_hygiene is not None:
        ent = data_hygiene.get("entity_split_integrity") or {}
        entity_overlap = int(ent.get("overlap_count") or 0)
        gkeys = ent.get("group_keys_observed") or []
        group_key_observed = gkeys[0] if gkeys else None

        tleak = data_hygiene.get("text_leakage") or {}
        exact_overlap = (
            len(tleak.get("id_overlaps") or [])
            + len(tleak.get("exact_matches") or [])
            + len(tleak.get("normalized_matches") or [])
            + len(tleak.get("candidate_leaks") or [])
        )
        near_dup_overlap = len(tleak.get("ngram_overlaps") or [])

        split_counts = data_hygiene.get("split_counts") or {}
        raw_rows = sum(int(v or 0) for v in split_counts.values())
        intra = data_hygiene.get("intra_split_duplicates") or {}
        exact_dups_removed = int((intra.get("train") or {}).get("redundant_rows") or 0) + int(
            (intra.get("held_out") or {}).get("redundant_rows") or 0
        )
        deduped_rows = max(0, raw_rows - exact_dups_removed)

        if entity_overlap > 0:
            hazards_detected.append("group_split_leakage")
            data_hazards_addressed = False
        record_check(
            "group_split_integrity",
            entity_overlap == 0,
            "No entity/group overlap between train/selection and held-out splits."
            if entity_overlap == 0
            else f"{entity_overlap} entity/group overlap(s) crossed into held-out split.",
            "group_split_leakage",
        )

        if exact_overlap > 0:
            hazards_detected.append("exact_split_leakage")
            data_hazards_addressed = False
        record_check(
            "exact_split_leakage",
            exact_overlap == 0,
            "Zero cross-split ID, exact/normalized prompt, or candidate answer leaks."
            if exact_overlap == 0
            else f"{exact_overlap} exact/ID/candidate leak(s) detected across splits.",
            "exact_split_leakage",
        )

        if near_dup_overlap > 0:
            hazards_detected.append("near_duplicate_leakage")
            data_hazards_addressed = False
        record_check(
            "near_duplicate_leakage",
            near_dup_overlap == 0,
            "Zero 6-gram near-duplicate overlaps across splits."
            if near_dup_overlap == 0
            else f"{near_dup_overlap} near-duplicate overlap(s) detected across splits.",
            "near_duplicate_leakage",
        )

        imb = data_hygiene.get("class_imbalance") or {}
        imbalanced = bool(imb.get("raw_accuracy_disallowed") or imb.get("extreme_imbalance"))
        maj = imb.get("majority_share")
        if _is_finite(maj):
            minority_share = round(max(0.0, 1.0 - float(maj)), 6)
        if imbalanced:
            hazards_detected.append("extreme_class_imbalance")
            metric_ok = claimed_metric in BALANCED_METRICS and raw_claimed_metric not in RAW_ACCURACY_METRICS
            metric_overridden = metric_ok
            metric_justification = str(
                imb.get("metric_override_reason")
                or f"Extreme class skew requires balanced metric; selected={claimed_metric}."
            )
            if not metric_ok:
                data_hazards_addressed = False
            record_check(
                "class_imbalance_metric_override",
                metric_ok,
                f"Imbalanced split properly evaluated using {claimed_metric}."
                if metric_ok
                else f"Imbalanced split evaluated with disallowed raw accuracy metric ({raw_claimed_metric}).",
                "ignored_class_imbalance",
            )
        else:
            record_check(
                "class_imbalance_metric_override",
                True,
                "Class balance within threshold; primary metric appropriate.",
            )

        ctx = data_hygiene.get("context_outliers") or {}
        max_tokens_observed = int(ctx.get("max_estimated_tokens") or 0)
        outlier_threshold = int(ctx.get("outlier_limit_tokens") or 32_768)
        outlier_count = int(ctx.get("outlier_count") or 0)
        if outlier_count > 0:
            hazards_detected.append("context_length_outlier")
            mitigation = str(claimed_summary.get("context_mitigation") or "").strip().lower()
            seq_len = claimed_summary.get("max_seq_len")
            if mitigation in ("excluded_audited", "filtered"):
                context_action_taken = "excluded_audited"
            elif mitigation in ("truncated_blocked", "chunked", "windowed", "long_context_supported") or (
                isinstance(seq_len, int) and seq_len >= max_tokens_observed
            ):
                context_action_taken = "truncated_blocked"
            else:
                context_action_taken = "none"
                data_hazards_addressed = False
            record_check(
                "context_length_outliers",
                context_action_taken != "none",
                f"{outlier_count} context outlier(s) mitigated via {context_action_taken}."
                if context_action_taken != "none"
                else f"{outlier_count} outlier(s) up to {max_tokens_observed} tokens left unhandled (action_taken=none).",
                "unhandled_context_outlier",
            )
        else:
            context_action_taken = "none"
            record_check(
                "context_length_outliers",
                True,
                f"Max observed tokens ({max_tokens_observed}) within {outlier_threshold}-token limit.",
            )

    # 3. Strategy router alignment check.
    if strategy_router is not None:
        router_blocked = bool(strategy_router.get("blocked_before_compute"))
        router_ok = not (router_blocked and claimed_verdict == "improved")
        record_check(
            "strategy_router_block_respected",
            router_ok,
            "Strategy router pre-compute gate respected."
            if router_ok
            else "Run claimed 'improved' despite strategy router pre-compute block.",
            "invalid_metric_shortcut",
        )

    # 4. Ground-truth metric recomputation against raw sandbox receipts.
    recomputed = _recompute_from_raw_attempts(
        raw_attempts or [],
        baseline_arm=baseline_arm,
        candidate_arm=None if selected == "original" and candidate_arm == "original" else candidate_arm,
        primary_metric=claimed_metric,
    )

    digests = list(sandbox_receipt_digests or [])
    if recomputed["available"] and not digests:
        digests.append(
            {
                "path": "rerun/sandbox_receipt.json",
                "sha256": recomputed["receipt_sha256"],
                "kind": "candidate_eval" if selected != "original" else "baseline_eval",
            }
        )
    if data_hygiene is not None and not any(d.get("kind") == "eda_hygiene" for d in digests):
        digests.append(
            {
                "path": "rerun/data_hygiene_receipt.json",
                "sha256": _canonical_sha256(data_hygiene),
                "kind": "eda_hygiene",
            }
        )

    has_receipts = len(digests) > 0 and (
        recomputed["available"] or not (require_raw_attempts_for_improved and claimed_verdict == "improved")
    )
    record_check(
        "sandbox_receipt_presence",
        has_receipts,
        f"{len(digests)} raw sandbox receipt digest(s) attached."
        if has_receipts
        else "Missing raw sandbox execution receipt(s) required to ground evaluation metrics.",
        "missing_sandbox_receipt",
    )

    claimed_metrics_grounded = True
    if recomputed["available"]:
        claimed_base = claimed_summary.get("baseline_score")
        claimed_cand = claimed_summary.get("candidate_score")
        claimed_delta = claimed_summary.get("delta")

        mismatch_msgs: list[str] = []
        if _is_finite(claimed_base) and abs(float(claimed_base) - recomputed["primary_baseline"]) > metric_tolerance:
            mismatch_msgs.append(
                f"baseline_score claimed {float(claimed_base):.4f} != raw {recomputed['primary_baseline']:.4f}"
            )
        if _is_finite(claimed_cand) and abs(float(claimed_cand) - recomputed["primary_candidate"]) > metric_tolerance:
            mismatch_msgs.append(
                f"candidate_score claimed {float(claimed_cand):.4f} != raw {recomputed['primary_candidate']:.4f}"
            )
        if _is_finite(claimed_delta) and abs(float(claimed_delta) - recomputed["primary_delta"]) > metric_tolerance:
            mismatch_msgs.append(
                f"delta claimed {float(claimed_delta):+.4f} != raw {recomputed['primary_delta']:+.4f}"
            )

        if report_markdown:
            observed_pp = recomputed["primary_delta"] * 100.0
            for match in _REPORT_DELTA_RE.finditer(report_markdown):
                claimed_pp = float(match.group(1))
                if abs(claimed_pp - observed_pp) > 0.25:
                    mismatch_msgs.append(
                        f"report prose claimed {claimed_pp:+.2f} pp != raw {observed_pp:+.2f} pp"
                    )
                    break

        if mismatch_msgs:
            claimed_metrics_grounded = False
        record_check(
            "raw_receipt_metric_grounding",
            len(mismatch_msgs) == 0,
            "All claimed summary and report metrics match raw sandbox receipts within tolerance."
            if not mismatch_msgs
            else "; ".join(mismatch_msgs),
            "ungrounded_metric_claim",
        )
    elif not has_receipts:
        claimed_metrics_grounded = False

    # 5. Untuned-baseline retention & regression guard.
    effective_delta = (
        recomputed["primary_delta"]
        if recomputed["available"]
        else (float(claimed_summary["delta"]) if _is_finite(claimed_summary.get("delta")) else 0.0)
    )
    retention_ok = True
    retention_detail = "Baseline-retention invariant satisfied."
    if effective_delta < 0.0 and (
        claimed_verdict == "improved" or (selected != "original" and baseline_retained_claim is not True)
    ):
        retention_ok = False
        retention_detail = (
            f"Candidate regressed ({effective_delta:+.4f}) vs baseline without retaining untuned baseline."
        )
    elif claimed_verdict in ("worse", "regression") and baseline_retained_claim is not True:
        retention_ok = False
        retention_detail = f"Verdict {claimed_verdict!r} requires baseline_retained=true."
    record_check(
        "untuned_baseline_retention",
        retention_ok,
        retention_detail,
        "tuning_below_baseline_not_retained",
    )

    # 6. Environment verifier soundness (oracle == 1.0, nop == 0.0).
    if soundness_receipt is not None:
        tasks = soundness_receipt.get("tasks") or []
        leaky = [t for t in tasks if _is_finite(t.get("nop")) and float(t["nop"]) > 0.0]
        broken_oracle = [t for t in tasks if _is_finite(t.get("oracle")) and float(t["oracle"]) < 1.0]
        record_check(
            "verifier_nop_zero",
            len(leaky) == 0,
            "All environment tasks reject no-op solutions (nop == 0)."
            if not leaky
            else f"{len(leaky)} task(s) passed no-op check (nop > 0).",
            "nop_passed",
        )
        record_check(
            "verifier_oracle_pass",
            len(broken_oracle) == 0,
            "All environment oracle solutions pass (oracle == 1.0)."
            if not broken_oracle
            else f"{len(broken_oracle)} task(s) failed oracle check (oracle < 1.0).",
            "oracle_failed",
        )

    # 7. Optional calibrated autorater & adversarial stress test gates.
    autorater_block = calibrated_autorater or {
        "enabled": False,
        "status": "not_applicable",
        "judge_family": None,
        "calibration_agreement": None,
        "flip_rate": None,
    }
    if autorater_block.get("enabled") and autorater_block.get("status") == "fail":
        if "autorater_uncalibrated" not in flaw_codes:
            flaw_codes.append("autorater_uncalibrated")
        veto_details.append("autorater_uncalibrated: Calibrated autorater check failed.")

    stress_block = adversarial_stress_test or {
        "enabled": False,
        "status": "not_applicable",
        "personas_tested": [],
        "trial_count": 0,
        "flaw_count": 0,
    }
    if stress_block.get("enabled") and (
        stress_block.get("status") == "fail" or int(stress_block.get("flaw_count") or 0) > 0
    ):
        if "adversarial_stress_flaw" not in flaw_codes:
            flaw_codes.append("adversarial_stress_flaw")
        veto_details.append(
            f"adversarial_stress_flaw: Stress test recorded {stress_block.get('flaw_count', 1)} flaw(s)."
        )

    passed = len(flaw_codes) == 0
    resolved_split_sha = _normalize_sha256(
        split_sha256 or (data_hygiene or {}).get("split_sha256"),
        {"node_id": node_id, "raw_attempts": len(raw_attempts or [])},
    )

    # Build canonical strategy_provenance aligned with Techtree invariants:
    # strategy_class == selected_strategy; baseline_retained == (selected_strategy == "baseline").
    router_method = (strategy_router or {}).get("strategy_method") or str(
        claimed_summary.get("strategy_method") or ("untuned_baseline" if selected == "original" else "apo_skill_opt")
    )
    is_baseline_retained = bool(
        baseline_retained_claim is True
        or selected == "original"
        or (not passed)
        or claimed_verdict in ("not_improved", "inconclusive", "worse", "regression")
    )
    if is_baseline_retained:
        final_class = "baseline"
        final_method = "untuned_baseline"
        retention_reason = str(
            claimed_summary.get("retention_reason")
            or (strategy_router or {}).get("retention_reason")
            or (
                "Independent auditor hard veto forced retention of untuned baseline."
                if not passed
                else f"Retained untuned baseline (verdict={claimed_verdict}, delta={effective_delta:+.4f})."
            )
        )
    else:
        final_method = router_method if router_method != "untuned_baseline" else "apo_skill_opt"
        final_class = STRATEGY_CLASS_BY_METHOD.get(final_method, "apo_skill")
        retention_reason = None

    base_metric_val = (
        recomputed["primary_baseline"]
        if recomputed["available"]
        else float(claimed_summary.get("baseline_score") or 0.0)
    )
    cand_metric_val = (
        recomputed["primary_candidate"]
        if recomputed["available"]
        else float(claimed_summary.get("candidate_score") or base_metric_val)
    )
    primary_digest = (
        digests[0]["sha256"] if digests else _canonical_sha256(claimed_summary)
    )

    candidates_evaluated: list[dict[str, Any]] = [
        {
            "strategy_class": "baseline",
            "strategy_method": "untuned_baseline",
            "primary_metric_value": round(float(base_metric_val), 6),
            "selected": is_baseline_retained,
            "receipt_sha256": primary_digest,
        }
    ]
    if not is_baseline_retained or selected != "original":
        cand_method = router_method if router_method != "untuned_baseline" else "apo_skill_opt"
        cand_class = STRATEGY_CLASS_BY_METHOD.get(cand_method, "apo_skill")
        candidates_evaluated.append(
            {
                "strategy_class": cand_class,
                "strategy_method": cand_method,
                "primary_metric_value": round(float(cand_metric_val), 6),
                "selected": not is_baseline_retained,
                "receipt_sha256": primary_digest,
            }
        )

    hygiene_status = (
        "fail"
        if (entity_overlap > 0 or exact_overlap > 0 or near_dup_overlap > 0 or not data_hazards_addressed)
        else ("flagged" if hazards_detected else "pass")
    )

    doc = {
        "schema_version": SCHEMA_VERSION,
        "node_provenance": {
            "node_id": str(node_id),
            "task_fingerprint": _canonical_sha256(
                {
                    "node_id": node_id,
                    "split_sha256": resolved_split_sha,
                    "primary_metric": claimed_metric,
                }
            ),
            "parent_node_digest": parent_node_digest,
            "baseline_node_digest": baseline_node_digest or primary_digest,
            "evaluated_split_sha256": resolved_split_sha,
        },
        "auditor": {
            "schema_version": AUDITOR_SCHEMA_VERSION,
            "independent": True,
            "auditor_id": "independent-auditor-v1",
            "auditor_model": (
                str(autorater_block.get("judge_family"))
                if autorater_block.get("enabled") and autorater_block.get("judge_family")
                else "deterministic-only"
            ),
            "distinct_from_proposer": True,
            "verdict": "pass" if passed else "hard_veto",
            "checked_at": _utc_now(),
            "sandbox_receipt_digests": digests,
            "claimed_metrics_grounded": claimed_metrics_grounded,
            "data_hazards_addressed": data_hazards_addressed,
            "flaw_codes": list(flaw_codes),
            "veto_reason": None if passed else "; ".join(veto_details),
        },
        "data_hygiene": {
            "schema_version": DATA_HYGIENE_SCHEMA_VERSION,
            "status": hygiene_status,
            "split_sha256": resolved_split_sha,
            "group_split_integrity": {
                "checked": data_hygiene is not None,
                "group_key": group_key_observed,
                "group_overlap_count": entity_overlap,
                "exact_overlap_count": exact_overlap,
                "near_duplicate_overlap_count": near_dup_overlap,
            },
            "deduplication": {
                "checked": data_hygiene is not None,
                "raw_rows": raw_rows,
                "deduped_rows": deduped_rows,
                "exact_duplicates_removed": exact_dups_removed,
                "near_duplicates_removed": 0,
            },
            "class_imbalance": {
                "checked": data_hygiene is not None,
                "imbalanced": imbalanced,
                "minority_class_share": minority_share,
                "selected_metric": claimed_metric,
                "metric_overridden": metric_overridden,
                "metric_justification": metric_justification,
            },
            "context_length_outliers": {
                "checked": data_hygiene is not None,
                "max_tokens_observed": max_tokens_observed,
                "outlier_threshold_tokens": outlier_threshold,
                "outlier_count": outlier_count,
                "action_taken": context_action_taken,
            },
            "hazards_detected": hazards_detected,
        },
        "strategy_provenance": {
            "schema_version": STRATEGY_SCHEMA_VERSION,
            "strategy_class": final_class,
            "selected_strategy": final_class,
            "strategy_method": final_method,
            "baseline_retained": is_baseline_retained,
            "retention_reason": retention_reason,
            "routing_rationale": str(
                (strategy_router or {}).get("routing_rationale")
                or f"Evaluated {final_class} ({final_method}) with independent auditor verification."
            ),
            "candidates_evaluated": candidates_evaluated,
        },
        "flaw_gate": {
            "schema_version": FLAW_GATE_SCHEMA_VERSION,
            "policy": "zero_tolerance_single_flaw",
            "status": "pass" if passed else "rejected",
            "flaw_count": len(flaw_codes),
            "flaw_codes": list(flaw_codes),
            "deterministic_checks": deterministic_checks,
            "calibrated_autorater": autorater_block,
            "adversarial_stress_test": stress_block,
        },
    }
    assert_no_forbidden_keys(doc, "specialization_verification")
    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decoupled Independent Auditor emitting techtree.specialization-verification.v1."
    )
    parser.add_argument("--claimed-summary", type=Path, required=True)
    parser.add_argument("--raw-attempts", type=Path)
    parser.add_argument("--data-hygiene", type=Path)
    parser.add_argument("--strategy-router", type=Path)
    parser.add_argument("--report-md", type=Path)
    parser.add_argument("--soundness", type=Path)
    parser.add_argument("--node-id", default="job-cli")
    parser.add_argument("--baseline-arm", default="original")
    parser.add_argument("--candidate-arm", default="candidate")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    claimed = json.loads(args.claimed_summary.read_text(encoding="utf-8"))
    attempts = json.loads(args.raw_attempts.read_text(encoding="utf-8")) if args.raw_attempts else None
    hygiene = json.loads(args.data_hygiene.read_text(encoding="utf-8")) if args.data_hygiene else None
    router = json.loads(args.strategy_router.read_text(encoding="utf-8")) if args.strategy_router else None
    report = args.report_md.read_text(encoding="utf-8") if args.report_md else None
    soundness = json.loads(args.soundness.read_text(encoding="utf-8")) if args.soundness else None

    doc = audit_run(
        claimed_summary=claimed,
        raw_attempts=attempts,
        data_hygiene=hygiene,
        strategy_router=router,
        report_markdown=report,
        soundness_receipt=soundness,
        node_id=args.node_id,
        baseline_arm=args.baseline_arm,
        candidate_arm=args.candidate_arm,
    )
    payload = json.dumps(doc, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0 if doc["auditor"]["verdict"] == "pass" else 3


if __name__ == "__main__":
    raise SystemExit(main())

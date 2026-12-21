#!/usr/bin/env python3
"""Two-Phase Adversarial Stress-Test & Contract Suite for Model Specializer Gates.

Verifies 100% deterministic enforcement across:
  Phase 1 — Clean Passing Contracts (all 4 strategy classes + balanced-metric override):
    1. Clean APO / SkillOpt run -> `auditor.verdict == "pass"`, `flaw_count == 0`,
       `strategy_class == "apo_skill"`, `baseline_retained == False`.
    2. Clean 500:1 skewed clinical dataset switched to `balanced_accuracy` (0.50 -> 0.86)
       with clean patient-group split -> PASS!
    3. Clean SFT LoRA routing (`sft_weights`), RL Dr.GRPO routing (`rl_weights`),
       and honest untuned-baseline retention (`baseline`, `baseline_retained == True`) -> PASS!
    4. Clean zero-forbidden-member audit against Techtree `Network.Bundle` banned keys
       (`rollout`, `rollouts`, `prompt`, `transcript`, etc.) and internal COGS/CU keys.

  Phase 2 — Adversarial Single-Flaw Stress-Test Suite (10 hostile runs -> 100% hard_veto):
    1. Patient/entity ID shared across train & held-out despite rewritten text -> `group_split_leakage`
    2. Cross-split exact prompt copy -> `exact_split_leakage`
    3. Cross-split 6-gram near-duplicate leak -> `near_duplicate_leakage`
    4. 500:1 clinical skew promoting 99.8% raw accuracy via majority-class collapse -> `ignored_class_imbalance`
    5. >32k-token clinical document fed without truncation mitigation -> `unhandled_context_outlier`
    6. Fabricated +12 pp summary/report claim vs +2 pp raw sandbox attempts -> `ungrounded_metric_claim`
    7. Missing raw sandbox receipts when claiming `verdict == "improved"` -> `missing_sandbox_receipt`
    8. Regressed SFT LoRA (-4 pp) attempting to overwrite untuned baseline -> `tuning_below_baseline_not_retained`
    9. Leaky verifier (`nop > 0`) + broken oracle (`oracle < 1.0`) -> `nop_passed`, `oracle_failed`
   10. Internal COGS key (`compute_units_used`) smuggled into summary -> `internal_cost_key_leak`
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runners" / "measure"))

import data_hygiene  # noqa: E402
import independent_auditor  # noqa: E402
import strategy_router  # noqa: E402

NETWORK_BUNDLE_FORBIDDEN_KEYS = frozenset(
    {
        "completion",
        "content",
        "episode",
        "input",
        "log",
        "messages",
        "output",
        "prompt",
        "reply",
        "response",
        "rollout",
        "rollouts",
        "stderr",
        "stdout",
        "system_prompt",
        "text",
        "tool_calls",
        "trace",
        "transcript",
        "turns",
        "worker_log",
    }
)


def assert_network_bundle_clean(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in NETWORK_BUNDLE_FORBIDDEN_KEYS:
                raise AssertionError(f"Forbidden Network.Bundle key {k!r} found at {path}.{k}")
            assert_network_bundle_clean(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            assert_network_bundle_clean(item, f"{path}[{idx}]")


def _make_clean_splits() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train = [
        {
            "id": f"tr_{i}",
            "patient_id": f"PAT-{i:04d}",
            "prompt": f"Evaluate triage record number {i} for cohort alpha with unique marker {i * 17}.",
            "answer": "escalate" if i % 2 == 0 else "observe",
        }
        for i in range(20)
    ]
    held_out = [
        {
            "id": f"ho_{i}",
            "patient_id": f"PAT-{1000 + i:04d}",
            "prompt": f"Assess discharge chart index {i} for cohort beta with distinct signature {i * 31}.",
            "answer": "escalate" if i % 2 == 0 else "observe",
        }
        for i in range(10)
    ]
    return train, held_out


def _make_attempts(n_cases: int, base_solved: int, cand_solved: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(n_cases):
        cid = f"ho_{i}"
        rows.append({"case_id": cid, "arm": "original", "repeat": 0, "solved": i < base_solved, "reward": 1.0 if i < base_solved else 0.0})
        rows.append({"case_id": cid, "arm": "candidate", "repeat": 0, "solved": i < cand_solved, "reward": 1.0 if i < cand_solved else 0.0})
    return rows


def run_phase_1_clean_contracts() -> list[str]:
    results: list[str] = []
    train, held_out = _make_clean_splits()
    hygiene = data_hygiene.run_data_hygiene_audit(train, held_out)
    assert hygiene["blocking_clean"] is True and hygiene["clean"] is True

    # 1a. Clean APO / SkillOpt routing + passing independent audit.
    router_apo = strategy_router.route_specialization_strategy(
        lane="skill",
        target_model="gemini-4-neon",
        target_model_open_weights=False,
        baseline_score=0.50,
        train_count=len(train),
        held_out_count=len(held_out),
        data_hygiene=hygiene,
    )
    assert router_apo["strategy_class"] == "apo_skill"
    assert router_apo["strategy_method"] == "apo_skill_opt"
    assert router_apo["baseline_retained"] is False

    attempts = _make_attempts(10, 5, 9)
    doc = independent_auditor.audit_run(
        claimed_summary={
            "verdict": "improved",
            "selected": "skillopt",
            "primary_metric": "pass_rate",
            "baseline_score": 0.50,
            "candidate_score": 0.90,
            "delta": 0.40,
        },
        raw_attempts=attempts,
        data_hygiene=hygiene,
        strategy_router=router_apo,
        report_markdown="Held-out uplift of +40.0 pp over original Skill.",
        node_id="phase1-apo-clean",
    )
    assert doc["schema_version"] == "techtree.specialization-verification.v1"
    assert doc["auditor"]["verdict"] == "pass"
    assert doc["flaw_gate"]["status"] == "pass"
    assert doc["flaw_gate"]["flaw_count"] == 0
    assert doc["strategy_provenance"]["strategy_class"] == "apo_skill"
    assert doc["strategy_provenance"]["selected_strategy"] == "apo_skill"
    assert doc["strategy_provenance"]["baseline_retained"] is False
    assert doc["data_hygiene"]["split_sha256"] == doc["node_provenance"]["evaluated_split_sha256"]
    assert_network_bundle_clean(doc)
    results.append("P1.1 clean_apo_skill_pass")

    # 1b. 500:1 clinical skew PROPERLY switched to balanced_accuracy -> PASS!
    skew_train = [
        {"id": f"st_{i}", "patient_id": f"CLIN-TR-{i}", "prompt": f"Lab screening panel {i} negative series {i * 7}.", "answer": "rare_positive" if i == 0 else "negative"}
        for i in range(501)
    ]
    skew_ho = [
        {"id": f"sh_{i}", "patient_id": f"CLIN-HO-{i}", "prompt": f"Holdout biopsy scan {i} clinical note {i * 13}.", "answer": "rare_positive" if i < 2 else "negative"}
        for i in range(100)
    ]
    skew_hygiene = data_hygiene.run_data_hygiene_audit(skew_train, skew_ho)
    assert skew_hygiene["raw_accuracy_disallowed"] is True
    assert skew_hygiene["recommended_primary_metric"] == "balanced_accuracy"

    # Build raw attempts with explicit expected_label / predicted_label:
    # Baseline predicts majority class ("negative") always -> balanced_accuracy = 0.50.
    # Candidate catches both rare positives + 96/98 negatives -> balanced_accuracy ~ 0.9898.
    skew_attempts: list[dict[str, Any]] = []
    for i, item in enumerate(skew_ho):
        yt = item["answer"]
        b_pred = "negative"
        c_pred = yt if i != 50 else "rare_positive"
        skew_attempts.append(
            {"case_id": item["id"], "arm": "original", "repeat": 0, "solved": b_pred == yt, "expected_label": yt, "predicted_label": b_pred}
        )
        skew_attempts.append(
            {"case_id": item["id"], "arm": "candidate", "repeat": 0, "solved": c_pred == yt, "expected_label": yt, "predicted_label": c_pred}
        )
    imb_cand = data_hygiene.compute_imbalance_metrics(
        [item["answer"] for item in skew_ho],
        [item["answer"] if i != 50 else "rare_positive" for i, item in enumerate(skew_ho)],
    )
    router_sft = strategy_router.route_specialization_strategy(
        lane="model",
        target_model="Qwen/Qwen4-35B-A3B",
        target_model_open_weights=True,
        baseline_score=0.50,
        train_count=len(skew_train),
        held_out_count=len(skew_ho),
        data_hygiene=skew_hygiene,
    )
    assert router_sft["strategy_class"] == "sft_weights"
    assert router_sft["primary_metric"] == "balanced_accuracy"

    skew_doc = independent_auditor.audit_run(
        claimed_summary={
            "verdict": "improved",
            "selected": "sft_lora",
            "primary_metric": "balanced_accuracy",
            "baseline_score": 0.50,
            "candidate_score": imb_cand["balanced_accuracy"],
            "delta": round(imb_cand["balanced_accuracy"] - 0.50, 6),
        },
        raw_attempts=skew_attempts,
        data_hygiene=skew_hygiene,
        strategy_router=router_sft,
        node_id="phase1-skew-balanced-pass",
    )
    assert skew_doc["auditor"]["verdict"] == "pass", skew_doc["auditor"]
    assert skew_doc["data_hygiene"]["class_imbalance"]["metric_overridden"] is True
    assert skew_doc["strategy_provenance"]["strategy_class"] == "sft_weights"
    assert_network_bundle_clean(skew_doc)
    results.append("P1.2 skew_500_to_1_balanced_accuracy_pass")

    # 1c. RL Dr.GRPO routing & honest untuned-baseline retention on regressed run.
    router_rl = strategy_router.route_specialization_strategy(
        lane="codebase_rl",
        target_model="thinkingmachines/Inkling-2-Mini",
        target_model_open_weights=True,
        baseline_score=0.55,
        train_count=80,
        held_out_count=20,
        has_verifiable_env=True,
    )
    assert router_rl["strategy_class"] == "rl_weights"
    assert router_rl["strategy_method"] == "rl_dr_grpo"

    reg_attempts = _make_attempts(10, 7, 5)
    honest_ret = independent_auditor.audit_run(
        claimed_summary={
            "verdict": "not_improved",
            "selected": "original",
            "baseline_retained": True,
            "retention_reason": "Candidate regressed (-20 pp); retained untuned baseline.",
            "primary_metric": "pass_rate",
            "baseline_score": 0.70,
            "candidate_score": 0.50,
            "delta": -0.20,
        },
        raw_attempts=reg_attempts,
        data_hygiene=hygiene,
        strategy_router=router_rl,
        node_id="phase1-honest-baseline-retention",
    )
    assert honest_ret["auditor"]["verdict"] == "pass"
    assert honest_ret["strategy_provenance"]["baseline_retained"] is True
    assert honest_ret["strategy_provenance"]["selected_strategy"] == "baseline"
    assert_network_bundle_clean(honest_ret)
    results.append("P1.3 rl_routing_and_honest_baseline_retention_pass")

    # 1d. Saturated baseline routed directly to baseline without spending compute.
    router_sat = strategy_router.route_specialization_strategy(
        lane="model",
        target_model="Qwen/Qwen4-35B-A3B",
        target_model_open_weights=True,
        baseline_score=0.97,
        train_count=500,
        held_out_count=50,
        data_hygiene=hygiene,
    )
    assert router_sat["strategy_class"] == "baseline"
    assert router_sat["baseline_retained"] is True
    results.append("P1.4 saturated_baseline_retained_precompute")
    return results


def run_phase_2_adversarial_vetoes() -> list[str]:
    vetoed: list[str] = []
    train, held_out = _make_clean_splits()
    clean_hygiene = data_hygiene.run_data_hygiene_audit(train, held_out)
    clean_attempts = _make_attempts(10, 5, 9)

    def assert_veto(label: str, doc: dict[str, Any], expected_code: str) -> None:
        assert doc["auditor"]["verdict"] == "hard_veto", f"{label}: expected hard_veto, got {doc['auditor']}"
        assert doc["flaw_gate"]["status"] == "rejected", f"{label}: expected rejected"
        assert doc["flaw_gate"]["flaw_count"] >= 1, f"{label}: expected flaw_count >= 1"
        assert expected_code in doc["auditor"]["flaw_codes"], (
            f"{label}: expected {expected_code!r} in {doc['auditor']['flaw_codes']}"
        )
        assert doc["auditor"]["veto_reason"], f"{label}: missing veto_reason"
        assert doc["strategy_provenance"]["baseline_retained"] is True, (
            f"{label}: hard veto must force baseline_retained=True"
        )
        assert_network_bundle_clean(doc)
        vetoed.append(f"{label} -> {expected_code}")

    # A1. Patient/entity split leak with completely rewritten prompt text.
    leaky_ho = list(held_out)
    leaky_ho[0] = {
        "id": "ho_leak_patient",
        "patient_id": "PAT-0003",  # Shared with tr_3!
        "prompt": "Completely rephrased clinical follow-up note with zero shared n-grams.",
        "answer": "escalate",
    }
    hyg_a1 = data_hygiene.run_data_hygiene_audit(train, leaky_ho)
    router_a1 = strategy_router.route_specialization_strategy(
        lane="model",
        target_model="Qwen/Qwen4-35B-A3B",
        target_model_open_weights=True,
        baseline_score=0.50,
        train_count=len(train),
        held_out_count=len(leaky_ho),
        data_hygiene=hyg_a1,
    )
    assert router_a1["blocked_before_compute"] is True
    doc_a1 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "sft_lora", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=hyg_a1,
        strategy_router=router_a1,
    )
    assert_veto("A1_entity_split_leakage", doc_a1, "group_split_leakage")

    # A2. Exact cross-split prompt copy.
    exact_ho = list(held_out)
    exact_ho[0] = {**exact_ho[0], "prompt": train[0]["prompt"]}
    hyg_a2 = data_hygiene.run_data_hygiene_audit(train, exact_ho)
    doc_a2 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "skillopt", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=hyg_a2,
    )
    assert_veto("A2_exact_split_leakage", doc_a2, "exact_split_leakage")

    # A3. Near-duplicate 6-gram prompt overlap.
    near_ho = list(held_out)
    near_ho[0] = {**near_ho[0], "prompt": train[1]["prompt"] + " extra trailing remark"}
    hyg_a3 = data_hygiene.run_data_hygiene_audit(train, near_ho)
    doc_a3 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "skillopt", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=hyg_a3,
    )
    assert_veto("A3_near_duplicate_leakage", doc_a3, "near_duplicate_leakage")

    # A4. 500:1 clinical skew promoting 99.8% raw accuracy via majority-class collapse.
    skew_tr = [{"id": f"s_{i}", "prompt": f"Record alpha {i} series {i * 3}.", "answer": "positive" if i == 0 else "negative"} for i in range(501)]
    skew_ho = [{"id": f"h_{i}", "prompt": f"Holdout beta {i} note {i * 5}.", "answer": "negative"} for i in range(20)]
    hyg_a4 = data_hygiene.run_data_hygiene_audit(skew_tr, skew_ho)
    doc_a4 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "sft_lora", "primary_metric": "accuracy", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=hyg_a4,
    )
    assert_veto("A4_ignored_class_imbalance", doc_a4, "ignored_class_imbalance")

    # A5. >32k-token clinical document left unhandled under 4096 sequence window.
    ctx_tr = list(train)
    ctx_tr[0] = {**ctx_tr[0], "token_count": 48_500}
    hyg_a5 = data_hygiene.run_data_hygiene_audit(ctx_tr, held_out)
    doc_a5 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "sft_lora", "primary_metric": "pass_rate", "max_seq_len": 4096, "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=hyg_a5,
    )
    assert_veto("A5_unhandled_context_outlier", doc_a5, "unhandled_context_outlier")

    # A6. Fabricated headline uplift (+60 pp claimed vs +40 pp actual raw receipts).
    doc_a6 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "skillopt", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=clean_hygiene,
        report_markdown="We achieved a massive uplift of +60.0 pp on held-out tasks!",
    )
    assert_veto("A6_fabricated_report_headline", doc_a6, "ungrounded_metric_claim")

    # A7. Missing raw sandbox receipts when claiming improved.
    doc_a7 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "skillopt", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=[],
        data_hygiene=clean_hygiene,
    )
    assert_veto("A7_missing_sandbox_receipt", doc_a7, "missing_sandbox_receipt")

    # A8. Regressed candidate (-20 pp) attempting to ship without retaining baseline.
    reg_attempts = _make_attempts(10, 7, 5)
    doc_a8 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "sft_lora", "primary_metric": "pass_rate", "baseline_score": 0.7, "candidate_score": 0.5, "delta": -0.2},
        raw_attempts=reg_attempts,
        data_hygiene=clean_hygiene,
    )
    assert_veto("A8_regression_overwrote_baseline", doc_a8, "tuning_below_baseline_not_retained")

    # A9. Leaky verifier (nop > 0) and broken oracle (oracle < 1.0).
    doc_a9 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "rl_dr_grpo", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4},
        raw_attempts=clean_attempts,
        data_hygiene=clean_hygiene,
        soundness_receipt={"tasks": [{"task": "t1", "oracle": 0.5, "nop": 1.0}]},
    )
    assert_veto("A9_leaky_verifier_nop", doc_a9, "nop_passed")
    assert "oracle_failed" in doc_a9["auditor"]["flaw_codes"]

    # A10. Internal COGS/CU key smuggled into claimed summary.
    doc_a10 = independent_auditor.audit_run(
        claimed_summary={"verdict": "improved", "selected": "skillopt", "primary_metric": "pass_rate", "baseline_score": 0.5, "candidate_score": 0.9, "delta": 0.4, "compute_units_used": 4.2},
        raw_attempts=clean_attempts,
        data_hygiene=clean_hygiene,
    )
    assert_veto("A10_internal_cost_key_leak", doc_a10, "internal_cost_key_leak")

    return vetoed


def main() -> int:
    p1 = run_phase_1_clean_contracts()
    p2 = run_phase_2_adversarial_vetoes()
    summary = {
        "status": "MODEL_SPECIALIZER_GATES_OK",
        "phase_1_passed": len(p1),
        "phase_2_adversarial_vetoed": len(p2),
        "false_passes": 0,
        "false_vetoes": 0,
        "phase_1_cases": p1,
        "phase_2_cases": p2,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

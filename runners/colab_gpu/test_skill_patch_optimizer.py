#!/usr/bin/env python3
"""Offline unit tests for Stage 1 decoupled patch optimizer, protected rules, LOO ablation, GEPA Pareto, and case-level stats."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
MEASURE_DIR = ROOT.parent / "measure"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(MEASURE_DIR))

import proper_scoring  # noqa: E402
import skill_patch_optimizer as spo  # noqa: E402

SAMPLE_SKILL = """---
name: incident-router-v1
description: Route production alerts using existing policy rules.
---

# Incident Router

## Decision Procedure

1. If `data_loss_risk=true`, immediately return `P0-PAGE` regardless of maintenance windows.
2. If `active_maintenance=true` and `maintenance_ticket` starts with `CHG-`, return `IGNORE-MAINT`.
3. If `customer_impact=enterprise` and `error_rate >= 10%`, return `P0-PAGE`.
4. If `customer_impact=none` and `data_loss_risk=false`, return `P3-BACKLOG`.

Return only the routing code.
"""


def test_protected_rule_extraction_and_deletion_block() -> None:
    rules = spo.extract_protected_rules(SAMPLE_SKILL)
    assert len(rules) >= 4
    assert any("data_loss_risk=true" in r.anchor_tokens or "data_loss_risk" in r.anchor_tokens for r in rules)

    # Silent deletion of data_loss_risk must be caught!
    bad_skill = SAMPLE_SKILL.replace(
        "1. If `data_loss_risk=true`, immediately return `P0-PAGE` regardless of maintenance windows.\n",
        "",
    )
    ok, violations = spo.check_protected_rules(bad_skill, rules)
    assert not ok
    assert any("data_loss_risk" in str(v["missing_anchors"]) for v in violations)

    # Preserving all anchors passes
    good_skill = SAMPLE_SKILL + "\n- If `latency_p99_ms >= 3000`, return `P1-ONCALL`.\n"
    ok2, violations2 = spo.check_protected_rules(good_skill, rules)
    assert ok2 and violations2 == []


def test_apply_typed_patches_and_block_destructive_reorder() -> None:
    rules = spo.extract_protected_rules(SAMPLE_SKILL)

    # Valid ADD_RULE preserves protected rules
    patched, applied, errs = spo.apply_typed_patches(
        SAMPLE_SKILL,
        [
            {
                "operation": "ADD_RULE",
                "section": "Decision Procedure",
                "position": "end",
                "content": "5. If `latency_p99_ms >= 3000` and `customer_impact=enterprise`, return `P1-ONCALL`.",
                "hypothesis": "Handle high enterprise latency",
            }
        ],
        protected_rules=rules,
    )
    assert not errs and len(applied) == 1
    assert "latency_p99_ms >= 3000" in patched
    assert "data_loss_risk=true" in patched

    # Destructive REORDER_RULES that drops data_loss_risk is rejected!
    unchanged, applied_bad, errs_bad = spo.apply_typed_patches(
        SAMPLE_SKILL,
        [
            {
                "operation": "REORDER_RULES",
                "section": "Decision Procedure",
                "content": "1. If `active_maintenance=true`, return `IGNORE-MAINT`.\n2. Return `P3-BACKLOG`.",
                "hypothesis": "Simplify",
            }
        ],
        protected_rules=rules,
    )
    assert unchanged == SAMPLE_SKILL
    assert applied_bad == []
    assert any("protected_rule_violation" in e for e in errs_bad)


def test_loo_edit_ablation_prunes_dead_edit() -> None:
    rules = spo.extract_protected_rules(SAMPLE_SKILL)
    cases = [
        {"id": "c1", "prompt": "data_loss_risk=true", "answer": "P0-PAGE"},
        {"id": "c2", "prompt": "latency_p99_ms=3500", "answer": "P1-ONCALL"},
    ]

    def fake_eval(skill: str, batch: list[dict[str, Any]]):
        obs, reps = [], []
        for c in batch:
            ok = False
            if c["id"] == "c1" and "data_loss_risk" in skill:
                ok = True
            if c["id"] == "c2" and "latency_p99_ms" in skill:
                ok = True
            ans = c["answer"] if ok else "P3-BACKLOG"
            obs.append({"case_id": c["id"], "repeat": 1, "score": int(ok)})
            reps.append({"case_id": c["id"], "repeat": 1, "reply": ans})
        return obs, reps

    patches = [
        {
            "operation": "ADD_RULE",
            "section": "Decision Procedure",
            "rule_id": "useful_latency",
            "content": "5. If `latency_p99_ms >= 3000`, return `P1-ONCALL`.",
        },
        {
            "operation": "ADD_EXCEPTION",
            "section": "Edge Cases and Overrides",
            "rule_id": "dead_bloat",
            "content": "- Note: Always double check weather forecasts before routing.",
        },
    ]
    full_skill, applied, errs = spo.apply_typed_patches(SAMPLE_SKILL, patches, protected_rules=rules)
    assert not errs and len(applied) == 2
    best = spo._evaluate_candidate(fake_eval, "full", full_skill, cases, {"c1"}, applied_patches=applied)
    assert best.working_solved == 2

    pruned, rows = spo.run_loo_edit_ablation(
        base_skill=SAMPLE_SKILL,
        patches=applied,
        best_record=best,
        cases=cases,
        protected_rules=rules,
        protected_case_ids={"c1"},
        eval_fn=fake_eval,
    )
    assert pruned.working_solved == 2
    assert "latency_p99_ms" in pruned.skill_text
    assert "weather forecasts" not in pruned.skill_text
    assert any(r.get("pruned") for r in rows)


def test_pareto_frontier_and_complementary_pair() -> None:
    c_a = spo.CandidateRecord("a", "skill a", 2, 3, {"c1": 1.0, "c2": 1.0, "c3": 0.0}, {"c1": 1.0})
    c_b = spo.CandidateRecord("b", "skill b", 2, 3, {"c1": 1.0, "c2": 0.0, "c3": 1.0}, {"c1": 1.0})
    c_dom = spo.CandidateRecord("d", "skill d", 1, 3, {"c1": 1.0, "c2": 0.0, "c3": 0.0}, {"c1": 1.0})
    frontier: list[spo.CandidateRecord] = []
    for c in (c_dom, c_a, c_b):
        frontier = spo.update_pareto_frontier(frontier, c)
    ids = {c.candidate_id for c in frontier}
    assert ids == {"a", "b"}
    pair = spo.pick_complementary_pair(frontier)
    assert pair is not None
    assert {pair[0].candidate_id, pair[1].candidate_id} == {"a", "b"}


def test_case_level_paired_stats_underpowered_vs_powered() -> None:
    # 3 independent cases repeated 3x: CMH can be <0.05 (9/9 vs 0/9), but case-level N=3 can NEVER be <0.05!
    a3 = {f"c{i}": (0, 3) for i in range(3)}
    b3 = {f"c{i}": (3, 3) for i in range(3)}
    cmh3 = proper_scoring.cmh_p_value(a3, b3)
    cl3 = proper_scoring.case_level_paired_test(a3, b3)
    assert cmh3 < 0.01
    assert cl3["n_cases"] == 3
    assert cl3["underpowered_for_005"] is True
    assert cl3["p_value"] == 0.25  # 2 * (1/2)^3 = 0.25!
    assert cl3["mcnemar_p_value"] == 0.25

    # 40 independent cases: +16 improved, 0 regressed -> strongly significant on BOTH CMH and case-level!
    a40 = {f"c{i:02d}": (3 if i < 20 else 0, 3) for i in range(40)}
    b40 = {f"c{i:02d}": (3 if i < 36 else 0, 3) for i in range(40)}
    cl40 = proper_scoring.case_level_paired_test(a40, b40)
    assert cl40["n_cases"] == 40
    assert cl40["improved_cases"] == 16
    assert cl40["regressed_cases"] == 0
    assert cl40["p_value"] < 0.001
    assert cl40["mcnemar_p_value"] < 0.001
    assert cl40["ci_95"][0] > 0.20


if __name__ == "__main__":
    test_protected_rule_extraction_and_deletion_block()
    test_apply_typed_patches_and_block_destructive_reorder()
    test_loo_edit_ablation_prunes_dead_edit()
    test_pareto_frontier_and_complementary_pair()
    test_case_level_paired_stats_underpowered_vs_powered()
    print("ALL STAGE 1 OPTIMIZER & STATS UNIT TESTS PASSED")

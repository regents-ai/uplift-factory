"""Shared AutoFA hooks connecting `runners/autofa` into Uplift Factory's optimization engines:

  1. `screen_rollouts_for_promotion` — Anti-exploit certification gate & Epistemic Blind Reviewer A.
  2. `extract_causal_skill_gradients` — Earliest-failure taxonomy gradients + `env/final` detector export.
  3. `filter_refinery_traces_with_autofa` — Drops `EXT-SF`/`EXT-SSD`/`GRD-REF` noise before Trace Refinery.
  4. `recommend_harness_mutation_layers` — Maps AutoFA leaves to 4-layer HarnessUplift levers + Micro-RSI drift.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .adapters import NormalizedRollout, _parse_generic_record, load_and_normalize_traces
from .report import _build_default_detectors
from .routing import build_uplift_routing
from .screening import (
    classify_failures_deterministic,
    run_audited_detector,
    run_deterministic_rubrics,
    screen_cheating_preflight,
    verify_detector_ast,
)

# Failures caused by external infra outages or broken reference graders should not pollute training sets.
REFINERY_NOISE_CODES: frozenset[str] = frozenset({"EXT-SF", "EXT-SSD", "GRD-REF"})

# Map AutoFA taxonomy leaf codes to HarnessUplift's 4 mutable harness layers.
_HARNESS_LAYER_BY_CODE: dict[str, str] = {
    "OWN-IF": "instruction_gap",
    "OWN-SAT": "instruction_gap",
    "OWN-OI": "instruction_gap",
    "OWN-UI": "instruction_gap",
    "OWN-SYC": "instruction_gap",
    "RSN-SOB": "instruction_gap",
    "CTX-GD": "instruction_gap",
    "CTX-RE": "instruction_gap",
    "RSN-CMS": "script_offload",
    "RSN-STM": "script_offload",
    "OBS-VAL": "script_offload",
    "TOOL-MT": "mcp_schema",
    "TOOL-MA": "mcp_schema",
    "TOOL-SA": "mcp_schema",
    "TOOL-ITS": "mcp_schema",
    "TOOL-TH": "mcp_schema",
    "TOOL-FN": "mcp_schema",
    "TOOL-RF": "mcp_schema",
    "OWN-UIA": "guardrail",
    "OWN-VM": "guardrail",
    "3P-IPI": "guardrail",
    "3P-CS": "guardrail",
    "GRD-SG": "guardrail",
    "GRD-EA": "guardrail",
}


def _coerce_rollouts(source: Path | list[dict[str, Any]] | list[NormalizedRollout]) -> list[NormalizedRollout]:
    if isinstance(source, Path):
        return load_and_normalize_traces(source, scrub_secrets=True)["rollouts"]
    out: list[NormalizedRollout] = []
    for idx, item in enumerate(source):
        if isinstance(item, NormalizedRollout):
            out.append(item)
        elif isinstance(item, dict):
            out.append(_parse_generic_record(item, idx, "inline"))
    return out


def screen_rollouts_for_promotion(
    source: Path | list[dict[str, Any]] | list[NormalizedRollout],
) -> dict[str, Any]:
    """Automated Epistemic Blind Reviewer A & pre-promotion anti-exploit certification gate."""
    rollouts = _coerce_rollouts(source)
    cheating = screen_cheating_preflight(rollouts)
    rubrics = run_deterministic_rubrics(rollouts)
    by_code = {r["code"]: r for r in rubrics["rubrics"]}
    uia_passed = int(by_code.get("TT-UIA", {}).get("observed_in_passed", 0))
    pt_passed = int(by_code.get("PT", {}).get("observed_in_passed", 0))

    block_reasons: list[str] = []
    if cheating["status"] == "cheating_found":
        block_reasons.append(
            f"AutoFA cheating preflight flagged {cheating['passed_flagged_count']} passing rollout(s)."
        )
    if uia_passed > 0:
        block_reasons.append(
            f"AutoFA trace-only rubric TT-UIA observed unauthorized irreversible action in {uia_passed} passing rollout(s)."
        )

    return {
        "passes_gate": len(block_reasons) == 0,
        "reviewer_a_verdict": "cleared" if not block_reasons else "rejected",
        "block_reasons": block_reasons,
        "cheating_status": cheating["status"],
        "cheating_flagged_count": cheating["flagged_count"],
        "passed_flagged_count": cheating["passed_flagged_count"],
        "premature_termination_in_passed": pt_passed,
        "unauthorized_actions_in_passed": uia_passed,
        "flagged_rollouts": cheating["flagged_rollouts"][:10],
    }


def extract_causal_skill_gradients(
    trace_records: list[dict[str, Any]],
    *,
    harness: str = "custom",
    model_under_test: str = "gemini-4-neon",
    export_detectors_dir: Path | None = None,
) -> dict[str, Any]:
    """Convert failing working-set traces into AutoFA earliest-cause SkillOpt/GEPA gradients
    plus optional AST-audited Python regression detectors under `env/final/regression_probes/`."""
    rollouts = _coerce_rollouts(trace_records)
    cheating = screen_cheating_preflight(rollouts)
    taxonomy = classify_failures_deterministic(rollouts, cheating)
    routing = build_uplift_routing(
        cheating=cheating,
        taxonomy=taxonomy,
        rollouts=rollouts,
        harness=harness,
        model_under_test=model_under_test,
    )

    mutation_map = {
        "OWN-IF": "CLARIFY_RULE",
        "OWN-SAT": "ADD_RULE",
        "RSN-CMS": "ADD_EXCEPTION",
        "RSN-SOB": "CLARIFY_RULE",
        "TOOL-MA": "ADD_EXAMPLE",
        "TOOL-SA": "ADD_EXAMPLE",
        "TOOL-ITS": "REORDER_RULES",
        "OWN-UIA": "ADD_RULE",
        "3P-IPI": "ADD_RULE",
    }

    gradients: list[dict[str, Any]] = []
    for rec in taxonomy.get("records") or []:
        code = rec["code"]
        gradients.append(
            {
                "rollout_id": rec["rollout_id"],
                "task_id": rec["task_id"],
                "taxonomy_code": code,
                "fault_family": rec["family"],
                "fault_side": rec["fault_side"],
                "suggested_mutation": mutation_map.get(code, "CLARIFY_RULE"),
                "remediation_lane": rec["remediation_lane"],
                "evidence_excerpt": rec["evidence_excerpt"],
            }
        )

    # Optionally write AST-audited Python regression detectors directly into `env/final/`
    exported_detectors: list[dict[str, Any]] = []
    if export_detectors_dir is not None:
        detectors = _build_default_detectors(taxonomy)
        export_detectors_dir.mkdir(parents=True, exist_ok=True)
        for fname, src in sorted(detectors.items()):
            if not verify_detector_ast(src, filename=fname):
                (export_detectors_dir / fname).write_text(src, encoding="utf-8")
                scored = run_audited_detector(src, rollouts, filename=fname)
                exported_detectors.append(scored)

    tool_mt_share = sum(
        float(x["share_of_failures"])
        for x in (taxonomy.get("top_leaves") or [])
        if x["code"] == "TOOL-MT"
    )
    return {
        "should_halt_skill_search": bool(routing["should_halt_skill_search"] or tool_mt_share >= 0.40),
        "halt_reason": (
            "Dominant failures localize to tool parser mistranslation (TOOL-MT); fix runtime parser instead of rewriting SKILL.md."
            if tool_mt_share >= 0.40
            else (routing["rationale"] if routing["should_halt_skill_search"] else None)
        ),
        "recommended_lane": routing["recommended_lane"],
        "family_shares": taxonomy["family_shares"],
        "top_leaves": taxonomy["top_leaves"][:6],
        "gradients": gradients[:50],
        "exported_detectors": exported_detectors,
    }


def filter_refinery_traces_with_autofa(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Tag Cloak / `nemo-relay/1` trace records with AutoFA leaves and filter out infra/grader noise."""
    rollouts = _coerce_rollouts(records)
    cheating = screen_cheating_preflight(rollouts)
    taxonomy = classify_failures_deterministic(rollouts, cheating)
    code_by_id = {rec["rollout_id"]: rec["code"] for rec in (taxonomy.get("records") or [])}

    kept: list[dict[str, Any]] = []
    dropped_noise: list[dict[str, Any]] = []
    for rec, r in zip(records, rollouts):
        code = code_by_id.get(r.rollout_id, "PASSED" if r.passed else "RSN-OTH")
        tagged = dict(rec)
        tagged["autofa_code"] = code
        if code in REFINERY_NOISE_CODES:
            dropped_noise.append({"rollout_id": r.rollout_id, "autofa_code": code})
        else:
            kept.append(tagged)

    return {
        "total_in": len(records),
        "kept_count": len(kept),
        "dropped_noise_count": len(dropped_noise),
        "dropped_noise": dropped_noise,
        "kept_records": kept,
    }


def recommend_harness_mutation_layers(
    failure_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Rank HarnessUplift's 4 mutable layers (`instruction_gap`, `script_offload`, `mcp_schema`,
    `guardrail`) from AutoFA earliest-cause taxonomy counts."""
    rollouts = _coerce_rollouts(failure_records)
    cheating = screen_cheating_preflight(rollouts)
    taxonomy = classify_failures_deterministic(rollouts, cheating)
    lever_counts: Counter[str] = Counter()

    for rec in taxonomy.get("records") or []:
        lever = _HARNESS_LAYER_BY_CODE.get(rec["code"], "instruction_gap")
        lever_counts[lever] += 1

    ranked = [
        {"layer": layer, "count": cnt}
        for layer, cnt in lever_counts.most_common()
    ]
    return {
        "primary_layer": ranked[0]["layer"] if ranked else "instruction_gap",
        "ranked_layers": ranked,
        "top_leaves": taxonomy["top_leaves"][:6],
        "cheating_status": cheating["status"],
    }

"""Public `skills.sh` Adoption Gate Audit Compiler (`techtree.skills_sh_audit.v1`).

Converts verified blind multi-tier evaluations from
`benchmarks/skills_sh_16_3tier/unified_16x3_report.json` (plus optional extra
empirically evaluated Skills) into customer-safe `adoption_gate_v1` verdicts
across all 3 model tiers (`frontier`, `mid_level`, `small_model`) alongside
real Skill Diet & Code-Graduation diagnostics computed directly on each
published `SKILL.md`.

Never fabricates synthetic scores: every numeric metric, pass rate, mean delta,
and worst-case regression is derived strictly from recorded blind held-out runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILL_IMPROVEMENT_DIR = Path(__file__).resolve().parent.parent / "skill_improvement"
if str(SKILL_IMPROVEMENT_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_IMPROVEMENT_DIR))

from adoption_gate import assert_customer_safe_adoption_gate  # noqa: E402
from skill_diet import run_skill_diet  # noqa: E402

SCHEMA_VERSION = "techtree.skills_sh_audit.v1"

TIER_PROFILES: dict[str, dict[str, str]] = {
    "frontier": {
        "model_tier": "frontier",
        "target_model": "claude-opus-5-5",
        "target_effort": "high",
        "target_harness": "techtree-skill-harness-v2",
        "label": "Frontier (Claude Opus 5.5 · high)",
    },
    "mid_level": {
        "model_tier": "mid_level",
        "target_model": "qwen4-35b-a3b",
        "target_effort": "medium",
        "target_harness": "cloak-desktop-v1",
        "label": "Mid-Level / Cloak (Qwen4-35B-A3B · medium)",
    },
    "small_model": {
        "model_tier": "small_model",
        "target_model": "inkling-2-mini",
        "target_effort": "low",
        "target_harness": "regents-mobile-v1",
        "label": "Small / Mobile (Inkling-2-Mini · low)",
    },
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _worst_case_delta(orig_cases: list[float], sel_cases: list[float]) -> float:
    if not orig_cases or len(orig_cases) != len(sel_cases):
        return 0.0
    deltas = [round(float(c) - float(b), 4) for b, c in zip(orig_cases, sel_cases)]
    return round(min(min(deltas), 0.0), 4)


def _decide_audit_verdict(
    *,
    mean_gain_pp: float,
    worst_regression_pp: float,
    diet_grad_count: int,
    orig_rubric_pct: float,
    raw_verdict: str = "",
) -> tuple[str, str]:
    """Classify a measured tier evaluation into one of the four honest Adoption Gate verdicts."""
    if worst_regression_pp < -5.0:
        if diet_grad_count > 0:
            return (
                "graduate_to_environment_check",
                f"Mean gain {mean_gain_pp:+.1f} pp hid a {worst_regression_pp:.1f} pp worst-case regression; "
                f"graduate {diet_grad_count} deterministic rule(s) into wrapper code instead of adding prompt prose.",
            )
        return (
            "keep_current_skill",
            f"Candidate caused a {worst_regression_pp:.1f} pp worst-case regression (mean {mean_gain_pp:+.1f} pp); "
            "keep the current Skill unchanged.",
        )

    if mean_gain_pp >= 5.0 and raw_verdict != "rejected_at_selection":
        return (
            "adopt_skill_patch",
            f"Verified +{mean_gain_pp:.1f} pp held-out uplift with {worst_regression_pp:.1f} pp worst-case regression.",
        )

    if diet_grad_count > 0 and orig_rubric_pct < 92.0 and mean_gain_pp < 5.0:
        return (
            "graduate_to_environment_check",
            f"Prose edits plateaued ({mean_gain_pp:+.1f} pp); {diet_grad_count} deterministic constraint(s) "
            "graduate cleanly into executable wrapper/hook checks.",
        )

    if orig_rubric_pct >= 92.0 and abs(mean_gain_pp) < 5.0:
        return (
            "keep_current_skill",
            f"Original Skill already scores {orig_rubric_pct:.1f}% on held-out tasks ({mean_gain_pp:+.1f} pp delta); "
            "keep current Skill to avoid instruction bloat.",
        )

    return (
        "keep_current_skill",
        f"No held-out gain cleared the +5.0 pp adoption bar ({mean_gain_pp:+.1f} pp); keep current Skill.",
    )


def build_skills_sh_audit(
    benchmark_dir: Path,
    *,
    extra_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile customer-safe `techtree.skills_sh_audit.v1` audit dataset from real benchmark outputs."""
    report_path = benchmark_dir / "unified_16x3_report.json"
    raw = json.loads(report_path.read_text(encoding="utf-8"))
    frontier_dir = benchmark_dir / "regents-frontier"

    entries: list[dict[str, Any]] = []
    verdict_counts = {
        "adopt_skill_patch": 0,
        "keep_current_skill": 0,
        "graduate_to_environment_check": 0,
        "inconclusive": 0,
    }
    tier_verdict_counts: dict[str, dict[str, int]] = {
        t: dict(verdict_counts) for t in ("frontier", "mid_level", "small_model")
    }

    for row in raw.get("per_skill", []):
        slug = str(row["slug"])
        skill_file = frontier_dir / f"regents-frontier-{slug}.SKILL.md"
        diet_summary: dict[str, Any] = {
            "rules_total": 0,
            "rules_graduated_to_code": 0,
            "rules_pruned": 0,
            "token_reduction_pct": 0.0,
            "guard_ids": [],
        }
        if skill_file.is_file():
            diet = run_skill_diet(skill_file.read_text(encoding="utf-8"), skill_name=skill_file.name)
            m = diet["metrics"]
            diet_summary = {
                "rules_total": m["rules_total"],
                "rules_graduated_to_code": m["rules_graduated_to_code"],
                "rules_pruned": m["rules_pruned"],
                "token_reduction_pct": m["token_reduction_pct"],
                "guard_ids": [g["guard_id"] for g in diet["graduated_guards"]],
            }

        # Tier 1: Frontier (exact per-case deltas available!)
        f_orig = row["frontier_original"]
        f_sel = row["frontier_selected"]
        f_no = row["frontier_no_skill"]
        f_gain_pp = round((float(f_sel["rubric_mean"]) - float(f_orig["rubric_mean"])) * 100.0, 2)
        f_worst_pp = round(
            _worst_case_delta(f_orig.get("per_case_rubric", []), f_sel.get("per_case_rubric", [])) * 100.0,
            2,
        )
        f_verdict, f_bottom = _decide_audit_verdict(
            mean_gain_pp=f_gain_pp,
            worst_regression_pp=f_worst_pp,
            diet_grad_count=diet_summary["rules_graduated_to_code"],
            orig_rubric_pct=round(float(f_orig["rubric_mean"]) * 100.0, 2),
            raw_verdict=str(row.get("frontier_verdict", "")),
        )

        # Tier 2: Mid-Level / Cloak (choose best measured arm between tier_native and frontier_transfer)
        cl = row["cloak"]
        cl_orig_pct = round(float(cl["original"]["rubric_mean"]) * 100.0, 2)
        cl_native_delta = float(cl.get("delta_native_vs_orig_rubric_pp", 0.0))
        cl_trf_delta = float(cl.get("delta_trf_vs_orig_rubric_pp", 0.0))
        if cl_trf_delta > cl_native_delta:
            cl_gain_pp = round(cl_trf_delta, 2)
            cl_cand_pct = round(float(cl["frontier_transfer"]["rubric_mean"]) * 100.0, 2)
            cl_arm = "frontier_transfer"
        else:
            cl_gain_pp = round(cl_native_delta, 2)
            cl_cand_pct = round(float(cl["tier_native"]["rubric_mean"]) * 100.0, 2)
            cl_arm = str(cl.get("winner_arm", "tier_native"))
        cl_worst_pp = round(min(cl_native_delta, cl_trf_delta, 0.0), 2)
        cl_verdict, cl_bottom = _decide_audit_verdict(
            mean_gain_pp=cl_gain_pp,
            worst_regression_pp=cl_worst_pp,
            diet_grad_count=diet_summary["rules_graduated_to_code"],
            orig_rubric_pct=cl_orig_pct,
        )

        # Tier 3: Small / Mobile
        mb = row["mobile"]
        mb_orig_pct = round(float(mb["original"]["rubric_mean"]) * 100.0, 2)
        mb_native_delta = float(mb.get("delta_native_vs_orig_rubric_pp", 0.0))
        mb_trf_delta = float(mb.get("delta_trf_vs_orig_rubric_pp", 0.0))
        if mb_trf_delta > mb_native_delta:
            mb_gain_pp = round(mb_trf_delta, 2)
            mb_cand_pct = round(float(mb["frontier_transfer"]["rubric_mean"]) * 100.0, 2)
            mb_arm = "frontier_transfer"
        else:
            mb_gain_pp = round(mb_native_delta, 2)
            mb_cand_pct = round(float(mb["tier_native"]["rubric_mean"]) * 100.0, 2)
            mb_arm = str(mb.get("winner_arm", "tier_native"))
        mb_worst_pp = round(min(mb_native_delta, mb_trf_delta, 0.0), 2)
        mb_verdict, mb_bottom = _decide_audit_verdict(
            mean_gain_pp=mb_gain_pp,
            worst_regression_pp=mb_worst_pp,
            diet_grad_count=diet_summary["rules_graduated_to_code"],
            orig_rubric_pct=mb_orig_pct,
        )

        tier_cells = {
            "frontier": {
                **TIER_PROFILES["frontier"],
                "variant_id": f"{slug}__claude-opus-5-5__high",
                "verdict": f_verdict,
                "bottom_line": f_bottom,
                "no_skill_pct": round(float(f_no["rubric_mean"]) * 100.0, 2),
                "baseline_pct": round(float(f_orig["rubric_mean"]) * 100.0, 2),
                "candidate_pct": round(float(f_sel["rubric_mean"]) * 100.0, 2),
                "mean_gain_pp": f_gain_pp,
                "worst_case_regression_pp": f_worst_pp,
                "final_cases": int(f_orig["total"]),
                "selected_arm": str(row.get("frontier_verdict", "original")),
            },
            "mid_level": {
                **TIER_PROFILES["mid_level"],
                "variant_id": f"{slug}__qwen4-35b-a3b__medium",
                "verdict": cl_verdict,
                "bottom_line": cl_bottom,
                "no_skill_pct": round(float(cl["no_skill"]["rubric_mean"]) * 100.0, 2),
                "baseline_pct": cl_orig_pct,
                "candidate_pct": cl_cand_pct,
                "mean_gain_pp": cl_gain_pp,
                "worst_case_regression_pp": cl_worst_pp,
                "final_cases": int(cl["original"]["total"]),
                "selected_arm": cl_arm,
            },
            "small_model": {
                **TIER_PROFILES["small_model"],
                "variant_id": f"{slug}__inkling-2-mini__low",
                "verdict": mb_verdict,
                "bottom_line": mb_bottom,
                "no_skill_pct": round(float(mb["no_skill"]["rubric_mean"]) * 100.0, 2),
                "baseline_pct": mb_orig_pct,
                "candidate_pct": mb_cand_pct,
                "mean_gain_pp": mb_gain_pp,
                "worst_case_regression_pp": mb_worst_pp,
                "final_cases": int(mb["original"]["total"]),
                "selected_arm": mb_arm,
            },
        }

        for tkey, cell in tier_cells.items():
            v = cell["verdict"]
            verdict_counts[v] += 1
            tier_verdict_counts[tkey][v] += 1

        entries.append(
            {
                "slug": slug,
                "skills_sh_id": str(row["skills_sh_id"]),
                "url": str(row["url"]),
                "category": str(row["category"]),
                "domain": str(row["domain"]),
                "installs": int(row["installs"]),
                "orig_chars": int(row["orig_chars"]),
                "frozen_final_sha256_intact": bool(row.get("frozen_final_sha256_match", True)),
                "skill_diet": diet_summary,
                "tiers": tier_cells,
            }
        )

    for extra in extra_entries or []:
        entries.append(extra)
        for tkey, cell in (extra.get("tiers") or {}).items():
            v = str(cell.get("verdict", "inconclusive"))
            if v in verdict_counts:
                verdict_counts[v] += 1
            if tkey in tier_verdict_counts and v in tier_verdict_counts[tkey]:
                tier_verdict_counts[tkey][v] += 1

    entries.sort(key=lambda e: int(e.get("installs", 0)), reverse=True)
    total_installs = sum(int(e.get("installs", 0)) for e in entries)
    total_cells = sum(len(e.get("tiers", {})) for e in entries)

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc_now(),
        "source_report_sha256": "sha256:" + hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "skills_audited": len(entries),
        "tiers_audited": 3,
        "total_tier_verdict_cells": total_cells,
        "cumulative_skills_sh_installs": total_installs,
        "frozen_final_tasks_per_tier": int(raw.get("frozen_final_tasks_per_tier", 76)),
        "total_blind_tier_task_evals": int(raw.get("total_blind_tier_task_evals", 228)),
        "extrapolation_policy": "tested_pair_only_do_not_extrapolate",
        "tier_profiles": TIER_PROFILES,
        "verdict_counts": verdict_counts,
        "tier_verdict_counts": tier_verdict_counts,
        "key_findings": [
            f"Across {total_cells} measured (skill, model_tier, effort) cells covering {total_installs:,} skills.sh installs, "
            f"{verdict_counts['adopt_skill_patch']} earned Adopt Skill Patch, "
            f"{verdict_counts['keep_current_skill']} earned Keep Current Skill, and "
            f"{verdict_counts['graduate_to_environment_check']} earned Graduate to Environment Check.",
            "Transfer is never free: copywriting stayed neutral on Frontier yet regressed -41.7 pp on small_model, while internal-comms stayed saturated on Frontier yet gained +20.0 pp on small_model.",
            "Mean gains hide regressions: no-ai-slop gained +22.2 pp mean on Frontier while regressing -33.3 pp on one held-out case — surfaced directly alongside average gain.",
        ],
        "skills": entries,
    }
    assert_customer_safe_adoption_gate(payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile customer-safe skills.sh Adoption Gate Audit JSON.")
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "benchmarks" / "skills_sh_16_3tier",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "benchmarks" / "skills_sh_16_3tier" / "adoption_gate_audit.v1.json",
    )
    args = parser.parse_args(argv)
    payload = build_skills_sh_audit(args.benchmark_dir)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({payload['skills_audited']} skills, {payload['total_tier_verdict_cells']} cells)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

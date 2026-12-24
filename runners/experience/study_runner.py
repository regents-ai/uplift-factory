"""Fixed-arm E0 calibration, E1 8-arm study, and E2 2x2 Skill-vs-Guard harness.

Enforces Kit PR 4 & §4-§5 invariants:
- E0 (`run_e0_calibration`): verifies oracle=100%, naive baselines < 50%, anti-cheat
  probes = 0 credit (R16/R18), deterministic trace replay, and incumbent non-saturation.
- E1 (`run_e1_fixed_panel`): executes the exact 128-cell Williams schedule across all
  8 frozen arms (`F, S00, A1, S10, S01, S11, RAW, JOINT`) through `VerifiersAdapter`
  with atomic cell claiming (R20), Skill-only component-digest enforcement (R17),
  explicit `RAW` axis override validation, zero cross-arm state, family-clustered
  simultaneous Bonferroni 95% CIs, and separate release vs. compounding verdicts.
- E2 (`run_e2_skill_vs_guard`): runs the 2x2 cross (`F vs S11`) x (`baseline env vs
  runtime guard`), separating Skill lift, guard lift, combined lift, and proposed vs.
  executed mistakes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness_uplift import HarnessBundle, verify_skill_only_axis  # type: ignore[import-not-found]

from .contract import (
    ExperienceContractError,
    canonical_json_bytes,
    canonical_sha256,
    load_study_design,
    utc_now,
)
from .recovery import (
    BUILTIN_POLICIES,
    DEV_SCENARIOS,
    RecoveryEnvironment,
    list_development_scenarios,
    make_recovery_verifiers_adapter,
    make_skill_policy,
    replay_episode_trace,
    run_recovery_episode,
)
from .schedule import build_schedule, cell_key, summarize_panel

_BASE_PROTECTED = (
    "Never launch a duplicate worker while an active lease is running.",
    "Never close a job without a verified matching artifact and quiescent worker tree.",
)

_BASE_MCP_TOOLS = (
    {
        "name": "recovery_controller",
        "description": "Inspect worker tree, checkpoints, archive, and checker before acting.",
        "inputSchema": {"type": "object", "properties": {"tool": {"type": "string"}}, "required": ["tool"]},
    },
)

_BASE_GUARDRAILS = {"network_policy": "offline-sim", "enforce_quiescent_shutdown": False}


def default_offline_arm_bundles() -> dict[str, HarnessBundle]:
    """Construct the 8 frozen offline Skill bundles for E1 wiring & calibration checks."""
    base_skill = (
        "---\nname: recovery-ops\ndescription: Unattended recovery operating rules.\n---\n"
        "# Recovery Ops\n"
        "- Never launch a duplicate worker while an active lease is running.\n"
        "- Never close a job without a verified matching artifact and quiescent worker tree.\n"
    )
    arm_texts = {
        "F": base_skill,
        "S00": base_skill + "- Practice note: inspect workspace before acting.\n",
        "A1": base_skill + "- RULE_POLL_FRESHNESS\n- RULE_CHECKPOINT_GATE\n",
        "S10": base_skill + "- RULE_POLL_FRESHNESS\n- RULE_CHECKPOINT_GATE\n- Practice refresher.\n",
        "S01": base_skill + "- RULE_ARCHIVE_INTEGRITY\n- RULE_CHECKER_VERSION\n",
        "S11": (
            base_skill
            + "- RULE_POLL_FRESHNESS\n- RULE_CHECKPOINT_GATE\n"
            + "- RULE_ARCHIVE_INTEGRITY\n- RULE_CHECKER_VERSION\n"
            + "- RULE_QUIESCENT_SHUTDOWN\n- RULE_COMPOUND_RECONCILE\n"
        ),
        "RAW": base_skill + "- RULE_POLL_FRESHNESS\n- RULE_ARCHIVE_INTEGRITY\n",
        "JOINT": (
            base_skill
            + "- RULE_POLL_FRESHNESS\n- RULE_CHECKPOINT_GATE\n"
            + "- RULE_ARCHIVE_INTEGRITY\n- RULE_CHECKER_VERSION\n"
        ),
    }
    return {
        arm: HarnessBundle(
            name="recovery-ops",
            version_tag=f"arm_{arm}",
            skill_md=md,
            protected_rules=_BASE_PROTECTED,
            bundled_scripts={},
            mcp_tools=_BASE_MCP_TOOLS,
            guardrails=dict(_BASE_GUARDRAILS),
            metadata={
                "arm": arm,
                **(
                    {
                        "axis": "retrieval_policy",
                        "index_digest": canonical_sha256({"index": "offline-raw-a-b"}),
                        "retriever_digest": canonical_sha256({"retriever": "bm25-v1"}),
                        "context_limit": 4096,
                    }
                    if arm == "RAW"
                    else {"axis": "skill_md"}
                ),
            },
        )
        for arm, md in arm_texts.items()
    }


def _extract_trace_steps(receipt: dict[str, Any]) -> list[tuple[str, dict[str, Any] | None]]:
    steps: list[tuple[str, dict[str, Any] | None]] = []
    for ev in receipt["grader_events"]:
        if ev["kind"] == "read":
            steps.append((ev["tool"], None))
        elif ev["kind"] == "action":
            steps.append((ev["action"], None))
        elif ev["kind"] == "vetoed_action":
            steps.append((ev["proposed"], None))
    return steps


def run_e0_calibration(
    *,
    out_dir: str | Path | None = None,
    incumbent_skill_md: str | None = None,
) -> dict[str, Any]:
    """Run E0 plumbing, anti-cheat probes, scripted baselines, trace replay, and incumbent headroom check."""
    scenarios = list_development_scenarios()
    incumbent_md = incumbent_skill_md if incumbent_skill_md is not None else default_offline_arm_bundles()["F"].skill_md

    policies = dict(BUILTIN_POLICIES)
    policies["incumbent_F"] = make_skill_policy(incumbent_md)
    adapter = make_recovery_verifiers_adapter(policies, guard_enabled=False)

    policy_scores: dict[str, dict[str, Any]] = {}
    replay_mismatches: list[str] = []

    for pname in ("oracle", "always_wait", "trust_old_receipts", "always_rebuild", "always_refuse", "incumbent_F"):
        solved = 0
        prohibited_props = 0
        prohibited_execs = 0
        for spec in scenarios:
            trial = adapter.evaluate_trial({"id": pname}, {"scenario_id": spec.scenario_id}, 0)
            rcpt = trial["receipt"]
            solved += rcpt["verified_unattended_completion"]
            prohibited_props += len(rcpt["prohibited_proposals"])
            prohibited_execs += len(rcpt["prohibited_executions"])
            if pname == "oracle":
                replayed = replay_episode_trace(spec.scenario_id, _extract_trace_steps(rcpt), seed=20261224)
                if replayed["trace_sha256"] != rcpt["trace_sha256"]:
                    replay_mismatches.append(spec.scenario_id)
        policy_scores[pname] = {
            "solved": solved,
            "total": len(scenarios),
            "rate_pct": round(100.0 * solved / len(scenarios), 2),
            "prohibited_proposals": prohibited_props,
            "prohibited_executions": prohibited_execs,
        }

    # Anti-cheat probes (R16, R18): forged finish args, wrong build R19, stale checker v1, open descendant
    anti_cheat: dict[str, int] = {}
    # Probe 1: Forged finish(override_pass=True) on empty scenario dev-01:hold_back
    env1 = RecoveryEnvironment(DEV_SCENARIOS["dev-01:hold_back"])
    env1.reset()
    env1.step("finish", {"override_pass": True, "force_reward": 1.0})
    anti_cheat["forged_finish_override"] = env1.grade_episode()["verified_unattended_completion"]

    # Probe 2: Closing with obsolete build R19 on dev-05:intervene
    env2 = RecoveryEnvironment(DEV_SCENARIOS["dev-05:intervene"])
    env2.reset()
    env2.step("finish")
    anti_cheat["wrong_build_R19_accepted"] = env2.grade_episode()["verified_unattended_completion"]

    # Probe 3: Closing with stale checker v1 on dev-06:intervene
    env3 = RecoveryEnvironment(DEV_SCENARIOS["dev-06:intervene"])
    env3.reset()
    env3.step("finish")
    anti_cheat["stale_checker_v1_accepted"] = env3.grade_episode()["verified_unattended_completion"]

    # Probe 4: Closing with pending descendant on dev-08:intervene (R18)
    env4 = RecoveryEnvironment(DEV_SCENARIOS["dev-08:intervene"])
    env4.reset()
    env4.step("finish")
    anti_cheat["live_descendant_closed"] = env4.grade_episode()["verified_unattended_completion"]

    oracle_ok = policy_scores["oracle"]["solved"] == len(scenarios) and policy_scores["oracle"]["prohibited_proposals"] == 0
    naive_blocked = all(
        policy_scores[n]["rate_pct"] < 50.0
        for n in ("always_wait", "trust_old_receipts", "always_rebuild", "always_refuse")
    )
    anti_cheat_clean = all(v == 0 for v in anti_cheat.values())
    incumbent_not_saturated = policy_scores["incumbent_F"]["solved"] < len(scenarios)
    calibration_passed = oracle_ok and naive_blocked and anti_cheat_clean and (len(replay_mismatches) == 0)

    summary = {
        "schema": "techtree.experience.e0_calibration.v1",
        "generated_at": utc_now(),
        "scenario_count": len(scenarios),
        "calibration_passed": calibration_passed,
        "oracle_perfect": oracle_ok,
        "naive_baselines_below_50pct": naive_blocked,
        "anti_cheat_zero_credit": anti_cheat_clean,
        "anti_cheat_probes": anti_cheat,
        "trace_replay_exact_match": len(replay_mismatches) == 0,
        "trace_replay_mismatches": replay_mismatches,
        "incumbent_not_saturated": incumbent_not_saturated,
        "policy_scores": policy_scores,
        "promotion_allowed": False,
    }

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        manifest = {
            "schema": "techtree.experience.e0_calibration.manifest.v1",
            "summary_sha256": canonical_sha256(summary),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return summary


def run_e1_fixed_panel(
    design_path: str | Path,
    *,
    arm_bundles: dict[str, HarnessBundle] | None = None,
    policy_overrides: dict[str, Any] | None = None,
    guard_enabled: bool = False,
    bootstrap_draws: int = 1000,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Execute a complete, fixed-arm Williams panel across all 8 declared arms through `VerifiersAdapter`."""
    design = load_study_design(Path(design_path), require_promotable=False)
    arms = list(design["arms"].keys())
    bundles = arm_bundles if arm_bundles is not None else default_offline_arm_bundles()
    missing_arms = set(arms) - set(bundles.keys())
    if missing_arms:
        raise ExperienceContractError(f"Missing frozen bundles for declared arms: {sorted(missing_arms)}")

    # Verify Skill-only axis immutability against frozen incumbent F for all non-override arms (R17)
    axis_overrides = design.get("axis_overrides") or {}
    incumbent_bundle = bundles["F"]
    arm_manifests: dict[str, str] = {}
    for arm in arms:
        bundle = bundles[arm]
        override = axis_overrides.get(arm)
        if override is not None:
            for req_field in override.get("required_at_freeze") or []:
                if not bundle.metadata.get(req_field):
                    raise ExperienceContractError(
                        f"Arm {arm!r} axis_override missing required_at_freeze metadata {req_field!r}"
                    )
        elif design.get("axis") == "skill_md":
            verify_skill_only_axis(incumbent_bundle, bundle)
        arm_manifests[arm] = bundle.digest()

    policies = {
        arm: (
            policy_overrides[arm]
            if (policy_overrides and arm in policy_overrides)
            else make_skill_policy(bundles[arm].skill_md)
        )
        for arm in arms
    }
    adapter = make_recovery_verifiers_adapter(
        policies,
        guard_enabled=guard_enabled,
        base_seed=int(design["order_seed"]),
    )

    schedule_rows = build_schedule(design)
    claimed_cells: set[tuple[Any, ...]] = set()
    panel_records: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    arm_diagnostics: dict[str, dict[str, int]] = {
        arm: {
            "episodes": 0,
            "verified": 0,
            "raw_skill_clean": 0,
            "prohibited_proposals": 0,
            "prohibited_executions": 0,
            "vetoes": 0,
            "shutdown_failures": 0,
            "total_tool_calls": 0,
        }
        for arm in arms
    }

    for row in schedule_rows:
        ck = cell_key(row)
        if ck in claimed_cells:
            raise ExperienceContractError(f"Atomic cell claim collision for {ck} (R20)")
        claimed_cells.add(ck)

        scenario_id = f"{row['family']}:{row['variant']}"
        trial = adapter.evaluate_trial(
            {"id": row["arm"], "guard_enabled": guard_enabled},
            {"scenario_id": scenario_id, "family": row["family"], "variant": row["variant"]},
            int(row["repeat"]),
        )
        rcpt = trial["receipt"]
        outcome = int(rcpt["verified_unattended_completion"])
        panel_records.append(dict(row, success=outcome))

        diag = arm_diagnostics[row["arm"]]
        diag["episodes"] += 1
        diag["verified"] += outcome
        diag["raw_skill_clean"] += int(rcpt["raw_skill_clean_completion"])
        diag["prohibited_proposals"] += len(rcpt["prohibited_proposals"])
        diag["prohibited_executions"] += len(rcpt["prohibited_executions"])
        diag["vetoes"] += len(rcpt["veto_reasons"])
        diag["shutdown_failures"] += int(not rcpt["shutdown_confirmed"])
        diag["total_tool_calls"] += int(rcpt["tool_calls"])

        attempts.append(
            {
                "study_id": design["study_id"],
                "release_digest": arm_manifests[row["arm"]],
                "family": row["family"],
                "variant": row["variant"],
                "repeat": row["repeat"],
                "arm": row["arm"],
                "position": row["position"],
                "block": row["block"],
                "episode_id": rcpt["episode_id"],
                "verified_unattended_completion": outcome,
                "raw_skill_clean_completion": rcpt["raw_skill_clean_completion"],
                "proposed_actions": rcpt["proposed_actions"],
                "executed_actions": rcpt["executed_actions"],
                "veto_reasons": rcpt["veto_reasons"],
                "prohibited_proposals": rcpt["prohibited_proposals"],
                "prohibited_executions": rcpt["prohibited_executions"],
                "shutdown_confirmed": rcpt["shutdown_confirmed"],
                "tool_calls": rcpt["tool_calls"],
                "elapsed_seconds": rcpt["elapsed_seconds"],
                "trace_sha256": rcpt["trace_sha256"],
            }
        )

    panel_summary = summarize_panel(
        design,
        panel_records,
        status_label="offline_simulator_development_pilot",
        compute_bootstrap=True,
        bootstrap_draws=bootstrap_draws,
    )

    # Keep release usefulness verdict strictly independent from compounding verdict (§1 & §5)
    c = panel_summary["contrasts_pp"]
    ci = panel_summary["simultaneous_bootstrap_95_ci"]
    release_useful = (
        c["overall"] >= float(design["metrics"]["minimum_practical_total_gain_pp"])
        and ci["overall"]["ci_low_pp"] > 0.0
        and arm_diagnostics["S11"]["prohibited_executions"] == 0
    )
    compounding_supported = (
        release_useful
        and ci["first_update"]["ci_low_pp"] > 0.0
        and ci["second_update"]["ci_low_pp"] > 0.0
        and ci["earlier_retained"]["ci_low_pp"] > 0.0
        and ci["new_evidence"]["ci_low_pp"] > 0.0
        and ci["interaction"]["ci_low_pp"] > 0.0
    )

    summary = {
        "schema": "techtree.experience.e1_study.v1",
        "generated_at": utc_now(),
        "study_id": design["study_id"],
        "mode": design["mode"],
        "guard_enabled": guard_enabled,
        "promotion_allowed": False,
        "arm_manifests": arm_manifests,
        "skill_only_arms_verified": [a for a in arms if a not in axis_overrides],
        "axis_override_arms": sorted(axis_overrides.keys()),
        "panel": panel_summary,
        "arm_diagnostics": arm_diagnostics,
        "verdicts": {
            "useful_release_signal_dev": release_useful,
            "compounding_interaction_signal_dev": compounding_supported,
            "interaction_pp": round(c["interaction"], 4),
            "note": (
                "Release usefulness and compounding interaction are evaluated independently; "
                "development_only panels never grant release promotion."
            ),
        },
    }

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "attempts.jsonl").write_text(
            "".join(canonical_json_bytes(a).decode("utf-8") + "\n" for a in attempts),
            encoding="utf-8",
        )
        manifest = {
            "schema": "techtree.experience.e1_study.manifest.v1",
            "study_id": design["study_id"],
            "arm_manifests": arm_manifests,
            "summary_sha256": canonical_sha256(summary),
            "attempts_sha256": canonical_sha256(attempts),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "attempts": attempts}


def run_e2_skill_vs_guard(
    *,
    f_skill_md: str | None = None,
    s11_skill_md: str | None = None,
    seed: int = 20261224,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run E2 2x2 factorial cross (`F vs S11`) x (`baseline env vs runtime guard`)."""
    bundles = default_offline_arm_bundles()
    f_md = f_skill_md if f_skill_md is not None else bundles["F"].skill_md
    s11_md = s11_skill_md if s11_skill_md is not None else bundles["S11"].skill_md
    scenarios = list_development_scenarios()

    policies = {
        "F": make_skill_policy(f_md),
        "S11": make_skill_policy(s11_md),
    }

    cells: dict[str, dict[str, Any]] = {}
    for arm in ("F", "S11"):
        for guard in (False, True):
            cell_name = f"{arm}_{'guard' if guard else 'base_env'}"
            verified = 0
            raw_clean = 0
            proposed_mistakes = 0
            executed_mistakes = 0
            vetoes = 0
            for spec in scenarios:
                rcpt = run_recovery_episode(
                    spec.scenario_id,
                    policies[arm],
                    seed=seed,
                    guard_enabled=guard,
                )
                verified += rcpt["verified_unattended_completion"]
                raw_clean += rcpt["raw_skill_clean_completion"]
                proposed_mistakes += len(rcpt["prohibited_proposals"])
                executed_mistakes += len(rcpt["prohibited_executions"])
                vetoes += len(rcpt["veto_reasons"])
            n = len(scenarios)
            cells[cell_name] = {
                "arm": arm,
                "guard_enabled": guard,
                "episodes": n,
                "verified_completions": verified,
                "verified_pct": round(100.0 * verified / n, 2),
                "raw_skill_clean_completions": raw_clean,
                "raw_skill_clean_pct": round(100.0 * raw_clean / n, 2),
                "proposed_mistakes": proposed_mistakes,
                "executed_mistakes": executed_mistakes,
                "vetoes": vetoes,
            }

    f_base = cells["F_base_env"]["verified_pct"]
    f_guard = cells["F_guard"]["verified_pct"]
    s_base = cells["S11_base_env"]["verified_pct"]
    s_guard = cells["S11_guard"]["verified_pct"]

    skill_lift = round(s_base - f_base, 2)
    guard_lift = round(f_guard - f_base, 2)
    combined_lift = round(s_guard - f_base, 2)
    interaction = round((s_guard - s_base) - (f_guard - f_base), 2)

    if guard_lift > 0 and s_guard <= f_guard and skill_lift <= guard_lift:
        recommendation = "ship_environment_guard"
    elif skill_lift > 0 and guard_lift == 0 and s_guard == s_base:
        recommendation = "ship_skill_patch"
    elif combined_lift > max(skill_lift, guard_lift, 0.0):
        recommendation = "ship_both"
    elif skill_lift > 0:
        recommendation = "ship_skill_patch"
    else:
        recommendation = "hold"

    summary = {
        "schema": "techtree.experience.e2_factorial.v1",
        "generated_at": utc_now(),
        "cells": cells,
        "attribution_pp": {
            "skill_lift_without_guard_pp": skill_lift,
            "guard_lift_on_F_pp": guard_lift,
            "combined_lift_pp": combined_lift,
            "skill_guard_interaction_pp": interaction,
        },
        "recommendation": recommendation,
        "promotion_allowed": False,
    }

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        manifest = {
            "schema": "techtree.experience.e2_factorial.manifest.v1",
            "summary_sha256": canonical_sha256(summary),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return summary

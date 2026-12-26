"""Five novel epistemic search & credit-burn engines for UpliftFactory.Epistemic.

1. BasinExitEngine       — Thermodynamic local-basin detector + 4 escape operators
                           + conditional dead-end resurrection matcher.
2. SaturationMonitor     — Wave information-gain tracker & clean handover builder.
3. ColabBurnAllocator    — Portfolio UCB scheduler across up to 3 concurrent Colab
                           VMs under a hard global CU ceiling (default 1,200 CU).
4. BlindReviewRouter     — Deterministic scrubbed payload builder + prompt generator
                           for blind failure-mode reviewers & fresh reproducers.
5. ControlEvolutionProbe — Detects control under-certification after a claim survives
                           and proposes upgraded v(N+1) shared control suites.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .backend import EpistemicBackend, EpistemicError, run_verification_check, validate_verification_check

COLAB_CU_PER_HOUR: dict[str, float] = {
    "CPU": 0.08,
    "T4": 1.24,
    "L4": 2.33,
    "A100": 8.16,
    "G4": 11.20,
    "H100": 14.50,
}

ESCAPE_OPERATORS = [
    "inversion",
    "dual_flip",
    "cross_campaign_transplant",
    "worst_slice_refocus",
]


def _normalize_rel_path(path: str) -> str:
    return "/".join(p for p in str(path or "").replace("\\", "/").strip().strip("/").split("/") if p not in ("", "."))


def validate_zero_overlap_ownership(assignments: list[dict[str, Any]]) -> dict[str, Any]:
    """Graduated F6 Zero-Overlap Multi-Agent File & Log Boundary Guard.

    Verifies that concurrent sibling workers do not overlap on owned file/module
    prefixes or shared log paths before parallel execution starts.
    """
    conflicts: list[dict[str, Any]] = []
    seen_files: list[tuple[str, str]] = []
    seen_logs: dict[str, str] = {}

    for idx, item in enumerate(assignments):
        worker_id = str(item.get("worker_id") or item.get("seed_id") or f"worker_{idx + 1}")
        owned = [_normalize_rel_path(p) for p in (item.get("owned_paths") or []) if _normalize_rel_path(p)]
        logs = [_normalize_rel_path(p) for p in (item.get("log_paths") or []) if _normalize_rel_path(p)]

        for lp in logs:
            prev = seen_logs.get(lp)
            if prev is not None and prev != worker_id:
                conflicts.append(
                    {"kind": "log_path_collision", "path": lp, "workers": [prev, worker_id]}
                )
            else:
                seen_logs[lp] = worker_id

        for op in owned:
            for prev_worker, prev_path in seen_files:
                if prev_worker == worker_id:
                    continue
                if op == prev_path or op.startswith(prev_path + "/") or prev_path.startswith(op + "/"):
                    conflicts.append(
                        {
                            "kind": "owned_path_overlap",
                            "paths": [prev_path, op],
                            "workers": [prev_worker, worker_id],
                        }
                    )
            seen_files.append((worker_id, op))

    return {
        "valid": len(conflicts) == 0,
        "action": "allow_parallel_wave" if not conflicts else "reject_overlapping_ownership",
        "workers_checked": len(assignments),
        "conflicts": conflicts,
    }


class BasinExitEngine:
    """Detects local idea-basin trapping and triggers orthogonal escape waves."""

    def __init__(self, backend: EpistemicBackend) -> None:
        self.backend = backend

    def evaluate_basin(self, slug: str, *, novelty_floor: float = 0.5, min_gain_per_cu: float = 0.0005) -> dict[str, Any]:
        state = self.backend.get_campaign(slug)
        waves = state["waves"]
        if len(waves) < 2:
            return {
                "trapped": False,
                "reason": "insufficient_waves_for_basin_detection",
                "novelty_ratio": 1.0,
                "recommended_operator": None,
                "directive": None,
            }

        recent_families: list[str] = []
        for w in waves[-2:]:
            recent_families.extend(w.get("families", []))
        novelty_ratio = len(set(recent_families)) / max(1, len(recent_families))

        promoted_recent = [
            c for c in state["claims"].values()
            if c["wave"] >= state["current_wave"] - 1 and c["state"] == "verified_promoted"
        ]
        recent_cu = sum(
            s.get("cu_spent", 0.0) for s in state["seeds"].values() if s["wave"] >= state["current_wave"] - 1
        )
        gain_per_cu = len(promoted_recent) / max(1.0, recent_cu)

        trapped = (novelty_ratio < novelty_floor) or (len(promoted_recent) == 0 and len(waves) >= 2)
        if not trapped and recent_cu >= 10.0 and gain_per_cu < min_gain_per_cu:
            trapped = True

        if not trapped:
            return {
                "trapped": False,
                "reason": "healthy_exploration_frontier",
                "novelty_ratio": round(novelty_ratio, 4),
                "recommended_operator": None,
                "directive": None,
            }

        exit_idx = len(state["basin_exits"])
        operator = ESCAPE_OPERATORS[exit_idx % len(ESCAPE_OPERATORS)]
        cross_transplants = self._find_cross_campaign_transplants(exclude_slug=slug)
        directive = self._build_directive(operator, state, cross_transplants)
        exit_rec = {
            "exit_index": exit_idx + 1,
            "wave": state["current_wave"],
            "operator": operator,
            "novelty_ratio": round(novelty_ratio, 4),
            "promoted_recent": len(promoted_recent),
            "directive": directive,
        }
        state["basin_exits"].append(exit_rec)
        self.backend._emit_event(
            state,
            "basin_exit_triggered",
            actor_role="basin_exit_engine",
            payload=exit_rec,
        )
        self.backend._save(state)
        return {"trapped": True, "recommended_operator": operator, **exit_rec}

    def _find_cross_campaign_transplants(self, *, exclude_slug: str) -> list[dict[str, Any]]:
        transplants: list[dict[str, Any]] = []
        for other in self.backend.list_campaigns():
            if other["slug"] == exclude_slug:
                continue
            for clm in other["claims"].values():
                if clm["state"] == "verified_promoted":
                    transplants.append(
                        {
                            "source_campaign": other["slug"],
                            "track": other["contract"]["track"],
                            "mechanism_family": clm["mechanism_family"],
                            "claim_statement": clm["claim_statement"],
                        }
                    )
        return transplants[:5]

    def _build_directive(
        self,
        operator: str,
        state: dict[str, Any],
        transplants: list[dict[str, Any]],
    ) -> dict[str, Any]:
        dead_families = sorted({d["mechanism_family"] for d in state["dead_ends"]})
        if operator == "inversion":
            return {
                "operator": "inversion",
                "instruction": "Negate the dominant assumption of the last 2 waves; forbid families already tried.",
                "forbidden_families": dead_families[-8:],
            }
        if operator == "dual_flip":
            return {
                "operator": "dual_flip",
                "instruction": (
                    "Switch representation/optimization space (e.g., primal latency -> memory traffic/occupancy dual; "
                    "raw completions -> redline edit diffs; reactive control -> offline trajectory + distilled residual)."
                ),
                "sideways_leads_available": [
                    l["lead_id"] for l in state["sideways_leads"].values() if l["status"] == "cleared_for_frontier_pivot"
                ],
            }
        if operator == "cross_campaign_transplant":
            return {
                "operator": "cross_campaign_transplant",
                "instruction": "Transplant a verified mechanism from another UpliftFactory.Epistemic campaign.",
                "verified_donors": transplants,
            }
        return {
            "operator": "worst_slice_refocus",
            "instruction": "Re-weight the working split onto the hardest 20% failure slice hidden by aggregate means.",
            "forbidden_families": dead_families[-4:],
        }

    def resurface_dead_ends(self, slug: str, active_context_triggers: list[str]) -> list[dict[str, Any]]:
        """Return conditional dead ends whose retest triggers match the new environment context."""
        state = self.backend.get_campaign(slug)
        trig_set = set(active_context_triggers)
        matches: list[dict[str, Any]] = []
        for de in state["dead_ends"]:
            overlap = sorted(trig_set.intersection(de.get("retest_triggers", [])))
            if overlap:
                matches.append(
                    {
                        "dead_end_id": de["id"],
                        "mechanism_family": de["mechanism_family"],
                        "original_hypothesis": de["hypothesis"],
                        "matched_triggers": overlap,
                        "suspected_mechanism": de["suspected_mechanism"],
                    }
                )
        return matches

    def select_curiosity_probes(
        self,
        slug: str,
        *,
        budget_fraction: float = 0.08,
        wave_budget: float = 100.0,
        seed: int = 20261224,
        max_probes: int = 2,
    ) -> dict[str, Any]:
        """Reserve a 5–10% Dead-End Curiosity Budget to randomly re-probe skipped dead-end routes."""
        if budget_fraction < 0.05 or budget_fraction > 0.10:
            raise EpistemicError(
                f"curiosity budget_fraction must be between 0.05 and 0.10; got {budget_fraction}"
            )
        if wave_budget <= 0:
            raise EpistemicError("wave_budget must be positive")

        state = self.backend.get_campaign(slug)
        dead_ends = list(state.get("dead_ends", []))
        reserved = round(float(wave_budget) * float(budget_fraction), 4)
        if not dead_ends:
            selected: list[dict[str, Any]] = []
        else:
            probe_count = min(len(dead_ends), max(1, min(int(max_probes), math.ceil(len(dead_ends) * budget_fraction))))
            indexed = list(enumerate(dead_ends))
            indexed.sort(
                key=lambda item: hashlib.sha256(
                    f"{seed}:{item[1].get('id', item[0])}:{item[1].get('mechanism_family', '')}".encode("utf-8")
                ).digest()
            )
            selected = [de for _, de in indexed[:probe_count]]

        return {
            "budget_fraction": float(budget_fraction),
            "wave_budget": float(wave_budget),
            "reserved_curiosity_budget": reserved,
            "dead_end_pool_size": len(dead_ends),
            "probes": [
                {
                    "dead_end_id": de.get("id"),
                    "mechanism_family": de.get("mechanism_family"),
                    "hypothesis": de.get("hypothesis"),
                    "suspected_mechanism": de.get("suspected_mechanism"),
                    "selection_reason": "curiosity_budget_reprobe",
                }
                for de in selected
            ],
        }

    def record_curiosity_probe_outcome(
        self,
        slug: str,
        probe: dict[str, Any],
        *,
        metric_gain: float = 0.0,
        missed_win: bool | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Log a dead-end curiosity re-probe result and flag missed wins when a dead end succeeds."""
        is_missed_win = bool(metric_gain > 0.0) if missed_win is None else bool(missed_win or metric_gain > 0.0)
        outcome = {
            "dead_end_id": probe.get("dead_end_id"),
            "mechanism_family": probe.get("mechanism_family"),
            "hypothesis": probe.get("hypothesis"),
            "missed_win": is_missed_win,
            "metric_gain": round(float(metric_gain), 6),
            "evidence": dict(evidence or {}),
            "action_recommended": "reopen_mechanism_family" if is_missed_win else "keep_in_dead_end_ledger",
        }
        return self.backend.record_curiosity_probe(slug, outcome)


class SaturationMonitor:
    """Computes per-wave epistemic information gain and seals clean handovers."""

    def __init__(self, backend: EpistemicBackend) -> None:
        self.backend = backend

    def evaluate_wave(
        self,
        slug: str,
        *,
        wave: int | None = None,
        external_oracle_required: bool = False,
        residual_uncertainty: str = "",
        validating_rivals: int | None = None,
    ) -> dict[str, Any]:
        state = self.backend.get_campaign(slug)
        w = state["current_wave"] if wave is None else wave

        new_verified_gains = sum(
            1 for c in state["claims"].values() if c["wave"] == w and c["state"] == "verified_promoted"
        )
        new_falsified_families = len(
            {d["mechanism_family"] for d in state["dead_ends"] if d["wave"] == w}
        )
        new_cleared_sideways = sum(
            1
            for c in state["claims"].values()
            if c["wave"] == w and c["kind"] == "sideways_dual" and c["state"] in {"sideways_cleared", "verified_promoted"}
        )
        ig = new_verified_gains + new_falsified_families + new_cleared_sideways

        if ig == 0:
            state["zero_ig_waves"] += 1
        else:
            state["zero_ig_waves"] = 0

        limit = int(state["contract"]["saturation_waves_limit"])
        budget_hit = (
            float(state["contract"]["cu_budget"]) > 0
            and state["cu_spent"] >= float(state["contract"]["cu_budget"])
        )
        saturated = (state["zero_ig_waves"] >= limit) or external_oracle_required or budget_hit
        ship_first_ready = bool(new_verified_gains > 0 and validating_rivals == 0)

        summary = {
            "wave": w,
            "information_gain": ig,
            "new_verified_gains": new_verified_gains,
            "new_falsified_families": new_falsified_families,
            "new_cleared_sideways": new_cleared_sideways,
            "zero_ig_waves": state["zero_ig_waves"],
            "ship_first_ready": ship_first_ready,
            "recommended_action": "freeze_and_submit_wave1" if ship_first_ready else None,
            "saturated": saturated,
            "saturation_reason": (
                "budget_exhausted"
                if budget_hit
                else ("external_oracle_required" if external_oracle_required else ("zero_ig_streak" if saturated else None))
            ),
        }
        for w_entry in state["waves"]:
            if w_entry["wave"] == w:
                w_entry["ig_summary"] = summary
        self.backend._save(state)

        if saturated:
            handover = self.build_handover(slug, residual_uncertainty=residual_uncertainty or summary["saturation_reason"])
            self.backend.finalize_campaign(slug, "saturated_handover", handover_packet=handover)
            summary["handover_packet"] = handover
        return summary

    def build_handover(self, slug: str, *, residual_uncertainty: str = "") -> dict[str, Any]:
        state = self.backend.get_campaign(slug)
        survivors = [c for c in state["claims"].values() if c["state"] == "verified_promoted"]
        return {
            "campaign_slug": slug,
            "track": state["contract"]["track"],
            "cu_spent": state["cu_spent"],
            "cu_budget": state["contract"]["cu_budget"],
            "waves_completed": state["current_wave"],
            "surviving_verified_artifacts": [
                {
                    "claim_id": c["claim_id"],
                    "mechanism_family": c["mechanism_family"],
                    "claim_statement": c["claim_statement"],
                    "artifact_path": c["artifact_path"],
                    "artifact_sha256": c["artifact_sha256"],
                    "reproduction": c["reproduction"],
                }
                for c in survivors
            ],
            "nothing_survived": len(survivors) == 0,
            "dead_end_ledger": state["dead_ends"],
            "sideways_leads": list(state["sideways_leads"].values()),
            "retired_splits": state["retired_splits"],
            "basin_exits_taken": state["basin_exits"],
            "residual_uncertainty": residual_uncertainty or "External target-hardware or human ground-truth adjudication required.",
        }


@dataclass
class AllocationSlot:
    slot_index: int
    campaign_slug: str
    track: str
    gpu_tier: str
    recommended_cu_slice: float
    ucb_score: float
    urgency_multiplier: float


class ColabBurnAllocator:
    """Schedules up to 3 concurrent Colab VMs across active campaigns under a global CU cap."""

    def __init__(
        self,
        backend: EpistemicBackend,
        *,
        global_cu_cap: float = 1200.0,
        max_concurrent_vms: int = 3,
    ) -> None:
        if global_cu_cap <= 0:
            raise EpistemicError("global_cu_cap must be positive")
        self.backend = backend
        self.global_cu_cap = float(global_cu_cap)
        self.max_concurrent_vms = int(max_concurrent_vms)

    def portfolio_status(self) -> dict[str, Any]:
        campaigns = self.backend.list_campaigns()
        total_spent = round(sum(float(c.get("cu_spent", 0.0)) for c in campaigns), 4)
        remaining = max(0.0, round(self.global_cu_cap - total_spent, 4))
        return {
            "global_cu_cap": self.global_cu_cap,
            "total_cu_spent": total_spent,
            "global_cu_remaining": remaining,
            "max_concurrent_vms": self.max_concurrent_vms,
            "active_campaigns": [c["slug"] for c in campaigns if c["status"] == "active"],
        }

    def plan_quota_safe_fanout(
        self,
        *,
        requested_agents: int,
        remaining_quota_turns: int,
        expected_turns_per_agent: int = 12,
        reserve_fraction: float = 0.20,
        max_agents_per_vm: int = 2,
    ) -> dict[str, Any]:
        """Graduated F6 Multi-Agent Quota & VM Fan-Out Cap.

        Prevents launching 10+ simultaneous subagents into a synchronized 429
        quota cliff while keeping a reserve for submission/recovery turns.
        """
        req = max(1, int(requested_agents))
        rem = max(0, int(remaining_quota_turns))
        per_agent = max(1, int(expected_turns_per_agent))
        res_frac = min(0.50, max(0.0, float(reserve_fraction)))
        usable_turns = int(rem * (1.0 - res_frac))
        quota_cap = usable_turns // per_agent
        vm_cap = max(1, self.max_concurrent_vms * max(1, int(max_agents_per_vm)))
        approved = min(req, quota_cap, vm_cap)
        throttled = approved < req
        reason = (
            "quota_exhausted_defer_wave"
            if approved == 0
            else ("throttled_for_quota_and_vm_safety" if throttled else "within_quota_and_vm_budget")
        )
        return {
            "requested_agents": req,
            "approved_agents": approved,
            "throttled": throttled,
            "usable_turns": usable_turns,
            "quota_cap": quota_cap,
            "vm_cap": vm_cap,
            "reason": reason,
        }

    def allocate_slots(self, *, preferred_tiers: dict[str, str] | None = None, now_utc: datetime | None = None) -> dict[str, Any]:
        status = self.portfolio_status()
        remaining = status["global_cu_remaining"]
        if remaining <= 0.0:
            return {**status, "slots": [], "halted_reason": "global_cu_cap_reached"}

        now = now_utc or datetime.now(timezone.utc)
        active = [c for c in self.backend.list_campaigns() if c["status"] == "active"]
        scored: list[tuple[float, float, dict[str, Any]]] = []
        total_waves = max(1, sum(max(1, int(c["current_wave"])) for c in active))

        for c in active:
            camp_rem = float(c["contract"]["cu_budget"]) - float(c["cu_spent"])
            if camp_rem <= 0.0:
                continue
            ig_total = sum(
                (w.get("ig_summary") or {}).get("information_gain", 0)
                for w in c.get("waves", [])
            )
            cu_eff = max(1.0, float(c["cu_spent"]))
            n_pulls = max(1, int(c["current_wave"]))
            exploit = (ig_total + 1.0) / cu_eff
            explore = math.sqrt(2.0 * math.log(total_waves + 2.0) / n_pulls)
            urgency = self._deadline_urgency(c["contract"].get("deadline_utc"), now)
            ucb = (exploit + explore) * urgency
            scored.append((ucb, urgency, c))

        scored.sort(key=lambda x: x[0], reverse=True)
        slots: list[dict[str, Any]] = []
        tier_map = preferred_tiers or {}
        budget_pool = remaining

        for idx, (ucb, urgency, c) in enumerate(scored[: self.max_concurrent_vms], 1):
            camp_rem = max(0.0, float(c["contract"]["cu_budget"]) - float(c["cu_spent"]))
            gpu = tier_map.get(c["slug"]) or self._default_tier_for_track(c["contract"]["track"])
            slice_cu = round(min(camp_rem, budget_pool / max(1, (len(scored[: self.max_concurrent_vms]) - idx + 1)), 80.0), 2)
            budget_pool = max(0.0, budget_pool - slice_cu)
            slots.append(
                {
                    "slot_index": idx,
                    "campaign_slug": c["slug"],
                    "track": c["contract"]["track"],
                    "gpu_tier": gpu,
                    "cu_per_hour": COLAB_CU_PER_HOUR.get(gpu, 2.33),
                    "recommended_cu_slice": slice_cu,
                    "ucb_score": round(ucb, 4),
                    "urgency_multiplier": round(urgency, 2),
                }
            )
        return {**status, "slots": slots, "halted_reason": None}

    @staticmethod
    def _default_tier_for_track(track: str) -> str:
        return {
            "halo": "G4",
            "writing_9b": "G4",
            "vrc": "L4",
            "yukon_mlxfast": "A100",
            "yukon_tpow": "H100",
            "tpow": "H100",
            "cuda_hopper": "H100",
            "yukon_ecdsafail": "CPU",
            "yukon_consensus": "CPU",
            "yukon_recursion": "CPU",
            "yukon_lean": "CPU",
            "yukon_commit_golf": "CPU",
            "yukon_hashsmash": "L4",
            "yukon_curvesmash": "L4",
            "techtree_meta": "A100",
            "verifier_arena": "A100",
        }.get(track, "L4")

    @staticmethod
    def _deadline_urgency(deadline_utc: str | None, now: datetime) -> float:
        if not deadline_utc:
            return 1.0
        try:
            dt = datetime.fromisoformat(deadline_utc.replace("Z", "+00:00"))
        except ValueError:
            return 1.0
        hours_left = (dt - now).total_seconds() / 3600.0
        if hours_left <= 0:
            return 0.1
        if hours_left <= 24:
            return 3.0
        if hours_left <= 48:
            return 2.0
        if hours_left <= 168:
            return 1.35
        return 1.0


class BlindReviewRouter:
    """Generates blind failure-mode review prompts and fresh reproducer prompts."""

    def __init__(self, backend: EpistemicBackend) -> None:
        self.backend = backend

    def build_blind_review_prompts(self, slug: str, claim_id: str) -> list[dict[str, Any]]:
        state = self.backend.get_campaign(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
        claim = state["claims"][claim_id]
        prompts: list[dict[str, Any]] = []
        for mode in claim["required_failure_modes"]:
            packet = self.backend.get_blind_review_packet(slug, claim_id, mode)
            prompt = (
                f"ROLE: Blind Failure-Mode Reviewer — Assigned Mode: {mode}\n"
                "BLINDNESS RULE: You are blind to the claiming agent and to all other reviewers. "
                f"Try to BREAK the claim specifically via {mode}.\n"
                f"CLAIM STATEMENT: {packet['claim_statement']}\n"
                f"ARTIFACT PATH: {packet['artifact_path']} (sha256={packet['artifact_sha256']})\n"
                f"CONTROL METRICS: {packet['control_metrics']}\n"
                f"SHARED CONTROLS: {packet['shared_controls']}\n"
                "RUNNABLE CHECK REQUIREMENT: Prose-only objections are rejected. You MUST return an "
                "independently runnable verification_check object with {command, expected_exit_code, expected_assertion}.\n"
                "RETURN JSON: {joint_status: 'cleared'|'broken'|'uncertain', concrete_probe_run, failure_found, "
                "residual_uncertainty, verification_check: {command, expected_exit_code, expected_assertion}}"
            )
            prompts.append({"failure_mode": mode, "packet": packet, "prompt": prompt})
        return prompts


class TwoSessionReviewerCalibrator:
    """Calibrates blind failure-mode reviewers across two strictly separate blind sessions.

    Session A (defective candidate): reviewer must identify the defect and emit
    an independently runnable verification_check that reproduces it.
    Session B (repaired candidate): the exact same check (matching SHA-256) must
    pass AND the reviewer must clear the repair.
    Tracks per-reviewer TPR/FPR and flags/retires noisy over-objecting reviewers.
    """

    def __init__(self, backend: EpistemicBackend) -> None:
        self.backend = backend

    def calibrate_live_pair(
        self,
        slug: str,
        *,
        reviewer_id: str,
        failure_mode: str,
        session_a_id: str,
        session_a_joint_status: str,
        verification_check: dict[str, Any],
        defective_cwd: str | Path,
        session_b_id: str,
        session_b_joint_status: str,
        repaired_cwd: str | Path,
        max_false_positive_rate: float = 0.25,
        min_true_positive_rate: float = 0.70,
        min_trials_for_retirement: int = 2,
    ) -> dict[str, Any]:
        """Run the reviewer's exact verification_check against defective (A) and repaired (B) workdirs."""
        validated = validate_verification_check(verification_check)
        run_a = run_verification_check(validated, cwd=defective_cwd)
        # On the defective candidate, the check reproduces the defect if it matches the reviewer's expected failure check.
        # On the repaired candidate, the exact same check must flip (repaired passes when check exits 0 or stops failing).
        run_b = run_verification_check(validated, cwd=repaired_cwd)
        repaired_check_passed = (run_b["actual_exit_code"] == 0) if validated["expected_exit_code"] != 0 else (not run_b["passed"])

        result = self.backend.record_reviewer_calibration(
            slug,
            reviewer_id=reviewer_id,
            failure_mode=failure_mode,
            session_a={
                "session_id": session_a_id,
                "joint_status": session_a_joint_status,
                "verification_check": validated,
                "check_reproduced_defect": run_a["passed"],
            },
            session_b={
                "session_id": session_b_id,
                "joint_status": session_b_joint_status,
                "verification_check": validated,
                "check_passed_on_repair": repaired_check_passed,
            },
            max_false_positive_rate=max_false_positive_rate,
            min_true_positive_rate=min_true_positive_rate,
            min_trials_for_retirement=min_trials_for_retirement,
        )
        result["session_a_execution"] = run_a
        result["session_b_execution"] = run_b
        return result

    def retired_reviewers(self, slug: str) -> list[str]:
        state = self.backend.get_campaign(slug)
        cals = state.get("reviewer_calibrations", {})
        return sorted(rid for rid, stats in cals.items() if isinstance(stats, dict) and stats.get("status") == "retired")

    def build_reproducer_prompt(self, slug: str, claim_id: str) -> dict[str, Any]:
        packet = self.backend.get_reproducer_packet(slug, claim_id)
        prompt = (
            "ROLE: Fresh Independent Reproducer\n"
            "RULE: You have zero access to claimant reasoning or reviewer logs. "
            "Reproduce the claimed result from scratch using ONLY the statement and artifact below.\n"
            f"CLAIM STATEMENT: {packet['claim_statement']}\n"
            f"ARTIFACT PATH: {packet['artifact_path']} (sha256={packet['artifact_sha256']})\n"
            f"SHARED CONTROLS: {packet['shared_controls']}\n"
            "RETURN JSON: {reproduced: bool, measured_baseline, measured_candidate, discrepancy, verdict: 'promote'|'reject'|'inconclusive'}"
        )
        return {"packet": packet, "prompt": prompt}


class ControlEvolutionProbe:
    """Upgrades shared controls when surviving claims expose under-certification."""

    def __init__(self, backend: EpistemicBackend) -> None:
        self.backend = backend

    def record_control_upgrade(
        self,
        slug: str,
        *,
        trigger_claim_id: str,
        new_probes: list[str],
        rationale: str,
    ) -> dict[str, Any]:
        if not new_probes:
            raise EpistemicError("Control evolution requires at least one new probe or invariant")
        state = self.backend.get_campaign(slug)
        latest = state["control_versions"][-1]
        next_ver = latest["version"] + 1
        updated_controls = dict(latest["controls"])
        existing_probes = list(updated_controls.get("adversarial_probes", []))
        updated_controls["adversarial_probes"] = sorted(set(existing_probes) | set(new_probes))
        entry = {
            "version": next_ver,
            "trigger_claim_id": trigger_claim_id,
            "controls": updated_controls,
            "new_probes": new_probes,
            "rationale": rationale,
        }
        state["control_versions"].append(entry)
        state["contract"]["shared_controls"] = updated_controls
        self.backend._emit_event(
            state,
            "controls_evolved",
            actor_role="control_evolution",
            payload=entry,
        )
        self.backend._save(state)
        return entry

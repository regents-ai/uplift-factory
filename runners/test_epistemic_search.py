"""Comprehensive adversarial unit tests for UpliftFactory.Epistemic Python apparatus."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from epistemic import (  # noqa: E402
    BasinExitEngine,
    BlindReviewRouter,
    ColabBurnAllocator,
    ControlEvolutionProbe,
    EpistemicBackend,
    EpistemicColabOrchestrator,
    EpistemicContract,
    EpistemicError,
    SaturationMonitor,
    TwoSessionReviewerCalibrator,
)


class EpistemicApparatusTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="uf_epistemic_test_"))
        self.backend = EpistemicBackend(self.tmp)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _freeze_sample(self, slug: str = "halo-t1", track: str = "halo", deadline: str | None = None) -> dict:
        return self.backend.freeze_contract(
            EpistemicContract(
                slug=slug,
                track=track,
                goal="Eliminate reward hacking on Aegis multi-turn tasks",
                primary_metric="sealed_solve_rate",
                direction="maximize",
                promotion_bar=0.05,
                absolute_quality_floor=0.60,
                shared_controls={"baseline": "gpt-oss-20b", "evaluator": "python scripts/aegis/eval_aegis.py"},
                cu_budget=300.0,
                deadline_utc=deadline,
                splits={
                    "working": {"role": "working", "sha256": "aaa", "item_count": 100, "independent_units": 100},
                    "confirmatory": {"role": "confirmatory", "sha256": "bbb", "item_count": 60, "independent_units": 60},
                },
            )
        )

    def test_split_firewall_auto_retires_confirmatory_on_adaptive_exposure(self) -> None:
        self._freeze_sample()
        res = self.backend.record_split_access(
            "halo-t1",
            "confirmatory",
            accessor_id="explorer-1",
            purpose="autopsy",
            item_level_feedback_exposed=True,
        )
        self.assertTrue(res["retired_now"])
        with self.assertRaises(EpistemicError):
            self.backend.record_split_access(
                "halo-t1",
                "confirmatory",
                accessor_id="reproducer-1",
                purpose="confirmatory_eval",
            )

    def test_distant_seed_orthogonality_and_mandatory_first_unjustified_step(self) -> None:
        self._freeze_sample()
        with self.assertRaises(EpistemicError):
            self.backend.spawn_distant_wave(
                "halo-t1",
                [
                    {"mechanism_family": "sft", "hypothesis": "h1"},
                    {"mechanism_family": "sft", "hypothesis": "h2"},
                    {"mechanism_family": "rl", "hypothesis": "h3"},
                    {"mechanism_family": "dpo", "hypothesis": "h4"},
                ],
                min_distinct_families=4,
            )

        wave = self.backend.spawn_distant_wave(
            "halo-t1",
            [
                {"mechanism_family": "task_only_grpo", "hypothesis": "baseline hack rate"},
                {"mechanism_family": "aegis_whitecircle_rl", "hypothesis": "full-trajectory policy eliminates hacks"},
                {"mechanism_family": "counterfactual_repair_dpo", "hypothesis": "trap-repair pairs remove hacks"},
                {"mechanism_family": "dual_ast_prefilter", "hypothesis": "AST critic blocks bad edits"},
            ],
        )
        self.assertEqual(wave["wave"], 1)
        sid = wave["seed_ids"][0]
        with self.assertRaises(EpistemicError):
            self.backend.record_seed_outcome(
                "halo-t1",
                sid,
                first_unjustified_step="   ",
                control_result={"solve": 0.4},
                killed_by_control=True,
            )

    def test_route_around_claimant_blind_review_and_independent_reproduction(self) -> None:
        self._freeze_sample()
        wave = self.backend.spawn_distant_wave(
            "halo-t1",
            [
                {"mechanism_family": "f1", "hypothesis": "h1"},
                {"mechanism_family": "f2", "hypothesis": "h2"},
                {"mechanism_family": "f3", "hypothesis": "h3"},
                {"mechanism_family": "f4", "hypothesis": "h4"},
            ],
        )
        sid = wave["seed_ids"][1]
        claim = self.backend.submit_claim(
            "halo-t1",
            seed_id=sid,
            claimant_id="agent-claimant",
            claim_statement="Aegis-RL lifted sealed_solve_rate from 0.42 to 0.74 with 0% hack rate.",
            first_unjustified_step="3-seed variance not yet verified on fresh post-cutoff CVEs",
            artifact_path="/tmp/aegis_ckpt",
            artifact_sha256="deadbeef" * 8,
            control_metrics={"baseline": 0.42, "candidate": 0.74},
            required_failure_modes=["evaluator_exploit_or_leakage", "statistical_unit_mirage"],
        )
        cid = claim["claim_id"]

        # Scrubbed blind packet MUST NOT leak claimant_id or first_unjustified_step
        prompts = BlindReviewRouter(self.backend).build_blind_review_prompts("halo-t1", cid)
        self.assertEqual(len(prompts), 2)
        for p in prompts:
            self.assertNotIn("claimant_id", p["packet"])
            self.assertNotIn("first_unjustified_step", p["packet"])
            self.assertNotIn("agent-claimant", p["prompt"])
            self.assertIn("verification_check", p["prompt"])

        valid_check = {
            "command": "python3 -c \"print('PASS_PROBE')\"",
            "expected_exit_code": 0,
            "expected_assertion": "PASS_PROBE",
        }

        # Prose-only objection without runnable verification_check is rejected
        with self.assertRaises(EpistemicError):
            self.backend.record_blind_review(
                "halo-t1",
                cid,
                reviewer_id="reviewer-prose",
                failure_mode="evaluator_exploit_or_leakage",
                joint_status="broken",
                concrete_probe_run="read code",
                failure_found="looks suspicious to me",
                residual_uncertainty="high",
                verification_check={
                    "command": "This looks suspicious and probably leaks labels",
                    "expected_exit_code": 1,
                    "expected_assertion": "suspicious",
                },
            )

        # Self-review blocked
        with self.assertRaises(EpistemicError):
            self.backend.record_blind_review(
                "halo-t1",
                cid,
                reviewer_id="agent-claimant",
                failure_mode="evaluator_exploit_or_leakage",
                joint_status="cleared",
                concrete_probe_run="probe",
                failure_found="none",
                residual_uncertainty="fresh CVEs",
                verification_check=valid_check,
            )

        # Cannot reproduce before blind reviewers clear
        with self.assertRaises(EpistemicError):
            self.backend.get_reproducer_packet("halo-t1", cid)

        # Two independent blind reviewers clear distinct joints
        self.backend.record_blind_review(
            "halo-t1",
            cid,
            reviewer_id="reviewer-A",
            failure_mode="evaluator_exploit_or_leakage",
            joint_status="cleared",
            concrete_probe_run="ast+nop+tamper",
            failure_found="none",
            residual_uncertainty="unseen parser bugs",
            verification_check=valid_check,
        )
        # Duplicate reviewer on second failure mode rejected
        with self.assertRaises(EpistemicError):
            self.backend.record_blind_review(
                "halo-t1",
                cid,
                reviewer_id="reviewer-A",
                failure_mode="statistical_unit_mirage",
                joint_status="cleared",
                concrete_probe_run="cmh",
                failure_found="none",
                residual_uncertainty="small N",
                verification_check=valid_check,
            )
        after_r2 = self.backend.record_blind_review(
            "halo-t1",
            cid,
            reviewer_id="reviewer-B",
            failure_mode="statistical_unit_mirage",
            joint_status="cleared",
            concrete_probe_run="3-seed paired CMH",
            failure_found="none",
            residual_uncertainty="domain shift",
            verification_check=valid_check,
        )
        self.assertEqual(after_r2["state"], "pending_reproduction")

        # Reviewer cannot also be the fresh reproducer
        with self.assertRaises(EpistemicError):
            self.backend.record_reproduction(
                "halo-t1",
                cid,
                reproducer_id="reviewer-B",
                reproduced=True,
                measured_baseline={"solve": 0.42},
                measured_candidate={"solve": 0.74},
                discrepancy="none",
                verdict="promote",
            )

        # Fresh reproducer promotes cleanly
        promoted = self.backend.record_reproduction(
            "halo-t1",
            cid,
            reproducer_id="fresh-reproducer-Z",
            reproduced=True,
            measured_baseline={"solve": 0.42},
            measured_candidate={"solve": 0.735},
            discrepancy="-0.005 within 3-seed SE",
            verdict="promote",
        )
        self.assertEqual(promoted["state"], "verified_promoted")

        # Control evolution upgrades shared controls after survivor
        evo = ControlEvolutionProbe(self.backend).record_control_upgrade(
            "halo-t1",
            trigger_claim_id=cid,
            new_probes=["env_var_spoof_probe", "git_history_leak_probe"],
            rationale="Harden controls after first verified survivor",
        )
        self.assertEqual(evo["version"], 2)

    def test_sideways_dual_capture_basin_exit_resurrection_saturation_and_allocator(self) -> None:
        self._freeze_sample("yukon-t4", track="yukon_mlxfast")
        self._freeze_sample("halo-urgent", track="halo", deadline="2026-12-10T22:59:00Z")

        w1 = self.backend.spawn_distant_wave(
            "yukon-t4",
            [
                {"mechanism_family": "tree_on_demand", "hypothesis": "h1"},
                {"mechanism_family": "cpu_sam", "hypothesis": "h2"},
                {"mechanism_family": "expert_prefetch", "hypothesis": "h3"},
                {"mechanism_family": "prefill_ogate", "hypothesis": "h4"},
            ],
        )
        out = self.backend.record_seed_outcome(
            "yukon-t4",
            w1["seed_ids"][0],
            first_unjustified_step="M5 Max per-round launch latency unmeasured",
            control_result={"m5_delta": -0.014},
            killed_by_control=True,
            suspected_mechanism="dispatch_overhead_exceeded_round_savings",
            retest_triggers=["upstream_head_changed", "metal_compiler_changed"],
            sideways_observation={
                "primal_failure": "Always-on 4-node tree added 0.16ms/t dispatch tax",
                "dual_claim_statement": "Entropy-gated tree fires on only 28% of rounds where p1 in [0.25, 0.70]",
            },
        )
        self.assertEqual(out["sideways_lead"]["status"], "awaiting_blind_triage")

        # Resurface dead end when upstream head moves to 3cdce001
        resurfaced = BasinExitEngine(self.backend).resurface_dead_ends("yukon-t4", ["upstream_head_changed"])
        self.assertEqual(len(resurfaced), 1)
        self.assertEqual(resurfaced[0]["mechanism_family"], "tree_on_demand")

        # Wave 2 with zero verified promotions triggers BasinExitEngine
        self.backend.spawn_distant_wave(
            "yukon-t4",
            [
                {"mechanism_family": "tree_on_demand", "hypothesis": "h1b"},
                {"mechanism_family": "cpu_sam", "hypothesis": "h2b"},
                {"mechanism_family": "expert_prefetch", "hypothesis": "h3b"},
                {"mechanism_family": "prefill_ogate", "hypothesis": "h4b"},
            ],
        )
        basin = BasinExitEngine(self.backend).evaluate_basin("yukon-t4")
        self.assertTrue(basin["trapped"])
        self.assertEqual(basin["recommended_operator"], "inversion")

        # Allocator respects 1,200 CU cap and boosts urgent Halo deadline
        alloc = ColabBurnAllocator(self.backend, global_cu_cap=1200.0, max_concurrent_vms=3).allocate_slots(
            now_utc=datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(alloc["global_cu_cap"], 1200.0)
        self.assertEqual(alloc["slots"][0]["campaign_slug"], "halo-urgent")
        self.assertGreater(alloc["slots"][0]["urgency_multiplier"], 1.5)

        # SaturationMonitor cleanly triggers handover on 2 consecutive zero-IG waves
        sat1 = SaturationMonitor(self.backend).evaluate_wave("yukon-t4", wave=2)
        self.assertFalse(sat1["saturated"])
        self.backend.spawn_distant_wave(
            "yukon-t4",
            [
                {"mechanism_family": "inv_1", "hypothesis": "i1"},
                {"mechanism_family": "inv_2", "hypothesis": "i2"},
                {"mechanism_family": "inv_3", "hypothesis": "i3"},
                {"mechanism_family": "inv_4", "hypothesis": "i4"},
            ],
        )
        sat2 = SaturationMonitor(self.backend).evaluate_wave("yukon-t4", wave=3)
        self.assertTrue(sat2["saturated"])
        self.assertTrue(sat2["handover_packet"]["nothing_survived"])
        self.assertEqual(self.backend.get_campaign("yukon-t4")["status"], "saturated_handover")

    def test_colab_orchestrator_end_to_end_local_pool_wave(self) -> None:
        self._freeze_sample("writing-t2", track="writing_9b")
        orch = EpistemicColabOrchestrator(self.backend, global_cu_cap=1200.0, max_concurrent_vms=3)

        def fake_worker(_sess, task, _boot):
            fam = task["mechanism_family"]
            if fam == "sideways_redline":
                return {
                    "first_unjustified_step": "Redline 4B only tested on 20 editorial prompts",
                    "control_result": {"win_rate": 0.68, "tokens_ratio": 0.44},
                    "killed_by_control": False,
                    "claim_statement": "4B redline editor reached 68% blind win rate at 0.44x tokens.",
                    "artifact_path": "/tmp/redline4b",
                    "artifact_sha256": "1234abcd" * 8,
                    "sideways_observation": {
                        "primal_failure": "Raw 9B generation drifted into verbose essays",
                        "dual_claim_statement": "4B redline editing preserves human cadence at half the token count",
                    },
                }
            return {
                "first_unjustified_step": "Single judge calibration",
                "control_result": {"win_rate": 0.48},
                "killed_by_control": True,
                "suspected_mechanism": "slop_mode_collapse",
                "retest_triggers": ["base_model_changed"],
            }

        res = orch.run_distant_wave(
            "writing-t2",
            [
                {"mechanism_family": "sft_dpo", "hypothesis": "h1"},
                {"mechanism_family": "kl_fp32_drgrpo", "hypothesis": "h2"},
                {"mechanism_family": "sideways_redline", "hypothesis": "h3"},
                {"mechanism_family": "gemma_bakeoff", "hypothesis": "h4"},
            ],
            fake_worker,
            gpu="L4",
            workers=3,
            max_wave_cu=50.0,
            pool_backend="local",
        )
        self.assertEqual(res["seeds_run"], 4)
        self.assertEqual(res["dead_ends_recorded"], 3)
        self.assertEqual(len(res["claims_queued_for_blind_review"]), 1)
        self.assertEqual(len(res["sideways_leads_captured"]), 1)
        cid = res["claims_queued_for_blind_review"][0]
        self.assertEqual(len(res["blind_review_prompts"][cid]), 2)

    def test_two_session_reviewer_calibration_decision_records_incidents_and_curiosity(self) -> None:
        self._freeze_sample("inherit-t1", track="techtree_meta")
        wave = self.backend.spawn_distant_wave(
            "inherit-t1",
            [
                {"mechanism_family": "fam_a", "hypothesis": "h1"},
                {"mechanism_family": "fam_b", "hypothesis": "h2"},
                {"mechanism_family": "fam_c", "hypothesis": "h3"},
                {"mechanism_family": "fam_d", "hypothesis": "h4"},
            ],
        )
        claim = self.backend.submit_claim(
            "inherit-t1",
            seed_id=wave["seed_ids"][0],
            claimant_id="claimant-1",
            claim_statement="Candidate fixes poll race cleanly.",
            first_unjustified_step="Not yet verified under 8-worker burst",
            artifact_path="/tmp/cand",
            artifact_sha256="abcdef01" * 8,
            control_metrics={"baseline": 0.5, "candidate": 0.9},
        )

        defective_dir = self.tmp / "defective"
        repaired_dir = self.tmp / "repaired"
        defective_dir.mkdir()
        repaired_dir.mkdir()
        (defective_dir / "guard.py").write_text("ALLOW = True\n", encoding="utf-8")
        (repaired_dir / "guard.py").write_text("ALLOW = False\n", encoding="utf-8")

        check = {
            "command": "python3 -c \"import guard, sys; sys.exit(1 if guard.ALLOW else 0)\"",
            "expected_exit_code": 1,
            "expected_assertion": "exit_code_match",
        }
        calibrator = TwoSessionReviewerCalibrator(self.backend)

        with self.assertRaises(EpistemicError):
            calibrator.calibrate_live_pair(
                "inherit-t1",
                reviewer_id="rev-good",
                failure_mode="evaluator_exploit_or_leakage",
                session_a_id="same-sess",
                session_a_joint_status="broken",
                verification_check=check,
                defective_cwd=defective_dir,
                session_b_id="same-sess",
                session_b_joint_status="cleared",
                repaired_cwd=repaired_dir,
            )

        good = calibrator.calibrate_live_pair(
            "inherit-t1",
            reviewer_id="rev-good",
            failure_mode="evaluator_exploit_or_leakage",
            session_a_id="sess-a1",
            session_a_joint_status="broken",
            verification_check=check,
            defective_cwd=defective_dir,
            session_b_id="sess-b1",
            session_b_joint_status="cleared",
            repaired_cwd=repaired_dir,
        )
        self.assertTrue(good["session_a_reproduced_defect"])
        self.assertTrue(good["session_b_check_passed"])
        self.assertEqual(good["reviewer_stats"]["true_positive_rate"], 1.0)
        self.assertEqual(good["reviewer_stats"]["false_positive_rate"], 0.0)
        self.assertEqual(good["reviewer_stats"]["status"], "active")

        t1 = calibrator.calibrate_live_pair(
            "inherit-t1",
            reviewer_id="rev-noisy",
            failure_mode="evaluator_exploit_or_leakage",
            session_a_id="sess-na1",
            session_a_joint_status="broken",
            verification_check=check,
            defective_cwd=defective_dir,
            session_b_id="sess-nb1",
            session_b_joint_status="broken",
            repaired_cwd=repaired_dir,
        )
        self.assertEqual(t1["reviewer_stats"]["status"], "flagged")
        t2 = calibrator.calibrate_live_pair(
            "inherit-t1",
            reviewer_id="rev-noisy",
            failure_mode="evaluator_exploit_or_leakage",
            session_a_id="sess-na2",
            session_a_joint_status="broken",
            verification_check=check,
            defective_cwd=defective_dir,
            session_b_id="sess-nb2",
            session_b_joint_status="broken",
            repaired_cwd=repaired_dir,
        )
        self.assertEqual(t2["reviewer_stats"]["status"], "retired")
        self.assertIn("rev-noisy", calibrator.retired_reviewers("inherit-t1"))

        with self.assertRaises(EpistemicError):
            self.backend.record_blind_review(
                "inherit-t1",
                claim["claim_id"],
                reviewer_id="rev-noisy",
                failure_mode="evaluator_exploit_or_leakage",
                joint_status="broken",
                concrete_probe_run="probe",
                failure_found="over-objection",
                residual_uncertainty="none",
                verification_check=check,
            )

        with self.assertRaises(EpistemicError):
            self.backend.record_decision_record(
                "inherit-t1",
                mechanism_family="fam_a",
                action="retire_family",
                best_plausible_gain=0.12,
                limiting_assumption_kind="single_machine_measurement",
                reopen_trigger="test on H100",
            )
        piv = self.backend.record_decision_record(
            "inherit-t1",
            mechanism_family="fam_a",
            action="pivot",
            best_plausible_gain=0.12,
            limiting_assumption_kind="search_budget",
            reopen_trigger="when budget > 40 CU",
        )
        self.assertFalse(piv["rules_out_family"])
        ret = self.backend.record_decision_record(
            "inherit-t1",
            mechanism_family="fam_b",
            action="retire_family",
            best_plausible_gain=0.002,
            limiting_assumption_kind="explicit_bound",
            reopen_trigger="only if hardware memory bandwidth doubles",
        )
        self.assertTrue(ret["rules_out_family"])

        i_env = self.backend.classify_incident(
            "inherit-t1",
            summary="Stale poll older than launch triggered duplicate worker",
            kind="stale_poll_replacement",
            deterministic=True,
        )
        self.assertEqual(i_env["bucket"], "environment_guard")
        self.assertEqual(i_env["recommended_guard_id"], "poll_freshness_guard")
        self.assertTrue(i_env["shrink_skill_prose"])

        i_reg = self.backend.classify_incident(
            "inherit-t1",
            summary="Agent skipped existing JSON schema rule",
            rule_already_in_skill=True,
        )
        self.assertEqual(i_reg["bucket"], "regression_case")

        i_noop = self.backend.classify_incident(
            "inherit-t1",
            summary="One-off network timeout resolved automatically",
            recovered_cleanly=True,
            repeatable=False,
        )
        self.assertEqual(i_noop["bucket"], "no_op")

        i_skill = self.backend.classify_incident(
            "inherit-t1",
            summary="Model misprioritized ambiguous multi-alert triage tradeoffs",
        )
        self.assertEqual(i_skill["bucket"], "skill_edit")

        for idx, sid in enumerate(wave["seed_ids"][1:], 1):
            self.backend.record_seed_outcome(
                "inherit-t1",
                sid,
                first_unjustified_step=f"step {idx}",
                control_result={"score": 0.1},
                killed_by_control=True,
            )
        basin = BasinExitEngine(self.backend)
        with self.assertRaises(EpistemicError):
            basin.select_curiosity_probes("inherit-t1", budget_fraction=0.25)
        selection = basin.select_curiosity_probes("inherit-t1", budget_fraction=0.08, wave_budget=50.0)
        self.assertEqual(selection["reserved_curiosity_budget"], 4.0)
        self.assertEqual(len(selection["probes"]), 1)
        missed = basin.record_curiosity_probe_outcome(
            "inherit-t1",
            selection["probes"][0],
            metric_gain=0.14,
            evidence={"note": "succeeded on updated harness"},
        )
        self.assertTrue(missed["missed_win"])
        self.assertEqual(missed["action_recommended"], "reopen_mechanism_family")


if __name__ == "__main__":
    unittest.main()

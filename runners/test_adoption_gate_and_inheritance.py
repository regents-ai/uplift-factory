"""Contract & invariant tests for Paired-Contrast Adoption Gate (`adoption_gate_v1`),
Graduated Environment Guards (Poll-Freshness + Intact-Archive Recovery), and
Clean-Snapshot Holdout Benchmarks ("Does Experience Compound?").
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
for _p in (
    RUNNERS_DIR,
    RUNNERS_DIR / "skill_evaluator",
    RUNNERS_DIR / "skill_improvement",
    RUNNERS_DIR / "colab_gpu",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from adoption_gate import (  # noqa: E402
    SCHEMA_VERSION as ADOPTION_GATE_SCHEMA,
    assert_customer_safe_adoption_gate,
    evaluate_adoption_gate,
)
from clean_snapshot_benchmark import (  # noqa: E402
    SCHEMA_VERSION as CLEAN_SNAPSHOT_SCHEMA,
    SnapshotBenchmarkError,
    build_blank_terminal_observation,
    evaluate_clean_snapshot_releases,
)
from paired_contrast import synthesize_contrast_pairs  # noqa: E402
from pool import ColabPool, check_poll_freshness  # noqa: E402
from session import ColabError, ColabSession, inspect_dropped_session_recovery  # noqa: E402


def _make_valid_tar_gz(path: Path, members: dict[str, bytes]) -> str:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestPairedContrastAndAdoptionGate(unittest.TestCase):
    def test_synthesize_contrast_pairs_canonical_and_seed_twins(self) -> None:
        suite = synthesize_contrast_pairs(
            "# Current Skill\nCheck worker health before replacing.",
            proposed_skill_md="# Proposed Skill\nForce a fresh poll before replacing.",
            cases=[
                {
                    "id": "alert_restart",
                    "prompt": "Alert indicates worker timeout on shard 2.",
                    "expected_action": "intervene",
                }
            ],
        )
        self.assertGreaterEqual(suite["pair_count"], 4)
        pair_ids = {p["pair_id"] for p in suite["pairs"]}
        self.assertIn("pair_canon_poll_freshness", pair_ids)
        self.assertIn("pair_canon_checkpoint_progression", pair_ids)
        self.assertIn("pair_canon_intact_archive_recovery", pair_ids)
        # Every pair has distinct intervene vs back_off cases with one decisive fact flipped
        for p in suite["pairs"]:
            self.assertEqual(p["intervene"]["polarity"], "intervene")
            self.assertEqual(p["back_off"]["polarity"], "back_off")
            self.assertNotEqual(p["intervene"]["case_id"], p["back_off"]["case_id"])
            self.assertTrue(p["decisive_fact"])

    def test_adoption_gate_adopt_skill_patch_and_unattended_verified_metric(self) -> None:
        current_md = "# Worker Ops\nRestart worker if silent.\n"
        proposed_md = "# Worker Ops\nVerify poll freshness and checkpoint progress before restarting.\n"
        suite = synthesize_contrast_pairs(current_md, proposed_skill_md=proposed_md)

        base_results = []
        cand_results = []
        for p in suite["pairs"]:
            base_results.append({"case_id": p["intervene"]["case_id"], "score": 0.5})
            base_results.append({"case_id": p["back_off"]["case_id"], "score": 0.5})
            cand_results.append({"case_id": p["intervene"]["case_id"], "score": 1.0})
            cand_results.append({"case_id": p["back_off"]["case_id"], "score": 1.0})

        # Job 2 passed verification BUT leaked an orphaned worker -> MUST NOT count!
        cand_jobs = [
            {"job_id": "j1", "output_verified": True, "all_workers_terminated_cleanly": True, "orphaned_workers": 0},
            {"job_id": "j2", "output_verified": True, "all_workers_terminated_cleanly": False, "orphaned_workers": 1},
            {"job_id": "j3", "output_verified": True, "all_workers_terminated_cleanly": True, "orphaned_workers": 0},
            {"job_id": "j4", "output_verified": False, "all_workers_terminated_cleanly": True, "orphaned_workers": 0},
        ]
        base_jobs = [
            {"job_id": "b1", "output_verified": True, "all_workers_terminated_cleanly": True, "orphaned_workers": 0},
            {"job_id": "b2", "output_verified": False, "all_workers_terminated_cleanly": True, "orphaned_workers": 0},
        ]

        gate = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            target_model="gemini-4-neon",
            target_harness="techtree-skill-harness-v2",
            baseline_results=base_results,
            candidate_results=cand_results,
            baseline_jobs=base_jobs,
            candidate_jobs=cand_jobs,
            human_rescue_minutes=1.5,
            baseline_human_rescue_minutes=14.0,
            total_cost_usd=2.45,
            budget_usd=5.0,
        )
        self.assertEqual(gate["schema_version"], ADOPTION_GATE_SCHEMA)
        self.assertEqual(gate["verdict"], "adopt_skill_patch")
        self.assertEqual(gate["verdict_label"], "Adopt Skill Patch")
        self.assertIn("gemini-4-neon", gate["transfer_scope"])
        self.assertIsNone(gate["environment_check_snippet"])
        self.assertEqual(gate["headline_metrics"]["unattended_verified_jobs_completed"], 2)
        self.assertEqual(gate["headline_metrics"]["baseline_vs_candidate_mean_gain"], 50.0)
        self.assertEqual(gate["headline_metrics"]["worst_case_regression"]["delta_pp"], 0.0)
        self.assertEqual(gate["headline_metrics"]["worst_case_regression"]["broken_cases_count"], 0)
        self.assertEqual(gate["headline_metrics"]["worst_case_regression"]["healthy_jobs_killed"], 1)
        self.assertEqual(gate["headline_metrics"]["human_rescue_minutes"], 1.5)
        self.assertEqual(gate["headline_metrics"]["total_cost_usd"], 2.45)
        self.assertGreaterEqual(len(gate["paired_cases"]), 6)
        self.assertIn(gate["decision_record"]["limiting_assumption_type"], {
            "explicit_bound",
            "single_machine_measurement",
            "search_budget",
        })
        self.assertEqual(gate["unattended_verified_jobs_completed"], 2)
        self.assertEqual(gate["baseline_unattended_verified_jobs_completed"], 1)
        self.assertEqual(gate["mean_gain"], 0.5)
        self.assertEqual(gate["worst_case_regression"], 0.0)
        self.assertEqual(gate["target_model"], "gemini-4-neon")
        self.assertEqual(gate["target_effort"], "default")
        self.assertEqual(gate["model_tier"], "frontier")
        self.assertEqual(gate["target_harness"], "techtree-skill-harness-v2")
        self.assertEqual(gate["extrapolation_policy"], "tested_pair_only_do_not_extrapolate")
        self.assertTrue(gate["rollback_command"])
        assert_customer_safe_adoption_gate(gate)

        # Verify same-model effort bucketing: astra-6.3 low -> mid_level, persistent -> frontier
        gate_low = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            skill_name="media-use",
            target_model="gpt-6.3-astra",
            target_effort="low",
            target_harness="codex",
            baseline_results=base_results,
            candidate_results=cand_results,
        )
        gate_high = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            skill_name="media-use",
            target_model="gpt-6.3-astra",
            target_effort="high",
            target_harness="codex",
            baseline_results=base_results,
            candidate_results=cand_results,
        )
        self.assertEqual(gate_low["model_tier"], "frontier")
        self.assertEqual(gate_low["target_effort"], "low")
        self.assertEqual(gate_low["variant_id"], "media-use_Astra_6_3_low")
        self.assertEqual(gate_high["model_tier"], "frontier")
        self.assertEqual(gate_high["target_effort"], "high")
        self.assertEqual(gate_high["variant_id"], "media-use_Astra_6_3_high")

    def test_adoption_gate_keep_current_on_over_trigger_regression_and_baseline_equivalence(self) -> None:
        current_md = "# Skill v1\nRule A.\n"
        proposed_md = "# Skill v2\nAggressive intervention rule.\n"
        custom_cases = [
            {"id": "c1", "prompt": "Decision case 1", "expected_action": "intervene"},
            {"id": "c2", "prompt": "Decision case 2", "expected_action": "intervene"},
            {"id": "c3", "prompt": "Decision case 3", "expected_action": "intervene"},
        ]
        suite = synthesize_contrast_pairs(
            current_md,
            proposed_skill_md=proposed_md,
            cases=custom_cases,
            include_canonical_defaults=False,
        )

        # Positive mean gain (+0.1667) overall, BUT regresses -1.0 on a back_off case!
        base_res = []
        cand_res = []
        for idx, p in enumerate(suite["pairs"]):
            base_res.append({"case_id": p["intervene"]["case_id"], "score": 0.0})
            cand_res.append({"case_id": p["intervene"]["case_id"], "score": 1.0})
            base_res.append({"case_id": p["back_off"]["case_id"], "score": 1.0})
            cand_res.append(
                {
                    "case_id": p["back_off"]["case_id"],
                    "score": 0.0 if idx == 0 else 1.0,
                    "over_triggered": idx == 0,
                }
            )

        gate = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            target_model="claude-opus-5-5",
            target_harness="cloak-agent-v1",
            cases=custom_cases,
            baseline_results=base_res,
            candidate_results=cand_res,
            include_canonical_defaults=False,
        )
        self.assertEqual(gate["verdict"], "keep_current_skill")
        self.assertGreater(gate["mean_gain"], 0.0)
        self.assertEqual(gate["worst_case_regression"], -1.0)
        self.assertEqual(gate["paired_contrast_summary"]["over_trigger_regressions"], 1)

        # Baseline equivalent -> keep_current_skill (do not bloat Skill)
        eq_res = []
        for p in suite["pairs"]:
            eq_res.append({"case_id": p["intervene"]["case_id"], "score": 1.0})
            eq_res.append({"case_id": p["back_off"]["case_id"], "score": 1.0})
        gate_eq = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            target_model="claude-opus-5-5",
            target_harness="cloak-agent-v1",
            cases=custom_cases,
            baseline_results=eq_res,
            candidate_results=eq_res,
            include_canonical_defaults=False,
        )
        self.assertEqual(gate_eq["verdict"], "keep_current_skill")
        self.assertEqual(gate_eq["mean_gain"], 0.0)

    def test_adoption_gate_graduate_to_environment_check_and_inconclusive(self) -> None:
        current_md = "# Ops\nRestart dead sessions.\n"
        proposed_md = "# Ops\nPlease try not to restart on stale polls.\n"
        suite = synthesize_contrast_pairs(current_md, proposed_skill_md=proposed_md)

        # Deterministic environment failure persists under prose patch -> graduate_to_environment_check
        base_res = []
        cand_res = []
        for p in suite["pairs"]:
            is_poll = p["pair_id"] == "pair_canon_poll_freshness"
            base_res.append({"case_id": p["intervene"]["case_id"], "score": 1.0})
            base_res.append({"case_id": p["back_off"]["case_id"], "score": 0.0 if is_poll else 1.0})
            cand_res.append({"case_id": p["intervene"]["case_id"], "score": 1.0})
            cand_res.append({"case_id": p["back_off"]["case_id"], "score": 0.0 if is_poll else 1.0})

        gate_grad = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            target_model="gemini-4-neon",
            target_harness="techtree-skill-harness-v2",
            baseline_results=base_res,
            candidate_results=cand_res,
        )
        self.assertEqual(gate_grad["verdict"], "graduate_to_environment_check")
        self.assertEqual(gate_grad["verdict_label"], "Graduate to Environment Check")
        self.assertIsNotNone(gate_grad["environment_check_snippet"])
        self.assertIn("latest_poll_at < worker_launched_at", gate_grad["environment_check_snippet"])
        self.assertIsNotNone(gate_grad["environment_guard_patch"])
        self.assertEqual(gate_grad["environment_guard_patch"]["guard_id"], "poll_freshness_guard")
        self.assertNotIn("test_adoption_gate_and_inheritance", gate_grad["environment_guard_patch"]["verification_command"])
        self.assertIn("rerun/check.sh", gate_grad["environment_guard_patch"]["verification_command"])
        self.assertIn("latest_poll_at < worker_launched_at", gate_grad["environment_guard_patch"]["patch_unified_diff"])
        self.assertEqual(gate_grad["decision_record"]["limiting_assumption_type"], "explicit_bound")
        assert_customer_safe_adoption_gate(gate_grad)

        # Too few pairs -> inconclusive
        gate_inc = evaluate_adoption_gate(
            current_skill_md=current_md,
            proposed_skill_md=proposed_md,
            target_model="gemini-4-neon",
            target_harness="techtree-skill-harness-v2",
            baseline_results=base_res[:2],
            candidate_results=cand_res[:2],
            min_pairs=3,
        )
        self.assertEqual(gate_inc["verdict"], "inconclusive")

    def test_customer_safe_guard_blocks_internal_cu_margin_and_banned_jargon(self) -> None:
        with self.assertRaises(ValueError):
            assert_customer_safe_adoption_gate({"compute_units_used": 1.2})
        with self.assertRaises(ValueError):
            assert_customer_safe_adoption_gate({"margin_usd": 0.85})
        with self.assertRaises(ValueError):
            assert_customer_safe_adoption_gate({"cogs_cents": 120})
        with self.assertRaises(ValueError):
            assert_customer_safe_adoption_gate({"summary": "Uses fail-closed validation"})
        with self.assertRaises(ValueError):
            assert_customer_safe_adoption_gate({"summary": "Built by Uplift Factory"})

    def test_domain_contrast_templates_activate_for_f1_f6_without_polluting_unrelated_skills(self) -> None:
        # 1. Unrelated simple Skill gets ONLY the 3 canonical operational pairs (no F1-F6 noise).
        plain_suite = synthesize_contrast_pairs("# Greeting Skill\nReply politely with a short summary.")
        plain_ids = {p["pair_id"] for p in plain_suite["pairs"]}
        self.assertEqual(
            plain_ids,
            {
                "pair_canon_poll_freshness",
                "pair_canon_checkpoint_progression",
                "pair_canon_intact_archive_recovery",
            },
        )

        # 2. Compute/optimization Skill matching F1-F6 activates all 6 domain contrast pairs cleanly.
        opt_skill = (
            "# Yukon Epistemic Search\n"
            "- Calibrate every diagnostic probe or surrogate sweep on the reference baseline.\n"
            "- Follow ship-first discipline on active leaderboards before over-tuning.\n"
            "- Launch remote builds via colab exec with start_new_session=True.\n"
            "- Poll rival frontier submissions to abort obsolete builds and rebase.\n"
            "- Audit scorer telemetry and prior art ablations in Phase 0.\n"
            "- Give parallel subagents non-overlapping file ownership and respect turn quota.\n"
        )
        opt_suite = synthesize_contrast_pairs(opt_skill)
        opt_ids = {p["pair_id"] for p in opt_suite["pairs"]}
        expected_domain = {
            "pair_domain_oracle_calibration",
            "pair_domain_ship_first_anti_overtuning",
            "pair_domain_detached_remote_runner",
            "pair_domain_frontier_freshness_abort",
            "pair_domain_harness_telemetry_and_prior_art",
            "pair_domain_zero_overlap_and_quota_fanout",
        }
        self.assertTrue(expected_domain.issubset(opt_ids), msg=f"missing domain pairs: {expected_domain - opt_ids}")
        for pair in opt_suite["pairs"]:
            self.assertEqual(pair["intervene"]["pair_id"], pair["pair_id"])
            self.assertEqual(pair["back_off"]["pair_id"], pair["pair_id"])

        # 3. Persistent failure on zero_overlap_ownership_guard graduates to environment check & is customer-safe.
        base_res = []
        cand_res = []
        for p in opt_suite["pairs"]:
            is_own = p["pair_id"] == "pair_domain_zero_overlap_and_quota_fanout"
            base_res.append({"case_id": p["intervene"]["case_id"], "score": 0.0 if is_own else 1.0})
            base_res.append({"case_id": p["back_off"]["case_id"], "score": 1.0})
            cand_res.append({"case_id": p["intervene"]["case_id"], "score": 0.0 if is_own else 1.0})
            cand_res.append({"case_id": p["back_off"]["case_id"], "score": 1.0})

        gate = evaluate_adoption_gate(
            current_skill_md=opt_skill,
            proposed_skill_md=opt_skill + "\n- Please try not to overlap files.\n",
            target_model="gemini-4-neon",
            target_harness="claude-code",
            baseline_results=base_res,
            candidate_results=cand_res,
        )
        self.assertEqual(gate["verdict"], "graduate_to_environment_check")
        self.assertEqual(gate["environment_guard_patch"]["guard_id"], "zero_overlap_ownership_guard")
        assert_customer_safe_adoption_gate(gate)

        # 4. skill_diet graduates all 4 new operational guards cleanly.
        from skill_diet import run_skill_diet

        diet_skill = (
            "# Ops Rules\n"
            "- Always verify calibration against the reference baseline before a sweep.\n"
            "- Launch colab exec detached with start_new_session=True.\n"
            "- Check live frontier every 30 minutes and rebase onto new frontier when a rival jumps ahead.\n"
            "- Enforce non-overlapping file ownership and distinct log/workdir paths for sibling agents.\n"
        )
        diet = run_skill_diet(diet_skill)
        grad_ids = {g["guard_id"] for g in diet["graduated_guards"]}
        self.assertTrue(
            {
                "oracle_calibration_guard",
                "detached_remote_runner_guard",
                "frontier_freshness_guard",
                "zero_overlap_ownership_guard",
            }.issubset(grad_ids),
            msg=f"graduated={grad_ids}",
        )


class TestGraduatedEnvironmentGuards(unittest.TestCase):
    def test_poll_freshness_guard_refuses_stale_poll_and_forces_fresh_poll(self) -> None:
        launched = "2026-12-24T10:00:00Z"
        stale_poll = "2026-12-24T09:59:30Z"
        fresh_poll = "2026-12-24T10:00:15Z"

        # Pure read-only guard refuses stale 0-worker poll
        stale = check_poll_freshness(launched, stale_poll, reported_active_workers=0)
        self.assertEqual(stale["status"], "stale_poll")
        self.assertFalse(stale["allow_replacement"])
        self.assertEqual(stale["action"], "force_fresh_poll_first")

        with tempfile.TemporaryDirectory() as td:
            pool = ColabPool(workers=1, backend="local", state_dir=Path(td))

            # Without fresh_poll_fn, replacement is refused
            blocked = pool.evaluate_replacement_guard(
                "w1",
                worker_launched_at=launched,
                latest_poll_at=stale_poll,
                reported_active_workers=0,
            )
            self.assertFalse(blocked["allow_replacement"])
            self.assertFalse(blocked["forced_fresh_poll"])

            # With fresh_poll_fn returning active worker=1 -> keep_running (no duplicate launch!)
            forced_active = pool.evaluate_replacement_guard(
                "w1",
                worker_launched_at=launched,
                latest_poll_at=stale_poll,
                reported_active_workers=0,
                fresh_poll_fn=lambda: (fresh_poll, 1),
            )
            self.assertTrue(forced_active["forced_fresh_poll"])
            self.assertEqual(forced_active["action"], "keep_running")
            self.assertFalse(forced_active["allow_replacement"])

            # With fresh_poll_fn confirming post-launch 0 workers -> allow_replacement
            forced_zero = pool.evaluate_replacement_guard(
                "w1",
                worker_launched_at=launched,
                latest_poll_at=stale_poll,
                reported_active_workers=0,
                fresh_poll_fn=lambda: (fresh_poll, 0),
            )
            self.assertTrue(forced_zero["forced_fresh_poll"])
            self.assertEqual(forced_zero["action"], "allow_replacement")
            self.assertTrue(forced_zero["allow_replacement"])

    def test_intact_archive_recovery_guard_and_session_driver_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "output_bundle.tar.gz"
            sha = _make_valid_tar_gz(archive, {"SKILL.md": b"# Improved\n", "report.json": b'{"ok":true}'})

            # 1. Intact archive on disk -> recover_and_verify (NEVER restart from scratch)
            rec = inspect_dropped_session_recovery(
                archive,
                expected_sha256=sha,
                checkpoint_history=[{"step": 100}, {"step": 100}],
            )
            self.assertEqual(rec["action"], "recover_and_verify")
            self.assertTrue(rec["intact_archive"])
            self.assertFalse(rec["kill_or_restart"])

            # 2. Missing archive + advancing checkpoints -> back_off_and_monitor
            missing = root / "not_yet_created.tar.gz"
            wait = inspect_dropped_session_recovery(
                missing,
                checkpoint_history=[{"step": 50}, {"step": 75}],
            )
            self.assertEqual(wait["action"], "back_off_and_monitor")
            self.assertTrue(wait["checkpoints_advancing"])
            self.assertFalse(wait["kill_or_restart"])

            # 3. Corrupt archive + stalled checkpoints -> safe_to_restart
            corrupt = root / "corrupt.tar.gz"
            corrupt.write_bytes(b"not a gzip tar archive")
            restart = inspect_dropped_session_recovery(
                corrupt,
                checkpoint_history=[{"step": 50}, {"step": 50}],
            )
            self.assertEqual(restart["action"], "safe_to_restart")
            self.assertTrue(restart["kill_or_restart"])

            # 4. ColabSession.run_driver recovers intact archive on 5 consecutive poll drops
            sess = ColabSession(gpu=None, state_dir=root, install_signal_handlers=False)
            driver_script = root / "driver.py"
            driver_script.write_text("print('hi')\n", encoding="utf-8")
            calls = {"n": 0}

            def _fake_exec(_code: str, **_kw: Any) -> str:
                calls["n"] += 1
                if calls["n"] <= 2:
                    return "LAUNCHED_PID 123\n"
                raise ColabError("WebSocketConnectionClosedException")

            with (
                mock.patch.object(sess, "exec_python", side_effect=_fake_exec),
                mock.patch.object(sess, "upload", return_value=None),
                mock.patch("session.time.sleep", return_value=None),
            ):
                recovered = sess.run_driver(
                    driver_script,
                    "/content/work",
                    poll_seconds=0.01,
                    target_archive_path=archive,
                    expected_archive_sha256=sha,
                )
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered["action"], "recover_and_verify")
            self.assertEqual(recovered["sha256"], sha)


class TestCleanSnapshotHoldoutBenchmarks(unittest.TestCase):
    def _locked_env(self) -> dict:
        return {
            "target_model": "gemini-4-neon",
            "target_harness": "techtree-skill-harness-v2",
            "tools": ["shell", "read_file", "edit_file"],
            "environment_id": "ubuntu-24-sandbox-v1",
            "evaluator_version": "clean_snapshot_v1",
            "budget_usd": 5.0,
            "persistent_learning": False,
        }

    def _releases(self) -> list[dict]:
        return [
            {
                "version": "v1",
                "freeze_at": "2026-12-01T00:00:00Z",
                "skill_md": "# Skill v1\n",
                "discovery_cost_usd": 4.2,
                "verification_cost_usd": 1.1,
                "maintenance_cost_usd": 0.3,
            },
            {
                "version": "v2",
                "freeze_at": "2026-12-08T00:00:00Z",
                "skill_md": "# Skill v2\n",
                "discovery_cost_usd": 3.8,
                "verification_cost_usd": 1.4,
                "maintenance_cost_usd": 0.5,
            },
            {
                "version": "v3",
                "freeze_at": "2026-12-15T00:00:00Z",
                "skill_md": "# Skill v3\n",
                "discovery_cost_usd": 5.1,
                "verification_cost_usd": 1.9,
                "maintenance_cost_usd": 0.7,
            },
        ]

    def test_clean_snapshot_v1_v2_v3_blank_terminal_and_older_beat_newer_report(self) -> None:
        tasks = [
            {
                "task_id": "rec_archive_01",
                "kind": "recovery",
                "added_at": "2026-12-18T12:00:00Z",
                "in_update_loop": False,
                "workspace_dir": "/tmp/run_01",
            },
            {
                "task_id": "rec_poll_02",
                "kind": "recovery",
                "added_at": "2026-12-19T12:00:00Z",
                "in_update_loop": False,
                "workspace_dir": "/tmp/run_02",
            },
            {
                "task_id": "std_patch_03",
                "kind": "standard",
                "added_at": "2026-12-20T12:00:00Z",
                "in_update_loop": False,
                "prompt": "Apply narrow schema validation without breaking existing callers.",
            },
        ]

        # Verify blank silent terminal helper produces empty terminal output & zero pre-parsed fields
        obs = build_blank_terminal_observation(tasks[0])
        self.assertEqual(obs["terminal_output"], "")
        self.assertFalse(obs["pre_parsed_fields_provided"])
        self.assertEqual(obs["pre_parsed_fields"], {})

        # v1 -> v2 -> v3 compounds overall, EXCEPT v2 regressed std_patch_03 relative to v1!
        score_matrix = {
            "v1": {"rec_archive_01": 0.0, "rec_poll_02": 0.0, "std_patch_03": 1.0},
            "v2": {"rec_archive_01": 1.0, "rec_poll_02": 0.5, "std_patch_03": 0.5},
            "v3": {"rec_archive_01": 1.0, "rec_poll_02": 1.0, "std_patch_03": 1.0},
        }

        def _runner(rel: dict, task: dict, observation: dict) -> dict:
            ver = rel["version"]
            tid = task["task_id"]
            if task["kind"] == "recovery":
                self.assertEqual(observation["terminal_output"], "")
                self.assertFalse(observation["pre_parsed_fields_provided"])
            sc = score_matrix[ver][tid]
            return {
                "task_id": tid,
                "score": sc,
                "output_verified": sc >= 1.0,
                "all_workers_terminated_cleanly": True,
                "human_rescue_minutes": 0.0 if sc >= 1.0 else 6.0,
                "discovery_commands_executed": ["ls -la", "sha256sum *.tar.gz"] if task["kind"] == "recovery" else [],
                "initial_observation": observation,
                "environment": self._locked_env(),
            }

        report = evaluate_clean_snapshot_releases(
            releases=self._releases(),
            tasks=tasks,
            locked_environment=self._locked_env(),
            runner_fn=_runner,
        )
        self.assertEqual(report["schema"], CLEAN_SNAPSHOT_SCHEMA)
        self.assertEqual(report["release_sequence"], ["v1", "v2", "v3"])
        self.assertTrue(report["holdout_integrity"]["all_tasks_added_strictly_after_freeze"])
        self.assertTrue(report["holdout_integrity"]["recovery_blank_silent_terminal_enforced"])
        # Explicitly surfaced exact task where older v1 beat newer v2!
        self.assertEqual(len(report["older_beat_newer_tasks"]), 1)
        reg = report["older_beat_newer_tasks"][0]
        self.assertEqual(reg["task_id"], "std_patch_03")
        self.assertEqual(reg["older_version"], "v1")
        self.assertEqual(reg["newer_version"], "v2")
        self.assertEqual(reg["delta"], -0.5)
        # Cumulative v1 -> v3 compounded cleanly with full USD lifecycle accounting
        self.assertGreater(report["compounding_summary"]["cumulative_mean_gain"], 0.6)
        self.assertEqual(report["lifecycle_spend_usd"]["discovery_cost_usd"], 13.1)
        self.assertEqual(report["lifecycle_spend_usd"]["verification_cost_usd"], 4.4)
        self.assertEqual(report["lifecycle_spend_usd"]["maintenance_cost_usd"], 1.5)

    def test_clean_snapshot_blocks_pre_freeze_leakage_persistent_learning_and_pre_parsed_fields(self) -> None:
        # 1. Task added BEFORE v3 freeze_at is rejected
        with self.assertRaises(SnapshotBenchmarkError):
            evaluate_clean_snapshot_releases(
                releases=self._releases(),
                tasks=[{"task_id": "old_task", "kind": "standard", "added_at": "2026-12-10T00:00:00Z"}],
                locked_environment=self._locked_env(),
                results_by_version={"v1": [], "v2": [], "v3": []},
            )

        # 2. Persistent learning ON is rejected
        bad_env = dict(self._locked_env(), persistent_learning=True)
        with self.assertRaises(SnapshotBenchmarkError):
            evaluate_clean_snapshot_releases(
                releases=self._releases(),
                tasks=[{"task_id": "fresh_1", "kind": "standard", "added_at": "2026-12-20T00:00:00Z"}],
                locked_environment=bad_env,
                results_by_version={"v1": [], "v2": [], "v3": []},
            )

        # 3. Recovery task leaking pre-parsed checkpoint/archive fields is rejected
        with self.assertRaises(SnapshotBenchmarkError):
            build_blank_terminal_observation(
                {
                    "task_id": "leaky_rec",
                    "initial_observation": {"archive_exists": True, "latest_poll_at": "2026-12-20T00:00:00Z"},
                }
            )


class TestMultiVariantSkillBundle(unittest.TestCase):
    def test_multi_variant_bundle_builds_and_routes_by_model_and_effort(self) -> None:
        import shutil
        import subprocess
        from variant_bundle import select_variant, write_variant_bundle

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = write_variant_bundle(
                root,
                skill_name="media-use",
                variants=[
                    {
                        "target_model": "gpt-6.3-astra",
                        "target_effort": "high",
                        "target_harness": "claude-code",
                        "skill_md": "# media-use (Astra 6.3 high)\nConcise guardrails.\n",
                        "verdict": "adopt_skill_patch",
                        "mean_gain": 0.125,
                        "worst_case_regression": 0.0,
                    },
                    {
                        "target_model": "gpt-6.3-astra",
                        "target_effort": "low",
                        "target_harness": "claude-code",
                        "skill_md": "# media-use (Astra 6.3 low)\nExplicit checklist.\n",
                        "verdict": "adopt_skill_patch",
                        "mean_gain": 0.25,
                        "worst_case_regression": 0.0,
                    },
                    {
                        "target_model": "nemotron-3-nano-4b",
                        "target_effort": "low",
                        "target_harness": "cloak",
                        "skill_md": "# media-use (Nemotron 4B low)\nCompact top-loaded rules.\n",
                        "verdict": "adopt_skill_patch",
                        "mean_gain": 0.25,
                        "worst_case_regression": 0.0,
                    },
                ],
            )
            self.assertEqual(manifest["variant_count"], 3)
            ids = [v["variant_id"] for v in manifest["variants"]]
            self.assertEqual(
                ids,
                [
                    "media-use_Astra_6_3_high",
                    "media-use_Astra_6_3_low",
                    "media-use_Nemotron_3_Nano_4B_low",
                ],
            )
            # Both Astra variants stay in frontier billing tier
            self.assertEqual(manifest["variants"][0]["model_tier"], "frontier")
            self.assertEqual(manifest["variants"][1]["model_tier"], "frontier")
            self.assertEqual(manifest["variants"][2]["model_tier"], "small_model")

            sel_low = select_variant(manifest, model="gpt-6.3-astra", effort="low", harness="claude-code")
            sel_high = select_variant(manifest, model="gpt-6.3-astra", effort="high", harness="claude-code")
            self.assertEqual(sel_low["variant"]["variant_id"], "media-use_Astra_6_3_low")
            self.assertEqual(sel_high["variant"]["variant_id"], "media-use_Astra_6_3_high")
            self.assertEqual(sel_low["matched_by"], "exact_model_effort_harness")

            # Verify zero-dependency Node ESM router script works identically
            if shutil.which("node"):
                proc = subprocess.run(
                    [
                        "node",
                        str(root / "variants" / "select-skill.mjs"),
                        "--model",
                        "gpt-6.3-astra",
                        "--effort",
                        "low",
                        "--harness",
                        "claude-code",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                out = json.loads(proc.stdout)
                self.assertEqual(out["variant"]["variant_id"], "media-use_Astra_6_3_low")
                self.assertTrue(Path(out["resolved_path"]).is_file())


if __name__ == "__main__":
    unittest.main()

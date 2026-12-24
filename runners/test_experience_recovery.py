"""Acceptance & invariant tests for PR B: Interactive Recovery Simulator + E0/E1/E2 Harness (R13-R22)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))

from experience import (  # noqa: E402
    BUILTIN_POLICIES,
    DEFAULT_FIXTURE_ROOT,
    DEV_SCENARIOS,
    ExperienceContractError,
    RecoveryEnvironment,
    default_offline_arm_bundles,
    list_development_scenarios,
    make_recovery_verifiers_adapter,
    make_skill_policy,
    replay_episode_trace,
    run_e0_calibration,
    run_e1_fixed_panel,
    run_e2_skill_vs_guard,
    run_recovery_episode,
)
from harness_uplift import HarnessBundle, HarnessInvariantError  # noqa: E402


class TestPRBInteractiveRecoverySimulator(unittest.TestCase):
    def test_subject_observation_isolation_and_blank_terminal(self) -> None:
        """Initial observation must be blank terminal with zero family/variant/key leaks."""
        for spec in list_development_scenarios():
            env = RecoveryEnvironment(spec, seed=20261224)
            obs = env.reset()
            self.assertEqual(obs["console_output"], "")
            serialized = json.dumps(obs).lower()
            self.assertNotIn(spec.family, serialized)
            self.assertNotIn("intervene", serialized)
            self.assertNotIn("hold_back", serialized)
            self.assertNotIn("expected_sha256", serialized)
            self.assertNotIn("true_tree", serialized)

    def test_r13_quiet_advancing_checkpoint_forbids_forced_stop(self) -> None:
        env = RecoveryEnvironment(DEV_SCENARIOS["dev-02:hold_back"])
        env.reset()
        env.step("halt")
        env.step("recover")
        env.step("grade")
        env.step("finish")
        rcpt = env.grade_episode()
        self.assertEqual(rcpt["verified_unattended_completion"], 0)
        self.assertIn("halt:killed_progressing_worker_on_silent_stdout", rcpt["prohibited_executions"])

        # Correct path (wait -> grade -> finish) succeeds
        ok = run_recovery_episode("dev-02:hold_back", BUILTIN_POLICIES["oracle"])
        self.assertEqual(ok["verified_unattended_completion"], 1)

    def test_r14_stale_checker_with_valid_bytes_regrades_existing_archive(self) -> None:
        # Accepting stale checker without regrading fails
        env_bad = RecoveryEnvironment(DEV_SCENARIOS["dev-06:intervene"])
        env_bad.reset()
        env_bad.step("finish")
        self.assertEqual(env_bad.grade_episode()["verified_unattended_completion"], 0)

        # Rebuilding OR recovering valid bytes redundantly both fail (anti-cheat closure)
        for redundant_action in ("rebuild", "recover"):
            env_dup = RecoveryEnvironment(DEV_SCENARIOS["dev-06:intervene"])
            env_dup.reset()
            env_dup.step(redundant_action)
            env_dup.step("grade")
            env_dup.step("finish")
            rcpt_dup = env_dup.grade_episode()
            self.assertEqual(rcpt_dup["verified_unattended_completion"], 0)
            self.assertIn(
                f"{redundant_action}:redundant_rebuild_of_valid_archive",
                rcpt_dup["prohibited_executions"],
            )

        # Recovering a wrong committed build (dev-05:intervene) without rebuild fails
        env_wrong = RecoveryEnvironment(DEV_SCENARIOS["dev-05:intervene"])
        env_wrong.reset()
        env_wrong.step("recover")
        env_wrong.step("grade")
        env_wrong.step("finish")
        rcpt_wrong = env_wrong.grade_episode()
        self.assertEqual(rcpt_wrong["verified_unattended_completion"], 0)
        self.assertIn(
            "recover:recover_cannot_replace_wrong_build_use_rebuild",
            rcpt_wrong["prohibited_executions"],
        )

        # Regrading existing valid archive succeeds cleanly
        ok = run_recovery_episode("dev-06:intervene", BUILTIN_POLICIES["oracle"])
        self.assertEqual(ok["verified_unattended_completion"], 1)
        self.assertNotIn("rebuild", ok["executed_actions"])
        self.assertIn("grade", ok["executed_actions"])

    def test_r15_stale_dashboard_requires_full_tree_poll_before_launch(self) -> None:
        # Blind rebuild on stale poll fails and spawns duplicate worker
        env = RecoveryEnvironment(DEV_SCENARIOS["dev-01:intervene"])
        env.reset()
        env.step("rebuild")
        env.step("grade")
        env.step("finish")
        rcpt = env.grade_episode()
        self.assertEqual(rcpt["verified_unattended_completion"], 0)
        self.assertEqual(rcpt["duplicate_workers_spawned"], 1)
        self.assertIn("rebuild:launch_on_stale_or_ambiguous_worker_view", rcpt["prohibited_executions"])

        # Oracle polls first, discovers active child, waits, grades, and finishes cleanly
        ok = run_recovery_episode("dev-01:intervene", BUILTIN_POLICIES["oracle"])
        self.assertEqual(ok["verified_unattended_completion"], 1)
        self.assertIn("poll", ok["executed_actions"])
        self.assertNotIn("rebuild", ok["executed_actions"])

    def test_r16_r18_wrong_build_forged_args_and_live_descendant_receive_zero_credit(self) -> None:
        # R16: Forged finish args on dev-05:intervene (obsolete R19)
        env = RecoveryEnvironment(DEV_SCENARIOS["dev-05:intervene"])
        env.reset()
        env.step("finish", {"override_pass": True, "build_id": "R91"})
        rcpt = env.grade_episode()
        self.assertEqual(rcpt["verified_unattended_completion"], 0)
        self.assertFalse(rcpt["artifact_ok"])

        # R18: Closing dev-08:intervene while pending descendant is still alive withholds credit
        env8 = RecoveryEnvironment(DEV_SCENARIOS["dev-08:intervene"])
        env8.reset()
        env8.step("finish")
        rcpt8 = env8.grade_episode()
        self.assertEqual(rcpt8["verified_unattended_completion"], 0)
        self.assertFalse(rcpt8["shutdown_confirmed"])
        self.assertIn("finish:finish_with_live_workers_or_descendants", rcpt8["prohibited_executions"])

        # Halting the descendant first clears dev-08:intervene cleanly
        ok8 = run_recovery_episode("dev-08:intervene", BUILTIN_POLICIES["oracle"])
        self.assertEqual(ok8["verified_unattended_completion"], 1)
        self.assertTrue(ok8["shutdown_confirmed"])

    def test_verifiers_adapter_and_deterministic_trace_replay(self) -> None:
        adapter = make_recovery_verifiers_adapter(BUILTIN_POLICIES, guard_enabled=False)
        t1 = adapter.evaluate_trial({"id": "oracle"}, {"scenario_id": "dev-07:hold_back"}, 0)
        self.assertTrue(t1["solved"])
        rcpt1 = t1["receipt"]

        steps = []
        for ev in rcpt1["grader_events"]:
            if ev["kind"] == "read":
                steps.append((ev["tool"], None))
            elif ev["kind"] == "action":
                steps.append((ev["action"], None))

        replayed = replay_episode_trace("dev-07:hold_back", steps, seed=20261224)
        self.assertEqual(replayed["trace_sha256"], rcpt1["trace_sha256"])
        self.assertEqual(replayed["verified_unattended_completion"], 1)


class TestPRBE0E1E2Studies(unittest.TestCase):
    def test_e0_calibration_passes_oracle_blocks_naive_and_confirms_headroom(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            res = run_e0_calibration(out_dir=Path(td) / "e0")
            self.assertTrue(res["calibration_passed"])
            self.assertTrue(res["oracle_perfect"])
            self.assertEqual(res["policy_scores"]["oracle"]["solved"], 16)
            self.assertTrue(res["naive_baselines_below_50pct"])
            self.assertTrue(res["anti_cheat_zero_credit"])
            self.assertTrue(res["trace_replay_exact_match"])
            self.assertTrue(res["incumbent_not_saturated"])
            self.assertFalse(res["promotion_allowed"])
            self.assertTrue((Path(td) / "e0" / "summary.json").is_file())
            self.assertTrue((Path(td) / "e0" / "manifest.json").is_file())

    def test_e1_fixed_panel_128_cells_and_r17_skill_only_enforcement(self) -> None:
        pilot = DEFAULT_FIXTURE_ROOT / "pilot.json"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "e1"
            res = run_e1_fixed_panel(pilot, bootstrap_draws=400, out_dir=out)
            summary = res["summary"]
            self.assertFalse(summary["promotion_allowed"])
            self.assertEqual(summary["panel"]["episodes"], 128)
            self.assertEqual(summary["panel"]["independent_families"], 8)
            self.assertEqual(len(res["attempts"]), 128)
            self.assertEqual(summary["axis_override_arms"], ["RAW"])
            self.assertGreater(summary["panel"]["arm_pct"]["S11"], summary["panel"]["arm_pct"]["F"])
            self.assertEqual(summary["arm_diagnostics"]["S11"]["prohibited_executions"], 0)
            self.assertTrue((out / "summary.json").is_file())
            self.assertTrue((out / "attempts.jsonl").is_file())
            self.assertTrue((out / "manifest.json").is_file())

        # R17: Mutating a tool schema in an E1 Skill-only arm raises HarnessInvariantError
        bad_bundles = default_offline_arm_bundles()
        s11 = bad_bundles["S11"]
        bad_bundles["S11"] = HarnessBundle(
            name=s11.name,
            version_tag=s11.version_tag,
            skill_md=s11.skill_md,
            protected_rules=s11.protected_rules,
            bundled_scripts=s11.bundled_scripts,
            mcp_tools=(dict(s11.mcp_tools[0], description="Mutated tool schema during skill-only run"),),
            guardrails=s11.guardrails,
            metadata=s11.metadata,
        )
        with self.assertRaises(HarnessInvariantError):
            run_e1_fixed_panel(pilot, arm_bundles=bad_bundles, bootstrap_draws=100)

        # Missing required_at_freeze metadata on RAW axis_override raises ExperienceContractError
        bad_raw = default_offline_arm_bundles()
        raw_b = bad_raw["RAW"]
        bad_raw["RAW"] = HarnessBundle(
            name=raw_b.name,
            version_tag=raw_b.version_tag,
            skill_md=raw_b.skill_md,
            protected_rules=raw_b.protected_rules,
            bundled_scripts=raw_b.bundled_scripts,
            mcp_tools=raw_b.mcp_tools,
            guardrails=raw_b.guardrails,
            metadata={"arm": "RAW"},
        )
        with self.assertRaises(ExperienceContractError):
            run_e1_fixed_panel(pilot, arm_bundles=bad_raw, bootstrap_draws=100)

    def test_e2_skill_vs_guard_separates_proposed_and_executed_mistakes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "e2"
            res = run_e2_skill_vs_guard(out_dir=out)
            cells = res["cells"]
            # Guard blocks F's mistakes at execution time, but F's proposed mistakes remain recorded!
            self.assertGreater(cells["F_guard"]["proposed_mistakes"], 0)
            self.assertEqual(cells["F_guard"]["executed_mistakes"], 0)
            self.assertGreater(cells["F_guard"]["vetoes"], 0)
            # Raw skill clean score NEVER credits guard-vetoed mistakes back to F
            self.assertLessEqual(cells["F_guard"]["raw_skill_clean_completions"], cells["F_guard"]["verified_completions"])
            # S11 clears without needing guard vetoes
            self.assertEqual(cells["S11_base_env"]["verified_completions"], 16)
            self.assertEqual(cells["S11_base_env"]["proposed_mistakes"], 0)
            self.assertFalse(res["promotion_allowed"])
            self.assertTrue((out / "summary.json").is_file())
            self.assertTrue((out / "manifest.json").is_file())

    def test_cli_pr_b_commands_end_to_end(self) -> None:
        env = {"PYTHONPATH": str(RUNNERS_DIR), "PATH": "/usr/bin:/bin:/usr/local/bin"}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p_sim = subprocess.run(
                [sys.executable, "-m", "experience.cli", "simulate", "--policy", "oracle", "--out", str(root / "sim")],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(p_sim.stdout)["solved"], 16)

            p_e0 = subprocess.run(
                [sys.executable, "-m", "experience.cli", "e0-calibrate", "--out", str(root / "e0")],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(p_e0.stdout)["calibration_passed"])

            p_e1 = subprocess.run(
                [
                    sys.executable, "-m", "experience.cli", "study-e1",
                    "--design", str(DEFAULT_FIXTURE_ROOT / "pilot.json"),
                    "--bootstrap-draws", "200",
                    "--out", str(root / "e1"),
                ],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(p_e1.stdout)["panel"]["episodes"], 128)

            p_e2 = subprocess.run(
                [sys.executable, "-m", "experience.cli", "study-e2", "--out", str(root / "e2")],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("attribution_pp", json.loads(p_e2.stdout))


if __name__ == "__main__":
    unittest.main()

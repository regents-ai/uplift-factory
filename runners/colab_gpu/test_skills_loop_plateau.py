#!/usr/bin/env python3
"""Unit tests for deep skill search variants, working_saturated stop, and spend-vs-uplift plateau math."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search_approaches as sa  # noqa: E402
import skills_loop as sl  # noqa: E402


class TestSkillsLoopPlateau(unittest.TestCase):
    def test_deep_variants_stay_in_canonical_pilot_families(self):
        trials = [sa.trial_for("skill", i, mode="deep") for i in range(1, 9)]
        families = {t["family"] for t in trials}
        variants = [t["variant"] for t in trials]
        self.assertEqual(families, {"decision_rules", "exceptions"})
        self.assertEqual(len(set(variants)), 8)
        for v in variants:
            self.assertIn(v, sl.SKILL_APPROACH)

    def test_working_saturated_stops_immediately(self):
        rounds = [{"family": "decision_rules", "kept": True, "observed_score": 12}]
        reason = sa.stop_reason("skill", rounds, mode="deep", max_working_score=12, best_score=12)
        self.assertEqual(reason, "working_saturated")

    def test_deep_plateau_requires_full_8_variant_sweep(self):
        seven_misses = [{"family": "decision_rules", "kept": False} for _ in range(7)]
        self.assertIsNone(sa.stop_reason("skill", seven_misses, mode="deep", max_working_score=12, best_score=6))
        eight_misses = seven_misses + [{"family": "exceptions", "kept": False}]
        self.assertEqual(
            sa.stop_reason("skill", eight_misses, mode="deep", max_working_score=12, best_score=6),
            "plateau",
        )

    def test_compute_spend_plateau_identifies_elbow_and_waste(self):
        spec = {
            "lane": "skill",
            "gpu": "L4",
            "eval_mode": "colab_local",
            "eval_hf_model": "Qwen/Qwen3-8B",
            "proposer_model": "Qwen/Qwen3-8B",
            "search_mode": "deep",
            "cap_cents": 1000,
            "baseline_solved": 4,
            "baseline_attempts": 12,
        }
        state = {
            "accounted_cents": 320,
            "stop_reason": "plateau",
            "colab_baseline": {"model": "Qwen/Qwen3-8B", "solved": 3, "attempts": 12, "rate": 0.25},
            "rounds": [
                {
                    "family": "decision_rules",
                    "variant": "ordered_steps",
                    "kept": True,
                    "observed_score": 8,
                    "elapsed_seconds_cumulative": 180,
                    "estimated_cents_cumulative": 40,
                },
                {
                    "family": "exceptions",
                    "variant": "boundary_cases",
                    "kept": True,
                    "observed_score": 11,
                    "elapsed_seconds_cumulative": 420,
                    "estimated_cents_cumulative": 110,
                },
                {
                    "family": "decision_rules",
                    "variant": "decision_table",
                    "kept": False,
                    "observed_score": 10,
                    "elapsed_seconds_cumulative": 900,
                    "estimated_cents_cumulative": 220,
                },
                {
                    "family": "exceptions",
                    "variant": "counterexamples",
                    "kept": False,
                    "observed_score": 11,
                    "elapsed_seconds_cumulative": 1300,
                    "estimated_cents_cumulative": 320,
                },
            ],
        }
        plateau = sl.compute_spend_plateau(spec, state)
        # Uses apples-to-apples colab_baseline (3/12 = 25%) rather than Ollama baseline (4/12)
        self.assertEqual(plateau["baseline_score"], 3)
        self.assertAlmostEqual(plateau["baseline_rate"], 0.25)
        self.assertEqual(plateau["best_working_score"], 11)
        self.assertEqual(plateau["best_working_reached_round"], 2)
        self.assertEqual(plateau["best_working_reached_cents"], 110)
        self.assertEqual(plateau["first_gain_round"], 1)
        self.assertEqual(plateau["first_gain_cents"], 40)
        self.assertEqual(plateau["post_best_exploration_cents"], 210)
        self.assertTrue(plateau["stopping_rule_triggered"])
        self.assertEqual(plateau["provisional_cap_heuristic_cents"], 165)
        self.assertEqual(len(plateau["curve"]), 4)

    def test_provisional_cap_heuristic_is_none_when_undefined(self):
        base_spec = {
            "lane": "skill",
            "gpu": "L4",
            "eval_mode": "colab_local",
            "eval_hf_model": "Qwen/Qwen3-8B",
            "proposer_model": "Qwen/Qwen3-4B-Instruct-2507",
            "search_mode": "deep",
            "cap_cents": 1000,
            "baseline_solved": 4,
            "baseline_attempts": 12,
        }
        # 1. No-gain run
        no_gain = sl.compute_spend_plateau(
            base_spec,
            {
                "accounted_cents": 200,
                "stop_reason": "plateau",
                "colab_baseline": {"solved": 4, "attempts": 12},
                "rounds": [
                    {"family": "decision_rules", "variant": "ordered_steps", "kept": False, "observed_score": 4, "estimated_cents_cumulative": 200}
                ],
            },
        )
        self.assertIsNone(no_gain["provisional_cap_heuristic_cents"])
        self.assertEqual(no_gain["proposer_model"], "Qwen/Qwen3-4B-Instruct-2507")

        # 2. Budget-exhausted run (peak unknown beyond budget)
        budget_hit = sl.compute_spend_plateau(
            base_spec,
            {
                "accounted_cents": 1000,
                "stop_reason": "budget_limit",
                "colab_baseline": {"solved": 4, "attempts": 12},
                "rounds": [
                    {"family": "decision_rules", "variant": "ordered_steps", "kept": True, "observed_score": 9, "estimated_cents_cumulative": 950}
                ],
            },
        )
        self.assertIsNone(budget_hit["provisional_cap_heuristic_cents"])
        self.assertFalse(budget_hit["stopping_rule_triggered"])

        # 3. Baseline-saturated run
        saturated = sl.compute_spend_plateau(
            base_spec,
            {
                "accounted_cents": 25,
                "stop_reason": "working_saturated",
                "colab_baseline": {"solved": 12, "attempts": 12},
                "rounds": [],
            },
        )
        self.assertIsNone(saturated["provisional_cap_heuristic_cents"])
        self.assertTrue(saturated["stopping_rule_triggered"])

    def test_failed_allocation_without_session_does_not_mask_as_unconfirmed_stop(self):
        import subprocess
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            orig_journal = sl.JOURNAL
            orig_config = sl.CONFIG
            try:
                sl.JOURNAL = tmp_path / "spend.json"
                sl.CONFIG = tmp_path / ".runtime" / "session.json"
                spec = {
                    "job_id": "test-alloc-fail",
                    "gpu": "L4",
                    "policy": {"work_seconds": 600, "max_cents_per_hour": 200},
                }
                state = {
                    "sessions": [],
                    "rounds": [],
                    "restarts": 0,
                    "reserved_cents": 0,
                    "accounted_cents": 0,
                    "pending": None,
                    "stop_reason": None,
                }
                fake_fail = subprocess.CompletedProcess(["colab"], 1, stdout="", stderr="503 Service Unavailable")
                with (
                    mock.patch.object(sl, "run_colab", return_value=fake_fail) as mock_rc,
                    mock.patch.object(sl, "stop") as mock_stop,
                    mock.patch.object(sl.time, "sleep"),
                    mock.patch.object(sl, "session_clock", return_value=("boot-1", lambda: 100.0)),
                ):
                    sl.session(spec, state, reserve=200, resume=False, run_round=lambda *a, **k: {})

                # Retried 4 times with assign_retries=6, never called stop() on nonexistent session
                self.assertEqual(mock_rc.call_count, 4)
                self.assertEqual(mock_rc.call_args.kwargs.get("assign_retries"), 6)
                mock_stop.assert_not_called()
                self.assertEqual(state["stop_reason"], "runtime_failed")
                self.assertIn("L4 GPU session could not be allocated", state["error"])
                self.assertEqual(state["accounted_cents"], 0)
            finally:
                sl.JOURNAL = orig_journal
                sl.CONFIG = orig_config

    def test_remote_caps_per_call_timeout_and_retries_on_timeout_error(self):
        import subprocess
        from unittest import mock

        calls = []

        def fake_run_colab(args, **kwargs):
            calls.append((args, kwargs))
            if len(calls) == 1:
                raise sl.ColabError("colab exec timed out after 195s")
            return subprocess.CompletedProcess(["colab"], 0, stdout="OK\n", stderr="")

        with (
            mock.patch.object(sl, "run_colab", side_effect=fake_run_colab),
            mock.patch.object(sl, "elapsed_time", return_value=100.0),
            mock.patch.object(sl.time, "sleep"),
        ):
            out = sl.remote("uf-test-1", "print('OK')", deadline=2000.0, call_timeout=180.0)

        self.assertEqual(out, "OK\n")
        self.assertEqual(len(calls), 2)
        # Bounded to 180s rather than the full 1900s remaining session deadline
        self.assertIn("180", calls[0][0])
        self.assertEqual(calls[0][1]["timeout"], 195.0)

    def test_propose_rejects_unchanged_incumbent_and_repairs_with_diversity(self):
        from unittest import mock

        orig = (
            "---\nname: incident-router\ndescription: Route production alerts.\n---\n\n"
            "1. If error_rate >= 10%, return P0-PAGE.\nReturn only the code.\n"
        )
        revised = (
            "---\nname: incident-router\ndescription: Route production alerts.\n---\n\n"
            "1. Check strictly top-to-bottom and STOP at the first match.\n"
            "2. If data_loss_risk=true, ALWAYS return P0-PAGE (overrides maintenance).\n"
            "Return only the code.\n"
        )
        cases = [{"id": "c1", "prompt": "data_loss_risk=true, active_maintenance=true", "answer": "P0-PAGE"}]
        replies = [{"case_id": "c1", "repeat": 1, "reply": "IGNORE-MAINT"}]
        seen_temps = []

        def fake_infer(_exec, instr, _prompt, **kwargs):
            seen_temps.append(kwargs.get("temperature"))
            if len(seen_temps) == 1:
                return orig  # Unchanged from incumbent -> must trigger repair pass!
            self.assertIn("IDENTICAL TO THE INCUMBENT", instr)
            return revised

        with mock.patch.object(sl, "infer", side_effect=fake_infer):
            out = sl.propose(
                lambda _c: "",
                orig,
                cases,
                {"family": "exceptions", "variant": "boundary_cases"},
                replies=replies,
                round_number=2,
            )

        self.assertEqual(out.strip(), revised.strip())
        # Round 2 starts with 0.35 sampling and escalates to 0.55 on unchanged-incumbent repair
        self.assertEqual(seen_temps, [0.35, 0.55])

    def test_format_proposal_prompt_surfaces_failing_vs_passing_cases_cleanly(self):
        orig = "---\nname: router\ndescription: Route alerts.\n---\n\nClassify alerts.\n"
        cases = [
            {"id": "c-fail", "prompt": "data_loss_risk=true, active_maintenance=true", "answer": "P0-PAGE"},
            {"id": "c-pass", "prompt": "data_loss_risk=false, active_maintenance=true", "answer": "IGNORE-MAINT"},
        ]
        replies = [
            {"case_id": "c-fail", "repeat": 1, "reply": "IGNORE-MAINT"},
            {"case_id": "c-pass", "repeat": 1, "reply": "IGNORE-MAINT"},
        ]
        diag = sl.cluster_failure_signals(cases, replies)
        prompt = sl._format_proposal_prompt(orig, cases, replies, diag)
        self.assertIn("## FAILING WORKING CASES (1 of 2", prompt)
        self.assertIn("Expected: P0-PAGE", prompt)
        self.assertIn("Current reply: IGNORE-MAINT", prompt)
        self.assertIn("## PASSING WORKING CASES (1 of 2", prompt)
        self.assertLess(prompt.index("## FAILING WORKING CASES"), prompt.index("## PASSING WORKING CASES"))
        # Disjoint label classification task must NOT emit spurious dropped_tokens_always_remove noise
        self.assertEqual(diag["dropped_tokens_always_remove"], [])
        self.assertEqual(diag["preserved_tokens_never_drop"], [])
        self.assertNotIn("Tokens always removed", prompt)


if __name__ == "__main__":
    unittest.main()

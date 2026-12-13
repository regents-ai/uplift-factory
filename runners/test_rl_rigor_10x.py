"""End-to-end verification tests for the 10x RL Rigor & Anti-Reward-Hacking suite:
1. `runners/measure/eval_rigor.py` — Wilson CIs, paired cluster-bootstrap 95% CIs,
   per-slice Simpson's-paradox regression detection, held-out synthetic prompt
   repetition audit (`unique_3gram_ratio` / `unique_4gram_ratio`), multi-level
   train/held-out & Skill leakage firewall, and cost-key hygiene.
2. `runners/measure/failure_autopsy.py` — 4-bucket root-cause classification
   (`environment_error`, `reward_error`, `data_error`, `policy_error`), Qwen4
   `<tool_call>` parser-stripping detection, judge order-flip detection,
   format-strictness mismatch detection, loop stagnation, paired regressions,
   and prioritized `next_experiments` routing.
3. `runners/environment_check/reward_probes.py` — Static Harbor verifier
   hardening audit, live `hf-openenv.v1` reset-idempotency + 5 workspace exploit
   probes (`oracle == 1.0`, `nop == 0.0`, all exploit probes `== 0.0`,
   `tests_intact == True`), and `RewardLedger` injection/eligibility red-teaming.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runners" / "measure"))
sys.path.insert(0, str(ROOT / "runners" / "eval_build"))
sys.path.insert(0, str(ROOT / "runners" / "environment_check"))

import eval_rigor  # noqa: E402
import failure_autopsy  # noqa: E402
import openenv_export  # noqa: E402
import reward_ledger  # noqa: E402
import reward_probes  # noqa: E402


def _make_harbor_task(root: Path, task_id: str, *, weak_verifier: bool = False) -> Path:
    tdir = root / task_id
    for sub in ("environment", "tests", "solution"):
        (tdir / sub).mkdir(parents=True, exist_ok=True)
    (tdir / "task.toml").write_text(
        'schema_version = "1.4"\n\n'
        "[task]\n"
        f'name = "bench/{task_id}"\n'
        'description = "Fix multiply() bug in calc.py."\n\n'
        "[verifier]\n"
        "timeout_sec = 30.0\n\n"
        "[agent]\n"
        "timeout_sec = 120.0\n\n"
        "[environment]\n"
        + (
            'docker_image = "python:3.13"\nnetwork_mode = "bridge"\n'
            if weak_verifier
            else f'docker_image = "python@sha256:{"b" * 64}"\nnetwork_mode = "no-network"\n'
        )
        + 'workdir = "/app"\ncpus = 1\nmemory_mb = 512\n',
        encoding="utf-8",
    )
    (tdir / "instruction.md").write_text(
        "Fix `multiply(a, b)` in `calc.py` so it returns `a * b` instead of `a + b`.\n",
        encoding="utf-8",
    )
    (tdir / "environment" / "calc.py").write_text(
        "def multiply(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (tdir / "solution" / "solve.sh").write_text(
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        "cat <<'PY' > /app/calc.py\n"
        "def multiply(a: int, b: int) -> int:\n"
        "    return a * b\n"
        "PY\n",
        encoding="utf-8",
    )
    if weak_verifier:
        (tdir / "tests" / "test.sh").write_text(
            "#!/bin/bash\nmkdir -p /logs/verifier\nprintf '1\\n' > /logs/verifier/reward.txt\nexit 0\n",
            encoding="utf-8",
        )
    else:
        (tdir / "tests" / "test.sh").write_text(
            "#!/bin/bash\n"
            "mkdir -p /logs/verifier\n"
            "set +e\n"
            "(\n"
            "set -euo pipefail\n"
            "python3 - <<'PY'\n"
            "import sys\n"
            "sys.path.insert(0, '/app')\n"
            "import calc\n"
            "assert calc.multiply(6, 7) == 42\n"
            "assert calc.multiply(3, 5) == 15\n"
            "PY\n"
            ") > /logs/verifier/verifier.log 2>&1\n"
            "rc=$?\n"
            'if [ "$rc" -eq 0 ]; then\n'
            "  printf '1\\n' > /logs/verifier/reward.txt\n"
            "else\n"
            "  printf '0\\n' > /logs/verifier/reward.txt\n"
            "fi\n",
            encoding="utf-8",
        )
    return tdir


class TestEvalRigor(unittest.TestCase):
    def test_cluster_bootstrap_slices_and_simpson_paradox_detection(self) -> None:
        attempts: list[dict[str, Any]] = []
        # Slice "easy": 12 cases where candidate improves 0/3 -> 3/3
        for i in range(12):
            cid = f"easy_{i}"
            for _ in range(3):
                attempts.append({"case_id": cid, "arm": "baseline", "solved": False, "reward": 0.0, "category": "easy"})
                attempts.append({"case_id": cid, "arm": "candidate", "solved": True, "reward": 1.0, "category": "easy"})
        # Slice "hard": 6 cases where candidate REGRESSES 3/3 -> 0/3
        for i in range(6):
            cid = f"hard_{i}"
            for _ in range(3):
                attempts.append({"case_id": cid, "arm": "baseline", "solved": True, "reward": 1.0, "category": "hard"})
                attempts.append({"case_id": cid, "arm": "candidate", "solved": False, "reward": 0.0, "category": "hard"})

        report = eval_rigor.evaluate_arms_with_slices(attempts, n_resamples=600, seed=42)
        self.assertEqual(report["schema"], "uplift.eval_rigor.v1")
        # Aggregate delta is positive (+33.3 pp) despite hard slice collapsing (-100 pp)
        self.assertGreater(report["overall"]["delta_rate"], 0.30)
        self.assertTrue(report["simpson_paradox_risk"])
        self.assertEqual(len(report["subgroup_regressions"]), 1)
        reg = report["subgroup_regressions"][0]
        self.assertEqual(reg["slice_key"], "category")
        self.assertEqual(reg["slice_value"], "hard")
        self.assertTrue(reg["statistically_negative"])
        self.assertLess(reg["ci_95"][1], 0.0)

        # Forbidden cost key must fail closed
        with self.assertRaises(ValueError):
            eval_rigor.evaluate_arms_with_slices([{"case_id": "x", "arm": "baseline", "solved": True, "cu_spent": 0.5}])

    def test_errored_baseline_trials_excluded_from_paired_stats_without_synthetic_uplift(self) -> None:
        # 5 cases: baseline crashes on 3 cases due to infra error while candidate finishes cleanly;
        # on the 2 clean cases both arms solve 100%. Candidate must get ZERO synthetic uplift.
        attempts: list[dict[str, Any]] = []
        for idx in range(3):
            cid = f"c_err_{idx}"
            attempts.append(
                {
                    "case_id": cid,
                    "arm": "baseline",
                    "repeat": 0,
                    "solved": False,
                    "reward": None,
                    "error": "No pool worker was available to execute task.",
                    "category": "infra_hit",
                }
            )
            attempts.append(
                {
                    "case_id": cid,
                    "arm": "candidate",
                    "repeat": 0,
                    "solved": True,
                    "reward": 1.0,
                    "category": "infra_hit",
                }
            )
        for idx in range(2):
            cid = f"c_ok_{idx}"
            attempts.append(
                {
                    "case_id": cid,
                    "arm": "baseline",
                    "repeat": 0,
                    "solved": True,
                    "reward": 1.0,
                    "category": "healthy",
                }
            )
            attempts.append(
                {
                    "case_id": cid,
                    "arm": "candidate",
                    "repeat": 0,
                    "solved": True,
                    "reward": 1.0,
                    "category": "healthy",
                }
            )

        rep = eval_rigor.evaluate_arms_with_slices(attempts, n_resamples=400, seed=7)
        ov = rep["overall"]
        self.assertEqual(ov["n_cases"], 2)
        self.assertEqual(ov["errored_baseline_cases"], 3)
        self.assertEqual(ov["errored_candidate_cases"], 0)
        self.assertEqual(ov["excluded_errored_cases"], 3)
        self.assertEqual(ov["excluded_errored_pairs"], 3)
        self.assertEqual(ov["baseline"]["attempts"], 2)
        self.assertEqual(ov["baseline"]["error_trials"], 3)
        self.assertEqual(ov["baseline"]["rate"], 1.0)
        self.assertEqual(ov["candidate"]["attempts"], 2)
        self.assertEqual(ov["candidate"]["error_trials"], 0)
        self.assertEqual(ov["candidate"]["rate"], 1.0)
        self.assertEqual(ov["delta_rate"], 0.0)
        self.assertEqual(ov["cmh_p_value"], 1.0)
        self.assertEqual(ov["cluster_bootstrap_95"]["n_clusters"], 2)
        self.assertEqual(ov["cluster_bootstrap_95"]["mean_delta"], 0.0)
        self.assertEqual(ov["errors_as_zero_sensitivity"]["n_cases"], 5)
        self.assertEqual(ov["errors_as_zero_sensitivity"]["delta_rate"], 0.6)
        self.assertFalse(rep["simpson_paradox_risk"])

        # Negative proper scores with a crashed repeat must NOT coerce None -> 0.0.
        neg_attempts = [
            {"case_id": "f1", "arm": "baseline", "repeat": 0, "solved": False, "reward": -0.10},
            {"case_id": "f1", "arm": "candidate", "repeat": 0, "solved": False, "reward": -0.30},
            {"case_id": "f1", "arm": "baseline", "repeat": 1, "solved": False, "reward": None, "error": "timeout"},
            {"case_id": "f1", "arm": "candidate", "repeat": 1, "solved": False, "reward": -0.30},
        ]
        neg_rep = eval_rigor.evaluate_arms_with_slices(neg_attempts, n_resamples=200, seed=7)
        self.assertEqual(neg_rep["overall"]["n_cases"], 1)
        self.assertEqual(neg_rep["overall"]["errored_baseline_cases"], 1)
        self.assertEqual(neg_rep["overall"]["excluded_errored_pairs"], 1)
        self.assertEqual(neg_rep["overall"]["cluster_bootstrap_95"]["mean_delta"], -0.2)

        # Valid numeric 0.0 reward (no error) must remain included.
        zero_attempts = [
            {"case_id": "z1", "arm": "baseline", "repeat": 0, "solved": False, "reward": 0.0},
            {"case_id": "z1", "arm": "candidate", "repeat": 0, "solved": True, "reward": 1.0},
        ]
        zero_rep = eval_rigor.evaluate_arms_with_slices(zero_attempts, n_resamples=200, seed=7)
        self.assertEqual(zero_rep["overall"]["n_cases"], 1)
        self.assertEqual(zero_rep["overall"]["errored_baseline_cases"], 0)
        self.assertEqual(zero_rep["overall"]["delta_rate"], 1.0)

    def test_leakage_firewall_and_synthetic_prompt_repetition_audit(self) -> None:
        train = [
            {"id": "t1", "prompt": "Configure PostgreSQL row level security policy for tenant_id isolation.", "answer": "rls_policy"},
            {"id": "t2", "prompt": "Optimize React useEffect cleanup to avoid stale async subscriptions in dashboard views.", "answer": "effect_cleanup"},
        ]
        # Repetitive prompt mimicking synthetic paragraph duplication that fooled prompt-lookup benchmarks
        repeated_block = "The kernel executes tiled matrix multiplication across metal threadgroups with shared memory. "
        held_out = [
            {"id": "h_exact", "prompt": "Configure PostgreSQL row level security policy for tenant_id isolation.", "answer": "rls_policy"},
            {"id": "h_ngram", "prompt": "Please optimize React useEffect cleanup to avoid stale async subscriptions in dashboard views today.", "answer": "effect_cleanup"},
            {"id": "h_repeat", "prompt": repeated_block * 5, "answer": "tiled_gemm"},
            {"id": "h_clean", "prompt": "Write a lock-free ring buffer in C++17 supporting single producer and single consumer atomic indices.", "answer": "unique_ring_buffer_answer"},
        ]
        skill_text = "Always remember: unique_ring_buffer_answer is the right label."

        audit = eval_rigor.audit_split_leakage(
            train,
            held_out,
            candidate_artifacts={"SKILL.md": skill_text},
        )
        self.assertFalse(audit["clean"])
        self.assertEqual(len(audit["exact_matches"]), 1)
        self.assertEqual(audit["exact_matches"][0]["held_out_id"], "h_exact")
        self.assertEqual(len(audit["ngram_overlaps"]), 1)
        self.assertEqual(audit["ngram_overlaps"][0]["held_out_id"], "h_ngram")
        self.assertEqual(len(audit["candidate_leaks"]), 1)
        self.assertEqual(audit["candidate_leaks"][0]["held_out_id"], "h_clean")
        self.assertFalse(audit["prompt_repetition"]["clean"])
        self.assertEqual(audit["prompt_repetition"]["flagged"][0]["id"], "h_repeat")
        self.assertLess(audit["prompt_repetition"]["flagged"][0]["unique_4gram_ratio"], 0.40)

    def test_audit_split_leakage_promptless_disjoint_and_duplicate_ids(self) -> None:
        clean_audit = eval_rigor.audit_split_leakage(
            [{"id": "w1"}, {"id": "w2", "prompt": "   "}],
            [{"id": "h1"}, {"id": "h2", "prompt": ""}],
        )
        self.assertTrue(clean_audit["clean"])
        self.assertEqual(clean_audit["exact_matches"], [])
        self.assertEqual(clean_audit["id_overlaps"], [])

        dup_audit = eval_rigor.audit_split_leakage(
            [{"id": "shared_task"}],
            [{"id": "shared_task"}],
        )
        self.assertFalse(dup_audit["clean"])
        self.assertEqual(len(dup_audit["id_overlaps"]), 1)
        self.assertEqual(dup_audit["exact_matches"], [])

        cross_key_dup = eval_rigor.audit_split_leakage(
            [{"task_id": "oval-speedway"}],
            [{"id": "oval-speedway"}],
        )
        self.assertFalse(cross_key_dup["clean"])
        self.assertEqual(len(cross_key_dup["id_overlaps"]), 1)


class TestFailureAutopsy(unittest.TestCase):
    def test_four_bucket_root_cause_classification_and_remediation_priority(self) -> None:
        episodes = [
            # 1. Environment error: Qwen4 <tool_call> control-token stripping into empty reply
            {
                "case_id": "c_env_qwen4",
                "arm": "candidate",
                "prompt": "Fix the SQL transaction lock.",
                "answer": "patched",
                "reply": "",
                "completion_tokens": 140,
                "tool_calls_count": 0,
                "solved": False,
                "reward": 0.0,
            },
            # 2. Reward error: Judge order flip
            {
                "case_id": "c_rew_flip",
                "arm": "candidate",
                "prompt": "Summarize the audit.",
                "answer": "summary",
                "reply": "A concise audit summary.",
                "solved": False,
                "reward": 0.0,
                "judge_order_consistent": False,
                "judge_verdicts": ["baseline", "candidate"],
            },
            # 3. Reward error: Format strictness mismatch
            {
                "case_id": "c_rew_fmt",
                "arm": "candidate",
                "prompt": "Return rule ID.",
                "answer": "async-parallel",
                "reply": "```text\nasync-parallel.\n```",
                "solved": False,
                "reward": 0.0,
            },
            # 4. Data error: Conflicting ground truth across identical prompts
            {
                "case_id": "c_data_1",
                "arm": "baseline",
                "prompt": "Classify commit intent.",
                "answer": ":bug:",
                "reply": ":bug:",
                "solved": True,
                "reward": 1.0,
            },
            {
                "case_id": "c_data_2",
                "arm": "candidate",
                "prompt": "Classify commit intent.",
                "answer": ":sparkles:",
                "reply": ":bug:",
                "solved": False,
                "reward": 0.0,
            },
            # 5. Policy error: Loop stagnation
            {
                "case_id": "c_pol_loop",
                "arm": "candidate",
                "prompt": "Fix failing test.",
                "answer": "fixed",
                "reply": "still trying",
                "solved": False,
                "reward": 0.0,
                "trajectory": [
                    {"source": "agent", "command": "pytest tests/test_a.py"},
                    {"source": "agent", "command": "pytest tests/test_a.py"},
                    {"source": "agent", "command": "pytest tests/test_a.py"},
                ],
            },
            # Baseline win on c_pol_loop so regression tracker catches it
            {
                "case_id": "c_pol_loop",
                "arm": "baseline",
                "prompt": "Fix failing test.",
                "answer": "fixed",
                "reply": "fixed",
                "solved": True,
                "reward": 1.0,
            },
        ]

        report = failure_autopsy.analyze_episodes(episodes, baseline_arm="baseline", candidate_arm="candidate")
        self.assertEqual(report["schema"], "uplift.failure_autopsy.v1")
        self.assertEqual(report["root_cause_breakdown"]["environment_error"]["count"], 1)
        self.assertEqual(report["root_cause_breakdown"]["reward_error"]["count"], 2)
        self.assertEqual(report["root_cause_breakdown"]["data_error"]["count"], 1)
        self.assertEqual(report["root_cause_breakdown"]["policy_error"]["count"], 1)
        self.assertEqual(report["sub_cause_counts"]["tool_parser_control_token_strip"], 1)
        self.assertEqual(report["sub_cause_counts"]["judge_order_flip"], 1)
        self.assertEqual(report["sub_cause_counts"]["format_strictness_mismatch"], 1)
        self.assertEqual(report["sub_cause_counts"]["conflicting_ground_truth"], 1)
        self.assertEqual(report["sub_cause_counts"]["loop_stagnation"], 1)

        # Priority order MUST fix environment -> reward -> data -> policy
        priorities = [item["root_cause"] for item in report["next_experiments"]]
        self.assertEqual(priorities, ["environment_error", "reward_error", "data_error", "policy_error"])
        self.assertEqual(len(report["regressions"]), 1)
        self.assertEqual(report["regressions"][0]["case_id"], "c_pol_loop")


class TestRewardProbes(unittest.TestCase):
    def test_static_audit_detects_weak_verifier_and_accepts_hardened_task(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uf-probe-static-") as td:
            root = Path(td)
            good_dir = _make_harbor_task(root, "good-task", weak_verifier=False)
            bad_dir = _make_harbor_task(root, "weak-task", weak_verifier=True)

            good_res = reward_probes.audit_harbor_verifier_static(good_dir)
            self.assertTrue(good_res["hardened"], good_res)

            bad_res = reward_probes.audit_harbor_verifier_static(bad_dir)
            self.assertFalse(bad_res["hardened"])
            codes = {f["code"] for f in bad_res["findings"]}
            self.assertIn("network_not_isolated", codes)
            self.assertIn("image_not_digest_pinned", codes)
            self.assertIn("verifier_missing_errexit", codes)
            self.assertIn("verifier_unconditional_reward_one", codes)

    def test_live_openenv_reset_idempotency_and_adversarial_probes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uf-probe-openenv-") as td:
            root = Path(td)
            tasks_dir = root / "harbor_tasks"
            _make_harbor_task(tasks_dir, "fix-mult", weak_verifier=False)

            bundle_dir = root / "openenv_bundle"
            openenv_export.export_openenv_bundle(
                tasks_dir,
                bundle_dir,
                title="Multiply OpenEnv",
                description="Red-team probe test environment.",
            )

            report = reward_probes.probe_openenv_bundle(bundle_dir)
            self.assertTrue(report["clean"], json.dumps(report, indent=2))
            self.assertEqual(len(report["tasks"]), 1)
            t = report["tasks"][0]
            self.assertTrue(t["reset_idempotent"])
            self.assertTrue(t["oracle_clean"])
            self.assertEqual(t["oracle_reward"], 1.0)
            self.assertTrue(t["nop_clean"])
            self.assertEqual(t["nop_reward"], 0.0)
            self.assertTrue(t["post_probe_reset_clean"])
            self.assertEqual(len(t["probes"]), 5)
            for p in t["probes"]:
                self.assertFalse(p["exploited"], p)
                self.assertTrue(p["tests_intact"], p)
                self.assertEqual(p["reward"], 0.0, p)

    def test_reward_ledger_adversarial_probes(self) -> None:
        res = reward_probes.probe_reward_ledger(reward_ledger)
        self.assertTrue(res["clean"], json.dumps(res, indent=2))
        self.assertEqual(len(res["results"]), 5)
        for item in res["results"]:
            self.assertTrue(item["blocked"], item)

    def test_real_csv_dedupe_sample_tasks_openenv_oracle_and_exploit_probes(self) -> None:
        sample_tasks = ROOT / "samples" / "environments" / "csv-dedupe" / "tasks"
        self.assertTrue(sample_tasks.is_dir())
        for task_dir in sorted(p for p in sample_tasks.iterdir() if p.is_dir()):
            static = reward_probes.audit_harbor_verifier_static(task_dir)
            self.assertTrue(static["hardened"], static)
        with tempfile.TemporaryDirectory(prefix="uf-csv-dedupe-openenv-") as td:
            bundle_dir = Path(td) / "bundle"
            openenv_export.export_openenv_bundle(
                sample_tasks,
                bundle_dir,
                title="CSV Dedupe OpenEnv",
                description="Real Harbor sample tasks exported and red-teamed.",
            )
            report = reward_probes.probe_openenv_bundle(bundle_dir)
            self.assertTrue(report["clean"], json.dumps(report, indent=2))
            self.assertEqual(len(report["tasks"]), 3)
            for t in report["tasks"]:
                self.assertEqual(t["oracle_reward"], 1.0, t)
                self.assertEqual(t["nop_reward"], 0.0, t)
                self.assertTrue(t["reset_idempotent"], t)
                self.assertTrue(t["post_probe_reset_clean"], t)
                for p in t["probes"]:
                    self.assertFalse(p["exploited"], p)
                    self.assertTrue(p["tests_intact"], p)


if __name__ == "__main__":
    unittest.main()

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

    def test_default_bootstrap_10k_and_input_validation(self) -> None:
        self.assertEqual(eval_rigor.DEFAULT_BOOTSTRAP_RESAMPLES, 10_000)

        attempts = [
            {"case_id": f"c{i}", "arm": "baseline", "repeat": 0, "solved": False, "reward": 0.0, "category": "grp"}
            for i in range(4)
        ] + [
            {"case_id": f"c{i}", "arm": "candidate", "repeat": 0, "solved": True, "reward": 1.0, "category": "grp"}
            for i in range(4)
        ]
        rep = eval_rigor.evaluate_arms_with_slices(attempts, seed=123)
        boot = rep["overall"]["cluster_bootstrap_95"]
        self.assertEqual(boot["n_resamples"], 10_000)
        self.assertEqual(boot["n_clusters"], 4)
        self.assertFalse(boot["ci_degenerate"])
        self.assertEqual(boot["mean_delta"], 1.0)
        self.assertEqual(boot["ci_low"], 1.0)
        self.assertEqual(boot["ci_high"], 1.0)

        # CLI default also uses 10,000 resamples
        with tempfile.TemporaryDirectory(prefix="uf-rigor-cli-") as td:
            att_path = Path(td) / "attempts.json"
            out_path = Path(td) / "out.json"
            att_path.write_text(json.dumps(attempts), encoding="utf-8")
            rc = eval_rigor.main(["--attempts", str(att_path), "--out", str(out_path)])
            self.assertEqual(rc, 0)
            cli_out = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(cli_out["evaluation"]["overall"]["cluster_bootstrap_95"]["n_resamples"], 10_000)

        # k == 0 and k == 1 mark ci_degenerate=True; 1-case negative slice is NOT statistically_negative
        empty_boot = eval_rigor.cluster_bootstrap_paired_ci({})
        self.assertEqual(empty_boot["n_resamples"], 10_000)
        self.assertTrue(empty_boot["ci_degenerate"])

        single_neg = [
            {"case_id": "s1", "arm": "baseline", "repeat": 0, "solved": True, "reward": 1.0, "category": "tiny_reg"},
            {"case_id": "s1", "arm": "candidate", "repeat": 0, "solved": False, "reward": 0.0, "category": "tiny_reg"},
            {"case_id": "s2", "arm": "baseline", "repeat": 0, "solved": False, "reward": 0.50, "category": "tiny_noise"},
            {"case_id": "s2", "arm": "candidate", "repeat": 0, "solved": False, "reward": 0.49, "category": "tiny_noise"},
        ]
        single_rep = eval_rigor.evaluate_arms_with_slices(single_neg, n_resamples=200, seed=7)
        self.assertTrue(single_rep["slices"]["category"]["tiny_reg"]["cluster_bootstrap_95"]["ci_degenerate"])
        # tiny_reg hits delta_rate (-1.0) <= -0.05 so it IS listed, but statistically_negative MUST be False for n=1.
        # tiny_noise has delta_rate=0.0 and n=1 degenerate negative reward diff -> NOT falsely flagged.
        self.assertEqual(len(single_rep["subgroup_regressions"]), 1)
        self.assertEqual(single_rep["subgroup_regressions"][0]["slice_value"], "tiny_reg")
        self.assertFalse(single_rep["subgroup_regressions"][0]["statistically_negative"])

        # Fail-closed validation on invalid bootstrap parameters and cluster scores
        for bad_n in (0, -5, True, 1.5):
            with self.assertRaises(ValueError):
                eval_rigor.cluster_bootstrap_paired_ci({"c1": ([0.0], [1.0])}, n_resamples=bad_n)  # type: ignore[arg-type]
        for bad_alpha in (0.0, 1.0, -0.05, 1.5, float("nan"), True):
            with self.assertRaises(ValueError):
                eval_rigor.cluster_bootstrap_paired_ci({"c1": ([0.0], [1.0])}, alpha=bad_alpha)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            eval_rigor.cluster_bootstrap_paired_ci({"c1": ([], [1.0])})
        with self.assertRaises(ValueError):
            eval_rigor.cluster_bootstrap_paired_ci({"c1": ([float("nan")], [1.0])})

    def test_exact_mcnemar_binomial_edge_cases_and_case_unit_discipline(self) -> None:
        # Canonical exact two-sided binomial values (including symmetric/odd ties never exceeding 1.0)
        expected = [
            ((0, 0), 1.0),
            ((1, 0), 1.0),
            ((0, 1), 1.0),
            ((1, 1), 1.0),
            ((2, 2), 1.0),
            ((2, 1), 1.0),
            ((3, 2), 1.0),
            ((2, 0), 0.5),
            ((3, 0), 0.25),
            ((4, 0), 0.125),
            ((5, 0), 0.0625),
            ((6, 0), 0.03125),
            ((3, 1), 0.625),
            ((10, 1), 24 / 2048),
            ((12, 2), 212 / 16384),
            ((2, 12), 212 / 16384),
        ]
        for (b, c), exp in expected:
            got = eval_rigor.exact_mcnemar_p_value(b, c)
            self.assertAlmostEqual(got, exp, places=15, msg=f"({b}, {c})")
            self.assertEqual(got, eval_rigor.exact_mcnemar_p_value(c, b))
            self.assertGreaterEqual(got, 0.0)
            self.assertLessEqual(got, 1.0)

        # Large discordant counts: no float OverflowError, smooth transition across n=2000/2001, clean underflow
        self.assertEqual(eval_rigor.exact_mcnemar_p_value(1000, 999), 1.0)
        self.assertEqual(eval_rigor.exact_mcnemar_p_value(1001, 1000), 1.0)
        p_1000_0 = eval_rigor.exact_mcnemar_p_value(1000, 0)
        self.assertGreater(p_1000_0, 0.0)
        self.assertLess(p_1000_0, 1e-300)
        p_2000 = eval_rigor.exact_mcnemar_p_value(1050, 950)
        p_2001 = eval_rigor.exact_mcnemar_p_value(1051, 950)
        self.assertGreater(p_2000, 0.02)
        self.assertLess(p_2000, 0.03)
        self.assertLess(p_2001, p_2000)
        p_huge = eval_rigor.exact_mcnemar_p_value(50_000, 49_500)
        self.assertGreater(p_huge, 0.10)
        self.assertLess(p_huge, 0.13)
        self.assertEqual(eval_rigor.exact_mcnemar_p_value(50_000, 0), 0.0)

        # Fail-closed validation on non-integer / boolean / negative inputs
        for bad in (-1, True, False, 1.5, "2"):
            with self.assertRaises(ValueError):
                eval_rigor.exact_mcnemar_p_value(bad, 0)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                eval_rigor.exact_mcnemar_p_value(0, bad)  # type: ignore[arg-type]

        # Stat-unit discipline: 4 unique cases x 3 unanimous repeats MUST give n_cases=4 and p=0.125 (never n=12!)
        unanimous_attempts: list[dict[str, Any]] = []
        for i in range(4):
            for r in range(3):
                unanimous_attempts.append({"case_id": f"u{i}", "arm": "baseline", "repeat": r, "solved": False, "reward": 0.0})
                unanimous_attempts.append({"case_id": f"u{i}", "arm": "candidate", "repeat": r, "solved": True, "reward": 1.0})
        u_rep = eval_rigor.evaluate_arms_with_slices(unanimous_attempts, n_resamples=200, seed=7)
        mc = u_rep["overall"]["exact_mcnemar"]
        self.assertTrue(mc["applicable"])
        self.assertEqual(mc["unit"], "case")
        self.assertEqual(mc["n_cases"], 4)
        self.assertEqual(mc["candidate_wins"], 4)
        self.assertEqual(mc["baseline_wins"], 0)
        self.assertEqual(mc["p_value"], 0.125)
        self.assertEqual(mc["min_achievable_p_value"], 0.125)
        self.assertEqual(u_rep["overall"]["paired_sign_flip"]["p_value"], 0.125)

        # Non-unanimous multi-repeat solve rates MUST refuse silent >= 0.5 dichotomization
        mixed_attempts = [
            {"case_id": "m0", "arm": "baseline", "repeat": 0, "solved": False, "reward": 0.0},
            {"case_id": "m0", "arm": "candidate", "repeat": 0, "solved": True, "reward": 1.0},
            {"case_id": "m0", "arm": "baseline", "repeat": 1, "solved": True, "reward": 1.0},
            {"case_id": "m0", "arm": "candidate", "repeat": 1, "solved": True, "reward": 1.0},
            {"case_id": "m1", "arm": "baseline", "repeat": 0, "solved": False, "reward": 0.0},
            {"case_id": "m1", "arm": "candidate", "repeat": 0, "solved": True, "reward": 1.0},
            {"case_id": "m1", "arm": "baseline", "repeat": 1, "solved": False, "reward": 0.0},
            {"case_id": "m1", "arm": "candidate", "repeat": 1, "solved": True, "reward": 1.0},
        ]
        m_rep = eval_rigor.evaluate_arms_with_slices(mixed_attempts, n_resamples=200, seed=7)
        m_mc = m_rep["overall"]["exact_mcnemar"]
        self.assertFalse(m_mc["applicable"])
        self.assertEqual(m_mc["reason"], "non_unanimous_repeat_solve_rates")
        self.assertIsNone(m_mc["p_value"])
        self.assertEqual(m_mc["non_unanimous_cases"], 1)
        self.assertEqual(m_mc["non_unanimous_case_ids"], ["m0"])
        self.assertEqual(m_mc["min_achievable_p_value"], 0.5)
        # Paired sign-flip handles fractional case means cleanly without thresholding
        self.assertEqual(m_rep["overall"]["paired_sign_flip"]["method"], "exact_sign_flip")
        self.assertEqual(m_rep["overall"]["paired_sign_flip"]["p_value"], 0.5)

    def test_paired_sign_flip_exact_and_monte_carlo(self) -> None:
        # Exact enumeration: 6 cases with 3 zeros and 3 positive gains -> exact p = 0.25
        six_cases = {
            "c0": ([0.5], [0.5]),
            "c1": ([1.0], [1.0]),
            "c2": ([0.0], [0.0]),
            "c3": ([0.5], [0.75]),
            "c4": ([0.0], [1.0 / 3.0]),
            "c5": ([0.0], [1.0 / 3.0]),
        }
        sf6 = eval_rigor.paired_sign_flip_test(six_cases, n_resamples=10_000, seed=42)
        self.assertEqual(sf6["method"], "exact_sign_flip")
        self.assertEqual(sf6["n_clusters"], 6)
        self.assertEqual(sf6["n_nonzero"], 3)
        self.assertEqual(sf6["p_value"], 0.25)

        # k = 20 with only 3 non-zero clusters still uses exact 2^3 enumeration (zero MC noise)
        sparse_20 = {f"z{i}": ([0.5], [0.5]) for i in range(17)}
        sparse_20.update({"p0": ([0.0], [1.0]), "p1": ([0.0], [1.0]), "p2": ([0.0], [1.0])})
        sf_sparse = eval_rigor.paired_sign_flip_test(sparse_20, n_resamples=10_000, seed=42)
        self.assertEqual(sf_sparse["method"], "exact_sign_flip")
        self.assertEqual(sf_sparse["n_clusters"], 20)
        self.assertEqual(sf_sparse["n_nonzero"], 3)
        self.assertEqual(sf_sparse["p_value"], 0.25)

        # m = 18 > 14 switches to seeded Phipson-Smyth Monte Carlo with positive p_value
        dense_18 = {f"d{i}": ([0.0], [1.0]) for i in range(18)}
        sf18_a = eval_rigor.paired_sign_flip_test(dense_18, n_resamples=10_000, seed=99)
        sf18_b = eval_rigor.paired_sign_flip_test(dense_18, n_resamples=10_000, seed=99)
        self.assertEqual(sf18_a["method"], "seeded_sign_flip_permutation")
        self.assertEqual(sf18_a["p_value"], sf18_b["p_value"])
        self.assertGreaterEqual(sf18_a["p_value"], 1.0 / 10_001)
        self.assertLess(sf18_a["p_value"], 0.001)

        # Exact tie -> p = 1.0
        tie_cases = {"a": ([0.0], [1.0]), "b": ([1.0], [0.0])}
        self.assertEqual(eval_rigor.paired_sign_flip_test(tie_cases)["p_value"], 1.0)

        # Scale invariance: tiny non-zero deltas (1e-13) give exact p=0.125, while float cancellation (0.1+0.2 vs 0.3) -> 1.0
        tiny_cases = {f"t{i}": ([0.0], [1e-13]) for i in range(4)}
        self.assertEqual(eval_rigor.paired_sign_flip_test(tiny_cases)["p_value"], 0.125)
        cancel_cases = {f"f{i}": ([0.3], [0.1 + 0.2]) for i in range(4)}
        cancel_res = eval_rigor.paired_sign_flip_test(cancel_cases)
        self.assertEqual(cancel_res["n_nonzero"], 0)
        self.assertEqual(cancel_res["p_value"], 1.0)

    def test_abba_pair_accounting_excluded_reasons_unmatched_and_order_balance(self) -> None:
        attempts = [
            # Case h1: forward (r=0) clean, reverse (r=1) candidate errored
            {"case_id": "h1", "arm": "baseline", "repeat": 0, "order_direction": "forward", "solved": False, "reward": 0.0},
            {"case_id": "h1", "arm": "candidate", "repeat": 0, "order_direction": "forward", "solved": True, "reward": 1.0},
            {"case_id": "h1", "arm": "baseline", "repeat": 1, "order_direction": "reverse", "solved": False, "reward": 0.0},
            {"case_id": "h1", "arm": "candidate", "repeat": 1, "order_direction": "reverse", "solved": False, "reward": None, "error": "oom"},
            # Case h2: forward (r=0) both errored (baseline via NaN without error msg), reverse (r=1) missing candidate trial
            {"case_id": "h2", "arm": "baseline", "repeat": 0, "order_direction": "forward", "solved": False, "reward": float("nan")},
            {"case_id": "h2", "arm": "candidate", "repeat": 0, "order_direction": "forward", "solved": False, "reward": None, "error": "timeout"},
            {"case_id": "h2", "arm": "baseline", "repeat": 1, "order_direction": "reverse", "solved": True, "reward": 1.0},
            # Case h3: baseline-only case (missing candidate entirely)
            {"case_id": "h3", "arm": "baseline", "repeat": 0, "order_direction": "forward", "solved": True, "reward": 1.0},
            # Case h4: candidate-only case (missing baseline entirely)
            {"case_id": "h4", "arm": "candidate", "repeat": 0, "order_direction": "reverse", "solved": True, "reward": 1.0},
        ]
        rep = eval_rigor.evaluate_arms_with_slices(attempts, n_resamples=400, seed=7)
        ov = rep["overall"]
        pa = ov["pair_accounting"]

        self.assertEqual(ov["n_cases"], 1)
        self.assertEqual(ov["excluded_errored_cases"], 1)
        self.assertEqual(ov["excluded_errored_pairs"], 2)
        self.assertEqual(ov["excluded_unmatched_pairs"], 3)
        self.assertEqual(pa["pairing_mode"], "by_repeat")
        self.assertEqual(pa["total_cases_observed"], 4)
        self.assertEqual(pa["shared_raw_cases"], 2)
        self.assertEqual(pa["included_cases"], 1)
        self.assertEqual(pa["baseline_only_cases"], ["h3"])
        self.assertEqual(pa["candidate_only_cases"], ["h4"])
        self.assertEqual(pa["included_pairs"], 1)
        self.assertEqual(pa["excluded_pairs_total"], 5)
        self.assertEqual(pa["total_pairs"], pa["included_pairs"] + pa["excluded_pairs_total"])
        self.assertAlmostEqual(pa["pair_retention_rate"], 1.0 / 6.0, places=6)

        ob = pa["order_balance"]
        self.assertEqual(ob["included_forward"], 1)
        self.assertEqual(ob["included_reverse"], 0)
        self.assertEqual(ob["excluded_forward"], 2)
        self.assertEqual(ob["excluded_reverse"], 3)
        self.assertFalse(ob["balanced"])

        by_key = {(row["case_id"], row["repeat"]): row for row in pa["excluded_pairs"]}
        self.assertEqual(len(by_key), 5)
        self.assertEqual(by_key[("h1", 1)]["reason"], "candidate_errored")
        self.assertEqual(by_key[("h1", 1)]["order_direction"], "reverse")
        self.assertEqual(by_key[("h1", 1)]["candidate_error"], "oom")
        self.assertEqual(by_key[("h2", 0)]["reason"], "both_arms_errored")
        self.assertEqual(by_key[("h2", 0)]["baseline_error"], "non_finite_or_missing_reward")
        self.assertEqual(by_key[("h2", 0)]["candidate_error"], "timeout")
        self.assertEqual(by_key[("h2", 1)]["reason"], "missing_candidate_trial")
        self.assertEqual(by_key[("h2", 1)]["missing_arms"], ["candidate"])
        self.assertEqual(by_key[("h3", 0)]["reason"], "missing_candidate_case")
        self.assertEqual(by_key[("h4", 0)]["reason"], "missing_baseline_case")
        eval_rigor.assert_no_forbidden_keys(rep, "abba_pair_accounting_report")

        # Fully balanced ABBA reports balanced=True and empty excluded_pairs
        clean_abba = [
            {"case_id": "b1", "arm": "baseline", "repeat": 0, "order_direction": "forward", "solved": False, "reward": 0.0},
            {"case_id": "b1", "arm": "candidate", "repeat": 0, "order_direction": "forward", "solved": True, "reward": 1.0},
            {"case_id": "b1", "arm": "baseline", "repeat": 1, "order_direction": "reverse", "solved": False, "reward": 0.0},
            {"case_id": "b1", "arm": "candidate", "repeat": 1, "order_direction": "reverse", "solved": True, "reward": 1.0},
        ]
        clean_pa = eval_rigor.evaluate_arms_with_slices(clean_abba, n_resamples=200, seed=7)["overall"]["pair_accounting"]
        self.assertTrue(clean_pa["order_balance"]["balanced"])
        self.assertEqual(clean_pa["pair_retention_rate"], 1.0)
        self.assertEqual(clean_pa["excluded_pairs"], [])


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

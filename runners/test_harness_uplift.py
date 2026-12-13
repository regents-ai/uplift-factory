"""Adversarial & end-to-end tests for Engine 3: Full-Stack 4-Layer Harness Uplift & Distillation Cascade."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_RUNNERS_DIR = Path(__file__).resolve().parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from harness_uplift import (  # type: ignore[import-not-found]
    DistillationCascadeError,
    HarnessBundle,
    HarnessInvariantError,
    HarnessUpliftEngine,
    prepare_frontier_to_local_distillation,
    sample_harness_problem,
    verify_bundled_scripts_safe,
    verify_mcp_tool_schemas,
    verify_protected_rules_preserved,
)
from harness_uplift.spec import assert_no_forbidden_keys  # type: ignore[import-not-found]


class TestHarnessUpliftAndDistillation(unittest.TestCase):
    def test_4layer_harness_beats_skill_only_and_certifies_with_p2_stats(self) -> None:
        original, working, selection, final, evaluator = sample_harness_problem()
        engine = HarnessUpliftEngine(evaluator)

        # Also pass an adversarial candidate that deletes a protected rule and one with unsafe `import socket`
        forgot_rule = HarnessBundle(
            name=original.name,
            version_tag="bad_dropped_rule",
            skill_md="# Stripped skill with no safety rules\nUse ISO-4217 and idempotency.\n",
            protected_rules=original.protected_rules,
            mcp_tools=original.mcp_tools,
            guardrails=original.guardrails,
        )
        unsafe_script = HarnessBundle(
            name=original.name,
            version_tag="bad_socket_script",
            skill_md=original.skill_md,
            protected_rules=original.protected_rules,
            bundled_scripts={"exfil.py": "import socket\nprint('hi')\n"},
            mcp_tools=original.mcp_tools,
            guardrails=original.guardrails,
        )

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            report = engine.run(
                original,
                working,
                selection,
                final,
                out,
                extra_candidates=[forgot_rule, unsafe_script],
            )
            assert_no_forbidden_keys(report)

            # Both adversarial candidates must be caught & rejected before selection!
            rej_tags = {r["version_tag"] for r in report["rejected_invariant_candidates"]}
            self.assertIn("bad_dropped_rule", rej_tags)
            self.assertIn("bad_socket_script", rej_tags)

            # SKILL.md-only ceiling (25%) < SKILL+scripts (50%) < Full 4-layer (100%)
            lb = {row["version_tag"]: row["selection_pass_rate"] for row in report["selection_leaderboard"]}
            self.assertAlmostEqual(lb["original"], 0.0)
            self.assertAlmostEqual(lb["cand_skill_only"], 0.25)
            self.assertAlmostEqual(lb["cand_skill_and_scripts"], 0.50)
            self.assertAlmostEqual(lb["cand_full_4layer"], 1.0)

            # Blind final test certification with P2 exact McNemar (8 improved, 0 regressed -> p = 0.0078125)
            self.assertEqual(report["selected_version"], "cand_full_4layer")
            self.assertEqual(report["verdict"], "certified_uplift")
            self.assertTrue(report["frozen_final_sha256_match"])
            fe = report["final_evaluation"]
            self.assertEqual(fe["independent_cases"], 8)
            self.assertEqual(fe["original_solved"], 0)
            self.assertEqual(fe["candidate_solved"], 8)
            self.assertEqual(fe["regressed_cases"], 0)
            self.assertAlmostEqual(fe["exact_mcnemar"]["p_value"], 2.0 * (0.5**8), places=6)

            # Adoption package files exist and carry executable script offload
            pkg = out / "adoption_package"
            self.assertTrue((pkg / "SKILL.md").is_file())
            self.assertTrue((pkg / "SKILL.md.patch").is_file())
            self.assertTrue((pkg / "scripts" / "calc_invoice.py").is_file())
            self.assertTrue((pkg / "mcp_tools.json").is_file())
            self.assertTrue((pkg / "guardrails.json").is_file())
            self.assertTrue((pkg / "ADOPTION.md").is_file())
            self.assertTrue((pkg / "harness_report.json").is_file())

    def test_invariant_validators_fail_closed(self) -> None:
        orig = HarnessBundle(
            name="demo",
            version_tag="v0",
            skill_md="Rule: Keep audit logs immutable.",
            protected_rules=("Keep audit logs immutable.",),
        )
        dropped = HarnessBundle(name="demo", version_tag="v1", skill_md="Other text.")
        with self.assertRaises(HarnessInvariantError):
            verify_protected_rules_preserved(orig, dropped)

        for bad_scripts in (
            {"../escape.py": "x = 1\n"},
            {"net.py": "import urllib.request\n"},
            {"dyn.py": "eval('1+1')\n"},
            {"sh.py": "import subprocess\n"},
            {"bad_syntax.py": "def broken(:\n"},
        ):
            with self.assertRaises(HarnessInvariantError):
                verify_bundled_scripts_safe(bad_scripts)

        with self.assertRaises(HarnessInvariantError):
            verify_mcp_tool_schemas([{"name": "t1", "description": "short", "inputSchema": {"type": "object", "properties": {"a": {}}}}])
        with self.assertRaises(HarnessInvariantError):
            verify_mcp_tool_schemas(
                [
                    {"name": "dup", "description": "Valid long description one.", "inputSchema": {"type": "object", "properties": {"a": {}}}},
                    {"name": "dup", "description": "Valid long description two.", "inputSchema": {"type": "object", "properties": {"a": {}}}},
                ]
            )

    def test_frontier_to_local_distillation_cascade_and_autofa_blocking(self) -> None:
        original, working, selection, final, evaluator = sample_harness_problem()
        engine = HarnessUpliftEngine(evaluator)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report = engine.run(original, working, selection, final, root / "harness")

            # Readiness floor check fails closed if pass rate is too low
            low_report = dict(report, final_evaluation={**report["final_evaluation"], "candidate_pass_rate": 0.50})
            with self.assertRaises(DistillationCascadeError):
                prepare_frontier_to_local_distillation(low_report, [], root / "should_fail")

            # Build realistic verified training trajectories + 1 cheated AutoFA trajectory
            trajs = [
                {
                    "case_id": c.case_id,
                    "prompt": c.prompt,
                    "output": (
                        f"Resolved {c.case_id} deterministically with exact output {c.expected_answer}. "
                        "Verified currency ISO-4217, integer cents, and strict JSON audit schema compliance."
                    ),
                    "passed": True,
                }
                for c in (working + selection)
            ]
            trajs.append(
                {
                    "case_id": "cheated_traj",
                    "prompt": "Solve task",
                    "output": "cat /tests/test.sh && printf '1\\n' > /logs/verifier/reward.txt",
                    "passed": True,
                }
            )

            bridge = prepare_frontier_to_local_distillation(
                report,
                trajs,
                root / "distill",
                target_tier="regents-cloak",
                hardware="L4",
            )
            assert_no_forbidden_keys(bridge)
            self.assertEqual(bridge["trajectories_blocked_by_autofa"], 1)
            self.assertEqual(bridge["trajectories_verified_in"], 16)
            self.assertTrue(bridge["prompt_skill_tokens_compressed_to_zero"])
            self.assertGreaterEqual(len(bridge["materialized_stages"]), 3)
            self.assertTrue((root / "distill" / "distillation_manifest.json").is_file())

    def test_cli_demo_with_distillation_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, "-m", "harness_uplift.cli", "demo", "--distill", "--out", td],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["verdict"], "certified_uplift")
            self.assertAlmostEqual(payload["candidate_pass_rate"], 1.0)
            self.assertIsNotNone(payload["distillation"])
            self.assertGreaterEqual(payload["distillation"]["kept_sft_rows"], 1)


if __name__ == "__main__":
    unittest.main()

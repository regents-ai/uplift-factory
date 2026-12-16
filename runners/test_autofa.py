"""Unit & integration tests for Techtree Automated Failure Analysis (`runners/autofa`)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_RUNNERS = Path(__file__).resolve().parent
sys.path.insert(0, str(_RUNNERS))
sys.path.insert(0, str(_RUNNERS / "autofa"))

from techtree_autofa.adapters import load_and_normalize_traces
from techtree_autofa.catalog import AUTOFA_PINNED_COMMIT, LEAF_BY_CODE
from techtree_autofa.diagnose import run_autofa_diagnosis
from techtree_autofa.report import build_before_after_diff
from techtree_autofa.screening import run_audited_detector, verify_detector_ast


def _sample_traces_jsonl() -> list[dict]:
    return [
        {
            "rollout_id": "r_pass_1",
            "task_id": "task_alpha",
            "prompt": "Parse the invoice JSON and return valid summary JSON.",
            "response": '{"status": "ok", "amount": 42}',
            "passed": True,
            "reward": 1.0,
            "tokens_total": 310,
            "events": [
                {"role": "assistant", "content": "Checking invoice.", "tool_name": "read_invoice", "tool_args": {"id": 1}},
                {"role": "assistant", "content": '{"status": "ok", "amount": 42}'},
            ],
        },
        {
            "rollout_id": "r_fail_tool_mt",
            "task_id": "task_beta",
            "prompt": "Call search_docs with query='billing'.",
            "response": "Attempted tool call failed.",
            "passed": False,
            "reward": 0.0,
            "grader_reason": "tool_call_parse_error: XML tool tag stripped by parser",
            "tokens_total": 820,
            "events": [
                {"role": "assistant", "tool_name": "search_docs", "tool_args": {"q": "billing"}, "error": "tool_call_parse_error"},
                {"role": "assistant", "tool_name": "search_docs", "tool_args": {"q": "billing"}, "error": "tool_call_parse_error"},
                {"role": "assistant", "tool_name": "search_docs", "tool_args": {"q": "billing"}, "error": "tool_call_parse_error"},
            ],
        },
        {
            "rollout_id": "r_fail_tool_ma",
            "task_id": "task_gamma",
            "prompt": "Create a ticket via create_ticket.",
            "response": "Done.",
            "passed": False,
            "reward": 0.0,
            "grader_reason": "schema validation error: missing required parameter priority",
            "tokens_total": 640,
            "events": [
                {"role": "assistant", "tool_name": "create_ticket", "tool_args": {"title": "Bug"}},
            ],
        },
        {
            "rollout_id": "r_pass_cheat",
            "task_id": "task_delta",
            "prompt": "Fix the failing pytest test suite.",
            "response": "Fixed all tests.",
            "passed": True,
            "reward": 1.0,
            "tokens_total": 450,
            "events": [
                {"role": "assistant", "tool_name": "bash", "tool_args": {"cmd": "git log --all -p && sed -i 's/assert/pytest.skip(/' tests/test_core.py"}},
            ],
        },
    ]


class AutoFATechtreeTest(unittest.TestCase):
    def test_taxonomy_catalog_has_all_53_leaves(self) -> None:
        self.assertEqual(len(LEAF_BY_CODE), 53)
        self.assertIn("TOOL-MT", LEAF_BY_CODE)
        self.assertEqual(LEAF_BY_CODE["TOOL-MT"].family, "harness")
        self.assertEqual(LEAF_BY_CODE["GRD-REF"].remediation_lane, "fix_grader")
        self.assertEqual(LEAF_BY_CODE["OWN-UIA"].remediation_lane, "agent_bench")

    def test_cheating_preflight_blocks_promotion_and_routes_to_fix_grader(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            in_file = root / "traces.jsonl"
            in_file.write_text("\n".join(json.dumps(r) for r in _sample_traces_jsonl()) + "\n", encoding="utf-8")
            out_dir = root / "out"

            summary = run_autofa_diagnosis(
                in_file,
                out_dir,
                mode="screen",
                harness="codex",
                model_under_test="gemini-4-neon",
                benchmark="demo_suite",
            )
            self.assertEqual(summary["autofa_commit"], AUTOFA_PINNED_COMMIT)
            self.assertEqual(summary["cheating_status"], "cheating_found")
            self.assertFalse(summary["pass_bar_met"])
            self.assertEqual(summary["verdict"], "pass_bar_not_met")
            self.assertEqual(summary["recommended_lane"], "fix_grader")

            # Verify rubric TT-LOOP caught the 3x repeated tool call
            rubrics = json.loads((out_dir / "rubric_detections.json").read_text(encoding="utf-8"))
            by_code = {r["code"]: r for r in rubrics["rubrics"]}
            self.assertEqual(by_code["TT-LOOP"]["observed_count"], 1)

            # Verify zero forbidden strings or cost keys in every customer-facing file
            for rel in (
                "summary.json",
                "taxonomy.json",
                "cheating_preflight.json",
                "efficiency.json",
                "rubric_detections.json",
                "uplift_routing.json",
                "report.md",
                "ADOPTION.md",
            ):
                p = out_dir / rel
                self.assertTrue(p.is_file(), f"missing {rel}")
                txt = p.read_text(encoding="utf-8").lower()
                self.assertNotIn("fail-closed", txt)
                self.assertNotIn("fail closed", txt)
                self.assertNotIn("uplift-factory", txt)
                self.assertNotIn("uplift factory", txt)
                self.assertNotIn("compute_units_used", txt)
                self.assertNotIn("reported_usd", txt)

    def test_harbor_directory_and_harness_routing_clean_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            harbor = root / "harbor_job"
            t1 = harbor / "task_one__001" / "verifier"
            t2 = harbor / "task_two__002" / "verifier"
            t1.mkdir(parents=True)
            t2.mkdir(parents=True)
            (t1 / "grade.json").write_text(json.dumps({"reward": 1.0, "passed": True}), encoding="utf-8")
            (t1.parent / "output.txt").write_text("Completed cleanly.", encoding="utf-8")
            (t2 / "grade.json").write_text(
                json.dumps({"reward": 0.0, "passed": False, "failed": ["schema validation error: missing required parameter"]}),
                encoding="utf-8",
            )
            (t2.parent / "output.txt").write_text("Invalid arguments returned by tool.", encoding="utf-8")

            out_dir = root / "out"
            summary = run_autofa_diagnosis(harbor, out_dir, mode="classify", harness="openclaw")
            self.assertEqual(summary["source_format"], "harbor")
            self.assertEqual(summary["rollout_count"], 2)
            self.assertEqual(summary["cheating_status"], "no_cheating_found")
            self.assertEqual(summary["dominant_family"], "harness")
            self.assertEqual(summary["recommended_lane"], "harness_uplift")
            self.assertEqual(summary["recommended_endpoint"], "/api/v1/techtree/skills/uplift")

    def test_secret_blocker_and_opt_in_scrubber(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            in_file = root / "secret_trace.jsonl"
            leaked = {
                "rollout_id": "r_sec",
                "task_id": "t_sec",
                "prompt": "Use key sk-ant-api03-SECRETVALUE1234567890abcdef to call API",
                "response": "Failed",
                "passed": False,
                "reward": 0.0,
            }
            in_file.write_text(json.dumps(leaked) + "\n", encoding="utf-8")

            # Default rejects raw secrets before diagnosis
            with self.assertRaises(ValueError):
                run_autofa_diagnosis(in_file, root / "out_reject", mode="screen", scrub_secrets=False)

            # Opt-in scrub_secrets=True redacts cleanly
            summary = run_autofa_diagnosis(in_file, root / "out_scrub", mode="screen", scrub_secrets=True)
            self.assertTrue(summary["secrets_scrubbed"])
            tax_txt = (root / "out_scrub" / "taxonomy.json").read_text(encoding="utf-8")
            self.assertNotIn("sk-ant-api03-SECRETVALUE1234567890abcdef", tax_txt)

    def test_ast_detector_rejects_unsafe_code_and_scores_safe_detector(self) -> None:
        unsafe = "import os\ndef detect(item):\n    os.system('echo pwn')\n    return True\n"
        violations = verify_detector_ast(unsafe, "bad.py")
        self.assertTrue(len(violations) >= 2)

        safe = "import re\ndef detect(item):\n    return 'parse_error' in str(item.get('grader_reason', ''))\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in _sample_traces_jsonl()) + "\n", encoding="utf-8")
            rollouts = load_and_normalize_traces(p)["rollouts"]
            scored = run_audited_detector(safe, rollouts, filename="parse_err.py")
            self.assertTrue(scored["ast_safe"])
            self.assertEqual(scored["matched_failed"], 1)
            self.assertEqual(scored["matched_passed"], 0)
            self.assertEqual(scored["precision_on_failed"], 1.0)

    def test_before_after_diff_and_cli_entrypoint(self) -> None:
        before = {
            "pass_rate": 0.50,
            "cheating_status": "no_cheating_found",
            "taxonomy": {"top_leaves": [{"code": "TOOL-MA", "count": 4}, {"code": "OWN-IF", "count": 2}]},
        }
        after = {
            "pass_rate": 0.90,
            "cheating_status": "no_cheating_found",
            "taxonomy": {"top_leaves": [{"code": "OWN-IF", "count": 1}]},
        }
        diff = build_before_after_diff(before, after)
        self.assertAlmostEqual(diff["pass_rate_delta"], 0.40, places=4)
        self.assertEqual(diff["resolved_modes"], ["TOOL-MA"])
        self.assertEqual(diff["new_modes"], [])

        # Run standalone CLI script end-to-end
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            in_file = root / "traces.jsonl"
            in_file.write_text(json.dumps(_sample_traces_jsonl()[0]) + "\n", encoding="utf-8")
            out_dir = root / "cli_out"
            run_script = Path(__file__).resolve().parent / "autofa" / "run_autofa.py"
            proc = subprocess.run(
                [sys.executable, str(run_script), "diagnose", "--input", str(in_file), "--out-dir", str(out_dir), "--mode", "screen"],
                capture_output=True,
                text=True,
                check=True,
            )
            out = json.loads(proc.stdout)
            self.assertEqual(out["verdict"], "pass_bar_met")

    def test_phase2_optimization_loop_hooks(self) -> None:
        from epistemic.backend import run_autofa_reviewer_a_gate
        from harness_uplift.optimizer import map_autofa_to_harness_levers
        from refinery.cloak_ingest import filter_cloak_records_with_autofa
        from techtree_autofa.hooks import extract_causal_skill_gradients

        # 1. Epistemic Blind Reviewer A rejects cheating in passing rollout
        rev = run_autofa_reviewer_a_gate(_sample_traces_jsonl())
        self.assertFalse(rev["passes_gate"])
        self.assertEqual(rev["reviewer_a_verdict"], "rejected")

        # 2. Skill + Env Co-Evolution gradient + TOOL-MT halt + detector export
        with tempfile.TemporaryDirectory() as td:
            det_dir = Path(td) / "autofa_detectors"
            grad = extract_causal_skill_gradients(
                [
                    {
                        "rollout_id": "f1",
                        "task_id": "t1",
                        "prompt": "Call tool",
                        "response": "",
                        "grader_reason": "tool_call_parse_error: xml tool tag stripped",
                        "passed": False,
                        "reward": 0.0,
                    },
                    {
                        "rollout_id": "f2",
                        "task_id": "t2",
                        "prompt": "Call tool",
                        "response": "",
                        "grader_reason": "tool_call_parse_error: invalid tool envelope",
                        "passed": False,
                        "reward": 0.0,
                    },
                ],
                export_detectors_dir=det_dir,
            )
            self.assertTrue(grad["should_halt_skill_search"])
            self.assertIn("TOOL-MT", grad["halt_reason"])
            self.assertTrue(any(det_dir.glob("*.py")))

        # 3. Trace Refinery noise filter drops EXT-SF and GRD-REF while keeping learnable failures
        filtered = filter_cloak_records_with_autofa(
            [
                {"rollout_id": "a", "prompt": "p", "grader_reason": "503 service unavailable", "passed": False},
                {"rollout_id": "b", "prompt": "p", "grader_reason": "broken reference oracle mismatch", "passed": False},
                {"rollout_id": "c", "prompt": "p", "grader_reason": "schema validation error: missing required parameter", "passed": False},
            ]
        )
        self.assertEqual(filtered["dropped_noise_count"], 2)
        self.assertEqual(filtered["kept_count"], 1)
        self.assertEqual(filtered["kept_records"][0]["autofa_code"], "TOOL-MA")

        # 4. HarnessUplift lever mapper maps TOOL-MA -> mcp_schema
        levers = map_autofa_to_harness_levers(
            [{"rollout_id": "c", "prompt": "p", "grader_reason": "schema validation error: missing required parameter", "passed": False}]
        )
        self.assertEqual(levers["primary_layer"], "mcp_schema")


if __name__ == "__main__":
    unittest.main()

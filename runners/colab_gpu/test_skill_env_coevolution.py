#!/usr/bin/env python3
"""Unit tests for Stage 2 coupled (Skill, Env) co-evolution (`skill_env_coevolution.py`)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_env_coevolution as sec  # noqa: E402

SAMPLE_SKILL_V1 = """---
name: alert-router
description: Route service incidents accurately.
---
# Alert Router
## Mandatory Constraints
- If `data_loss_risk=true`, ALWAYS return `P0-PAGE`.
## Decision Procedure
1. Check `data_loss_risk=true` -> `P0-PAGE`.
2. Otherwise return `P3-BACKLOG`.
"""

SAMPLE_SKILL_V2 = """---
name: alert-router
description: Route service incidents accurately.
---
# Alert Router
## Mandatory Constraints
- If `data_loss_risk=true`, ALWAYS return `P0-PAGE`.
## Decision Procedure
1. Check `data_loss_risk=true` -> `P0-PAGE`.
2. If `env=prod` and `error_rate_pct>=10` and `maint_window=false`, return `P1-ESCALATE`.
3. Otherwise return `P3-BACKLOG`.
"""


class SkillEnvCoevolutionTest(unittest.TestCase):
    def test_rubric_evaluator_and_oracle_nop_gate(self) -> None:
        task = {
            "id": "t1",
            "category": "security",
            "prompt": "Configure an auth handler",
            "checks": [
                {"id": "c1", "type": "regex_must_match", "pattern": r"hmac\.compare_digest"},
                {"id": "c2", "type": "regex_must_not_match", "pattern": r"==\s*secret"},
                {"id": "c3", "type": "any_of_substrings", "values": ["constant-time", "timing attack"]},
            ],
            "oracle_response": "Use hmac.compare_digest(sig, expected) for constant-time verification.",
            "nop_response": "Check if sig == secret and return True.",
        }
        ok, reason = sec.qualify_task_oracle_and_nop(task)
        self.assertTrue(ok, reason)
        res_bad = sec.evaluate_rubric_task(task, "Check if sig == secret")
        self.assertFalse(res_bad["passed"])
        self.assertLess(res_bad["score"], 0.5)

        # Empty reply must fail closed with 0.0 (never pass regex_must_not_match vacuously)
        res_empty = sec.evaluate_rubric_task(task, "   ")
        self.assertFalse(res_empty["passed"])
        self.assertEqual(res_empty["score"], 0.0)

        # Trivial task where nop passes must be rejected
        trivial = dict(task, nop_response=task["oracle_response"])
        ok2, reason2 = sec.qualify_task_oracle_and_nop(trivial)
        self.assertFalse(ok2)
        self.assertEqual(reason2, "nop_passed_trivially")

    def test_near_duplicate_grouping_prevents_split_leakage(self) -> None:
        cases = [
            {"id": "a1", "category": "cat1", "prompt": "Deploy postgres migration with lock timeout 5s on orders table", "answer": "A", "wrong": "B"},
            {"id": "a2", "category": "cat1", "prompt": "Deploy postgres migration with lock timeout 5s on orders table!", "answer": "A", "wrong": "B"},
            {"id": "b1", "category": "cat2", "prompt": "Configure Redis eviction policy volatile-lru for cache cluster", "answer": "C", "wrong": "D"},
            {"id": "c1", "category": "cat3", "prompt": "Audit TLS 1.3 cipher suite ordering in nginx ingress controller", "answer": "E", "wrong": "F"},
            {"id": "d1", "category": "cat4", "prompt": "Rotate Kubernetes service account tokens with projected volumes", "answer": "G", "wrong": "H"},
        ]
        splits = sec.stratified_group_split(cases)
        # a1 and a2 MUST land in the exact same split!
        split_of = {c["id"]: s for s, items in splits.items() for c in items}
        self.assertEqual(split_of["a1"], split_of["a2"])

    def test_initial_and_final_env_strict_anti_leakage_and_sizes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_dir = root / "env" / "initial"
            final_dir = root / "env" / "final"
            trace_file = root / "traces.jsonl"
            trace_file.write_text(
                json.dumps({"task_id": "t1", "prompt": "alert json", "reply": "P3", "outcome": "fail"}) + "\n",
                encoding="utf-8",
            )
            cases = [
                {"id": f"c{i:02d}", "category": f"cat_{i % 3}", "prompt": f"Unique incident scenario #{i} on service_{i} with error_rate_pct={i * 5}", "answer": "P1-ESCALATE", "wrong": "P3-BACKLOG"}
                for i in range(1, 13)
            ]
            init_m = sec.build_initial_env(
                env_dir=init_dir,
                skill_name="alert-router",
                skill_text=SAMPLE_SKILL_V1,
                cases=cases,
                trace_paths=[trace_file],
            )
            self.assertEqual(init_m["snapshot"], "initial")
            self.assertEqual(init_m["qualified_cases"], 12)
            self.assertEqual(init_m["ingested_trace_count"], 1)
            self.assertGreater(init_m["size"]["compressed_bytes"], 100)

            final_m = sec.build_final_env(
                initial_env_dir=init_dir,
                final_env_dir=final_dir,
                skill_name="alert-router",
                original_skill=SAMPLE_SKILL_V1,
                improved_skill=SAMPLE_SKILL_V2,
                synthesizer=None,
                probe_count=3,
            )
            self.assertEqual(final_m["snapshot"], "final")
            self.assertTrue(final_m["frozen_final_untouched"])
            self.assertEqual(final_m["frozen_final_sha256"], init_m["frozen_final_sha256"])
            self.assertGreaterEqual(final_m["regression_probes_added"], 1)
            self.assertTrue((final_dir / "regression_probes").is_dir())
            # Ensure zero internal COGS keys leaked into customer-facing Env manifests
            for mfile in (init_dir / "env_manifest.json", final_dir / "env_manifest.json"):
                txt = mfile.read_text(encoding="utf-8")
                for forbidden in ("cost_cents", "accounted_cents", "compute_units", "api_cents"):
                    self.assertNotIn(forbidden, txt)


if __name__ == "__main__":
    unittest.main()

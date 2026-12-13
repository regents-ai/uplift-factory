"""Adversarial & end-to-end tests for Engine 4A: Continuous Micro-RSI Autopilot."""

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

from harness_uplift.spec import assert_no_forbidden_keys  # type: ignore[import-not-found]
from micro_rsi import (  # type: ignore[import-not-found]
    DriftSignal,
    MicroRSIAutopilot,
    MicroRSIContract,
    MicroRSIError,
)
from refinery import sample_production_traces  # type: ignore[import-not-found]


class TestMicroRSIAutopilot(unittest.TestCase):
    def test_auto_deploy_true_is_refused_fail_closed(self) -> None:
        with self.assertRaises(MicroRSIError):
            MicroRSIContract(deployment_id="prod_agent", domain="ops", auto_deploy=True).validate()

    def test_closed_loop_cloak_cluster_to_signed_proposal_and_budget_caps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            contract = MicroRSIContract(
                deployment_id="billing_prod_v1",
                domain="billing_ops",
                max_cycles=2,
                max_usd_per_cycle=5.0,
                total_usd_cap=6.0,
                min_failure_cluster_size=2,
            )
            autopilot = MicroRSIAutopilot(contract, root)

            # 1. Below minimum cluster size -> no_trigger
            small_sig = DriftSignal(
                trigger_kind="cloak_failure_cluster",
                cycle_index=1,
                summary="Single transient failure",
                traces=(sample_production_traces()[0],),
                org_terms=("AcmeCorp", "AcmeHoldings"),
                estimated_cycle_usd=1.0,
            )
            r_noop = autopilot.run_cycle(small_sig)
            self.assertEqual(r_noop["status"], "no_trigger")
            self.assertFalse(r_noop["proposal_ready"])

            # 2. Valid cluster of 2 Cloak incidents -> chains Refinery + 4-Layer Harness + SplitFirewall -> proposal_ready_for_pr!
            real_sig = DriftSignal(
                trigger_kind="cloak_failure_cluster",
                cycle_index=2,
                summary="2 Cloak billing failures",
                traces=tuple(sample_production_traces()),
                org_terms=("AcmeCorp", "AcmeHoldings"),
                estimated_cycle_usd=4.5,
            )
            r_ok = autopilot.run_cycle(real_sig)
            assert_no_forbidden_keys(r_ok)
            self.assertEqual(r_ok["status"], "proposal_ready_for_pr")
            self.assertTrue(r_ok["proposal_ready"])
            self.assertFalse(r_ok["auto_deployed"])
            self.assertEqual(r_ok["harness_verdict"], "certified_uplift")
            self.assertEqual(r_ok["regressed_cases"], 0)
            self.assertEqual(r_ok["refinery"]["tasks_certified"], 2)
            self.assertTrue(r_ok["refinery"]["zero_leak_verified"])
            self.assertEqual(r_ok["refinery"]["red_team_hacks_found"], 0)
            self.assertEqual(len(r_ok["proposal_sha256"]), 64)

            # Confirm Epistemic SplitFirewall logged cycle 2 confirmatory holdout
            ep = autopilot.epistemic.get_campaign("mrsi_billing_prod_v1")
            self.assertIn("cycle_002_final", ep["splits"])

            # 3. Exceeding remaining total USD cap (4.5 spent + 2.0 > 6.0) -> fail-closed budget_cap_reached!
            over_budget = DriftSignal(
                trigger_kind="frontier_model_release",
                cycle_index=3,
                summary="New frontier model dropped",
                new_model_id="gemini-4-neon",
                estimated_cycle_usd=2.0,
            )
            r_cap = autopilot.run_cycle(over_budget)
            self.assertEqual(r_cap["status"], "budget_cap_reached")
            self.assertFalse(r_cap["proposal_ready"])

    def test_cli_demo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, "-m", "micro_rsi.cli", "demo", "--out", td],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "proposal_ready_for_pr")
            self.assertTrue(payload["proposal_ready"])
            self.assertFalse(payload["auto_deployed"])
            self.assertEqual(payload["refinery_tasks_certified"], 2)


if __name__ == "__main__":
    unittest.main()

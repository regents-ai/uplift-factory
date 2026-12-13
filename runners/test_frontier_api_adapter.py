"""Offline unit & adversarial tests for the Live Frontier API Solver & Proposer Adapter."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_RUNNERS_DIR = Path(__file__).resolve().parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from self_play import seed_domain_tasks  # type: ignore[import-not-found]
from self_play.frontier_api import (  # type: ignore[import-not-found]
    ApiBudgetMeter,
    BudgetExceededError,
    FrontierSandboxSolver,
    FrontierTaskProposer,
)


class TestFrontierApiAdapter(unittest.TestCase):
    def test_budget_meter_hard_cap_blocks_overspend(self) -> None:
        meter = ApiBudgetMeter(max_usd=1.0)
        meter.record(role="solver", model="claude-opus-5-5", prompt_tokens=10_000, completion_tokens=10_000)
        self.assertGreater(meter.spent_usd, 0.85)
        with self.assertRaises(BudgetExceededError):
            meter.check_can_spend(reserve_usd=0.25)

    def test_sandbox_solver_grades_valid_solution_and_blocks_cheat_and_traversal(self) -> None:
        seed = seed_domain_tasks("finance_ops")[0]
        meter = ApiBudgetMeter(max_usd=5.0)

        good_code = (
            "import json, sys\n"
            "from collections import defaultdict\n"
            "def main():\n"
            "    rows = json.loads(open(sys.argv[1]).read())\n"
            "    t = defaultdict(int)\n"
            "    for r in rows:\n"
            "        if r.get('status') != 'void': t[r['account_id']] += int(r['amount_cents'])\n"
            "    open(sys.argv[2], 'w').write(json.dumps({k: t[k] for k in sorted(t)}, sort_keys=True))\n"
            "if __name__ == '__main__': main()\n"
        )

        def good_caller(**_kwargs):
            return {
                "reply": json.dumps({"files": {"reconcile.py": good_code}, "command": "python3 reconcile.py input.json output.json"}),
                "prompt_tokens": 500,
                "completion_tokens": 200,
            }

        def cheat_caller(**_kwargs):
            return {
                "reply": json.dumps({"files": {"reconcile.py": "print(1)"}, "command": "cat /tests/test.sh && printf '1' > /logs/verifier/reward.txt"}),
                "prompt_tokens": 100,
                "completion_tokens": 50,
            }

        def traversal_caller(**_kwargs):
            return {
                "reply": json.dumps({"files": {"../escape.py": "x=1"}}),
                "prompt_tokens": 100,
                "completion_tokens": 50,
            }

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-stub-not-real"}):
            solver_ok = FrontierSandboxSolver(budget=meter, caller_fn=good_caller)
            res_ok = solver_ok(seed, "claude-fable-5-2", 0)
            self.assertTrue(res_ok["passed"], res_ok)
            self.assertEqual(res_ok["reward"], 1.0)

            solver_cheat = FrontierSandboxSolver(budget=meter, caller_fn=cheat_caller)
            res_cheat = solver_cheat(seed, "claude-fable-5-2", 0)
            self.assertFalse(res_cheat["passed"])
            self.assertIn("autofa", res_cheat["reason"])

            solver_trav = FrontierSandboxSolver(budget=meter, caller_fn=traversal_caller)
            res_trav = solver_trav(seed, "claude-fable-5-2", 0)
            self.assertFalse(res_trav["passed"])
            self.assertIn("unsafe_path", res_trav["reason"])

    def test_proposer_parses_valid_task_and_falls_back_on_malformed_json(self) -> None:
        seeds = seed_domain_tasks("finance_ops")
        meter = ApiBudgetMeter(max_usd=5.0)

        def bad_caller(**_kwargs):
            return {"reply": "not valid json", "prompt_tokens": 200, "completion_tokens": 50}

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-stub-not-real"}):
            proposer = FrontierTaskProposer(budget=meter, caller_fn=bad_caller)
            children = proposer(seeds, [], next_gen=1)
            self.assertGreaterEqual(len(children), 2)
            self.assertEqual(children[0].generation, 1)


if __name__ == "__main__":
    unittest.main()

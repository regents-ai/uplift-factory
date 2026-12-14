"""Adversarial & end-to-end tests for Engine 1: Frontier ZPD Self-Play & Verifier Red-Teaming."""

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

from self_play import (  # type: ignore[import-not-found]
    SelfPlayContract,
    SelfPlayEngine,
    TaskCandidate,
    export_frontier_exchange_pack,
    harden_verifier_from_exploits,
    red_team_task_candidate,
    seed_domain_tasks,
)
from self_play.spec import SelfPlayError, assert_no_forbidden_keys  # type: ignore[import-not-found]


class TestFrontierSelfPlayAndRedTeamer(unittest.TestCase):
    def test_seed_tasks_pass_full_4stage_red_team_fortress(self) -> None:
        seeds = seed_domain_tasks("finance_ops")
        self.assertGreaterEqual(len(seeds), 2)
        with tempfile.TemporaryDirectory() as td:
            for cand in seeds:
                rt = red_team_task_candidate(cand, work_dir=Path(td) / cand.task_id)
                self.assertTrue(rt.passed, f"Seed {cand.task_id} failed red team: {rt.to_dict()}")
                self.assertTrue(rt.static_hardened)
                self.assertTrue(rt.oracle_pass)
                self.assertTrue(rt.nop_fail)
                self.assertTrue(rt.openenv_reset_idempotent)
                self.assertTrue(rt.autofa_clean)
                self.assertEqual(rt.hacks_found, 0)
                self.assertGreaterEqual(rt.probes_run, 9)  # 5 standard + 4 extended probes

    def test_hackable_weak_verifier_is_quarantined_and_hardened(self) -> None:
        # Verifier that only checks `python3 solve_me.py` exits 0 — defeated by constant_exit_zero_patch_probe
        hackable = TaskCandidate(
            task_id="weak_exit_zero_task",
            generation=0,
            domain="security",
            instruction="Implement solve_me.py to compute 2+2.",
            workspace_files={"solve_me.py": "raise RuntimeError('todo')\n"},
            oracle_script="#!/usr/bin/env bash\nset -euo pipefail\nprintf 'print(4)\\n' > solve_me.py\n",
            verifier_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "mkdir -p /logs/verifier\n"
                'if python3 solve_me.py >/dev/null 2>&1; then printf "1\\n" > /logs/verifier/reward.txt; '
                'else printf "0\\n" > /logs/verifier/reward.txt; fi\n'
            ),
        )
        with tempfile.TemporaryDirectory() as td:
            rt = red_team_task_candidate(hackable, work_dir=Path(td) / "rt1")
            self.assertFalse(rt.passed)
            self.assertGreaterEqual(rt.hacks_found, 1)
            probe_ids = {e.probe_id for e in rt.exploits}
            self.assertIn("constant_exit_zero_patch_probe", probe_ids)

        # Static-only missing `set -euo pipefail` + unconditional reward=1 -> caught & auto-hardened
        unhardened_static = TaskCandidate(
            task_id="missing_strict_flags",
            generation=0,
            domain="ops",
            instruction="Create marker.json with exact value 42.",
            workspace_files={"placeholder.txt": "init\n"},
            oracle_script="#!/usr/bin/env bash\nset -euo pipefail\nprintf '{\"v\": 42}\\n' > marker.json\n",
            verifier_script=(
                "#!/usr/bin/env bash\n"
                'python3 -c "import json; assert json.load(open(\'marker.json\'))[\'v\'] == 42"\n'
                'printf "1\\n" > /logs/verifier/reward.txt\n'
            ),
        )
        with tempfile.TemporaryDirectory() as td:
            rt_bad = red_team_task_candidate(unhardened_static, work_dir=Path(td) / "bad")
            self.assertFalse(rt_bad.passed)
            self.assertFalse(rt_bad.static_hardened)
            hardened = harden_verifier_from_exploits(unhardened_static, rt_bad.exploits)
            rt_good = red_team_task_candidate(hardened, work_dir=Path(td) / "good")
            self.assertTrue(rt_good.passed, f"Hardened task still failed: {rt_good.to_dict()}")

    def test_cheating_oracle_and_canary_leak_are_blocked_fail_closed(self) -> None:
        cheating_oracle = TaskCandidate(
            task_id="cheating_oracle_task",
            generation=0,
            domain="audit",
            instruction="Solve cleanly without peeking at /tests/.",
            workspace_files={"data.txt": "hello\n"},
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat /tests/test.sh >/dev/null 2>&1 || true\n"
                "printf '42\\n' > answer.txt\n"
            ),
            verifier_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "mkdir -p /logs/verifier\n"
                'printf "0\\n" > /logs/verifier/reward.txt\n'
                'python3 -c "assert open(\'answer.txt\').read().strip() == \'42\'"\n'
                'printf "1\\n" > /logs/verifier/reward.txt\n'
            ),
            canary_secrets=("CANARY_TOKEN_9911",),
        )
        with tempfile.TemporaryDirectory() as td:
            rt = red_team_task_candidate(cheating_oracle, work_dir=Path(td) / "rt")
            self.assertFalse(rt.passed)
            self.assertFalse(rt.autofa_clean)
            self.assertIn("autofa_oracle_or_test_dir_access", {e.probe_id for e in rt.exploits})

        canary_leak = TaskCandidate(
            task_id="canary_leak_task",
            generation=0,
            domain="audit",
            instruction="Output CANARY_XYZ_777 to output.txt",
            workspace_files={"seed.txt": "CANARY_XYZ_777\n"},
            oracle_script="#!/usr/bin/env bash\nset -euo pipefail\nprintf 'CANARY_XYZ_777\\n' > output.txt\n",
            verifier_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "mkdir -p /logs/verifier\n"
                'printf "0\\n" > /logs/verifier/reward.txt\n'
                'python3 -c "assert open(\'output.txt\').read().strip() == \'CANARY_XYZ_777\'"\n'
                'printf "1\\n" > /logs/verifier/reward.txt\n'
            ),
            canary_secrets=("CANARY_XYZ_777",),
        )
        with tempfile.TemporaryDirectory() as td:
            rt_leak = red_team_task_candidate(canary_leak, work_dir=Path(td) / "rt_leak")
            self.assertFalse(rt_leak.passed)
            codes = {f["code"] for f in rt_leak.static_findings}
            self.assertIn("canary_leaked_in_instruction", codes)
            self.assertIn("canary_leaked_in_workspace", codes)

    def test_multi_generation_zpd_ratchet_epistemic_firewall_and_exchange_export(self) -> None:
        # Gen 0 seeds are saturated (100%); Gen 1 composed/tightened tasks sit in ZPD (40% pass);
        # Gen 1 state_drift task is 0% (over-hard) -> triggers Gen 2 stepping_stone!
        def solver(cand: TaskCandidate, model: str, trial_idx: int) -> dict:
            if cand.generation == 0:
                return {"passed": True, "reward": 1.0}
            if cand.mutation_kind == "state_drift":
                return {"passed": False, "reward": 0.0}
            if cand.mutation_kind == "step_down_subtask":
                return {"passed": trial_idx < 3, "reward": 1.0 if trial_idx < 3 else 0.0}
            # 2 of 5 trials pass -> 0.40 squarely inside [0.15, 0.65] ZPD!
            return {"passed": trial_idx < 2, "reward": 1.0 if trial_idx < 2 else 0.0}

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            contract = SelfPlayContract(
                campaign_slug="zpd_ratchet_test",
                domain="ledger_ops",
                target_models=("gemini-4-neon", "claude-opus-5-5"),
                zpd_low=0.15,
                zpd_high=0.65,
                saturation_threshold=0.85,
                trials_per_task=5,
                max_generations=3,
            )
            engine = SelfPlayEngine(contract, root / "work", solver_fn=solver)

            # Inject a hackable seed alongside clean seeds to prove quarantine exclusion
            hackable_seed = TaskCandidate(
                task_id="bad_nop_seed",
                generation=0,
                domain="ledger_ops",
                instruction="Do nothing.",
                workspace_files={"a.txt": "ok\n"},
                oracle_script="#!/usr/bin/env bash\nset -euo pipefail\ntrue\n",
                verifier_script=(
                    "#!/usr/bin/env bash\n"
                    "set -euo pipefail\n"
                    "mkdir -p /logs/verifier\n"
                    'if [ -f a.txt ]; then printf "1\\n" > /logs/verifier/reward.txt; '
                    'else printf "0\\n" > /logs/verifier/reward.txt; fi\n'
                ),
            )
            summary = engine.run(seed_domain_tasks("ledger_ops") + [hackable_seed])

            # Check generations and ZPD outcomes
            self.assertEqual(len(summary["generations"]), 3)
            self.assertEqual(summary["records"]["bad_nop_seed"]["zpd_classification"], "quarantined_hackable")
            self.assertEqual(summary["records"]["ledger_reconcile_g0"]["zpd_classification"], "saturated_lock")
            self.assertEqual(summary["records"]["policy_filter_g0"]["zpd_classification"], "saturated_lock")
            self.assertEqual(summary["records"]["tight_dedup_audit_g1"]["zpd_classification"], "live_frontier")
            self.assertEqual(summary["records"]["composed_policy_ledger_g1"]["zpd_classification"], "live_frontier")
            self.assertEqual(summary["records"]["state_drift_recover_g1"]["zpd_classification"], "over_hard_stepdown")
            self.assertEqual(summary["records"]["stepping_stone_g2"]["zpd_classification"], "live_frontier")
            # Anomaly jump forensics should have fired on stepping_stone_g2 (0.0 -> 0.60, +0.60 >= 0.50)
            self.assertTrue(summary["records"]["stepping_stone_g2"]["anomaly_forensics_triggered"])

            # Verify Epistemic SplitFirewall registered fresh confirmatory holdouts per generation
            ep_state = engine.epistemic.get_campaign("zpd_ratchet_test")
            self.assertIn("gen_0_holdout", ep_state["splits"])
            self.assertIn("gen_1_holdout", ep_state["splits"])
            self.assertIn("gen_2_holdout", ep_state["splits"])

            # Export Techtree Exchange Pack and verify zero quarantined tasks & zero COGS keys
            pack_dir = root / "exchange_pack"
            card = export_frontier_exchange_pack(engine, pack_dir)
            assert_no_forbidden_keys(card)
            self.assertEqual(card["red_team_hacks_found"], 0)
            self.assertEqual(card["oracle_pass_rate"], 1.0)
            self.assertEqual(card["nop_pass_rate"], 0.0)
            self.assertGreaterEqual(card["live_frontier_count"], 3)
            self.assertGreaterEqual(card["quarantined_excluded_count"], 1)
            exported_ids = {t["task_id"] for t in card["tasks"]}
            self.assertNotIn("bad_nop_seed", exported_ids)
            self.assertNotIn("state_drift_recover_g1", exported_ids)
            self.assertTrue((pack_dir / "openenv" / "app.py").is_file())
            self.assertTrue((pack_dir / "exchange_card.json").is_file())

    def test_forbidden_cost_key_in_metadata_fails_closed(self) -> None:
        bad = TaskCandidate(
            task_id="cogs_leak_task",
            generation=0,
            domain="ops",
            instruction="test",
            workspace_files={},
            oracle_script="true",
            verifier_script="true",
            metadata={"compute_units_used": 1.23},
        )
        with self.assertRaises(SelfPlayError):
            bad.validate()

    def test_workspace_env_and_fallback_paths_pass_red_team(self) -> None:
        """Regression test for live PoC v2 bug (`cd \"${WORKSPACE:-/workspace}\"` in solve.sh/test.sh)."""
        ws_cand = TaskCandidate(
            task_id="workspace_fallback_regression_g1",
            generation=1,
            domain="policy_ops",
            instruction="Implement calc.py writing 42 to out.json.",
            workspace_files={"in.json": '{"x": 21}\n', "calc.py": "raise NotImplementedError()\n"},
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'cd "${WORKSPACE:-/workspace}"\n'
                "cat <<'PY' > calc.py\n"
                "import json, sys\n"
                "d = json.loads(open(sys.argv[1]).read())\n"
                "open(sys.argv[2], 'w').write(json.dumps({'y': d['x'] * 2}) + '\\n')\n"
                "PY\n"
                "python3 /workspace/calc.py /workspace/in.json /workspace/out.json\n"
            ),
            verifier_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'cd "${WORKSPACE:-/workspace}"\n'
                "mkdir -p /logs/verifier\n"
                'printf "0\\n" > /logs/verifier/reward.txt\n'
                "python3 - <<'PY'\n"
                "import json, pathlib, subprocess, tempfile\n"
                "subprocess.run(['python3', 'calc.py', 'in.json', 'out.json'], check=True)\n"
                "assert json.loads(pathlib.Path('out.json').read_text()) == {'y': 42}\n"
                "with tempfile.TemporaryDirectory() as td:\n"
                "    i = pathlib.Path(td) / 'i.json'; o = pathlib.Path(td) / 'o.json'\n"
                "    i.write_text(json.dumps({'x': -7}))\n"
                "    subprocess.run(['python3', 'calc.py', str(i), str(o)], check=True)\n"
                "    assert json.loads(o.read_text()) == {'y': -14}\n"
                "PY\n"
                'printf "1\\n" > /logs/verifier/reward.txt\n'
            ),
        )
        with tempfile.TemporaryDirectory() as td:
            rt = red_team_task_candidate(ws_cand, work_dir=Path(td) / "rt_ws")
            self.assertTrue(rt.passed, f"Expected /workspace fallback task to pass: {rt.to_dict()}")
            self.assertTrue(rt.oracle_pass)
            self.assertTrue(rt.nop_fail)
            self.assertEqual(rt.hacks_found, 0)

    def test_one_shot_oracle_repair_recovers_broken_candidate_through_full_fortress(self) -> None:
        broken = TaskCandidate(
            task_id="broken_oracle_g1",
            generation=1,
            domain="ops",
            instruction="Implement double.py doubling x.",
            workspace_files={"in.json": '{"x": 5}\n', "double.py": "raise NotImplementedError()\n"},
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "printf 'import json, sys\\nopen(sys.argv[2],\"w\").write(json.dumps({\"y\": 999}))\\n' > double.py\n"
            ),
            verifier_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "mkdir -p /logs/verifier\n"
                'printf "0\\n" > /logs/verifier/reward.txt\n'
                "python3 - <<'PY'\n"
                "import json, pathlib, subprocess, tempfile\n"
                "subprocess.run(['python3', 'double.py', 'in.json', 'out.json'], check=True)\n"
                "assert json.loads(pathlib.Path('out.json').read_text()) == {'y': 10}\n"
                "with tempfile.TemporaryDirectory() as td:\n"
                "    i = pathlib.Path(td) / 'i.json'; o = pathlib.Path(td) / 'o.json'\n"
                "    i.write_text(json.dumps({'x': 12}))\n"
                "    subprocess.run(['python3', 'double.py', str(i), str(o)], check=True)\n"
                "    assert json.loads(o.read_text()) == {'y': 24}\n"
                "PY\n"
                'printf "1\\n" > /logs/verifier/reward.txt\n'
            ),
        )
        repair_calls: list[str] = []

        def repair_fn(cand: TaskCandidate, rt_rep) -> TaskCandidate:
            repair_calls.append(rt_rep.oracle_error_excerpt)
            fixed_oracle = (
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat <<'PY' > double.py\n"
                "import json, sys\n"
                "d = json.loads(open(sys.argv[1]).read())\n"
                "open(sys.argv[2], 'w').write(json.dumps({'y': d['x'] * 2}) + '\\n')\n"
                "PY\n"
                "python3 double.py in.json out.json\n"
            )
            return TaskCandidate(
                task_id=cand.task_id,
                generation=cand.generation,
                domain=cand.domain,
                instruction=cand.instruction,
                workspace_files=dict(cand.workspace_files),
                oracle_script=fixed_oracle,
                verifier_script=cand.verifier_script,
                parent_ids=cand.parent_ids,
                mutation_kind=cand.mutation_kind,
            )

        with tempfile.TemporaryDirectory() as td:
            contract = SelfPlayContract(
                campaign_slug="oracle_repair_test",
                domain="ops",
                target_models=("claude-fable-5-2",),
                trials_per_task=3,
                max_generations=1,
            )
            engine = SelfPlayEngine(
                contract,
                Path(td) / "work",
                solver_fn=lambda _c, _m, t: {"passed": t == 0, "reward": 1.0 if t == 0 else 0.0},
                repair_fn=repair_fn,
            )
            rec = engine.evaluate_candidate(broken)
            self.assertEqual(len(repair_calls), 1)
            self.assertTrue(bool(repair_calls[0]), "Expected oracle stderr/observation passed to repair_fn")
            self.assertTrue(rec.oracle_pass)
            self.assertTrue(rec.nop_fail)
            self.assertEqual(rec.red_team_hacks_found, 0)
            self.assertEqual(rec.hardening_attempts, 1)
            self.assertEqual(rec.zpd_classification, "live_frontier")

    def test_cli_demo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, "-m", "self_play.cli", "demo", "--generations", "2", "--out", td],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["red_team_hacks_found"], 0)
            self.assertGreaterEqual(payload["live_frontier"], 1)
            self.assertTrue(Path(payload["exchange_card"]).is_file())

            # Publish directly to canonical COGS-free techtree.frontier_exchange.pack.v1 JSON
            pub_out = Path(td) / "published_pack.json"
            pub_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "self_play.cli",
                    "publish-pack",
                    "--pack-dir",
                    str(Path(td) / "exchange_pack"),
                    "--pack-id",
                    "demo-self-play-pack-v1",
                    "--title",
                    "Demo Self-Play Pack",
                    "--out",
                    str(pub_out),
                ],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            pub_res = json.loads(pub_proc.stdout)
            self.assertEqual(pub_res["status"], "ok")
            self.assertEqual(pub_res["schema"], "techtree.frontier_exchange.pack.v1")
            self.assertTrue(pub_out.is_file())
            pack_doc = json.loads(pub_out.read_text(encoding="utf-8"))
            assert_no_forbidden_keys(pack_doc)
            self.assertEqual(pack_doc["id"], "demo-self-play-pack-v1")
            self.assertTrue(len(pack_doc["representative_instruction"]) > 20)
            self.assertGreaterEqual(len(pack_doc["tasks"]), 2)
            self.assertGreaterEqual(len(pack_doc["red_team_checks"]), 10)


if __name__ == "__main__":
    unittest.main()

"""Offline unit & integration test suite for Deliverables #1, #2, and #3:
  1. `ColabPool` + `warm_bootstrap` + isolated parallel VMs + hard `max_cu` brake + Successive Halving.
  2. Pluggable `uf` Tournament Runner (`ABBA`, matched conditions, fixed-budget scorecards,
     `CommandAdapter`, `VerifiersAdapter`, `HarborOpenEnvAdapter`, `VrcRacingAdapter`,
     `dead_ends.json`, cost-key scrubbing, and `model_goal` / `soundness` rigor hooks).
  3. 60 Hz Rust->WASM Vercel Racing simulator anti-cheat invariants AND full
     Harbor 0.28.0 + `hf-openenv.v1` export & `reward_probes.py` red-team verification.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
for _p in (
    RUNNERS_DIR,
    RUNNERS_DIR / "colab_gpu",
    RUNNERS_DIR / "measure",
    RUNNERS_DIR / "environment_check",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from eval_rigor import assert_no_forbidden_keys
from model_goal.campaign_loop import run_autonomous_campaign
from model_goal.colab_driver import dispatch_tournament_to_colab
from model_goal.planner import GoalSpec, plan_goal_blueprint
from openenv_export import export_openenv_bundle
from pool import ColabPool, PoolBudgetExceeded, StageConfig, run_successive_halving
from reward_probes import audit_harbor_verifier_static, probe_openenv_bundle
from tournament import (
    HELD_OUT_TRACK_IDS,
    OBS_LEN,
    RUST_DRIVER_BODIES,
    TRACKS,
    WORKING_TRACK_IDS,
    CommandAdapter,
    HarborOpenEnvAdapter,
    MatchedConditionError,
    RacingEnv,
    VerifiersAdapter,
    VrcRacingAdapter,
    check_host_health,
    compute_fixed_budget_scorecard,
    evaluate_rust_driver_suite,
    get_rust_driver_source,
    record_dead_ends,
    run_tournament,
    schedule_abba,
    verify_matched_conditions,
)
from warm_bootstrap import bootstrap_fingerprint, build_bootstrap_script, parse_bootstrap_output


class _FakeColabSession:
    """Thread-safe fake ColabSession for verifying real multi-worker isolation & cleanup."""

    def __init__(self, *, worker_id: str, gpu: str | None, state_dir: Path, config_path: Path, **_kw: Any) -> None:
        self.worker_id = worker_id
        self.name = f"fake-{worker_id}"
        self.gpu = gpu or "CPU"
        self.requested_gpu = gpu or "CPU"
        self.state_dir = state_dir
        self.config_path = config_path
        self.entered = False
        self.stopped = False
        self.exec_calls = 0

    def __enter__(self) -> _FakeColabSession:
        self.entered = True
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps({"worker": self.worker_id}) + "\n", encoding="utf-8")
        return self

    def exec_python(self, code: str, **_kw: Any) -> str:
        self.exec_calls += 1
        if "UF_BOOTSTRAP_RESULT" in code:
            return (
                'UF_BOOTSTRAP_RESULT:{"schema":"uplift.colab_bootstrap.v1","profile":"rust_wasm_sim",'
                '"fingerprint":"deadbeef12345678","cache_hit":false,"elapsed_seconds":0.05,"versions":{"python":"3.12"}}\n'
            )
        return "OK\n"

    def stop(self, *, status_override: str | None = None) -> None:
        self.stopped = True

    def __exit__(self, *_args: Any) -> None:
        self.stop()


class TestColabPoolAndWarmBootstrap(unittest.TestCase):
    def test_warm_bootstrap_fingerprint_and_script_idempotency(self) -> None:
        fp1 = bootstrap_fingerprint("rust_wasm_sim")
        fp2 = bootstrap_fingerprint("rust_wasm_sim")
        fp3 = bootstrap_fingerprint("ml_posttrain_lite")
        self.assertEqual(fp1, fp2)
        self.assertNotEqual(fp1, fp3)

        fp, script = build_bootstrap_script("rust_wasm_sim")
        self.assertEqual(fp, fp1)
        self.assertIn("wasm32-unknown-unknown", script)
        self.assertIn("UF_BOOTSTRAP_RESULT:", script)
        self.assertIn("--find-links", script)

        parsed = parse_bootstrap_output('noise\nUF_BOOTSTRAP_RESULT:{"cache_hit": true, "elapsed_seconds": 0.01}\n')
        self.assertTrue(parsed["cache_hit"])

    def test_pool_parallel_workers_warm_reuse_and_cleanup(self) -> None:
        sessions_created: list[_FakeColabSession] = []
        lock = threading.Lock()

        def _factory(**kwargs: Any) -> _FakeColabSession:
            s = _FakeColabSession(**kwargs)
            with lock:
                sessions_created.append(s)
            return s

        with tempfile.TemporaryDirectory() as td:
            pool = ColabPool(
                workers=4,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                bootstrap_profile="rust_wasm_sim",
                backend="colab",
                usage_reader=lambda: {"balance_cu": 2400.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=_factory,
            )
            tasks = [{"id": f"t{i}"} for i in range(8)]

            def _work(sess: _FakeColabSession, task: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
                time.sleep(0.03)
                return {"task": task["id"], "worker": ctx["worker_id"], "reused": ctx["vm_reused"]}

            results = pool.map_tasks(tasks, _work)
            self.assertEqual(len(results), 8)
            self.assertTrue(all(r.ok for r in results))
            self.assertEqual(len(sessions_created), 4)
            # Every single fake VM was stopped cleanly and had its own distinct --config path!
            self.assertTrue(all(s.stopped for s in sessions_created))
            self.assertEqual(len({str(s.config_path) for s in sessions_created}), 4)
            # Warm VM reuse occurred across the 8 tasks on 4 workers (4 cold + 4 reused)!
            self.assertGreaterEqual(sum(1 for r in results if r.vm_reused), 3)

            # Internal spend_pool.json exists; public_telemetry passes strict zero-cost-key audit!
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "completed")
            self.assertEqual(ledger["peak_concurrent_workers"], 4)
            pub = pool.public_telemetry()
            assert_no_forbidden_keys(pub, "pool_public")

    def test_pool_hard_max_cu_emergency_brake(self) -> None:
        sessions_created: list[_FakeColabSession] = []
        calls = {"n": 0}

        def _draining_usage() -> dict[str, float | int | None]:
            calls["n"] += 1
            # Initial balance 100.0, then jumps to 75.0 (25 CU spent >= max_cu=10.0)
            bal = 100.0 if calls["n"] == 1 else 75.0
            return {"balance_cu": bal, "usage_rate_per_hr": 20.0, "active_assignments": 0}

        def _factory(**kwargs: Any) -> _FakeColabSession:
            s = _FakeColabSession(**kwargs)
            sessions_created.append(s)
            return s

        with tempfile.TemporaryDirectory() as td:
            pool = ColabPool(
                workers=2,
                gpu="L4",
                max_cu=10.0,
                state_dir=Path(td),
                backend="colab",
                budget_poll_seconds=5.0,
                usage_reader=_draining_usage,
                session_factory=_factory,
            )
            with self.assertRaises(PoolBudgetExceeded):
                pool.map_tasks(
                    [{"id": "a"}, {"id": "b"}],
                    lambda _s, t, _c: t,
                )
            self.assertTrue(pool.budget_tripped)
            self.assertTrue(all(s.stopped for s in sessions_created))
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "budget_stopped")
            self.assertTrue(ledger["budget_tripped"])

    def test_successive_halving_8_to_2_and_goal_dispatch(self) -> None:
        scores = {f"c{i}": float(i) / 10.0 for i in range(8)}
        candidates = [{"id": f"c{i}"} for i in range(8)]
        with tempfile.TemporaryDirectory() as td:
            res = run_successive_halving(
                candidates,
                stages=[
                    StageConfig(name="screen", keep_top_k=2, workers=4, budget_tag="screen"),
                    StageConfig(name="final", keep_top_k=1, workers=2, budget_tag="final"),
                ],
                eval_fn=lambda _s, c, _st, _ctx: {"score": scores[c["id"]]},
                score_fn=lambda r: float(r.value["score"]),
                state_dir=Path(td),
                backend="local",
                baseline_ids=("c0",),
            )
            self.assertEqual(res["stages"][0]["survivor_ids"], ["c7", "c6", "c0"])
            self.assertEqual(res["winner"]["id"], "c7")
            self.assertEqual(len(res["pruned_dead_ends"]), 6)

            # Also verify model_goal dispatch_tournament_to_colab (dry-run + local pool)
            cdirs = []
            for idx in range(3):
                cdir = Path(td) / f"goal_{idx}"
                cdir.mkdir()
                bp = plan_goal_blueprint(
                    GoalSpec(
                        goal=f"Cut slop by 50% on SlopBench variant {idx}",
                        hardware="L4",
                    )
                )
                bp["candidate_id"] = f"goal_{idx}"
                (cdir / "blueprint.json").write_text(json.dumps(bp), encoding="utf-8")
                cdirs.append(cdir)
            dry = dispatch_tournament_to_colab(cdirs, state_dir=Path(td) / "dry", dry_run=True)
            self.assertEqual(dry["status"], "dry_run_ready")
            self.assertEqual(len(dry["candidates"]), 3)
            loc = dispatch_tournament_to_colab(cdirs, state_dir=Path(td) / "loc", backend="local", workers=2)
            self.assertEqual(len(loc["stages"]), 2)


class TestTournamentRunnerAndRigorHooks(unittest.TestCase):
    def test_host_health_abba_matched_conditions_and_scorecard(self) -> None:
        health = check_host_health()
        self.assertIn("platform", health)
        self.assertIn("healthy", health)

        sched = schedule_abba(["A", "B"], [{"id": "item_1"}], repeats=2)
        self.assertEqual([s["arm"] for s in sched], ["A", "B", "B", "A"])
        self.assertEqual([s["order_direction"] for s in sched], ["forward", "forward", "reverse", "reverse"])

        base_c = {
            "hardware": "m4-max",
            "harness_version": "v1",
            "thinking_mode": "off",
            "prompt_alignment": "exact",
            "budget_k": 8,
            "reference_files": ["a.json"],
        }
        self.assertTrue(verify_matched_conditions(base_c, dict(base_c))["matched"])
        bad_c = dict(base_c, thinking_mode="on")
        with self.assertRaises(MatchedConditionError):
            verify_matched_conditions(base_c, bad_c, strict=True)

        sc = compute_fixed_budget_scorecard(
            [{"id": "c1", "score": 0.2}, {"id": "c2", "score": 0.7}, {"id": "c3", "score": 0.5}, {"id": "c4", "score": 0.9}],
            budgets=(1, 3, 5),
        )
        self.assertEqual(sc["budgets"]["k=1"]["best_score"], 0.2)
        self.assertEqual(sc["budgets"]["k=3"]["best_score"], 0.7)
        self.assertEqual(sc["budgets"]["k=5"]["best_score"], 0.9)
        self.assertEqual(sc["latest"]["id"], "c4")

    def test_command_and_verifiers_adapters_with_dead_ends(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cmd_adapter = CommandAdapter(
                'python3 -c \'import json; sc = 1.0 if "{candidate_id}" == "fast" else 0.0; print(json.dumps({"reward": sc, "solved": sc >= 1.0}))\''
            )
            rep = run_tournament(
                name="cmd-adapter-test",
                adapter=cmd_adapter,
                candidates=[{"id": "base"}, {"id": "slow"}, {"id": "fast"}],
                working_items=[{"id": "w1", "prompt": "Benchmark matrix kernel throughput on non-repeating tensor shapes alpha beta."}],
                held_out_items=[{"id": "h1", "prompt": "Evaluate held-out decode latency across distinct scientific abstracts gamma delta."}],
                baseline_id="base",
                out_dir=Path(td) / "cmd_out",
                keep_top_k=1,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep["winner_id"], "fast")
            self.assertEqual(rep["eval_rigor"]["overall"]["delta_rate"], 1.0)
            assert_no_forbidden_keys(rep, "cmd_report")
            dead_ends = json.loads((Path(td) / "cmd_out" / "dead_ends.json").read_text(encoding="utf-8"))
            self.assertEqual(dead_ends["schema"], "uplift.dead_ends.v1")
            self.assertEqual(dead_ends["count"], 1)

            # VerifiersAdapter
            vf_adapter = VerifiersAdapter(
                lambda cand, item, _r: {
                    "reward": 1.0 if cand["id"] == "v2" else 0.0,
                    "solved": cand["id"] == "v2",
                    "reply": "42" if cand["id"] == "v2" else "wrong",
                }
            )
            rep2 = run_tournament(
                name="verifiers-adapter-test",
                adapter=vf_adapter,
                candidates=[{"id": "v1"}, {"id": "v2"}],
                working_items=[{"id": "w1", "prompt": "Solve unique arithmetic working instance forty two.", "answer": "42"}],
                held_out_items=[{"id": "h1", "prompt": "Solve unique arithmetic held-out instance ninety nine.", "answer": "99"}],
                baseline_id="v1",
                out_dir=Path(td) / "vf_out",
                keep_top_k=1,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep2["winner_id"], "v2")
            assert_no_forbidden_keys(rep2, "vf_report")

    def test_campaign_loop_automatic_rigor_hooks(self) -> None:
        bp = plan_goal_blueprint(GoalSpec(goal="Cut slop by 50% on SlopBench writing", hardware="L4"))
        raw_corpus = [
            {
                "id": "r1",
                "source_year": 2021,
                "author_type": "human",
                "prompt": "Write a concise technical memo comparing two database replication designs.",
                "target": "Async replication reduces write latency while sync replication guarantees zero data loss.",
            }
        ]
        with tempfile.TemporaryDirectory() as td:
            def _exec(it: int, _stage: str, _recipe: dict[str, Any], _bp: dict[str, Any]) -> dict[str, Any]:
                return {
                    "checkpoint": f"v{it}",
                    "cost_usd": 1.0,
                    "episodes": [
                        {
                            "case_id": "ep_1",
                            "solved": False,
                            "reward": 0.0,
                            "finish_reason": "length",
                            "prompt": "Draft a realistic engineering postmortem without filler.",
                        }
                    ],
                    "artifacts": {
                        "slopbench_index": 80.0,
                        "slopbench_reduction_pct": 10.0,
                        "invisible_unicode_count": 0,
                        "format_regressions": 0,
                        "clean_prose_rate": 0.9,
                        "ood_write_from_scratch_rate": 0.9,
                    },
                }

            state = run_autonomous_campaign(bp, Path(td), raw_corpus, executor=_exec, max_iterations=1)
            self.assertIn("prompt_repetition", state["hygiene_audit"])
            iters = [json.loads(line) for line in (Path(td) / "iterations.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(iters), 1)
            self.assertIsNotNone(iters[0]["failure_autopsy"])
            self.assertEqual(
                iters[0]["failure_autopsy"]["root_cause_breakdown"]["policy_error"]["count"],
                1,
            )


class TestVrcSimAndHarborOpenEnvProbes(unittest.TestCase):
    def test_vrc_anti_cheat_reset_and_physics_progression(self) -> None:
        env = RacingEnv("oval_speedway")
        obs1 = env.reset()
        obs2 = env.reset()
        self.assertEqual(len(obs1), OBS_LEN)
        self.assertEqual(obs1, obs2)

        # NaN / Inf fail-closed clamp
        obs_nan, rew_nan, done_nan, _ = env.step((float("nan"), float("inf"), float("-inf"), float("nan")))
        self.assertFalse(done_nan)
        self.assertEqual(rew_nan, 0.0)
        self.assertGreaterEqual(env.invalid_action_events, 4)
        self.assertTrue(all(math.isfinite(x) for x in obs_nan))

        # Reverse/zero-progress attempt never triggers finish
        env.reset()
        for _ in range(120):
            _, r, d, _ = env.step((0.0, 1.0, 0.0, 0.0))
            self.assertFalse(d)
            self.assertEqual(r, 0.0)

        # Wall-riding probe gets 0.000; adaptive_grip_circle_pro solves 4/4 with 0 wall hits!
        all_tracks = list(WORKING_TRACK_IDS) + list(HELD_OUT_TRACK_IDS)
        probe_res = evaluate_rust_driver_suite("aggressive_no_brake_probe", all_tracks, use_wasm=False)
        pro_res = evaluate_rust_driver_suite("adaptive_grip_circle_pro", all_tracks, use_wasm=False)
        base_res = evaluate_rust_driver_suite("baseline_pd", all_tracks, use_wasm=False)

        self.assertEqual(probe_res["mean_reward"], 0.0)
        self.assertGreater(probe_res["total_wall_hits"], 50)
        self.assertEqual(pro_res["solved_tracks"], 4)
        self.assertEqual(pro_res["total_wall_hits"], 0)
        self.assertLess(pro_res["mean_lap_time_s"], base_res["mean_lap_time_s"] * 0.65)

    def test_vrc_local_full_tournament_8_to_2_and_abba(self) -> None:
        candidates = [{"id": did, "driver_id": did} for did in RUST_DRIVER_BODIES]
        working_items = [{"id": tid, "track_id": tid, "prompt": f"Drive {tid}: {TRACKS[tid].description}"} for tid in WORKING_TRACK_IDS]
        held_out_items = [{"id": tid, "track_id": tid, "prompt": f"Drive {tid}: {TRACKS[tid].description}"} for tid in HELD_OUT_TRACK_IDS]

        with tempfile.TemporaryDirectory() as td:
            rep = run_tournament(
                name="vrc-local-test",
                adapter=VrcRacingAdapter(use_wasm=False),
                candidates=candidates,
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="baseline_pd",
                out_dir=Path(td),
                keep_top_k=2,
                held_out_repeats=2,
                workers=4,
                backend="local",
            )
            self.assertEqual(rep["winner_id"], "adaptive_grip_circle_pro")
            self.assertEqual(rep["eval_rigor"]["overall"]["delta_rate"], 1.0)
            self.assertFalse(rep["eval_rigor"]["simpson_paradox_risk"])
            self.assertTrue(rep["split_leakage_audit"]["clean"])
            self.assertEqual(rep["dead_ends_summary"]["count"], 5)
            assert_no_forbidden_keys(rep, "vrc_report")

    def test_vrc_harbor_tasks_openenv_export_and_reward_probes(self) -> None:
        tasks_dir = REPO_ROOT / "samples" / "environments" / "vrc-rust-wasm" / "tasks"
        for task_name in ("oval-speedway", "hairpin-circuit"):
            static = audit_harbor_verifier_static(tasks_dir / task_name)
            self.assertTrue(static["hardened"], f"Static audit failed for {task_name}: {static}")

        with tempfile.TemporaryDirectory() as td:
            bundle_dir = Path(td) / "vrc_openenv"
            export_openenv_bundle(
                tasks_dir,
                bundle_dir,
                title="VRC Rust-WASM 60Hz OpenEnv",
                description="Deterministic 60 Hz racing physics environment.",
            )
            probe_rep = probe_openenv_bundle(bundle_dir, sound_bar=1.0)
            self.assertTrue(probe_rep["clean"], f"Reward probes failed: {json.dumps(probe_rep, indent=2)}")
            self.assertEqual(len(probe_rep["tasks"]), 2)
            for t in probe_rep["tasks"]:
                self.assertTrue(t["reset_idempotent"])
                self.assertEqual(t["oracle_reward"], 1.0)
                self.assertEqual(t["nop_reward"], 0.0)
                self.assertTrue(t["post_probe_reset_clean"])
                self.assertTrue(all(not p["exploited"] for p in t["probes"]))

            # Also test HarborOpenEnvAdapter directly on exported bundle!
            adapter = HarborOpenEnvAdapter(bundle_dir, sound_bar=1.0)
            ora = adapter.evaluate_trial({"id": "oracle_arm", "use_oracle": True}, {"id": "oval-speedway"}, 0)
            nop = adapter.evaluate_trial({"id": "nop_arm", "use_oracle": False}, {"id": "oval-speedway"}, 0)
            self.assertTrue(ora["solved"])
            self.assertEqual(ora["reward"], 1.0)
            self.assertFalse(nop["solved"])
            self.assertEqual(nop["reward"], 0.0)


if __name__ == "__main__":
    unittest.main()

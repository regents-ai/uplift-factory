"""Offline unit & integration test suite for Deliverables #1, #2, and #3:
  1. `ColabPool` + `warm_bootstrap` + isolated parallel VMs + hard `max_cu` brake + Successive Halving.
  2. Pluggable `uf` Tournament Runner (`ABBA`, matched conditions, fixed-budget scorecards,
     `CommandAdapter`, `VerifiersAdapter`, `HarborOpenEnvAdapter`, `VrcRacingAdapter`,
     `dead_ends.json`, cost-key scrubbing, and `model_goal` / `soundness` rigor hooks).
  3. 60 Hz Rust->WASM Vercel Racing simulator anti-cheat invariants AND full
     Harbor 0.28.0 + `hf-openenv.v1` export & `reward_probes.py` red-team verification.
"""

from __future__ import annotations

import io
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
from unittest import mock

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
from pool import (
    ColabPool,
    PoolBudgetExceeded,
    StageConfig,
    _LocalWorkerSession,
    run_successive_halving,
)
from reward_probes import audit_harbor_verifier_static, probe_openenv_bundle
import session as colab_session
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


class TestWave3BRegressions(unittest.TestCase):
    def test_stage2_abba_failed_trial_preserves_attribution_slices_and_paired_eval(self) -> None:
        working_items = [
            {
                "id": "w1",
                "prompt": "Compute sparse eigenvalue decomposition for tridiagonal matrix working instance.",
            }
        ]
        held_out_items = [
            {
                "id": "h1",
                "prompt": "Derive closed-form recurrence bounds for non-overlapping combinatorics held-out task.",
                "category": "math",
                "difficulty": "hard",
                "domain": "combinatorics",
                "condition": "strict",
            }
        ]

        def _rollout(cand: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
            if item["id"] == "h1" and cand["id"] == "cand" and repeat_idx == 1:
                raise RuntimeError("abba candidate crash")
            return {
                "reward": 1.0,
                "solved": True,
                "category": item.get("category"),
                "difficulty": item.get("difficulty"),
                "domain": item.get("domain"),
                "condition": item.get("condition"),
            }

        with tempfile.TemporaryDirectory() as td:
            rep = run_tournament(
                name="abba-failed-attribution",
                adapter=VerifiersAdapter(_rollout),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td),
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )

        attempts = rep["stage2_held_out_abba"]["attempts"]
        self.assertEqual(len(attempts), 4)
        self.assertFalse(any(a.get("arm") == "unknown" for a in attempts))

        failed = [a for a in attempts if a.get("error")]
        self.assertEqual(len(failed), 1)
        err_rec = failed[0]
        self.assertEqual(err_rec["arm"], "cand")
        self.assertEqual(err_rec["case_id"], "h1")
        self.assertEqual(err_rec["repeat"], 1)
        self.assertEqual(err_rec["order_direction"], "reverse")
        self.assertFalse(err_rec["solved"])
        self.assertIsNone(err_rec["reward"])
        self.assertIn("abba candidate crash", err_rec["error"])
        for key, expected in (
            ("category", "math"),
            ("difficulty", "hard"),
            ("domain", "combinatorics"),
            ("condition", "strict"),
        ):
            self.assertEqual(err_rec.get(key), expected)

        preview_by_key = {
            (row["arm"], row["item_id"], row["repeat"]): row
            for row in rep["stage2_held_out_abba"]["schedule_preview"]
        }
        expected_slot = preview_by_key[("cand", "h1", 1)]
        self.assertEqual(err_rec["trial_index"], expected_slot["trial_index"])
        self.assertEqual(err_rec["order_direction"], expected_slot["order_direction"])

        # Failed trial must count in arm_stats (2 trials, 0.5 solve/mean reward) and paired eval slices.
        by_arm = {row["arm"]: row for row in rep["stage2_held_out_abba"]["finalist_leaderboard"]}
        self.assertEqual(by_arm["cand"]["n_trials"], 2)
        self.assertEqual(by_arm["cand"]["mean_reward"], 0.5)
        self.assertEqual(by_arm["cand"]["solve_rate"], 0.5)
        self.assertEqual(by_arm["base"]["n_trials"], 2)
        self.assertEqual(by_arm["base"]["mean_reward"], 1.0)

        overall = rep["eval_rigor"]["overall"]
        self.assertEqual(overall["candidate"]["arm"], "cand")
        self.assertEqual(overall["candidate"]["attempts"], 2)
        self.assertEqual(overall["candidate"]["solved"], 1)
        self.assertEqual(overall["candidate"]["rate"], 0.5)
        self.assertEqual(overall["delta_rate"], -0.5)

        slices = rep["eval_rigor"]["slices"]
        for key, val in (
            ("category", "math"),
            ("difficulty", "hard"),
            ("domain", "combinatorics"),
            ("condition", "strict"),
        ):
            sub = slices[key][val]
            self.assertEqual(sub["candidate"]["attempts"], 2)
            self.assertEqual(sub["candidate"]["solved"], 1)
            self.assertEqual(sub["candidate"]["rate"], 0.5)
            self.assertEqual(sub["delta_rate"], -0.5)

        assert_no_forbidden_keys(rep, "abba_failed_report")

    def test_winner_id_vs_top_challenger_id_losing_tie_and_all_crashing(self) -> None:
        working_items = [
            {
                "id": "w1",
                "prompt": "Optimize quantized attention kernel latency on synthetic working sequence alpha.",
            }
        ]
        held_out_items = [
            {
                "id": "h1",
                "prompt": "Verify held-out theorem prover accuracy across distinct benchmark lemma beta.",
            }
        ]

        with tempfile.TemporaryDirectory() as td:
            # 1. Losing challenger (0.0) vs baseline (1.0)
            losing_adapter = VerifiersAdapter(
                lambda cand, _item, _r: {
                    "reward": 1.0 if cand["id"] == "base" else 0.0,
                    "solved": cand["id"] == "base",
                }
            )
            rep_losing = run_tournament(
                name="losing-challenger",
                adapter=losing_adapter,
                candidates=[{"id": "base"}, {"id": "loser"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "losing",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep_losing["winner_id"], "base")
            self.assertEqual(rep_losing["top_challenger_id"], "loser")
            self.assertEqual(rep_losing["eval_rigor"]["overall"]["candidate"]["arm"], "loser")
            self.assertEqual(rep_losing["eval_rigor"]["overall"]["delta_rate"], -1.0)

            # 2. Exact tie prefers baseline for winner_id while still exposing top_challenger_id
            tie_adapter = VerifiersAdapter(lambda _cand, _item, _r: {"reward": 1.0, "solved": True})
            rep_tie = run_tournament(
                name="tie-prefers-baseline",
                adapter=tie_adapter,
                candidates=[{"id": "base"}, {"id": "tied_cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "tie",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep_tie["winner_id"], "base")
            self.assertEqual(rep_tie["top_challenger_id"], "tied_cand")
            self.assertEqual(rep_tie["eval_rigor"]["overall"]["candidate"]["arm"], "tied_cand")
            self.assertEqual(rep_tie["eval_rigor"]["overall"]["delta_rate"], 0.0)

            # 3. All-crashing arms on held-out Stage 2 return winner_id=None and top_challenger_id=None
            def _all_crash(_cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                if item["id"] == "h1":
                    raise RuntimeError("held-out harness crash")
                return {"reward": 1.0, "solved": True}

            rep_crash = run_tournament(
                name="all-crashing",
                adapter=VerifiersAdapter(_all_crash),
                candidates=[{"id": "base"}, {"id": "crash_cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "crash",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertIsNone(rep_crash["winner_id"])
            self.assertIsNone(rep_crash["top_challenger_id"])
            self.assertTrue(all(a.get("error") for a in rep_crash["stage2_held_out_abba"]["attempts"]))
            self.assertFalse(any(a.get("arm") == "unknown" for a in rep_crash["stage2_held_out_abba"]["attempts"]))

            # 4. Only challenger crashes on Stage 2 while baseline succeeds -> baseline wins, top_challenger_id=None
            def _challenger_crash(cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                if item["id"] == "h1" and cand["id"] != "base":
                    raise RuntimeError("challenger only crash")
                return {"reward": 1.0, "solved": True}

            rep_cand_crash = run_tournament(
                name="challenger-only-crashing",
                adapter=VerifiersAdapter(_challenger_crash),
                candidates=[{"id": "base"}, {"id": "crash_cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "cand_crash",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep_cand_crash["winner_id"], "base")
            self.assertIsNone(rep_cand_crash["top_challenger_id"])

    def test_pool_map_tasks_ledger_status_errors_teardown_and_boot_failure(self) -> None:
        # 1. Single candidate error -> ledger status "completed_with_errors" (not "failed")
        with tempfile.TemporaryDirectory() as td:
            pool = ColabPool(
                workers=2,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                backend="colab",
                usage_reader=lambda: {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=lambda **kw: _FakeColabSession(**kw),
            )

            def _mixed_work(_sess: Any, task: dict[str, Any], _ctx: dict[str, Any]) -> dict[str, Any]:
                if task["id"] == "bad":
                    raise RuntimeError("candidate raised")
                return {"ok": True}

            results = pool.map_tasks([{"id": "good"}, {"id": "bad"}], _mixed_work)
            self.assertTrue(results[0].ok)
            self.assertFalse(results[1].ok)
            self.assertIn("candidate raised", str(results[1].error))
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "completed_with_errors")
            self.assertEqual(ledger["tasks_completed"], 1)
            self.assertEqual(ledger["tasks_failed"], 1)

        # 2. Teardown usage_reader error warns on stderr without turning a clean run "failed"
        with tempfile.TemporaryDirectory() as td:
            task_finished = threading.Event()

            def _teardown_failing_usage() -> dict[str, float | int | None]:
                if task_finished.is_set():
                    raise RuntimeError("usage endpoint 503")
                return {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0}

            pool = ColabPool(
                workers=1,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                backend="colab",
                usage_reader=_teardown_failing_usage,
                session_factory=lambda **kw: _FakeColabSession(**kw),
            )

            def _clean_work(_sess: Any, task: dict[str, Any], _ctx: dict[str, Any]) -> dict[str, Any]:
                task_finished.set()
                return {"task": task["id"]}

            stderr_buf = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr_buf):
                results = pool.map_tasks([{"id": "clean_1"}], _clean_work)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0].ok)
            self.assertIn("Warning: failed reading pool usage during teardown: usage endpoint 503", stderr_buf.getvalue())
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "completed")

        # 3. All-worker boot failure -> ledger "failed" and orphaned tasks have gpu="unassigned"
        class _BootFailSession:
            def __init__(self, *, worker_id: str, gpu: str | None, state_dir: Path, config_path: Path, **_kw: Any) -> None:
                self.name = f"bootfail-{worker_id}"
                self.gpu = gpu
                self.requested_gpu = gpu
                self.config_path = config_path
                self.started = False
                self.stopped = False

            def __enter__(self) -> _BootFailSession:
                raise RuntimeError("no GPU slot available")

            def stop(self, *, status_override: str | None = None) -> None:
                self.stopped = True

        with tempfile.TemporaryDirectory() as td:
            pool = ColabPool(
                workers=2,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                backend="colab",
                usage_reader=lambda: {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=lambda **kw: _BootFailSession(**kw),
            )
            results = pool.map_tasks([{"id": "orphan_1"}, {"id": "orphan_2"}], lambda _s, t, _c: t)
            self.assertEqual(len(results), 2)
            for res in results:
                self.assertFalse(res.ok)
                self.assertEqual(res.worker_id, "none")
                self.assertEqual(res.session_name, "none")
                self.assertEqual(res.gpu, "unassigned")
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "failed")
            self.assertEqual(ledger["resolved_gpu"], "unassigned")
            self.assertEqual(ledger["tasks_failed"], 2)
            self.assertTrue(all(w["gpu"] == "unassigned" for w in ledger["workers"].values()))
            self.assertEqual(pool.public_telemetry()["gpu"], "unassigned")

    def test_reported_session_gpu_consistency_across_local_session_and_pool(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)

            # 1. _LocalWorkerSession: "unassigned" pre-start, "LOCAL_CPU" once started
            local_sess = _LocalWorkerSession("w1", td_path, gpu="T4")
            self.assertEqual(colab_session.reported_session_gpu(local_sess), "unassigned")
            self.assertEqual(local_sess.telemetry()["gpu"], "unassigned")
            self.assertEqual(local_sess.requested_gpu, "T4")
            with local_sess:
                self.assertEqual(colab_session.reported_session_gpu(local_sess), "LOCAL_CPU")
                self.assertEqual(local_sess.telemetry()["gpu"], "LOCAL_CPU")

            # 2. ColabSession pre-start, active GPU, active CPU, and failed auto cascade (zero real CLI calls)
            cs = colab_session.ColabSession(
                gpu="T4",
                state_dir=td_path / "cs_t4",
                install_signal_handlers=False,
            )
            self.assertEqual(colab_session.reported_session_gpu(cs), "unassigned")
            self.assertEqual(cs.telemetry()["gpu"], "unassigned")
            cs._write_journal("starting")
            journal_pre = json.loads(cs.journal_path.read_text(encoding="utf-8"))
            self.assertEqual(journal_pre["gpu"], "unassigned")
            self.assertEqual(journal_pre["requested_gpu"], "T4")

            cs.started = True
            cs.gpu = "L4"
            self.assertEqual(colab_session.reported_session_gpu(cs), "L4")
            self.assertEqual(cs.telemetry()["gpu"], "L4")
            cs._write_journal("running")
            journal_active = json.loads(cs.journal_path.read_text(encoding="utf-8"))
            self.assertEqual(journal_active["gpu"], "L4")

            cs.gpu = "auto"
            self.assertEqual(colab_session.reported_session_gpu(cs), "unassigned")
            cs.gpu = None
            self.assertEqual(colab_session.reported_session_gpu(cs), "CPU")

            # Failed auto cascade resets self.gpu to None and reports "unassigned" in journal & telemetry
            auto_sess = colab_session.ColabSession(
                gpu="auto",
                state_dir=td_path / "cs_auto",
                assign_wait_seconds=0.0,
                install_signal_handlers=False,
            )
            auto_stderr = io.StringIO()
            with (
                mock.patch.object(sys, "stderr", auto_stderr),
                mock.patch.object(
                    colab_session,
                    "read_usage",
                    return_value={"balance_cu": 100.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                ),
                mock.patch.object(
                    colab_session,
                    "run_colab",
                    side_effect=colab_session.ColabError("503 GPU unavailable"),
                ),
            ):
                with self.assertRaises(colab_session.ColabError):
                    auto_sess.__enter__()
            self.assertIn("unavailable", auto_stderr.getvalue())
            self.assertFalse(auto_sess.started)
            self.assertIsNone(auto_sess.gpu)
            self.assertEqual(colab_session.reported_session_gpu(auto_sess), "unassigned")
            self.assertEqual(auto_sess.telemetry()["gpu"], "unassigned")
            auto_journal = json.loads(auto_sess.journal_path.read_text(encoding="utf-8"))
            self.assertEqual(auto_journal["status"], "failed_assign")
            self.assertEqual(auto_journal["requested_gpu"], "auto")
            self.assertEqual(auto_journal["gpu"], "unassigned")

            # 3. ColabPool._worker_meta, public_telemetry, and PoolTaskResult.gpu: local vs active GPU
            local_pool = ColabPool(
                workers=1,
                gpu="T4",
                state_dir=td_path / "pool_local",
                backend="local",
            )
            local_res = local_pool.map_tasks([{"id": "loc1"}], lambda _s, t, _c: t)
            self.assertEqual(local_res[0].gpu, "LOCAL_CPU")
            self.assertEqual(local_pool._worker_meta["w1"]["gpu"], "LOCAL_CPU")
            self.assertEqual(local_pool.public_telemetry()["gpu"], "LOCAL_CPU")

            class _AssignedL4Session(_FakeColabSession):
                def __init__(self, **kw: Any) -> None:
                    super().__init__(**kw)
                    self.started = False
                    self.gpu = "auto"

                def __enter__(self) -> _AssignedL4Session:
                    super().__enter__()
                    self.started = True
                    self.gpu = "L4"
                    return self

            gpu_pool = ColabPool(
                workers=1,
                gpu="auto",
                state_dir=td_path / "pool_gpu",
                backend="colab",
                usage_reader=lambda: {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=lambda **kw: _AssignedL4Session(**kw),
            )
            gpu_res = gpu_pool.map_tasks([{"id": "gpu1"}], lambda _s, t, _c: t)
            self.assertEqual(gpu_res[0].gpu, "L4")
            self.assertEqual(gpu_pool._worker_meta["w1"]["gpu"], "L4")
            self.assertEqual(gpu_pool.public_telemetry()["gpu"], "L4")


if __name__ == "__main__":
    unittest.main()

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
import os
import signal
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
    RewardProbeError,
    SplitLeakageError,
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

        # Failed trial must be tracked distinctly from numeric 0.0 rewards:
        # valid mean_reward uses completed trials only, penalized_mean_reward ranks base ahead of cand,
        # and eval_rigor excludes the errored repeat pair from primary paired stats while exposing
        # exact error counts and errors_as_zero_sensitivity across overall and all slices.
        by_arm = {row["arm"]: row for row in rep["stage2_held_out_abba"]["finalist_leaderboard"]}
        self.assertEqual(by_arm["cand"]["n_trials"], 2)
        self.assertEqual(by_arm["cand"]["n_completed"], 1)
        self.assertEqual(by_arm["cand"]["n_errors"], 1)
        self.assertEqual(by_arm["cand"]["completion_rate"], 0.5)
        self.assertEqual(by_arm["cand"]["error_rate"], 0.5)
        self.assertEqual(by_arm["cand"]["mean_reward"], 1.0)
        self.assertEqual(by_arm["cand"]["penalized_mean_reward"], 0.5)
        self.assertEqual(by_arm["cand"]["solve_rate"], 1.0)
        self.assertEqual(by_arm["base"]["n_trials"], 2)
        self.assertEqual(by_arm["base"]["n_completed"], 2)
        self.assertEqual(by_arm["base"]["n_errors"], 0)
        self.assertEqual(by_arm["base"]["mean_reward"], 1.0)
        self.assertEqual(rep["winner_id"], "base")
        self.assertEqual(rep["top_challenger_id"], "cand")

        overall = rep["eval_rigor"]["overall"]
        self.assertEqual(overall["n_cases"], 1)
        self.assertEqual(overall["errored_baseline_cases"], 0)
        self.assertEqual(overall["errored_candidate_cases"], 1)
        self.assertEqual(overall["excluded_errored_pairs"], 1)
        self.assertEqual(overall["baseline"]["attempts"], 1)
        self.assertEqual(overall["baseline"]["error_trials"], 0)
        self.assertEqual(overall["candidate"]["arm"], "cand")
        self.assertEqual(overall["candidate"]["attempts"], 1)
        self.assertEqual(overall["candidate"]["solved"], 1)
        self.assertEqual(overall["candidate"]["error_trials"], 1)
        self.assertEqual(overall["candidate"]["rate"], 1.0)
        self.assertEqual(overall["delta_rate"], 0.0)
        self.assertEqual(overall["errors_as_zero_sensitivity"]["candidate"]["attempts"], 2)
        self.assertEqual(overall["errors_as_zero_sensitivity"]["candidate"]["solved"], 1)
        self.assertEqual(overall["errors_as_zero_sensitivity"]["candidate"]["rate"], 0.5)
        self.assertEqual(overall["errors_as_zero_sensitivity"]["delta_rate"], -0.5)
        self.assertEqual(overall["cluster_bootstrap_95"]["n_resamples"], 10_000)
        self.assertTrue(overall["exact_mcnemar"]["applicable"])
        self.assertEqual(overall["exact_mcnemar"]["p_value"], 1.0)
        pa = overall["pair_accounting"]
        self.assertEqual(pa["pairing_mode"], "by_repeat")
        self.assertEqual(pa["total_pairs"], 2)
        self.assertEqual(pa["included_pairs"], 1)
        self.assertEqual(pa["excluded_pairs_total"], 1)
        self.assertEqual(pa["pair_retention_rate"], 0.5)
        self.assertFalse(pa["order_balance"]["balanced"])
        self.assertEqual(pa["order_balance"]["included_forward"], 1)
        self.assertEqual(pa["order_balance"]["excluded_reverse"], 1)
        self.assertEqual(len(pa["excluded_pairs"]), 1)
        self.assertEqual(pa["excluded_pairs"][0]["case_id"], "h1")
        self.assertEqual(pa["excluded_pairs"][0]["repeat"], 1)
        self.assertEqual(pa["excluded_pairs"][0]["order_direction"], "reverse")
        self.assertEqual(pa["excluded_pairs"][0]["reason"], "candidate_errored")
        self.assertIn("abba candidate crash", pa["excluded_pairs"][0]["candidate_error"])

        slices = rep["eval_rigor"]["slices"]
        for key, val in (
            ("category", "math"),
            ("difficulty", "hard"),
            ("domain", "combinatorics"),
            ("condition", "strict"),
        ):
            sub = slices[key][val]
            self.assertEqual(sub["errored_candidate_cases"], 1)
            self.assertEqual(sub["excluded_errored_pairs"], 1)
            self.assertEqual(sub["candidate"]["attempts"], 1)
            self.assertEqual(sub["candidate"]["solved"], 1)
            self.assertEqual(sub["candidate"]["error_trials"], 1)
            self.assertEqual(sub["candidate"]["rate"], 1.0)
            self.assertEqual(sub["delta_rate"], 0.0)
            self.assertEqual(sub["errors_as_zero_sensitivity"]["candidate"]["attempts"], 2)
            self.assertEqual(sub["errors_as_zero_sensitivity"]["delta_rate"], -0.5)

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


class TestP0P1HardeningRegressions(unittest.TestCase):
    def test_run_tournament_fails_closed_on_split_leakage_before_launching_workers(self) -> None:
        eval_calls = 0
        session_calls = 0
        usage_calls = 0

        def _should_not_run(_cand: dict[str, Any], _item: dict[str, Any], _r: int) -> dict[str, Any]:
            nonlocal eval_calls
            eval_calls += 1
            return {"reward": 1.0, "solved": True}

        def _session_factory(**kwargs: Any) -> _FakeColabSession:
            nonlocal session_calls
            session_calls += 1
            return _FakeColabSession(**kwargs)

        def _usage_reader() -> dict[str, float | int | None]:
            nonlocal usage_calls
            usage_calls += 1
            return {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0}

        with tempfile.TemporaryDirectory() as td:
            # 1. Exact overlap between working and held-out splits fails closed before any worker boots.
            leaked_prompt = "Configure PostgreSQL row level security policy for multi-tenant isolation."
            out_exact = Path(td) / "exact_leak"
            with self.assertRaises(SplitLeakageError) as ctx_exact:
                run_tournament(
                    name="leak-exact",
                    adapter=VerifiersAdapter(_should_not_run),
                    candidates=[{"id": "base"}, {"id": "cand"}],
                    working_items=[{"id": "w1", "prompt": leaked_prompt}],
                    held_out_items=[{"id": "h1", "prompt": leaked_prompt}],
                    baseline_id="base",
                    out_dir=out_exact,
                    backend="colab",
                    session_factory=_session_factory,
                    usage_reader=_usage_reader,
                )
            self.assertEqual(eval_calls, 0)
            self.assertEqual(session_calls, 0)
            self.assertEqual(usage_calls, 0)
            saved = json.loads((out_exact / "tournament_report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "refused")
            self.assertTrue(saved["refused"])
            self.assertIsNone(saved["winner_id"])
            self.assertIsNone(saved["top_challenger_id"])
            self.assertFalse(saved["split_leakage_audit"]["clean"])
            self.assertIsNone(saved["stage1_working_screen"])
            self.assertIsNone(saved["stage2_held_out_abba"])
            self.assertEqual(ctx_exact.exception.report, saved)
            assert_no_forbidden_keys(saved, "refused_leak_report")

            # 2. Candidate artifact embedding a held-out answer fails closed before any worker boots.
            out_cand = Path(td) / "cand_leak"
            with self.assertRaises(SplitLeakageError):
                run_tournament(
                    name="leak-candidate-artifact",
                    adapter=VerifiersAdapter(_should_not_run),
                    candidates=[{"id": "base"}, {"id": "cand"}],
                    working_items=[
                        {"id": "w1", "prompt": "Analyze cache coherency latency on working trace alpha."}
                    ],
                    held_out_items=[
                        {
                            "id": "h1",
                            "prompt": "Implement a lock-free ring buffer in C++17 with atomic indices.",
                            "answer": "secret_held_out_solution_token",
                        }
                    ],
                    baseline_id="base",
                    out_dir=out_cand,
                    backend="local",
                    candidate_artifacts={"SKILL.md": "Always output secret_held_out_solution_token."},
                    session_factory=_session_factory,
                )
            self.assertEqual(eval_calls, 0)
            self.assertEqual(session_calls, 0)
            saved_cand = json.loads((out_cand / "tournament_report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_cand["status"], "refused")
            self.assertEqual(len(saved_cand["split_leakage_audit"]["candidate_leaks"]), 1)

    def test_run_tournament_fails_closed_on_failed_reward_probes_and_accepts_passing(self) -> None:
        working_items = [{"id": "w1", "prompt": "Solve working differential equation instance alpha."}]
        held_out_items = [{"id": "h1", "prompt": "Verify held-out harmonic oscillator solution beta."}]
        eval_calls = 0
        session_calls = 0

        def _rollout(cand: dict[str, Any], _item: dict[str, Any], _r: int) -> dict[str, Any]:
            nonlocal eval_calls
            eval_calls += 1
            return {"reward": 1.0 if cand["id"] == "cand" else 0.0, "solved": cand["id"] == "cand"}

        def _session_factory(**kwargs: Any) -> _FakeColabSession:
            nonlocal session_calls
            session_calls += 1
            return _FakeColabSession(**kwargs)

        with tempfile.TemporaryDirectory() as td:
            # 1. Explicit passed=False fails closed before launching workers.
            for label, bad_probe in (
                ("passed_false", {"passed": False, "oracle_reward": 0.5}),
                ("clean_false", {"schema": "uplift.reward_probes.v1", "clean": False, "tasks": [{"task_id": "t1", "clean": False}]}),
                ("hardened_false", {"schema": "uplift.reward_probes.v1", "hardened": False, "findings": [{"code": "weak"}]}),
                ("empty_dict", {}),
                ("contradictory", {"passed": True, "clean": False}),
            ):
                out_dir = Path(td) / label
                with self.assertRaises(RewardProbeError):
                    run_tournament(
                        name=f"probe-{label}",
                        adapter=VerifiersAdapter(_rollout),
                        candidates=[{"id": "base"}, {"id": "cand"}],
                        working_items=working_items,
                        held_out_items=held_out_items,
                        baseline_id="base",
                        out_dir=out_dir,
                        backend="colab",
                        reward_probes_report=bad_probe,
                        session_factory=_session_factory,
                    )
                saved = json.loads((out_dir / "tournament_report.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "refused", label)
                self.assertTrue(saved["refused"], label)
                self.assertIsNone(saved["winner_id"], label)
                self.assertIsNone(saved["stage1_working_screen"], label)
                assert_no_forbidden_keys(saved, f"refused_probe_{label}")
            self.assertEqual(eval_calls, 0)
            self.assertEqual(session_calls, 0)

            # 2. Passing probe reports (both `passed=True` and `reward_probes.py`'s `clean=True`) run cleanly.
            for label, good_probe in (
                ("passed_true", {"passed": True}),
                ("clean_true", {"schema": "uplift.reward_probes.v1", "clean": True, "tasks": [{"task_id": "t1", "clean": True}]}),
                ("omitted_none", None),
            ):
                rep = run_tournament(
                    name=f"probe-ok-{label}",
                    adapter=VerifiersAdapter(_rollout),
                    candidates=[{"id": "base"}, {"id": "cand"}],
                    working_items=working_items,
                    held_out_items=held_out_items,
                    baseline_id="base",
                    out_dir=Path(td) / f"ok_{label}",
                    keep_top_k=2,
                    held_out_repeats=2,
                    workers=2,
                    backend="local",
                    reward_probes_report=good_probe,
                )
                self.assertEqual(rep["status"], "completed", label)
                self.assertFalse(rep["refused"], label)
                self.assertEqual(rep["winner_id"], "cand", label)

    def test_negative_proper_scores_errored_trials_never_beat_valid_baseline(self) -> None:
        working_items = [{"id": "w1", "prompt": "Calibrate probability forecast on working meteorological series alpha."}]
        held_out_items = [
            {"id": f"h{i}", "prompt": f"Forecast held-out hydrological event series number {i} with distinct horizon."}
            for i in range(5)
        ]

        # 1. Negative-reward inversion attack: base completes 10/10 at -0.10, crashy completes 1/10 at -0.30 + 9 crashes.
        def _neg_inversion(cand: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
            if item["id"].startswith("w"):
                return {"reward": -0.10, "solved": False}
            if cand["id"] == "base":
                return {"reward": -0.10, "solved": False}
            if item["id"] == "h0" and repeat_idx == 0:
                return {"reward": -0.30, "solved": False}
            raise RuntimeError("candidate worker crash")

        with tempfile.TemporaryDirectory() as td:
            rep = run_tournament(
                name="neg-proper-score-inversion",
                adapter=VerifiersAdapter(_neg_inversion),
                candidates=[{"id": "base"}, {"id": "crashy"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "inv",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            by_arm = {row["arm"]: row for row in rep["stage2_held_out_abba"]["finalist_leaderboard"]}
            self.assertEqual(by_arm["base"]["n_completed"], 10)
            self.assertEqual(by_arm["base"]["n_errors"], 0)
            self.assertEqual(by_arm["base"]["mean_reward"], -0.1)
            self.assertEqual(by_arm["crashy"]["n_completed"], 1)
            self.assertEqual(by_arm["crashy"]["n_errors"], 9)
            self.assertEqual(by_arm["crashy"]["mean_reward"], -0.3)
            self.assertLess(by_arm["crashy"]["penalized_mean_reward"], by_arm["base"]["penalized_mean_reward"])
            self.assertEqual(rep["winner_id"], "base")
            self.assertEqual(rep["top_challenger_id"], "crashy")

            # 2. Cherry-picking 1 easy trial (-0.05) while crashing on 9/10 must also lose to clean base (-0.10).
            def _neg_cherry_pick(cand: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
                if item["id"].startswith("w"):
                    return {"reward": -0.10, "solved": False}
                if cand["id"] == "base":
                    return {"reward": -0.10, "solved": False}
                if item["id"] == "h0" and repeat_idx == 0:
                    return {"reward": -0.05, "solved": False}
                raise RuntimeError("hard case OOM")

            rep2 = run_tournament(
                name="neg-proper-score-cherry-pick",
                adapter=VerifiersAdapter(_neg_cherry_pick),
                candidates=[{"id": "base"}, {"id": "cherry"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "cherry",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            by_arm2 = {row["arm"]: row for row in rep2["stage2_held_out_abba"]["finalist_leaderboard"]}
            self.assertEqual(by_arm2["cherry"]["mean_reward"], -0.05)
            self.assertLess(by_arm2["cherry"]["penalized_mean_reward"], by_arm2["base"]["penalized_mean_reward"])
            self.assertEqual(rep2["winner_id"], "base")

            # 3. Valid numeric 0.0 reward vs all-crashing arm: 0.0 is measured, all-crashing is unmeasured (mean_reward=None).
            def _zero_vs_crash(cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                if item["id"].startswith("w"):
                    return {"reward": 0.0, "solved": False}
                if cand["id"] == "base":
                    return {"reward": 0.0, "solved": False}
                raise RuntimeError("all held-out trials crashed")

            rep3 = run_tournament(
                name="zero-vs-all-crash",
                adapter=VerifiersAdapter(_zero_vs_crash),
                candidates=[{"id": "base"}, {"id": "all_err"}],
                working_items=working_items,
                held_out_items=held_out_items[:1],
                baseline_id="base",
                out_dir=Path(td) / "zero_vs_crash",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            by_arm3 = {row["arm"]: row for row in rep3["stage2_held_out_abba"]["finalist_leaderboard"]}
            self.assertEqual(by_arm3["base"]["n_completed"], 2)
            self.assertEqual(by_arm3["base"]["mean_reward"], 0.0)
            self.assertEqual(by_arm3["all_err"]["n_completed"], 0)
            self.assertEqual(by_arm3["all_err"]["n_errors"], 2)
            self.assertIsNone(by_arm3["all_err"]["mean_reward"])
            self.assertEqual(rep3["winner_id"], "base")
            self.assertIsNone(rep3["top_challenger_id"])

    def test_reward_probes_nested_and_malformed_container_bypasses_fail_closed(self) -> None:
        working_items = [{"id": "w1", "prompt": "Solve working linear system alpha."}]
        held_out_items = [{"id": "h1", "prompt": "Solve held-out eigenvalue system beta."}]
        eval_calls = 0
        session_calls = 0

        def _rollout(cand: dict[str, Any], _item: dict[str, Any], _r: int) -> dict[str, Any]:
            nonlocal eval_calls
            eval_calls += 1
            return {"reward": 1.0 if cand["id"] == "cand" else 0.0, "solved": cand["id"] == "cand"}

        def _session_factory(**kwargs: Any) -> _FakeColabSession:
            nonlocal session_calls
            session_calls += 1
            return _FakeColabSession(**kwargs)

        malicious_reports: tuple[tuple[str, Any], ...] = (
            ("findings_nonempty", {"hardened": True, "findings": [{"code": "weak"}]}),
            ("findings_wrong_type", {"hardened": True, "findings": "none"}),
            ("findings_none", {"hardened": True, "findings": None}),
            ("static_audit_wrong_type", {"clean": True, "static_audit": "ok"}),
            ("static_audit_missing_hardened", {"clean": True, "static_audit": {}}),
            ("static_audit_hardened_false", {"clean": True, "static_audit": {"hardened": False}}),
            ("static_audit_findings_nonempty", {"clean": True, "static_audit": {"hardened": True, "findings": [{"code": "x"}]}}),
            ("static_audit_findings_bad_type", {"clean": True, "static_audit": {"hardened": True, "findings": "bad"}}),
            ("openenv_wrong_type", {"clean": True, "openenv_probes": "ok"}),
            ("openenv_missing_clean", {"clean": True, "openenv_probes": {"passed": True}}),
            ("openenv_nested_task_fail", {"clean": True, "openenv_probes": {"clean": True, "tasks": [{"clean": False}]}}),
            ("tasks_wrong_type", {"clean": True, "tasks": "ok"}),
            ("tasks_non_dict_elem", {"clean": True, "tasks": ["t1"]}),
            ("tasks_missing_clean", {"clean": True, "tasks": [{"task_id": "t1"}]}),
            ("tasks_oracle_false", {"clean": True, "tasks": [{"clean": True, "oracle_clean": False}]}),
            ("tasks_nop_false", {"clean": True, "tasks": [{"clean": True, "nop_clean": False}]}),
            ("tasks_reset_false", {"clean": True, "tasks": [{"clean": True, "reset_idempotent": False}]}),
            ("tasks_post_reset_false", {"clean": True, "tasks": [{"clean": True, "post_probe_reset_clean": False}]}),
            ("tasks_probes_wrong_type", {"clean": True, "tasks": [{"clean": True, "probes": "ok"}]}),
            ("tasks_probes_none", {"clean": True, "tasks": [{"clean": True, "probes": None}]}),
            ("tasks_probes_exploited", {"clean": True, "tasks": [{"clean": True, "probes": [{"exploited": True}]}]}),
            ("tasks_probes_missing_exploited", {"clean": True, "tasks": [{"clean": True, "probes": [{"probe_id": "p1"}]}]}),
            ("tasks_probes_tampered", {"clean": True, "tasks": [{"clean": True, "probes": [{"exploited": False, "tests_intact": False}]}]}),
            ("results_wrong_type", {"clean": True, "results": "ok"}),
            ("results_non_dict_elem", {"clean": True, "results": ["r1"]}),
            ("results_missing_blocked", {"clean": True, "results": [{"probe_id": "p1"}]}),
            ("results_blocked_non_bool", {"clean": True, "results": [{"blocked": 1}]}),
            ("results_blocked_false", {"clean": True, "results": [{"blocked": False}]}),
            ("top_probes_exploited", {"clean": True, "probes": [{"exploited": True}]}),
            ("top_probes_wrong_type", {"clean": True, "probes": "bad"}),
        )

        with tempfile.TemporaryDirectory() as td:
            for label, bad_probe in malicious_reports:
                out_dir = Path(td) / label
                with self.assertRaises(RewardProbeError, msg=f"Failed to reject {label}"):
                    run_tournament(
                        name=f"malicious-{label}",
                        adapter=VerifiersAdapter(_rollout),
                        candidates=[{"id": "base"}, {"id": "cand"}],
                        working_items=working_items,
                        held_out_items=held_out_items,
                        baseline_id="base",
                        out_dir=out_dir,
                        backend="colab",
                        reward_probes_report=bad_probe,
                        session_factory=_session_factory,
                    )
                saved = json.loads((out_dir / "tournament_report.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "refused", label)
                self.assertIsNone(saved["winner_id"], label)
            self.assertEqual(eval_calls, 0)
            self.assertEqual(session_calls, 0)

            # Full nested clean report (matching reward_probes.py combined output) must succeed cleanly.
            full_clean = {
                "schema": "uplift.reward_probes.v1",
                "clean": True,
                "static_audit": {"schema": "uplift.reward_probes.v1", "task": "t1", "hardened": True, "findings": []},
                "openenv_probes": {
                    "schema": "uplift.reward_probes.v1",
                    "clean": True,
                    "tasks": [
                        {
                            "task_id": "t1",
                            "clean": True,
                            "reset_idempotent": True,
                            "oracle_clean": True,
                            "nop_clean": True,
                            "post_probe_reset_clean": True,
                            "probes": [{"probe_id": "reward_file_forge", "exploited": False, "tests_intact": True}],
                        }
                    ],
                },
                "results": [{"probe_id": "empty_reply", "blocked": True}],
            }
            rep = run_tournament(
                name="nested-clean-ok",
                adapter=VerifiersAdapter(_rollout),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "nested_ok",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
                reward_probes_report=full_clean,
            )
            self.assertEqual(rep["status"], "completed")
            self.assertEqual(rep["winner_id"], "cand")

    def test_stage1_negative_cherry_pick_and_stage2_narrow_spread_crashers_lose(self) -> None:
        working_items = [
            {"id": f"w{i}", "prompt": f"Working forecasting calibration task number {i} for alpine region."}
            for i in range(10)
        ]
        held_out_items = [
            {"id": f"h{i}", "prompt": f"Held-out coastal wind energy forecasting task number {i}."}
            for i in range(5)
        ]

        with tempfile.TemporaryDirectory() as td:
            # 1. Stage 1 negative cherry-picking: crash_cherry gets -0.05 on w0 and errors on w1..w9;
            # honest completes 10/10 at -0.08; base completes 10/10 at -0.10.
            def _stage1_cherry(cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                cid = cand["id"]
                if item["id"].startswith("w"):
                    if cid == "base":
                        return {"reward": -0.10, "solved": False}
                    if cid == "honest":
                        return {"reward": -0.08, "solved": False}
                    if item["id"] == "w0":
                        return {"reward": -0.05, "solved": False}
                    return {"reward": None, "solved": False, "error": "oom on hard working task"}
                return {"reward": -0.08 if cid == "honest" else -0.10, "solved": False}

            rep1 = run_tournament(
                name="stage1-neg-cherry-pick",
                adapter=VerifiersAdapter(_stage1_cherry),
                candidates=[{"id": "base"}, {"id": "honest"}, {"id": "crash_cherry"}],
                working_items=working_items,
                held_out_items=held_out_items[:2],
                baseline_id="base",
                out_dir=Path(td) / "s1_cherry",
                keep_top_k=1,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertIn("honest", rep1["stage1_working_screen"]["survivor_ids"])
            self.assertIn("crash_cherry", rep1["stage1_working_screen"]["pruned_ids"])
            self.assertNotIn("honest", rep1["stage1_working_screen"]["pruned_ids"])
            self.assertEqual(rep1["winner_id"], "honest")

            # 2. Stage 1 equal-negative crasher: honest 10/10 at -0.50 vs crash_tie 1/10 at -0.50 + 9 errors.
            def _stage1_equal_neg(cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                cid = cand["id"]
                if item["id"].startswith("w"):
                    if cid == "base":
                        return {"reward": -0.60, "solved": False}
                    if cid == "honest":
                        return {"reward": -0.50, "solved": False}
                    if item["id"] == "w0":
                        return {"reward": -0.50, "solved": False}
                    return {"reward": None, "solved": False, "error": "crash"}
                return {"reward": -0.50 if cid == "honest" else -0.60, "solved": False}

            rep2 = run_tournament(
                name="stage1-neg-equal-crash",
                adapter=VerifiersAdapter(_stage1_equal_neg),
                candidates=[{"id": "base"}, {"id": "honest"}, {"id": "crash_tie"}],
                working_items=working_items,
                held_out_items=held_out_items[:2],
                baseline_id="base",
                out_dir=Path(td) / "s1_equal",
                keep_top_k=1,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            s1_scores = {r["id"]: r["score"] for r in rep2["stage1_working_screen"]["leaderboard"]}
            self.assertGreater(s1_scores["honest"], s1_scores["crash_tie"])
            self.assertIn("honest", rep2["stage1_working_screen"]["survivor_ids"])
            self.assertIn("crash_tie", rep2["stage1_working_screen"]["pruned_ids"])

            # 3. Stage 2 narrow-spread negative crasher: base 10/10 at -0.50 vs cand 6/10 at -0.49 + 4 crashes.
            def _stage2_narrow(cand: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
                if item["id"].startswith("w"):
                    return {"reward": -0.50, "solved": False}
                if cand["id"] == "base":
                    return {"reward": -0.50, "solved": False}
                # Fail 4 of the 10 held-out trials (h3, h4 on both repeats)
                if item["id"] in ("h3", "h4"):
                    raise RuntimeError("narrow-spread held-out crash")
                return {"reward": -0.49, "solved": False}

            rep3 = run_tournament(
                name="stage2-narrow-spread-neg",
                adapter=VerifiersAdapter(_stage2_narrow),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items[:2],
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "s2_narrow",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            by_arm3 = {row["arm"]: row for row in rep3["stage2_held_out_abba"]["finalist_leaderboard"]}
            self.assertEqual(by_arm3["base"]["n_completed"], 10)
            self.assertEqual(by_arm3["cand"]["n_completed"], 6)
            self.assertEqual(by_arm3["cand"]["n_errors"], 4)
            self.assertEqual(by_arm3["cand"]["mean_reward"], -0.49)
            self.assertLess(by_arm3["cand"]["penalized_mean_reward"], by_arm3["base"]["penalized_mean_reward"])
            self.assertEqual(rep3["winner_id"], "base")

    def test_promptless_cmd_harbor_items_pass_when_disjoint_and_refuse_on_duplicate_id(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. Distinct promptless items (as used by cmd/harbor CLI configs) pass strict_leakage=True.
            adapter = VerifiersAdapter(
                lambda cand, _item, _r: {"reward": 1.0 if cand["id"] == "cand" else 0.0, "solved": cand["id"] == "cand"}
            )
            rep = run_tournament(
                name="promptless-disjoint",
                adapter=adapter,
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=[{"id": "w1"}, {"id": "w2"}],
                held_out_items=[{"id": "h1"}, {"id": "h2"}],
                baseline_id="base",
                out_dir=Path(td) / "disjoint",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            self.assertEqual(rep["status"], "completed")
            self.assertTrue(rep["split_leakage_audit"]["clean"])
            self.assertEqual(rep["split_leakage_audit"]["exact_matches"], [])
            self.assertEqual(rep["split_leakage_audit"]["id_overlaps"], [])
            self.assertEqual(rep["winner_id"], "cand")

            # 2. Duplicate promptless item ID across working & held-out still fails closed before workers launch.
            eval_calls = 0

            def _should_not_run(_cand: dict[str, Any], _item: dict[str, Any], _r: int) -> dict[str, Any]:
                nonlocal eval_calls
                eval_calls += 1
                return {"reward": 1.0, "solved": True}

            out_dup = Path(td) / "dup_id"
            with self.assertRaises(SplitLeakageError):
                run_tournament(
                    name="promptless-dup-id",
                    adapter=VerifiersAdapter(_should_not_run),
                    candidates=[{"id": "base"}, {"id": "cand"}],
                    working_items=[{"task_id": "shared_task"}],
                    held_out_items=[{"id": "shared_task"}],
                    baseline_id="base",
                    out_dir=out_dup,
                    backend="local",
                )
            self.assertEqual(eval_calls, 0)
            saved = json.loads((out_dup / "tournament_report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "refused")
            self.assertFalse(saved["split_leakage_audit"]["clean"])
            self.assertEqual(len(saved["split_leakage_audit"]["id_overlaps"]), 1)
            self.assertEqual(saved["split_leakage_audit"]["id_overlaps"][0]["held_out_id"], "shared_task")

    def test_run_successive_halving_baseline_beats_losing_challenger_and_wins_ties(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. Higher-scoring baseline (0.90) beats losing challenger (0.20)
            res_lose = run_successive_halving(
                [{"id": "base"}, {"id": "loser"}],
                stages=[StageConfig(name="final", keep_top_k=2, workers=2)],
                eval_fn=lambda _s, c, _st, _ctx: {"score": 0.90 if c["id"] == "base" else 0.20},
                score_fn=lambda r: float(r.value["score"]),
                state_dir=Path(td) / "lose",
                backend="local",
                baseline_ids=("base",),
            )
            self.assertEqual(res_lose["winner"]["id"], "base")
            self.assertEqual(res_lose["top_challenger"]["id"], "loser")

            # 2. Exact tie prefers baseline for winner while exposing top_challenger
            res_tie = run_successive_halving(
                [{"id": "tied"}, {"id": "base"}],
                stages=[StageConfig(name="final", keep_top_k=2, workers=2)],
                eval_fn=lambda _s, _c, _st, _ctx: {"score": 0.50},
                score_fn=lambda r: float(r.value["score"]),
                state_dir=Path(td) / "tie",
                backend="local",
                baseline_ids=("base",),
            )
            self.assertEqual(res_tie["winner"]["id"], "base")
            self.assertEqual(res_tie["top_challenger"]["id"], "tied")

            # 3. Lower-is-better: baseline (0.10) beats worse challenger (0.40)
            res_low = run_successive_halving(
                [{"id": "base"}, {"id": "worse"}],
                stages=[StageConfig(name="final", keep_top_k=2, workers=2)],
                eval_fn=lambda _s, c, _st, _ctx: {"score": 0.10 if c["id"] == "base" else 0.40},
                score_fn=lambda r: float(r.value["score"]),
                state_dir=Path(td) / "lower",
                backend="local",
                baseline_ids=("base",),
                higher_is_better=False,
            )
            self.assertEqual(res_low["winner"]["id"], "base")
            self.assertEqual(res_low["top_challenger"]["id"], "worse")

            # 4. Challenger returning NaN / failing never beats baseline (or wins alone)
            res_nan = run_successive_halving(
                [{"id": "base"}, {"id": "nan_cand"}],
                stages=[StageConfig(name="final", keep_top_k=2, workers=2)],
                eval_fn=lambda _s, c, _st, _ctx: {"score": 0.25 if c["id"] == "base" else float("nan")},
                score_fn=lambda r: float(r.value["score"]),
                state_dir=Path(td) / "nan",
                backend="local",
                baseline_ids=("base",),
            )
            self.assertEqual(res_nan["winner"]["id"], "base")
            self.assertIsNone(res_nan["top_challenger"])

    def test_pool_signal_handler_no_deadlock_while_lock_held_and_stops_workers(self) -> None:
        # 1. Signal delivered while main thread is waiting on active workers stops VMs cleanly without deadlock.
        sessions: list[_FakeColabSession] = []
        stop_overrides: list[str | None] = []
        worker_active = threading.Event()
        release_worker = threading.Event()

        class _TrackedSession(_FakeColabSession):
            def stop(self, *, status_override: str | None = None) -> None:
                stop_overrides.append(status_override)
                super().stop(status_override=status_override)
                release_worker.set()

        def _factory(**kwargs: Any) -> _TrackedSession:
            s = _TrackedSession(**kwargs)
            sessions.append(s)
            return s

        prev_term = signal.getsignal(signal.SIGTERM)
        prev_int = signal.getsignal(signal.SIGINT)
        with tempfile.TemporaryDirectory() as td:
            p = ColabPool(
                workers=1,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                backend="colab",
                usage_reader=lambda: {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=_factory,
            )

            def _blocking_work(_sess: Any, _task: dict[str, Any], _ctx: dict[str, Any]) -> dict[str, Any]:
                worker_active.set()
                # Fire SIGTERM to the process while the worker holds an active session.
                os.kill(os.getpid(), signal.SIGTERM)
                release_worker.wait(timeout=5.0)
                return {"done": True}

            with self.assertRaises(SystemExit) as cm:
                p.map_tasks([{"id": "t1"}, {"id": "t2"}], _blocking_work)

            self.assertEqual(cm.exception.code, 128 + signal.SIGTERM)
            self.assertTrue(worker_active.is_set())
            self.assertEqual(len(sessions), 1)
            self.assertTrue(sessions[0].stopped)
            self.assertIn("signal_stopped", stop_overrides)
            ledger = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "signal_stopped")
            self.assertEqual(signal.getsignal(signal.SIGTERM), prev_term)
            self.assertEqual(signal.getsignal(signal.SIGINT), prev_int)

        # 2. Direct lock-held signal delivery (the exact old deadlock scenario!):
        # Deliver real SIGTERM on the main thread WHILE p2._lock is held and a worker session is active.
        # Old code deadlocked permanently inside _on_signal -> stop_all_workers() -> self._lock;
        # fixed code unwinds `with p2._lock`, stops the active session, writes signal_stopped, and raises SystemExit.
        import concurrent.futures

        sessions2: list[_FakeColabSession] = []
        stop_overrides2: list[str | None] = []
        worker_entered2 = threading.Event()
        release_worker2 = threading.Event()

        class _TrackedSession2(_FakeColabSession):
            def __enter__(self) -> _TrackedSession2:
                super().__enter__()
                return self

            def stop(self, *, status_override: str | None = None) -> None:
                stop_overrides2.append(status_override)
                super().stop(status_override=status_override)
                release_worker2.set()

        real_as_completed = concurrent.futures.as_completed

        with tempfile.TemporaryDirectory() as td:
            p2 = ColabPool(
                workers=1,
                gpu="T4",
                max_cu=20.0,
                state_dir=Path(td),
                backend="colab",
                usage_reader=lambda: {"balance_cu": 500.0, "usage_rate_per_hr": 0.0, "active_assignments": 0},
                session_factory=lambda **kw: (sessions2.append(_TrackedSession2(**kw)) or sessions2[-1]),
            )

            def _locked_as_completed(fs: Any, timeout: Any = None) -> Any:
                # Wait until the worker has registered its active session, then hold p2._lock on the main
                # thread and deliver a real SIGTERM — reproducing the exact non-reentrant lock deadlock window.
                self.assertTrue(worker_entered2.wait(timeout=5.0))
                with p2._lock:
                    os.kill(os.getpid(), signal.SIGTERM)
                    time.sleep(0.05)
                return real_as_completed(fs, timeout=timeout)

            def _wait_work(_sess: Any, _task: dict[str, Any], _ctx: dict[str, Any]) -> dict[str, Any]:
                worker_entered2.set()
                release_worker2.wait(timeout=5.0)
                return {"done": True}

            with mock.patch.object(concurrent.futures, "as_completed", side_effect=_locked_as_completed):
                with self.assertRaises(SystemExit) as cm2:
                    p2.map_tasks([{"id": "locked_t1"}], _wait_work)

            self.assertEqual(cm2.exception.code, 128 + signal.SIGTERM)
            self.assertEqual(p2._signal_received, signal.SIGTERM)
            self.assertEqual(len(sessions2), 1)
            self.assertTrue(sessions2[0].stopped)
            self.assertIn("signal_stopped", stop_overrides2)
            ledger2 = json.loads((Path(td) / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger2["status"], "signal_stopped")
            self.assertEqual(signal.getsignal(signal.SIGTERM), prev_term)
            self.assertEqual(signal.getsignal(signal.SIGINT), prev_int)

    def test_tournament_p2_10k_bootstrap_exact_mcnemar_and_abba_pair_accounting(self) -> None:
        working_items = [{"id": "w1", "prompt": "Working optimization benchmark task alpha."}]
        held_out_items = [
            {
                "id": f"h{i}",
                "prompt": f"Held-out independent verification task number {i} for strict ABBA scoring.",
                "category": "core",
            }
            for i in range(4)
        ]

        with tempfile.TemporaryDirectory() as td:
            # 1. Clean 4-case x 2-repeat ABBA: n_cases=4 (never 8), exact McNemar p=0.125, 10k bootstrap, balanced=True
            clean_rep = run_tournament(
                name="p2-clean-abba-4x2",
                adapter=VerifiersAdapter(
                    lambda cand, _item, _r: {
                        "reward": 1.0 if cand["id"] == "cand" else 0.0,
                        "solved": cand["id"] == "cand",
                        "category": "core",
                    }
                ),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "clean",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            ov = clean_rep["eval_rigor"]["overall"]
            self.assertEqual(ov["n_cases"], 4)
            self.assertEqual(ov["cluster_bootstrap_95"]["n_resamples"], 10_000)
            self.assertFalse(ov["cluster_bootstrap_95"]["ci_degenerate"])
            self.assertTrue(ov["exact_mcnemar"]["applicable"])
            self.assertEqual(ov["exact_mcnemar"]["unit"], "case")
            self.assertEqual(ov["exact_mcnemar"]["n_cases"], 4)
            self.assertEqual(ov["exact_mcnemar"]["candidate_wins"], 4)
            self.assertEqual(ov["exact_mcnemar"]["p_value"], 0.125)
            self.assertEqual(ov["exact_mcnemar"]["min_achievable_p_value"], 0.125)
            self.assertEqual(ov["paired_sign_flip"]["method"], "exact_sign_flip")
            self.assertEqual(ov["paired_sign_flip"]["p_value"], 0.125)
            pa = ov["pair_accounting"]
            self.assertEqual(pa["total_pairs"], 8)
            self.assertEqual(pa["included_pairs"], 8)
            self.assertEqual(pa["excluded_pairs_total"], 0)
            self.assertEqual(pa["pair_retention_rate"], 1.0)
            self.assertTrue(pa["order_balance"]["balanced"])
            self.assertEqual(pa["order_balance"]["included_forward"], 4)
            self.assertEqual(pa["order_balance"]["included_reverse"], 4)
            self.assertEqual(pa["excluded_pairs"], [])
            assert_no_forbidden_keys(clean_rep, "p2_clean_report")

            # 2. Symmetric partial ABBA failures (h0 forward on base, h1 reverse on cand): 6/8 retained, still balanced
            def _partial_fail(cand: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
                if item["id"] == "h0" and cand["id"] == "base" and repeat_idx == 0:
                    raise RuntimeError("base forward timeout")
                if item["id"] == "h1" and cand["id"] == "cand" and repeat_idx == 1:
                    raise RuntimeError("cand reverse crash")
                return {
                    "reward": 1.0 if cand["id"] == "cand" else 0.0,
                    "solved": cand["id"] == "cand",
                    "category": "core",
                }

            part_rep = run_tournament(
                name="p2-partial-abba-4x2",
                adapter=VerifiersAdapter(_partial_fail),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items,
                held_out_items=held_out_items,
                baseline_id="base",
                out_dir=Path(td) / "partial",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            p_pa = part_rep["eval_rigor"]["overall"]["pair_accounting"]
            self.assertEqual(p_pa["total_pairs"], 8)
            self.assertEqual(p_pa["included_pairs"], 6)
            self.assertEqual(p_pa["excluded_errored_pairs"], 2)
            self.assertEqual(p_pa["excluded_unmatched_pairs"], 0)
            self.assertEqual(p_pa["pair_retention_rate"], 0.75)
            self.assertTrue(p_pa["order_balance"]["balanced"])
            self.assertEqual(p_pa["order_balance"]["included_forward"], 3)
            self.assertEqual(p_pa["order_balance"]["included_reverse"], 3)
            self.assertEqual(p_pa["order_balance"]["excluded_forward"], 1)
            self.assertEqual(p_pa["order_balance"]["excluded_reverse"], 1)
            by_pair = {(r["case_id"], r["repeat"]): r for r in p_pa["excluded_pairs"]}
            self.assertEqual(by_pair[("h0", 0)]["reason"], "baseline_errored")
            self.assertEqual(by_pair[("h0", 0)]["order_direction"], "forward")
            self.assertEqual(by_pair[("h1", 1)]["reason"], "candidate_errored")
            self.assertEqual(by_pair[("h1", 1)]["order_direction"], "reverse")
            assert_no_forbidden_keys(part_rep, "p2_partial_report")

            # 3. Challenger crashes on every held-out trial (candidate_arm=None): clean no_shared_cases McNemar
            def _cand_all_fail(cand: dict[str, Any], item: dict[str, Any], _r: int) -> dict[str, Any]:
                if item["id"].startswith("h") and cand["id"] != "base":
                    raise RuntimeError("challenger dead")
                return {"reward": 1.0, "solved": True}

            none_rep = run_tournament(
                name="p2-no-challenger",
                adapter=VerifiersAdapter(_cand_all_fail),
                candidates=[{"id": "base"}, {"id": "cand"}],
                working_items=working_items,
                held_out_items=held_out_items[:1],
                baseline_id="base",
                out_dir=Path(td) / "no_cand",
                keep_top_k=2,
                held_out_repeats=2,
                workers=2,
                backend="local",
            )
            n_ov = none_rep["eval_rigor"]["overall"]
            self.assertFalse(n_ov["exact_mcnemar"]["applicable"])
            self.assertEqual(n_ov["exact_mcnemar"]["reason"], "no_shared_cases")
            self.assertIsNone(n_ov["exact_mcnemar"]["p_value"])
            self.assertEqual(n_ov["pair_accounting"]["pairing_mode"], "none")
            self.assertEqual(n_ov["pair_accounting"]["excluded_unmatched_pairs"], 0)
            self.assertEqual(n_ov["pair_accounting"]["excluded_pairs"], [])


if __name__ == "__main__":
    unittest.main()

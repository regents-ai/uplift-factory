"""Regression tests for Colab warm-pool reuse, new bootstrap profiles, and Yukon Colab Engine."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RUNNERS_DIR = Path(__file__).resolve().parent
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))
COLAB_DIR = RUNNERS_DIR / "colab_gpu"
if str(COLAB_DIR) not in sys.path:
    sys.path.insert(0, str(COLAB_DIR))

from colab_gpu.pool import ColabPool, PoolBudgetExceeded
from colab_gpu.session import ColabError, ColabSession
from colab_gpu.warm_bootstrap import PROFILES, bootstrap_fingerprint, build_bootstrap_script
from epistemic import (
    ColabBurnAllocator,
    EpistemicBackend,
    EpistemicColabOrchestrator,
    EpistemicContract,
    EpistemicError,
    SaturationMonitor,
    validate_zero_overlap_ownership,
)
from yukon_colab import (
    TRACK_REGISTRY,
    CalibrationSpec,
    YukonColabRunner,
    YukonTrackSpec,
    audit_phase0_readiness,
    build_distant_seeds,
    check_frontier_freshness,
    evaluate_ship_first_gate,
    export_yukon_submission,
    validate_editable_overrides,
    verify_oracle_calibration,
)


class YukonColabEngineTest(unittest.TestCase):
    def test_new_warm_bootstrap_profiles_and_fingerprints(self) -> None:
        for profile in ("cuda_hopper", "rust_native", "lean4_yukon"):
            self.assertIn(profile, PROFILES)
            fp1, script = build_bootstrap_script(profile)
            fp2 = bootstrap_fingerprint(profile)
            self.assertEqual(fp1, fp2)
            self.assertEqual(len(fp1), 16)
            self.assertIn("UF_BOOTSTRAP_RESULT:", script)
            self.assertIn("/usr/local/cuda/bin", script)
            self.assertIn(".elan/bin", script)

    def test_session_kernel_readiness_retries_transient_connection_lost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sess = ColabSession(gpu="L4", state_dir=Path(tmp))
            calls = {"n": 0}

            def _fake_exec(code: str, **_kwargs):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise ColabError("RuntimeError: Connection was lost.")
                return "UF_KERNEL_READY\n"

            with mock.patch.object(sess, "exec_python", side_effect=_fake_exec), mock.patch("time.sleep"):
                sess._wait_for_kernel_ready(attempts=4)
            self.assertEqual(calls["n"], 3)

    def test_persistent_warm_pool_reuses_vms_across_multiple_waves_and_enforces_brake(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            balance = {"cu": 100.0}

            def _usage():
                return {"balance_cu": balance["cu"], "usage_rate_per_hr": 2.0, "active_assignments": 2}

            with ColabPool(
                workers=2,
                gpu=None,
                high_mem=True,
                max_cu=5.0,
                state_dir=Path(tmp) / "pool",
                bootstrap_profile="rust_native",
                backend="local",
                budget_poll_seconds=0.0,
                usage_reader=_usage,
            ) as pool:
                w1 = pool.run_batch(
                    [{"task_id": "s1"}, {"task_id": "s2"}],
                    lambda s, t, ctx: {"session": s.name, "reused": ctx["vm_reused"], "wave": ctx["warm_wave"]},
                )
                self.assertTrue(all(r.ok for r in w1))
                sessions_w1 = {r.session_name for r in w1}

                # Wave 2 must reuse the EXACT same warm worker sessions (zero cold boots).
                balance["cu"] = 98.5
                w2 = pool.run_batch(
                    [{"task_id": "s3"}, {"task_id": "s4"}],
                    lambda s, t, ctx: {"session": s.name, "reused": ctx["vm_reused"], "wave": ctx["warm_wave"]},
                )
                self.assertTrue(all(r.ok for r in w2))
                self.assertTrue({r.session_name for r in w2}.issubset(sessions_w1))
                self.assertTrue(all(r.vm_reused for r in w2))

                # Exceeding hard max_cu brake must stop all workers and raise PoolBudgetExceeded.
                balance["cu"] = 94.0
                with self.assertRaises(PoolBudgetExceeded):
                    pool.run_batch([{"task_id": "s5"}], lambda s, t, ctx: {"ok": True})
                self.assertTrue(pool.budget_tripped)

            ledger = json.loads((Path(tmp) / "pool" / "spend_pool.json").read_text(encoding="utf-8"))
            self.assertEqual(ledger["status"], "budget_stopped")
            self.assertEqual(ledger["tasks_completed"], 4)

    def test_editable_path_firewall_blocks_escape(self) -> None:
        ok = validate_editable_overrides({"src/point_add/mod.rs": "fn x(){}"}, ("src/point_add",))
        self.assertEqual(list(ok.keys()), ["src/point_add/mod.rs"])
        for bad in ("../outside.rs", "/etc/passwd", "src/eval_circuit.rs", "src/point_add/../../Cargo.toml"):
            with self.assertRaises(ValueError):
                validate_editable_overrides({bad: "bad"}, ("src/point_add",))

    def test_yukon_colab_runner_equivalence_gate_epistemic_waves_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "toy_yukon"
            (repo / "src" / "point_add").mkdir(parents=True)
            (repo / "src" / "point_add" / "params.json").write_text(
                json.dumps({"valid": True, "score": 1000}), encoding="utf-8"
            )

            spec = YukonTrackSpec(
                track_key="toy_ecdsafail",
                benchmark_ref="gpsanant/ecdsafail-challenge",
                track_name=None,
                editable_paths=("src/point_add",),
                metric_name="qubit_toffoli_product",
                direction="minimize",
                bootstrap_profile="rust_native",
                equivalence_cmd=(
                    "python3 -c 'import json,sys; d=json.load(open(\"src/point_add/params.json\")); "
                    "sys.exit(0 if d.get(\"valid\") else 1)'"
                ),
                benchmark_cmd=(
                    "python3 -c 'import json; d=json.load(open(\"src/point_add/params.json\")); "
                    "open(\"score.json\",\"w\").write(json.dumps({\"score\": d[\"score\"]}))'"
                ),
                score_json_path="score.json",
                score_field="score",
                predecessor_id="39ffed23-a638-40ee-969a-89c5c5907eb6",
            )

            runner = YukonColabRunner(spec, repo, baseline_score=1000.0, min_delta=5.0)
            backend = EpistemicBackend(root / "epistemic_store")
            backend.freeze_contract(
                EpistemicContract(
                    slug="toy-ecdsafail-wave",
                    track="yukon_ecdsafail",
                    goal="Minimize qubit_toffoli_product with exact equivalence",
                    primary_metric="qubit_toffoli_product",
                    direction="minimize",
                    promotion_bar=5.0,
                    shared_controls={"evaluator": "./benchmark.sh", "target_hardware": "colab_high_mem_cpu"},
                    cu_budget=50.0,
                )
            )
            orch = EpistemicColabOrchestrator(backend, global_cu_cap=500.0, max_concurrent_vms=4)

            seeds = build_distant_seeds("ecdsafail_challenge")
            self.assertGreaterEqual(len({s["mechanism_family"] for s in seeds}), 4)

            payload_by_family = {
                "q_cap_surgical_shave": {"valid": True, "score": 920},     # wins!
                "row_cap_profile_rebalance": {"valid": False, "score": 1}, # fails equivalence gate!
                "post_opt_toffoli_peephole": {"valid": True, "score": 999},# delta < 5 -> killed
                "vm_schedule_window_sweep": {"valid": True, "score": 1040},# regression -> killed
            }

            def _patch_builder(seed_spec: dict) -> dict[str, str]:
                fam = seed_spec["mechanism_family"]
                return {"src/point_add/params.json": json.dumps(payload_by_family[fam])}

            with ColabPool(
                workers=2,
                high_mem=True,
                max_cu=20.0,
                state_dir=root / "warm_pool",
                bootstrap_profile="rust_native",
                backend="local",
            ) as pool:
                out = orch.run_distant_wave(
                    "toy-ecdsafail-wave",
                    seeds,
                    runner.make_seed_runner(_patch_builder, artifact_root=root / "survivors"),
                    workers=2,
                    pool_backend="local",
                    warm_pool=pool,
                )

            self.assertEqual(out["seeds_run"], 4)
            self.assertEqual(len(out["claims_queued_for_blind_review"]), 1)
            self.assertEqual(out["dead_ends_recorded"], 3)
            camp = backend.get_campaign("toy-ecdsafail-wave")
            eq_dead_ends = [d for d in camp["dead_ends"] if d["suspected_mechanism"] == "equivalence_violation"]
            self.assertEqual(len(eq_dead_ends), 1)

            # Verify allocator Yukon track defaults
            self.assertEqual(ColabBurnAllocator._default_tier_for_track("yukon_tpow"), "H100")
            self.assertEqual(ColabBurnAllocator._default_tier_for_track("yukon_ecdsafail"), "CPU")
            self.assertEqual(ColabBurnAllocator._default_tier_for_track("yukon_hashsmash"), "L4")

            # Export Yukon submission bundle & check hygiene
            pkg = export_yukon_submission(
                TRACK_REGISTRY["ecdsafail_challenge"],
                root / "export_pkg",
                title="ecdsafail Q=1222 surgical shave",
                summary_markdown="Reduced peak qubit width from 1223 to 1222.",
                verification_markdown="All 9,024 shots passed with 0 errors and 0 garbage.",
            )
            deps = json.loads(Path(pkg["dependencies_path"]).read_text(encoding="utf-8"))
            self.assertIsInstance(deps, list)
            self.assertEqual(deps[0]["submissionId"], "39ffed23-a638-40ee-969a-89c5c5907eb6")
            self.assertIn("--model", pkg["submit_cmd"])

            with self.assertRaises(ValueError):
                export_yukon_submission(
                    TRACK_REGISTRY["ecdsafail_challenge"],
                    root / "bad_pkg",
                    title="Bad note",
                    summary_markdown="Uses fail-closed gating.",
                    verification_markdown="ok",
                )

    def test_reinforce_k_unclipped_is_and_rollout_kl_on_wire(self) -> None:
        from rl import compile_reinforce_k_group, compute_three_component_loss, reinforce_k_policy_loss

        # Under async lag / kernel mismatch, REINFORCE-K drops 0% of tokens and penalizes rollout KL
        lp_train = [-0.5, -1.2, -0.3, -2.0]
        lp_infer = [-0.6, -0.8, -0.3, -1.2]
        adv = [1.0, 1.0, -0.5, -0.5]
        rk_k3 = reinforce_k_policy_loss(lp_train, lp_infer, adv, kl_beta=0.1, kl_estimator="k3")
        rk_quad = reinforce_k_policy_loss(lp_train, lp_infer, adv, kl_beta=0.1, kl_estimator="quadratic")
        self.assertEqual(rk_k3["masked_fraction"], 0.0)
        self.assertGreater(rk_k3["rollout_kl_loss"], 0.0)
        self.assertGreater(rk_quad["rollout_kl_loss"], 0.0)
        self.assertGreater(rk_k3["effective_sample_size_ratio"], 0.0)
        self.assertLessEqual(rk_k3["effective_sample_size_ratio"], 1.0001)

        # Wire integration: compile_reinforce_k_group requires no frozen ref_logprobs
        group = compile_reinforce_k_group(
            "g1",
            [
                {"token_ids": [1, 2, 3], "inference_logprobs": [-0.5, -0.7, -0.4], "reward": 1.0},
                {"token_ids": [4, 5, 6], "inference_logprobs": [-0.6, -0.8, -0.5], "reward": 0.0},
            ],
            kl_beta=0.05,
        )
        self.assertEqual(group[0].algorithm, "reinforce_k")
        loss_out = compute_three_component_loss(
            group,
            [[-0.45, -0.72, -0.38], [-0.65, -0.75, -0.55]],
            policy_loss_mode="reinforce_k",
            reinforce_k_beta=0.05,
        )
        self.assertEqual(loss_out["policy_loss_mode"], "reinforce_k")
        self.assertEqual(loss_out["ipo_masked_fraction"], 0.0)
        self.assertGreater(loss_out["rollout_kl_loss"], 0.0)

    def test_f3_detached_remote_runner_and_cpu_contention_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sess = ColabSession(gpu="L4", state_dir=Path(tmp), install_signal_handlers=False)
            captured_code: list[str] = []

            def _fake_exec(code: str, **_kwargs):
                captured_code.append(code)
                return 'UF_DETACHED:{"pid": 4242, "log": "/content/work/build.log", "rc": "/content/work/build.rc", "pid_file": "/content/work/build.pid"}\n'

            with (
                mock.patch.object(
                    sess,
                    "check_vm_cpu_headroom",
                    return_value={"allow_launch": True, "active_cpu_jobs": 1, "max_cpu_jobs": 2},
                ),
                mock.patch.object(sess, "exec_python", side_effect=_fake_exec),
            ):
                res = sess.run_detached_command(
                    "cargo build --release",
                    "/content/work",
                    job_name="build",
                    max_cpu_jobs=2,
                )
            self.assertEqual(res["pid"], 4242)
            self.assertEqual(res["log"], "/content/work/build.log")
            self.assertIn("start_new_session=True", captured_code[0])
            self.assertIn(".cargo/bin", captured_code[0])
            self.assertIn(".elan/bin", captured_code[0])
            self.assertIn("/usr/local/cuda/bin", captured_code[0])
            self.assertNotIn("setsid", captured_code[0])

            # run_shell(detached=True) delegates cleanly to run_detached_command
            with mock.patch.object(sess, "run_detached_command", return_value={"pid": 99}) as m_det:
                out = sess.run_shell("echo hi", detached=True, work_dir="/tmp/w", job_name="j1", max_cpu_jobs=2)
            self.assertEqual(out["pid"], 99)
            m_det.assert_called_once()

            # Contention block when active_cpu_jobs >= max_cpu_jobs
            with mock.patch.object(
                sess,
                "check_vm_cpu_headroom",
                return_value={"allow_launch": False, "active_cpu_jobs": 3, "max_cpu_jobs": 2},
            ):
                with self.assertRaises(ColabError):
                    sess.run_detached_command("cargo test", "/content/work", job_name="blocked", max_cpu_jobs=2)

    def test_f1_f2_f4_f5_f6_wired_guards_in_runner_and_orchestrator(self) -> None:
        # F5: Phase 0 readiness blocks missing checks & duplicate nulled ablations
        incomplete = audit_phase0_readiness(harness_source_audited=False, prior_art_checked=True)
        self.assertFalse(incomplete["ready"])
        self.assertIn("harness_source_audited", incomplete["missing_checks"])

        dup = audit_phase0_readiness(
            harness_source_audited=True,
            prior_art_checked=True,
            candidate_mechanism="Enable TPOW_USE_SAT=1 for clock boost",
            known_nulled_ablations=["TPOW_USE_SAT=1"],
        )
        self.assertFalse(dup["ready"])
        self.assertEqual(dup["action"], "reject_duplicate_nulled_ablation")

        ready = audit_phase0_readiness(
            harness_source_audited=True,
            prior_art_checked=True,
            candidate_mechanism="Fresh 4-register pipeline interleave",
            known_nulled_ablations=["TPOW_USE_SAT=1"],
        )
        self.assertTrue(ready["ready"])

        # F6: Zero-overlap ownership guard catches prefix overlap & shared log collision
        bad_own = validate_zero_overlap_ownership(
            [
                {"worker_id": "w1", "owned_paths": ["src/point_add"], "log_paths": ["/tmp/shared.log"]},
                {"worker_id": "w2", "owned_paths": ["src/point_add/mod.rs"], "log_paths": ["/tmp/shared.log"]},
            ]
        )
        self.assertFalse(bad_own["valid"])
        kinds = {c["kind"] for c in bad_own["conflicts"]}
        self.assertEqual(kinds, {"owned_path_overlap", "log_path_collision"})

        good_own = validate_zero_overlap_ownership(
            [
                {"worker_id": "w1", "owned_paths": ["src/SignVm.lean"], "log_paths": ["/tmp/w1.log"]},
                {"worker_id": "w2", "owned_paths": ["src/TrackP.lean"], "log_paths": ["/tmp/w2.log"]},
            ]
        )
        self.assertTrue(good_own["valid"])

        # F1 + F2 + F4 direct helpers
        cal_spec = CalibrationSpec(reference_id="ref-1", expected_value=0.96, max_rel_err=0.01)
        cal_bad = verify_oracle_calibration(13.70, cal_spec)
        self.assertFalse(cal_bad["calibrated"])
        cal_ok = verify_oracle_calibration(0.962, cal_spec)
        self.assertTrue(cal_ok["calibrated"])

        fresh_bad = check_frontier_freshness(1000.0, 950.0, direction="minimize")
        self.assertFalse(fresh_bad["fresh"])
        ship = evaluate_ship_first_gate(920.0, 1000.0, direction="minimize", equivalence_passed=True, validating_rivals=0)
        self.assertEqual(ship["action"], "freeze_and_submit_wave1")

        # End-to-end orchestrator + YukonColabRunner + SaturationMonitor wiring
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "toy_wired"
            (repo / "src").mkdir(parents=True)
            (repo / "src" / "cfg.json").write_text(json.dumps({"score": 900}), encoding="utf-8")

            backend = EpistemicBackend(root / "store")
            backend.freeze_contract(
                EpistemicContract(
                    slug="wired-f1-f6",
                    track="yukon_ecdsafail",
                    goal="Minimize score with F1-F6 guards",
                    primary_metric="score",
                    direction="minimize",
                    promotion_bar=5.0,
                    shared_controls={"evaluator": "local"},
                    cu_budget=25.0,
                )
            )
            allocator = ColabBurnAllocator(backend, global_cu_cap=500.0, max_concurrent_vms=3)
            plan = allocator.plan_quota_safe_fanout(
                requested_agents=10, remaining_quota_turns=40, expected_turns_per_agent=12
            )
            self.assertTrue(plan["throttled"])
            self.assertEqual(plan["approved_agents"], 2)
            exhausted = allocator.plan_quota_safe_fanout(requested_agents=4, remaining_quota_turns=5)
            self.assertEqual(exhausted["approved_agents"], 0)
            self.assertEqual(exhausted["reason"], "quota_exhausted_defer_wave")

            orch = EpistemicColabOrchestrator(backend, global_cu_cap=500.0, max_concurrent_vms=3)
            # Orchestrator F5 block before boot
            with self.assertRaises(EpistemicError):
                orch.run_distant_wave(
                    "wired-f1-f6",
                    [{"seed_id": "s1", "mechanism_family": "fam_a"}],
                    lambda _s, _seed: {},
                    phase0_readiness=dup,
                )

            # Orchestrator F6 block on overlapping seeds before boot
            with self.assertRaises(EpistemicError):
                orch.run_distant_wave(
                    "wired-f1-f6",
                    [
                        {"seed_id": "s1", "mechanism_family": "fam_a", "owned_paths": ["src/a.rs"]},
                        {"seed_id": "s2", "mechanism_family": "fam_b", "owned_paths": ["src/a.rs"]},
                    ],
                    lambda _s, _seed: {},
                )

            # Orchestrator F4 abort at 0 CU when live frontier leapfrogged base
            aborted = orch.run_distant_wave(
                "wired-f1-f6",
                [{"seed_id": "s1", "mechanism_family": "fam_a"}],
                lambda _s, _seed: {},
                frontier_probe=lambda: {"fresh": False, "action": "abort_and_rebase"},
            )
            self.assertTrue(aborted["aborted_stale_frontier"])
            self.assertEqual(aborted["cu_used"], 0.0)
            self.assertEqual(aborted["seeds_run"], 0)

            # Runner F1 calibration abort, F4 stale frontier abort, and F2 ship_first emission
            spec = YukonTrackSpec(
                track_key="toy_wired",
                benchmark_ref="toy/bench",
                track_name=None,
                editable_paths=("src",),
                metric_name="score",
                direction="minimize",
                bootstrap_profile="rust_native",
                equivalence_cmd="python3 -c 'import sys; sys.exit(0)'",
                benchmark_cmd=(
                    "python3 -c 'import json; d=json.load(open(\"src/cfg.json\")); "
                    "open(\"score.json\",\"w\").write(json.dumps({\"score\": d[\"score\"]}))'"
                ),
                score_json_path="score.json",
                score_field="score",
            )
            cal_runner = YukonColabRunner(
                spec,
                repo,
                baseline_score=1000.0,
                calibration_spec=cal_spec,
                calibration_probe=lambda: (13.7, None),
            )
            cal_fn = cal_runner.make_seed_runner(lambda _s: {"src/cfg.json": json.dumps({"score": 900})})
            cal_out = cal_fn(None, {"seed_id": "s_cal", "mechanism_family": "fam_cal"}, {})
            self.assertTrue(cal_out["killed_by_control"])
            self.assertEqual(cal_out["suspected_mechanism"], "uncalibrated_oracle")

            stale_runner = YukonColabRunner(
                spec,
                repo,
                baseline_score=1000.0,
                frontier_probe=lambda: (950.0, "rival-sha"),
            )
            stale_fn = stale_runner.make_seed_runner(lambda _s: {"src/cfg.json": json.dumps({"score": 900})})
            stale_out = stale_fn(None, {"seed_id": "s_stale", "mechanism_family": "fam_stale"}, {})
            self.assertTrue(stale_out["killed_by_control"])
            self.assertEqual(stale_out["suspected_mechanism"], "stale_frontier_aborted")

            win_runner = YukonColabRunner(
                spec,
                repo,
                baseline_score=1000.0,
                min_delta=5.0,
                calibration_spec=cal_spec,
                calibration_probe=lambda: (0.961, None),
                frontier_probe=lambda: (1000.0, None),
                validating_rivals_probe=lambda: 0,
            )
            disjoint_seeds = [
                {
                    "seed_id": f"s_win_{i}",
                    "mechanism_family": f"fam_{i}",
                    "hypothesis": f"Mechanism fam_{i} lowers score without breaking equivalence",
                    "first_unjustified_step": f"Assumes fam_{i} reduces score",
                    "owned_paths": [f"src/mod_{i}.json"],
                    "log_paths": [f"/tmp/w_{i}.log"],
                }
                for i in range(1, 5)
            ]
            scores_by_fam = {"fam_1": 900, "fam_2": 1020, "fam_3": 1030, "fam_4": 1040}
            with ColabPool(
                workers=1,
                high_mem=True,
                max_cu=10.0,
                state_dir=root / "pool_win",
                bootstrap_profile="rust_native",
                backend="local",
            ) as pool:
                win_wave = orch.run_distant_wave(
                    "wired-f1-f6",
                    disjoint_seeds,
                    win_runner.make_seed_runner(
                        lambda s: {"src/cfg.json": json.dumps({"score": scores_by_fam[s["mechanism_family"]]})}
                    ),
                    workers=1,
                    pool_backend="local",
                    warm_pool=pool,
                    phase0_readiness=ready,
                )
            self.assertEqual(len(win_wave["claims_queued_for_blind_review"]), 1)
            claim_id = win_wave["claims_queued_for_blind_review"][0]
            st = backend._load("wired-f1-f6")
            claim = st["claims"][claim_id]
            self.assertEqual(claim["control_metrics"]["ship_first"]["action"], "freeze_and_submit_wave1")

            # Mark claim verified_promoted and confirm SaturationMonitor signals ship_first_ready
            claim["state"] = "verified_promoted"
            backend._save(st)
            sat = SaturationMonitor(backend).evaluate_wave("wired-f1-f6", validating_rivals=0)
            self.assertTrue(sat["ship_first_ready"])
            self.assertEqual(sat["recommended_action"], "freeze_and_submit_wave1")


if __name__ == "__main__":
    unittest.main()

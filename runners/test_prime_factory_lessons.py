"""End-to-end verification tests for all 7 Prime Intellect Model Factory lessons integrated into Uplift Factory."""

from __future__ import annotations

import ast
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

RUNNERS_DIR = Path(__file__).resolve().parent
REPO_ROOT = RUNNERS_DIR.parent
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))

from epistemic import (
    EpistemicBackend,
    EpistemicColabOrchestrator,
    EpistemicContract,
    EpistemicError,
    TraceStore,
    VerifiersV1Trace,
    feed_failures_to_epistemic_campaign,
    mine_failure_clusters,
)
from model_goal.train_pipeline import render_stage3_prime_rl_and_nemo_configs
from recipes import (
    CATALOG_SCHEMA_VERSION,
    build_recipe_catalog,
    build_remote_fake_fit_driver,
    compose_recipe_files,
    parse_dotted_overrides,
    run_preflight_fit,
    run_tool_call_smoke_check,
    validate_train_serve_parity,
)
from rl import (
    FrozenModelConfig,
    InflightConcurrencyGuard,
    LengthPenaltyConfig,
    apply_pass_rate_scaled_length_penalty,
    compile_echo_sample,
    compile_grpo_group,
    compile_opd_sample,
    compile_opsd_sample,
    compile_sft_sample,
    compute_ipo_mask,
    compute_ipo_vs_icepop_diagnostics,
    compute_three_component_loss,
    ipo_policy_loss,
    replay_eps_calibration,
)


class TestPrimeFactorySevenLessons(unittest.TestCase):
    # ---- Lesson 1: Composable 3-layer TOML recipes + schema v2 catalog ----
    def test_lesson1_3layer_compose_and_catalog(self) -> None:
        rdir = REPO_ROOT / "recipes"
        composed = compose_recipe_files(
            [
                rdir / "qwen3.5-9b" / "rl.toml",
                rdir / "qwen3.5-9b" / "gpu" / "rl" / "g4_96gb.toml",
                rdir / "data" / "rl" / "writing_9b.toml",
            ],
            overrides=parse_dotted_overrides(["--trainer.loss.eps", "0.2", "--orchestrator.max_staleness=12"]),
        )
        self.assertEqual(composed["model"]["name"], "Qwen/Qwen3.5-9B")
        self.assertEqual(composed["trainer"]["loss"]["type"], "ipo")
        self.assertAlmostEqual(composed["trainer"]["loss"]["eps"], 0.2)
        self.assertEqual(composed["orchestrator"]["max_staleness"], 12)
        self.assertEqual(composed["inference"]["vllm"]["mamba_cache_dtype"], "float32")
        self.assertEqual(composed["inference"]["vllm"]["limit_mm_per_prompt"], {"image": 0, "video": 0})
        self.assertEqual(len(composed["_composed_sources"]), 3)

        catalog = build_recipe_catalog(rdir)
        self.assertEqual(catalog["schema_version"], CATALOG_SCHEMA_VERSION)
        self.assertGreaterEqual(catalog["recipe_count"], 5)
        self.assertGreaterEqual(catalog["variant_count"], 8)
        slugs = {r["slug"] for r in catalog["recipes"]}
        self.assertIn("qwen/qwen3.5-9b", slugs)
        self.assertIn("deepseek-ai/deepseek-v4-flash", slugs)
        self.assertIn("nvidia/nemotron-3-nano-4b", slugs)

    # ---- Lesson 2: Fit-a-Trainer preflight gate ----
    def test_lesson2_preflight_catches_completion_truncation_and_vram_oom(self) -> None:
        rdir = REPO_ROOT / "recipes"
        # Simulate dependabot 13.8KB SKILL.md (~4,100 tokens) against a 2048 max_length overlay -> MUST fail closed!
        long_prompt = "dependabot-skill-rules " * 700  # ~16k chars -> ~4,700 approx tokens
        samples = [{"prompt": long_prompt, "completion": "npm,pip"}] * 40
        bad_recipe = compose_recipe_files(
            [rdir / "qwen3-4b" / "rl.toml", rdir / "qwen3-4b" / "gpu" / "rl" / "l4.toml", rdir / "data" / "sft" / "dependabot.toml"],
            overrides={"trainer": {"model": {"max_length": 2048}}},
        )
        rep_bad = run_preflight_fit(bad_recipe, sample_examples=samples, params_billions=4.0, gpu_tier="L4")
        self.assertFalse(rep_bad.passed)
        self.assertEqual(rep_bad.surviving_examples, 0)
        self.assertEqual(rep_bad.recommended_status, "failed_preflight")

        # Now at max_length=6144 -> MUST pass cleanly!
        good_recipe = compose_recipe_files(
            [rdir / "qwen3-4b" / "rl.toml", rdir / "qwen3-4b" / "gpu" / "rl" / "l4.toml", rdir / "data" / "sft" / "dependabot.toml"]
        )
        rep_good = run_preflight_fit(good_recipe, sample_examples=samples, params_billions=4.0, gpu_tier="L4")
        self.assertTrue(rep_good.passed, rep_good.errors)
        self.assertEqual(rep_good.surviving_examples, 40)
        self.assertEqual(rep_good.recommended_status, "fit_only")

        # VRAM headroom guard: 30B BF16 on 22.4 GiB L4 MUST fail closed!
        oom_rep = run_preflight_fit(good_recipe, params_billions=30.0, gpu_tier="L4")
        self.assertFalse(oom_rep.passed)
        self.assertLess(oom_rep.free_headroom_fraction, 0.10)

        # Remote fake.toml GPU probe script must be valid Python syntax
        drv = build_remote_fake_fit_driver(model_id="Qwen/Qwen3.5-9B", max_length=2048, quantization="qlora_nf4")
        ast.parse(drv)

    # ---- Lesson 3: Explicit train-serve numerical & parser parity contract ----
    def test_lesson3_parity_contract_passes_checked_in_and_catches_drift(self) -> None:
        rdir = REPO_ROOT / "recipes"
        for layers in [
            [rdir / "qwen3.5-9b" / "rl.toml", rdir / "qwen3.5-9b" / "gpu" / "rl" / "g4_96gb.toml"],
            [rdir / "qwen3.5-9b" / "dpo.toml", rdir / "qwen3.5-9b" / "gpu" / "dpo" / "l4.toml"],
            [rdir / "gemma-2-9b" / "dpo.toml", rdir / "gemma-2-9b" / "gpu" / "dpo" / "l4.toml"],
            [rdir / "nemotron-3-nano-4b" / "sft.toml", rdir / "nemotron-3-nano-4b" / "gpu" / "sft" / "a100_40gb.toml"],
            [rdir / "deepseek-v4-flash" / "rl.toml", rdir / "deepseek-v4-flash" / "gpu" / "rl" / "h200.toml"],
        ]:
            rep = validate_train_serve_parity(compose_recipe_files(layers))
            self.assertTrue(rep.passed, f"Recipe {layers} failed parity: {rep.errors}")

        # Mutate DeepSeek V4 with forbidden deepep_low_latency & E8M0=1 -> MUST fail closed!
        bad_ds = compose_recipe_files(
            [rdir / "deepseek-v4-flash" / "rl.toml", rdir / "deepseek-v4-flash" / "gpu" / "rl" / "h200.toml"],
            overrides={
                "inference": {
                    "env_vars": {"VLLM_USE_DEEP_GEMM_E8M0": "1"},
                    "vllm": {"all2all_backend": "deepep_low_latency"},
                }
            },
        )
        rep_bad = validate_train_serve_parity(bad_ds)
        self.assertFalse(rep_bad.passed)
        self.assertTrue(any("deepep_low_latency" in e for e in rep_bad.errors))
        self.assertTrue(any("VLLM_USE_DEEP_GEMM_E8M0" in e for e in rep_bad.errors))

        # Mutate Qwen3.5-9B dropping mamba_cache_dtype=float32 and vision skip -> MUST fail closed!
        bad_q = compose_recipe_files(
            [rdir / "qwen3.5-9b" / "rl.toml"],
            overrides={"inference": {"vllm": {"mamba_cache_dtype": "bfloat16", "limit_mm_per_prompt": {"image": 1}}}},
        )
        rep_q = validate_train_serve_parity(bad_q)
        self.assertFalse(rep_q.passed)
        self.assertEqual(len(rep_q.errors), 2)

        # Tool-call smoke check gate
        ok_smoke = run_tool_call_smoke_check(
            sample_model_output='<tool_call>{"name": "run_sql", "arguments": {"q": "SELECT 1"}}</tool_call>',
            parser_fn=lambda s: [json.loads(s.split("<tool_call>")[1].split("</tool_call>")[0])],
            executor_fn=lambda c: {"rows": [[1]]},
            expected_tool_name="run_sql",
        )
        self.assertTrue(ok_smoke["passed"])
        bad_smoke = run_tool_call_smoke_check(
            sample_model_output="plain text without tool call",
            parser_fn=lambda s: [],
            executor_fn=lambda c: {},
            expected_tool_name="run_sql",
        )
        self.assertFalse(bad_smoke["passed"])

    # ---- Lesson 4: IPO total-variation loss vs ratio-based IcePop ----
    def test_lesson4_ipo_vs_icepop_exact_counterexample(self) -> None:
        # Token 0: rare token 0.01 -> 0.06 (ratio=6x > 5 -> IcePop masks; TV=0.05 <= 0.3 -> IPO keeps!)
        # Token 1: likely token 0.90 -> 0.20 (ratio=0.22 in [0.2, 5] -> IcePop LEAKS; TV=0.70 > 0.3 -> IPO masks!)
        lt = [math.log(0.06), math.log(0.20), math.log(0.50)]
        li = [math.log(0.01), math.log(0.90), math.log(0.50)]
        mask = compute_ipo_mask(lt, li, eps=0.3)
        self.assertEqual(mask, [False, True, False])

        diag = compute_ipo_vs_icepop_diagnostics(lt, li, eps=0.3)
        self.assertEqual(diag.ipo_masked_tokens, 1)
        self.assertEqual(diag.icepop_masked_tokens, 1)
        self.assertAlmostEqual(diag.max_tv_distance, 0.7, places=5)

        loss_res = ipo_policy_loss(lt, li, [1.0, 1.0, 1.0], eps=0.3)
        self.assertAlmostEqual(loss_res["masked_fraction"], 1 / 3, places=5)

        calib = replay_eps_calibration(lt * 100, li * 100, target_mask_fraction=0.33)
        self.assertIn(calib["recommended_eps"], (0.1, 0.2, 0.3, 0.4, 0.5))

    # ---- Lesson 5: Algorithm-blind 3-weight wire + OPD / OPSD / GRPO / SFT / Echo ----
    def test_lesson5_algorithm_blind_wire_and_opd_opsd(self) -> None:
        # FrozenModelConfig MUST reject 'policy' as an OPD teacher
        with self.assertRaises(ValueError):
            FrozenModelConfig(name="policy", base_url="http://localhost:8001/v1")

        teacher = FrozenModelConfig(name="Qwen/Qwen3-32B", base_url="http://localhost:8001/v1")
        grpo = compile_grpo_group(
            "g1",
            [
                {"token_ids": [1, 2, 3], "inference_logprobs": [-0.2, -0.3, -0.4], "reward": 1.0},
                {"token_ids": [1, 2, 4], "inference_logprobs": [-0.2, -0.3, -0.5], "reward": 0.0},
            ],
        )
        sft = compile_sft_sample("sft1", [5, 6, 7], observation_mask=[True, False, False])
        opd = compile_opd_sample(
            "opd1",
            teacher=teacher,
            token_ids=[10, 11],
            student_inference_logprobs=[-0.5, -0.6],
            teacher_prefill_logprobs=[-0.2, -0.3],
        )
        opsd = compile_opsd_sample(
            "opsd1",
            token_ids=[12, 13],
            student_inference_logprobs=[-0.7, -0.4],
            conditioned_live_policy_logprobs=[-0.2, -0.2],
        )
        echo = compile_echo_sample(
            "echo1",
            token_ids=[20, 21, 22],
            inference_logprobs=[-0.3, -0.4, -0.5],
            observation_mask=[True, False, False],
            advantage=0.5,
            observation_ce_weight=0.1,
        )
        batch = grpo + [sft, opd, opsd, echo]
        trainer_lps = [
            [-0.2, -0.3, -0.4],
            [-0.2, -0.3, -0.5],
            [-0.1, -0.2, -0.3],
            [-0.4, -0.5],
            [-0.6, -0.3],
            [-0.3, -0.4, -0.5],
        ]
        res = compute_three_component_loss(batch, trainer_lps, ipo_eps=0.3)
        self.assertGreater(res["ce_loss"], 0.0)
        self.assertGreater(res["ref_kl_loss"], 0.0)
        self.assertEqual(res["ipo_masked_fraction"], 0.0)

    # ---- Lesson 6: Pass-rate-scaled linear length penalty + concurrency guard ----
    def test_lesson6_pass_rate_scaled_length_penalty_and_concurrency_guard(self) -> None:
        cfg = LengthPenaltyConfig(num_output_tokens_weight=0.05, max_output_tokens=1000, pass_rate_scaled=True)
        # All-failing group (pass_rate == 0.0) -> ZERO length penalty (preserves exploration on hard tasks!)
        hard_group = [
            {"id": "a", "reward": 0.0, "output_tokens": 900},
            {"id": "b", "reward": 0.0, "output_tokens": 100},
        ]
        shaped_hard = apply_pass_rate_scaled_length_penalty(hard_group, cfg)
        self.assertEqual(shaped_hard[0]["length_penalty"], 0.0)
        self.assertEqual(shaped_hard[1]["length_penalty"], 0.0)

        # Mixed group (pass_rate == 0.5): concise winner > verbose winner >> loser!
        mixed_group = [
            {"id": "concise_win", "reward": 1.0, "output_tokens": 150},
            {"id": "verbose_win", "reward": 1.0, "output_tokens": 950},
            {"id": "short_lose", "reward": 0.0, "output_tokens": 100},
            {"id": "long_lose", "reward": 0.0, "output_tokens": 900},
        ]
        shaped = {r["id"]: r for r in apply_pass_rate_scaled_length_penalty(mixed_group, cfg)}
        self.assertGreater(shaped["concise_win"]["shaped_reward"], shaped["verbose_win"]["shaped_reward"])
        self.assertGreater(shaped["verbose_win"]["shaped_reward"], shaped["short_lose"]["shaped_reward"])

        guard = InflightConcurrencyGuard(max_inflight=2, rollout_timeout_sec=10.0)
        self.assertTrue(guard.try_admit("r1", now_sec=0.0))
        self.assertTrue(guard.try_admit("r2", now_sec=1.0))
        self.assertFalse(guard.try_admit("r3", now_sec=2.0))  # at KV cap
        self.assertTrue(guard.try_admit("r3", now_sec=12.0))  # r1 & r2 reaped as hung!
        self.assertEqual(guard.timed_out_ids, ["r1", "r2"])

    # ---- Lesson 7: verifiers v1 trace ingestion -> Epistemic split firewall & worst-slice refocus ----
    def test_lesson7_verifiers_v1_traces_loop_and_split_firewall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = TraceStore(root / "traces")
            prod_traces = [
                VerifiersV1Trace(
                    trace_id=f"tr-{i}",
                    run_id="prod-run-1",
                    score=0.0,
                    messages=[
                        {"role": "user", "content": f"Write concise B2B note #{i} with zero em-dashes."},
                        {"role": "assistant", "content": f"Bad draft #{i} — uses em-dash."},
                    ],
                    failure_tags=["em_dash_violation"],
                    split_origin="production",
                )
                for i in range(3)
            ]
            ing = store.ingest(prod_traces)
            self.assertEqual(ing["ingested"], 3)
            self.assertEqual(store.ingest(prod_traces)["skipped_duplicates"], 3)
            self.assertEqual(len(store.search("em-dash", run_id="prod-run-1")), 3)

            clusters = mine_failure_clusters(store.list(run_id="prod-run-1"))
            self.assertEqual(clusters[0]["cluster_tag"], "em_dash_violation")
            self.assertEqual(clusters[0]["count"], 3)

            ep = EpistemicBackend(root / "ep_store", sync_elixir=False)
            ep.freeze_contract(
                EpistemicContract(
                    slug="trace-loop-test",
                    track="writing_9b",
                    goal="Verify closed-loop trace ingestion under B.6 split firewall",
                    primary_metric="lc_win_rate",
                    direction="maximize",
                    promotion_bar=0.55,
                    shared_controls={"evaluator": "blind_judge_panel_v2", "baseline": "live_bf16_cadence9b"},
                    cu_budget=20.0,
                    splits={
                        "working": {"role": "working", "sha256": "w1", "item_count": 10, "independent_units": 10, "leakage_checked": True},
                        "confirmatory": {"role": "confirmatory", "sha256": "c1", "item_count": 10, "independent_units": 10, "leakage_checked": True},
                    },
                )
            )
            res_prod = feed_failures_to_epistemic_campaign(
                ep, "trace-loop-test", prod_traces, out_tasks_jsonl=root / "next_working.jsonl"
            )
            self.assertEqual(res_prod["synthesized_working_tasks"], 3)
            self.assertFalse(res_prod["confirmatory_split_retired"])
            self.assertEqual(res_prod["recommended_basin_operator"], "worst_slice_refocus")

            # Confirmatory traces MUST be blocked unless allow_confirmatory_retirement=True!
            conf_traces = [
                VerifiersV1Trace(
                    trace_id="tr-conf-1",
                    run_id="eval-conf",
                    score=0.0,
                    messages=[{"role": "user", "content": "Held-out item"}, {"role": "assistant", "content": "Wrong"}],
                    failure_tags=["fact_drop"],
                    split_origin="confirmatory",
                )
            ]
            with self.assertRaises(EpistemicError):
                feed_failures_to_epistemic_campaign(
                    ep, "trace-loop-test", conf_traces, out_tasks_jsonl=root / "bad.jsonl"
                )
            res_ret = feed_failures_to_epistemic_campaign(
                ep,
                "trace-loop-test",
                conf_traces,
                out_tasks_jsonl=root / "retired_tasks.jsonl",
                min_cluster_size=1,
                allow_confirmatory_retirement=True,
            )
            self.assertTrue(res_ret["confirmatory_split_retired"])
            self.assertIn("confirmatory", ep.get_campaign("trace-loop-test")["retired_splits"])

    # ---- Cross-lesson integration: model_goal Stage-3 TOML + EpistemicColabOrchestrator preflight ----
    def test_model_goal_stage3_and_colab_orchestrator_preflight(self) -> None:
        bp = {
            "domain": "writing_humanization",
            "hardware": {"bf16_supported": True},
            "selected_base_model": {"model_id": "Qwen/Qwen3.5-9B", "training_precision": "qlora_nf4"},
        }
        cfgs = render_stage3_prime_rl_and_nemo_configs(
            bp,
            "/ckpt/s2",
            "techtree/writing",
            algo="opd",
            opd_teacher_name="Qwen/Qwen3-32B",
            opd_teacher_base_url="http://localhost:8001/v1",
        )
        toml_txt = cfgs["prime_rl_grpo.toml"]
        self.assertIn('type = "ipo"', toml_txt)
        self.assertIn('pass_rate_scaled = true', toml_txt)
        self.assertIn('mamba_cache_dtype = "float32"', toml_txt)
        self.assertIn('image = 0', toml_txt)
        self.assertIn('type = "opd"', toml_txt)
        self.assertIn('Qwen/Qwen3-32B', toml_txt)

        # EpistemicColabOrchestrator MUST fail closed at 0 CU when composed_recipe violates parity!
        with tempfile.TemporaryDirectory() as td:
            ep = EpistemicBackend(Path(td), sync_elixir=False)
            ep.freeze_contract(
                EpistemicContract(
                    slug="preflight-gate-test",
                    track="writing_9b",
                    goal="Test preflight gate",
                    primary_metric="lc_win_rate",
                    direction="maximize",
                    promotion_bar=0.55,
                    shared_controls={"evaluator": "blind_judge_panel_v2", "baseline": "live_bf16_cadence9b"},
                    cu_budget=10.0,
                )
            )
            orch = EpistemicColabOrchestrator(ep)
            bad_recipe = {"model": {"name": "Qwen/Qwen3.5-9B"}, "meta": {"architecture": "hybrid_deltanet_vlm"}}
            with self.assertRaises(EpistemicError):
                orch.run_distant_wave(
                    "preflight-gate-test",
                    [{"mechanism_family": "a", "hypothesis": "h"}],
                    lambda s, t, c: {},
                    min_distinct_families=1,
                    pool_backend="local",
                    composed_recipe=bad_recipe,
                )


if __name__ == "__main__":
    unittest.main()

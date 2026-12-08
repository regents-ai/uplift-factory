"""End-to-end verification tests for Techtree + Uplift Factory's Goal-Driven Model Factory.

Covers:
  1. Hardware-aware base-model selection (Cadence-9B writing goal -> Qwen3.5-9B BF16 on G4/2xA6000,
     QLoRA on L4; Nemotron-3-Nano-4B / 30B-A3B for efficiency/agentic goals).
  2. Strict curation & hygiene firewall:
     - strips zero-width unicode (U+200B), email timestamps, Reddit quotes, em dashes, API keys
     - blocks synthetic targets & post-2022 targets when human_targets_only=True
     - decontaminates exact & 8-gram overlapping held-out eval rows (0% leakage)
     - raises FirewallViolationError if Pangram or GPTZero is used in curation/filtering
  3. Full Cadence-9B-grade 4-iteration autonomous campaign progression:
     - v1 (Stage 1 SFT): slop worsens & format regressions fail -> auto-escalates to Stage 2 DPO
     - v2 (DPO v1): leaks U+200B zero-width spaces -> auto-discards checkpoint & re-scrubs corpus
     - v3 (DPO v2 scrubbed): passes rewrites & slop but OOD write-from-scratch snaps back -> augments system prompts
     - v4 (DPO v4): clears all 7 simultaneous gates -> emits HF README + COGS-scrubbed Techtree manifest
  4. Coding/Agentic +50% eval / -50% token efficiency Pareto campaign generating
     Prime-RL + Verifiers/Harbor TOML, NeMo-RL YAML, and NVIDIA ModelOpt FP8 export scripts.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runners"))

from model_goal.campaign_loop import run_autonomous_campaign
from model_goal.curator import (
    FirewallViolationError,
    assert_eval_only_firewall,
    count_invisible_unicode,
    curate_corpus,
)
from model_goal.gates import evaluate_all_gates, query_held_out_detector, score_slop_index
from model_goal.planner import GoalSpec, plan_goal_blueprint


class TestGoalModelFactory(unittest.TestCase):
    def test_hardware_aware_planning_for_writing_and_efficiency(self) -> None:
        prose_bp = plan_goal_blueprint(
            GoalSpec(
                goal="Build a model better than Slashy Prose on SlopBench, Pangram, and GPTZero",
                hardware="G4",
                max_hours=24.0,
                max_usd=35.0,
                publish_hf_repo="sean-regents/cadence-techtree-9b",
            )
        )
        self.assertEqual(prose_bp["domain"], "writing_humanization")
        self.assertEqual(prose_bp["selected_base_model"]["model_id"], "Qwen/Qwen3.5-9B")
        self.assertEqual(prose_bp["selected_base_model"]["training_precision"], "bf16_lora")
        stage_names = [s["stage"] for s in prose_bp["stages"]]
        self.assertIn("curate_and_scrub", stage_names)
        self.assertIn("stage1_sft_style_shift", stage_names)
        self.assertIn("stage2_on_policy_contrastive_dpo", stage_names)
        self.assertIn("stage4_modelopt_optimize_and_export", stage_names)
        self.assertEqual(prose_bp["gate_contract"]["strict_held_out_detectors"], ["pangram", "gptzero"])

        # Smaller GPU automatically drops to QLoRA or 4B Nemotron cleanly.
        l4_bp = plan_goal_blueprint(
            GoalSpec(
                goal="Cut reasoning tokens by 50% while matching or beating baseline accuracy on Harbor",
                hardware="L4",
                objective="tokens_minus_50",
            )
        )
        self.assertEqual(l4_bp["domain"], "coding_agent")
        self.assertEqual(l4_bp["selected_base_model"]["model_id"], "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16")
        self.assertEqual(l4_bp["selected_base_model"]["training_precision"], "bf16_lora")

    def test_curator_scrubs_artifacts_blocks_leakage_and_enforces_detector_firewall(self) -> None:
        with self.assertRaises(FirewallViolationError):
            assert_eval_only_firewall(["nemo_dedup", "pangram_filter"], ["pangram", "gptzero"])

        with self.assertRaises(RuntimeError):
            query_held_out_detector("gptzero", ["hello world"], eval_only_context=False)

        held_out = [
            "The American Academy of Pediatrics recommends nine to 12 hours of sleep each night for adolescents."
        ]
        raw_rows = [
            {
                "id": "r1",
                "source": "shp_2021",
                "source_year": 2021,
                "task_type": "rewrite",
                "prompt": "Rewrite this visa note with sk-proj-secret1234567890",
                "target": "> Flying through US airspace is not a problem.\u200b It's Canada's transit visa rule — travelers from Peru need a visa in advance.\nSent: Tue, 14 May 2001 09:12:00 -0700",
            },
            {
                "id": "r2_synthetic_blocked",
                "source": "llm_2025",
                "source_year": 2021,
                "synthetic_target": True,
                "target": "This model-written essay should be rejected by human_targets_only.",
            },
            {
                "id": "r3_post_2022_blocked",
                "source": "web_2024",
                "source_year": 2024,
                "target": "Post-ChatGPT 2024 text must not enter the pre-2022 human writing corpus.",
            },
            {
                "id": "r4_contaminated_blocked",
                "source": "openwebtext",
                "source_year": 2019,
                "target": "The American Academy of Pediatrics recommends nine to 12 hours of sleep each night for adolescents in school.",
            },
        ]
        curated, audit = curate_corpus(
            raw_rows,
            held_out_texts=held_out,
            human_targets_only=True,
            max_source_year=2022,
        )
        self.assertEqual(audit["kept_rows"], 1)
        self.assertEqual(audit["dropped"]["synthetic_target_blocked"], 1)
        self.assertEqual(audit["dropped"]["post_cutoff_year_blocked"], 1)
        self.assertEqual(audit["dropped"]["held_out_overlap"], 1)
        self.assertEqual(audit["scrubbed"]["invisible_chars_removed"], 1)
        self.assertEqual(audit["scrubbed"]["secrets_redacted"], 1)
        self.assertEqual(audit["residual_invisible_chars"], 0)
        self.assertEqual(count_invisible_unicode(curated[0]["target"]), 0)
        self.assertIn("[REDACTED_SECRET]", curated[0]["prompt"])
        self.assertNotIn("Sent:", curated[0]["target"])

    def test_cadence_style_4_iteration_autopsy_campaign_and_cogs_free_publish(self) -> None:
        bp = plan_goal_blueprint(
            GoalSpec(
                goal="Build a model better than Prose on SlopBench, Pangram, and GPTZero",
                hardware="2xA6000",
                max_hours=24.0,
                max_usd=38.0,
                publish_hf_repo="sean-regents/cadence-techtree-9b",
            )
        )
        raw_corpus = [
            {
                "id": "c1",
                "source": "openwebtext",
                "source_year": 2019,
                "task_type": "essay",
                "prompt": "Write an op-ed paragraph on school start times using the AAP sleep figures.",
                "target": "The American Academy of Pediatrics recommends nine to 12 hours of sleep each night for students age 14 and younger. Moving start times to 8:45 am adds 15 minutes of sleep.",
            },
            {
                "id": "c2",
                "source": "enronsent",
                "source_year": 2001,
                "task_type": "email",
                "prompt": "Rewrite this draft about Canada transit visas for Peru passport holders.",
                "target": "Flying through US airspace is not a problem. Canada's transit visa rule is the catch. Peru is not exempt, so you need the visa before boarding.",
            },
        ]

        sloppy_text = (
            "In today's fast-paced landscape, getting through airspace isn't just a hurdle; it's a pivotal testament to "
            "navigating the complexities. Furthermore, it's worth noting that travelers must seamlessly delve into visa rules."
        )
        clean_text_1 = (
            "Flying through US airspace is not a problem. Canada's transit visa rule is the catch. "
            "Unlike the US, Canada requires travelers from Peru to get a transit visa before boarding. "
            "Apply ahead of time."
        )
        clean_text_2 = (
            "The American Academy of Pediatrics recommends nine to 12 hours of sleep for kids 14 and under. "
            "An 8:45 am bell gives students 15 more minutes in bed."
        )
        base_slop = score_slop_index([sloppy_text])["slop_index"]
        self.assertGreater(base_slop, 20.0)
        self.assertLess(score_slop_index([clean_text_1, clean_text_2])["slop_index"], 12.0)

        observed_stages: list[tuple[int, str, dict]] = []

        def fake_gpu_executor(iteration: int, stage: str, recipe_state: dict, _bp: dict) -> dict:
            observed_stages.append((iteration, stage, dict(recipe_state)))
            fact_pairs = [
                {"source": "Peru requires a Canada transit visa before boarding.", "output": clean_text_1, "required_facts": ["Peru", "Canada", "transit visa"]},
                {"source": "AAP recommends 9 to 12 hours; 8:45 am adds 15 minutes.", "output": clean_text_2, "required_facts": ["12 hours", "8:45 am", "15"]},
            ]
            if iteration == 1:
                # Stage 1 SFT alone: slop stays high and JSON format breaks (matches Cadence log!).
                return {
                    "checkpoint": "v1_sft",
                    "cost_usd": 3.5,
                    "on_policy_rejections": {"c1": sloppy_text, "c2": sloppy_text},
                    "artifacts": {
                        "outputs": [sloppy_text, sloppy_text],
                        "fact_pairs": fact_pairs,
                        "format_cases": [{"expect_json": True, "required_keys": ["ok"], "output": "not json"}],
                        "ood_outputs": [clean_text_2],
                    },
                }
            if iteration == 2:
                # DPO v1: leaks zero-width unicode U+200B -> must trigger discard_and_rescrub!
                return {
                    "checkpoint": "v2_dpo_leaky",
                    "cost_usd": 4.0,
                    "artifacts": {
                        "outputs": [clean_text_1 + "\u200b", clean_text_2],
                        "fact_pairs": fact_pairs,
                        "format_cases": [{"expect_json": True, "required_keys": ["ok"], "output": '{"ok": true}'}],
                        "ood_outputs": [clean_text_2],
                    },
                }
            if iteration == 3:
                # DPO v2 scrubbed: passes rewrite & unicode, but OOD snaps back to chatbot voice!
                return {
                    "checkpoint": "v3_dpo_scrubbed",
                    "cost_usd": 4.0,
                    "artifacts": {
                        "outputs": [clean_text_1, clean_text_2],
                        "fact_pairs": fact_pairs,
                        "format_cases": [{"expect_json": True, "required_keys": ["ok"], "output": '{"ok": true}'}],
                        "ood_outputs": ["Certainly! Here is a helpful essay about school start times."],
                    },
                }
            # v4: clears ALL simultaneous gates including held-out Pangram/GPTZero + blind pairwise win!
            return {
                "checkpoint": "v4_cadence_pass",
                "cost_usd": 4.2,
                "artifacts": {
                    "outputs": [clean_text_1, clean_text_2],
                    "fact_pairs": fact_pairs,
                    "format_cases": [{"expect_json": True, "required_keys": ["ok"], "output": '{"ok": true}'}],
                    "ood_outputs": [clean_text_2],
                    "blind_pairwise_win_rate": 0.533,
                    "held_out_detector_results": {
                        "pangram": {"status": "evaluated", "human_rate": 29 / 30},
                        "gptzero": {"status": "evaluated", "human_rate": 28 / 30},
                    },
                },
            }

        with tempfile.TemporaryDirectory(prefix="uf-goal-model-") as tmp:
            work_dir = Path(tmp)
            state = run_autonomous_campaign(
                bp,
                work_dir,
                raw_corpus,
                baseline_metrics={"slop_index": base_slop},
                executor=fake_gpu_executor,
            )
            self.assertEqual(state["status"], "passed")
            self.assertEqual(state["iterations_completed"], 4)
            self.assertEqual(state["winner"]["checkpoint"], "v4_cadence_pass")
            # Verify failure-autopsy routing progression.
            self.assertEqual(observed_stages[0][1], "stage1_sft")
            self.assertEqual(observed_stages[1][1], "stage2_on_policy_contrastive_dpo")
            self.assertTrue(observed_stages[2][2].get("strict_unicode_scrub"))
            self.assertTrue(observed_stages[3][2].get("include_system_prompts"))
            # Verify Stage 1-4 executable artifacts were materialized.
            for key in ("stage1_sft", "stage2_dpo", "prime_rl_grpo.toml", "nemo_rl_grpo.yaml", "modelopt_export.py"):
                self.assertTrue(Path(state["stage_files"][key]).is_file(), f"missing {key}")
            # Verify DPO dataset was built from on-policy rejections.
            self.assertTrue((work_dir / "data" / "dpo_train.jsonl").is_file())
            # Verify published Techtree manifest has zero internal COGS keys.
            manifest = json.loads(Path(state["published"]["techtree_manifest"]).read_text(encoding="utf-8"))
            raw_manifest = json.dumps(manifest)
            for forbidden in ("cost_usd", "spent_usd", "est_usd_per_hour", "max_usd"):
                self.assertNotIn(forbidden, raw_manifest)
            readme = Path(state["published"]["model_card"]).read_text(encoding="utf-8")
            self.assertIn("Qwen/Qwen3.5-9B", readme)
            self.assertIn("v4_cadence_pass", readme)

    def test_efficiency_pareto_gate_plus_50_eval_or_minus_50_tokens(self) -> None:
        bp = plan_goal_blueprint(
            GoalSpec(
                goal="Beat Nemotron-3-Nano-4B by >=50% on Harbor eval or cut tokens by >=50%",
                domain="coding_agent",
                objective="pareto_10x",
                hardware="L4",
            )
        )
        # Case A: -54% fewer tokens at higher accuracy -> PASS!
        score_tok = evaluate_all_gates(
            bp,
            {
                "outputs": ["Patched token.py with secrets.token_urlsafe and verified pytest passes."],
                "primary_eval_score": 0.72,
                "mean_completion_tokens": 230.0,
            },
            baseline_metrics={"primary_eval_score": 0.68, "mean_completion_tokens": 500.0},
        )
        self.assertTrue(score_tok["all_passed"])
        self.assertGreaterEqual(score_tok["metrics"]["token_reduction_pct"], 50.0)

        # Case B: -54% fewer tokens BUT accuracy regressed -> FAIL!
        score_reg = evaluate_all_gates(
            bp,
            {
                "outputs": ["Done."],
                "primary_eval_score": 0.50,
                "mean_completion_tokens": 230.0,
            },
            baseline_metrics={"primary_eval_score": 0.68, "mean_completion_tokens": 500.0},
        )
        self.assertFalse(score_reg["all_passed"])
        self.assertIn("pareto_lift_or_token_efficiency", score_reg["failed_gates"])


if __name__ == "__main__":
    unittest.main()

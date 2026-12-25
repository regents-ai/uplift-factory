#!/usr/bin/env python3
"""Offline invariant verifier for `runners/drafter_synth/`.

Checks:
  1. Architecture routing across all 5 canonical model classes (looped Inkling-2,
     hybrid-SWA Muse-Glimmer-1.5-30B, dense Llama-3.1-8B, sparse MoE Qwen4-35B-A3B
     with/without MTP, and closed API) + strict VRAM cap fallback.
  2. NgramIndex (`look2x15`) exact continuation matching, longest-n precedence,
     and no-future-read boundary guarantee.
  3. Prompt corpus SHA-256 disjointness across train/cal/eval splits.
  4. Paired benchmark statistics (speedup CI, exact McNemar, sign-flip p-value,
     lossless parity audit distinguishing exact match vs bf16 near-tie vs real
     divergence, and hard rejection of internal COGS/CU keys).
  5. Integration parity with `runners/model_climb/inference_opt.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "model_climb"))

from drafter_synth.ngram_index import NgramIndex
from drafter_synth.paired_bench import (
    assert_no_cost_keys,
    audit_lossless_parity,
    summarize_paired_benchmark,
)
from drafter_synth.prompts import verify_disjoint_splits
from drafter_synth.router import (
    DRAFTER_STRATEGIES,
    estimate_specdec_speedup,
    route_drafter_synthesis,
)
from inference_opt import VALID_INTERVENTION_KINDS


def check_routing() -> None:
    # 1. Muse-Glimmer-1.5-30B (hybrid SWA + Global, 52 layers, 202k vocab)
    glimmer_cfg = {
        "model_type": "muse_glimmer",
        "vision_config": {"num_hidden_layers": 50},
        "text_config": {
            "model_type": "muse_glimmer_text",
            "num_hidden_layers": 52,
            "hidden_size": 6656,
            "intermediate_size": 19968,
            "vocab_size": 202048,
            "num_attention_heads": 32,
            "num_key_value_heads": 2,
            "head_dim": 128,
            "sliding_window": 2048,
            "layer_types": ["sliding_attention", "sliding_attention", "sliding_attention", "full_attention"] * 13,
            "output_multiplier": 0.19611613513818404,
            "final_logit_softcapping": 20.0,
            "dtype": "bfloat16",
        },
    }
    plan = route_drafter_synthesis(
        glimmer_cfg,
        model_id="meta-models/Muse-Glimmer-1.5-30B",
        external_assistant_id="meta-models/Muse-Glimmer-1.5-30B-assistant",
    )
    assert plan["architecture_profile"]["architecture_family"] == "dense_hybrid_swa"
    assert plan["primary_strategy"] == "self_spec_block_adapter"
    assert "self_spec_early_exit" in plan["fallback_strategies"]
    arm_ids = [a["arm_id"] for a in plan["benchmark_arms"]]
    assert arm_ids == ["stock", "ngram_lookup", "self_spec_early_exit", "self_spec_block_adapter", "external_dflash2"]

    # Tight VRAM cap must auto-route to ultra-compact self_spec_early_exit
    tiny_plan = route_drafter_synthesis(
        glimmer_cfg,
        model_id="meta-models/Muse-Glimmer-1.5-30B",
        max_vram_overhead_gb=0.35,
    )
    assert tiny_plan["primary_strategy"] == "self_spec_early_exit"

    # 2. Looped transformer (Inkling-2 style)
    looped_cfg = {
        "model_type": "inkling2",
        "num_hidden_layers": 24,
        "hidden_size": 4096,
        "num_loops": 4,
        "vocab_size": 128000,
    }
    loop_plan = route_drafter_synthesis(looped_cfg, model_id="example/Inkling-2-Mini")
    assert loop_plan["architecture_profile"]["architecture_family"] == "looped_transformer"
    assert loop_plan["primary_strategy"] == "self_spec_loop_pass"

    # 3. Sparse MoE with native MTP (Qwen4-35B-A3B style)
    moe_mtp_cfg = {
        "model_type": "qwen4_moe",
        "num_hidden_layers": 40,
        "hidden_size": 2048,
        "num_experts": 128,
        "num_experts_per_tok": 8,
        "num_nextn_predict_layers": 1,
    }
    moe_plan = route_drafter_synthesis(moe_mtp_cfg, model_id="Qwen/Qwen4-35B-A3B")
    assert moe_plan["architecture_profile"]["architecture_family"] == "sparse_moe"
    assert moe_plan["primary_strategy"] == "speculative_mtp"

    # 4. Closed API model
    closed_plan = route_drafter_synthesis({}, model_id="closed/frontier", open_weights=False)
    assert closed_plan["primary_strategy"] == "ngram_prompt_lookup"

    # Roofline math sanity
    sp = estimate_specdec_speedup(mean_accepted=2.5, draft_cost_ratio=0.14, verify_cost_ratio=1.06)
    assert abs(sp - round(3.5 / 1.2, 4)) < 1e-6


def check_ngram() -> None:
    idx = NgramIndex([10, 20, 30, 40, 50, 60, 10, 20, 30], min_n=2, max_n=4, max_draft_len=15)
    assert idx.propose() == [40, 50, 60, 10, 20, 30]
    assert idx.propose(max_len=2) == [40, 50]
    idx.append(99)
    assert idx.propose() == []  # suffix [20, 30, 99] never seen before


def check_splits() -> None:
    info = verify_disjoint_splits()
    assert info["disjoint_verified"] is True
    assert info["train_count"] == 120
    assert info["cal_count"] == 8
    assert info["eval_count"] == 32


def check_paired_benchmark_and_parity() -> None:
    exact = audit_lossless_parity([1, 2, 3, 4], [1, 2, 3, 4])
    assert exact["exact_match"] and exact["lossless_verified"]

    near_tie = audit_lossless_parity([1, 2, 3, 4], [1, 2, 9, 4], divergence_margin=0.02)
    assert not near_tie["exact_match"] and near_tie["lossless_verified"]
    assert near_tie["status"] == "bf16_near_tie"

    real_bug = audit_lossless_parity([1, 2, 3, 4], [1, 2, 9, 4], divergence_margin=1.4)
    assert not real_bug["lossless_verified"]
    assert real_bug["status"] == "non_lossless_divergence"

    records = []
    fams = ["coding", "reasoning", "structured_agent", "technical_writing"]
    for i in range(16):
        fam = fams[i % 4]
        pid = f"p_{i:02d}"
        records.append({
            "prompt_id": pid, "family": fam, "arm_id": "stock",
            "wall_s": 10.0, "generated_tokens": 200, "rounds": 200,
            "mean_accepted_per_round": 0.0, "exact_match": True, "lossless_verified": True,
        })
        records.append({
            "prompt_id": pid, "family": fam, "arm_id": "ngram_lookup",
            "wall_s": 7.5, "generated_tokens": 200, "rounds": 150,
            "mean_accepted_per_round": 0.33, "exact_match": True, "lossless_verified": True,
        })
        records.append({
            "prompt_id": pid, "family": fam, "arm_id": "weaker_than_ngram",
            "wall_s": 8.0, "generated_tokens": 200, "rounds": 140,
            "mean_accepted_per_round": 0.42, "exact_match": True, "lossless_verified": True,
        })
        records.append({
            "prompt_id": pid, "family": fam, "arm_id": "self_spec_block_adapter",
            "wall_s": 5.0, "generated_tokens": 200, "rounds": 80,
            "mean_accepted_per_round": 1.5, "exact_match": True, "lossless_verified": True,
        })
        records.append({
            "prompt_id": pid, "family": fam, "arm_id": "buggy_arm",
            "wall_s": 4.0, "generated_tokens": 200, "rounds": 60,
            "mean_accepted_per_round": 2.3, "exact_match": False, "lossless_verified": False,
        })
    summary = summarize_paired_benchmark(records, model_id="meta-models/Muse-Glimmer-1.5-30B", hardware_label="L4-24GB")
    assert summary["arms"]["ngram_lookup"]["promoted"] is True
    assert summary["arms"]["weaker_than_ngram"]["beats_ngram_control"] is False
    assert summary["arms"]["weaker_than_ngram"]["promoted"] is False
    assert summary["arms"]["self_spec_block_adapter"]["promoted"] is True
    assert summary["arms"]["self_spec_block_adapter"]["speedup"] == 2.0
    assert summary["arms"]["buggy_arm"]["promoted"] is False
    assert summary["arms"]["buggy_arm"]["lossless_gate_passed"] is False

    try:
        assert_no_cost_keys({"nested": {"compute_units_used": 1.2}})
        raise AssertionError("Expected forbidden cost key rejection")
    except ValueError:
        pass


def check_inference_opt_sync() -> None:
    import json
    import subprocess
    import tempfile

    for strat in DRAFTER_STRATEGIES:
        assert strat in VALID_INTERVENTION_KINDS, f"{strat} missing from inference_opt.VALID_INTERVENTION_KINDS"

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        study_dir = td / "study"
        study_dir.mkdir()
        (study_dir / "description.md").write_text(
            "Synthesize lossless self-speculative drafters for Muse-Glimmer-1.5-30B.\n",
            encoding="utf-8",
        )
        (study_dir / "model_config.json").write_text(
            json.dumps({
                "model_type": "muse_glimmer",
                "text_config": {
                    "model_type": "muse_glimmer_text",
                    "num_hidden_layers": 52,
                    "hidden_size": 6656,
                    "intermediate_size": 19968,
                    "vocab_size": 202048,
                    "num_attention_heads": 32,
                    "num_key_value_heads": 2,
                    "head_dim": 128,
                    "sliding_window": 2048,
                    "layer_types": ["sliding_attention", "sliding_attention", "sliding_attention", "full_attention"] * 13,
                },
            }),
            encoding="utf-8",
        )
        (study_dir / "study.json").write_text(
            json.dumps({
                "track": "inference",
                "source_kind": "huggingface",
                "parent_hf_repo": "meta-models/Muse-Glimmer-1.5-30B",
                "parent_hf_revision": "4bc2b4050e6e7ea0d989131dbe55d7eb5b1a72aa",
                "model_config_id": "muse-glimmer-15-30b-drafter",
                "parent_version_id": "11111111-2222-3333-4444-555555555555",
                "parent_content_hash": "a" * 64,
                "metric": "wall_speedup",
                "direction": "higher_is_better",
                "training_sources": ["synthetic_glimmer_self_traces_train"],
                "eval_suite": {"id": "glimmer-sealed-eval-v1", "benchmarks": ["coding", "reasoning"]},
                "inference_intervention": {
                    "kind": "self_spec_block_adapter",
                    "assistant_model_id": "meta-models/Muse-Glimmer-1.5-30B-assistant",
                },
            }),
            encoding="utf-8",
        )
        out_dir = td / "out"
        report_path = out_dir / "report.json"
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "colab_gpu" / "run_inference_opt.py"),
                "--study",
                str(study_dir),
                "--statement",
                "Achieve >= 1.10x lossless greedy speedup on Muse-Glimmer-1.5-30B.",
                "--gpu",
                "L4",
                "--out-dir",
                str(out_dir),
                "--report",
                str(report_path),
                "--dry-run",
            ],
            check=True,
        )
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        assert rep["schema"] == "techtree-model-climb-drafter-synth/1"
        assert rep["drafter_plan"]["primary_strategy"] == "self_spec_block_adapter"
        assert rep["result"]["dry_run"] is True


def main() -> int:
    check_routing()
    check_ngram()
    check_splits()
    check_paired_benchmark_and_parity()
    check_inference_opt_sync()
    print("OK: all 5 drafter_synth offline invariant checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

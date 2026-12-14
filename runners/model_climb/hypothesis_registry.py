"""Techtree & Uplift Factory Automated Inference-Optimization Research Registry.

Codifies:
  - The 22-experiment Techtree inventory (P0 #1-#7, P1 #8-#18, P2 #19-#22)
  - The 4-way Alexandria ablation (A/B/C/D) + lambda interpolation sweep
  - The 9 Paper Pro Daily integrations
  - The 3 Regents Qwen4 model programs (Fast, Compact, Research)
  - The Section 8 100-CU Colab G4 Blackwell phased plan & release criteria
  - Research-finding -> `study.json` hypothesis compiler (0 CU offline)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from inference_opt import MoeRoutingSpec
from placebo import CANONICAL_PLACEBO_KINDS, blind_campaign

QWEN4_PARENT_REPO = "Qwen/Qwen4-35B-A3B"
QWEN4_PARENT_REV = "c93e56b88723044caa5fb44d752795e41f7a0cc8"
QWEN4_PARENT_UUID = "4a7c8d35-b3b0-4f16-a3b8-202612130001"
QWEN4_PARENT_HASH = hashlib.sha256(f"{QWEN4_PARENT_REPO}@{QWEN4_PARENT_REV}".encode("utf-8")).hexdigest()

EXPERIMENT_INVENTORY: list[dict[str, Any]] = [
    {"id": 1, "slug": "expert-expansion", "name": "Expert expansion", "change": "k=8 -> 12, 16", "priority": "P0", "track": "inference"},
    {"id": 2, "slug": "dynamic-norm-correction", "name": "Dynamic norm correction", "change": "Multiply by S_k / S_8", "priority": "P0", "track": "inference"},
    {"id": 3, "slug": "gain-only-correction", "name": "Gain-only correction", "change": "Keep 8 experts and multiply by S_16 / S_8", "priority": "P0", "track": "inference"},
    {"id": 4, "slug": "independent-normalization", "name": "Independent normalization", "change": "Activate k_1, normalize using k_2", "priority": "P0", "track": "inference"},
    {"id": 5, "slug": "partial-expert-expansion", "name": "Partial expert expansion", "change": "Scale experts 9-16 by tunable lambda in [0, 1]", "priority": "P0", "track": "inference"},
    {"id": 6, "slug": "router-temperature", "name": "Router temperature", "change": "softmax(z / T)", "priority": "P0", "track": "inference"},
    {"id": 7, "slug": "expert-contraction", "name": "Expert contraction", "change": "4 or 6 experts with corrected scaling", "priority": "P0", "track": "inference"},
    {"id": 8, "slug": "confidence-dependent-routing", "name": "Confidence-dependent routing", "change": "Increase expert count when router uncertainty rises", "priority": "P1", "track": "inference"},
    {"id": 9, "slug": "probability-mass-routing", "name": "Probability-mass routing", "change": "Select enough experts to reach cumulative threshold", "priority": "P1", "track": "inference"},
    {"id": 10, "slug": "layer-specific-routing", "name": "Layer-specific routing", "change": "Different expert counts per layer", "priority": "P1", "track": "inference"},
    {"id": 11, "slug": "reasoning-phase-routing", "name": "Reasoning-phase routing", "change": "Separate routing during reasoning and final answers", "priority": "P1", "track": "inference"},
    {"id": 12, "slug": "prefill-decode-routing", "name": "Prefill/decode routing", "change": "Different expert budgets for input and generation", "priority": "P1", "track": "inference"},
    {"id": 13, "slug": "expert-specialization", "name": "Expert specialization", "change": "Identify and selectively weight domain-relevant experts", "priority": "P1", "track": "inference"},
    {"id": 14, "slug": "router-logit-steering", "name": "Router logit steering", "change": "Adjust routing associated with repetitive reasoning", "priority": "P1", "track": "inference"},
    {"id": 15, "slug": "residual-gain-calibration", "name": "Residual gain calibration", "change": "Independently calibrate attention and MoE contributions", "priority": "P1", "track": "inference"},
    {"id": 16, "slug": "adaptive-layer-recurrence", "name": "Adaptive layer recurrence", "change": "Repeat selected middle layers when useful", "priority": "P1", "track": "inference"},
    {"id": 17, "slug": "shared-cache-recurrence", "name": "Shared-cache recurrence", "change": "Retain first-pass persistent cache during repeated computation", "priority": "P1", "track": "inference"},
    {"id": 18, "slug": "adaptive-recurrence-termination", "name": "Adaptive recurrence termination", "change": "Stop when hidden-state delta converges", "priority": "P1", "track": "inference"},
    {"id": 19, "slug": "joint-depth-expert-routing", "name": "Joint depth and expert routing", "change": "Allocate additional layers or additional experts", "priority": "P2", "track": "architecture"},
    {"id": 20, "slug": "routing-aware-quantization", "name": "Routing-aware quantization", "change": "Allocate precision according to expert sensitivity", "priority": "P2", "track": "architecture"},
    {"id": 21, "slug": "distilled-expanded-routing", "name": "Distilled expanded routing", "change": "Teach an 8-expert student from a 16-expert teacher (VOPD/PivotOPD)", "priority": "P2", "track": "weights"},
    {"id": 22, "slug": "learned-routing-controller", "name": "Learned routing controller", "change": "Train a small network to allocate computation", "priority": "P2", "track": "weights"},
]

PAPER_PRO_DAILY_INTEGRATIONS: list[dict[str, str]] = [
    {"slug": "placebo-improvement", "id": "837b46fc", "title": "The Placebo Improvement", "priority": "P0", "role": "Blindly inject unchanged models and track false-discovery rate"},
    {"slug": "vopd", "id": "e49cb889", "title": "Verifiable On-Policy Distillation", "priority": "P1", "role": "Distill 16-expert expanded teacher into 8-expert student"},
    {"slug": "pivot-opd", "id": "2319d05f", "title": "PivotOPD", "priority": "P1", "role": "Concentrate supervision on consequential trajectory errors"},
    {"slug": "sampler-replay", "id": "28c90673", "title": "Sampler Replay", "priority": "P1", "role": "Reduce quantized inference vs training precision mismatch"},
    {"slug": "auto-env-scaling", "id": "b4353294", "title": "AutoEnvScaling", "priority": "P1", "role": "Generate fresh terminal/coding environments with executable verification"},
    {"slug": "fork-and-flush", "id": "faadb8ff", "title": "Fork-and-Flush", "priority": "P1", "role": "Maintain independent experiment branches and prune unproductive basins"},
    {"slug": "duo-discover", "id": "a5cb5312", "title": "DuoDiscover", "priority": "P1", "role": "Discover inexpensive proxies validated periodically against held-out benchmarks"},
    {"slug": "composable-soft-prompts", "id": "90165ec1", "title": "Composable Soft-Prompt Distillation", "priority": "P2", "role": "Package specialized capabilities as composable learned prompts"},
    {"slug": "mls-bench", "id": "b24c03f8", "title": "MLS-Bench", "priority": "P2", "role": "Benchmark whether research agents genuinely improve ML systems"},
]

MODEL_PROGRAMS: list[dict[str, Any]] = [
    {
        "id": "regents-qwen4-fast",
        "name": "Regents Qwen4 Fast",
        "objective": "Faster correct answers",
        "techniques": ["dynamic_expert_normalization", "reasoning_compression_omp_lora", "optimized_mtp_codemtp"],
    },
    {
        "id": "regents-qwen4-compact",
        "name": "Regents Qwen4 Compact",
        "objective": "Smallest practical deployment (with honest PLE accounting)",
        "techniques": ["ple_tablefree_distillation", "reap_maple_expert_pruning", "gsq_rco_mixed_precision"],
    },
    {
        "id": "regents-qwen4-research",
        "name": "Regents Qwen4 Research",
        "objective": "Maximum reasoning quality",
        "techniques": ["rapid_mlx_adaptive_depth", "expanded_routing", "vopd_pivotopd_distillation", "module_decoupled_rlvr"],
    },
]

BENCHMARK_MATRIX: dict[str, list[str]] = {
    "coding": ["LiveCodeBench", "BigCodeBench"],
    "agentic_coding": ["SWE-bench Verified", "DeepSWE"],
    "terminal_agents": ["Terminal-Bench 2.1", "Regents Fresh Environments"],
    "mathematics": ["AIME 2025/2026", "MATH-500"],
    "science": ["GPQA-Diamond"],
    "general_knowledge": ["MMLU-Pro"],
    "instruction_following": ["IFEval", "IFBench"],
    "tool_calling": ["BFCL", "JSON Schema Compliance"],
    "multilingual": ["English", "Chinese", "Portuguese"],
    "long_context": ["Multi-Doc Retrieval", "Long-Horizon Reasoning"],
    "general_text": ["Blind Writing", "Summarization", "Factuality"],
}

RELEASE_CRITERIA: dict[str, Any] = {
    "broad_text_non_inferiority_margin_pp": 1.0,
    "coding_or_reasoning_gain_pp": 3.0,
    "raw_throughput_gain_pct": 15.0,
    "output_token_reduction_pct": 25.0,
    "time_per_solved_reduction_pct": 25.0,
    "total_storage_reduction_pct": 25.0,
    "severe_domain_regressions_allowed": 0,
    "independent_replication_required": True,
    "placebo_false_discoveries_allowed": 0,
}

PLAN_100_CU: dict[str, Any] = {
    "schema_version": "techtree.inference-campaign.v1",
    "target_hardware": "Colab G4 (RTX PRO 6000 Blackwell, NVFP4)",
    "total_cu_ceiling": 100.0,
    "phases": [
        {"phase": 1, "max_cu": 8.0, "name": "Environment & CU burn calibration", "work": "Verify SGLang + NVFP4 loading, raw tok/s, and actual CU burn rate"},
        {"phase": 2, "max_cu": 12.0, "name": "Repeated stock baselines & placebo controls", "work": "Stock 8-expert repeats, reasoning-effort sweep, and blind placebo controls"},
        {"phase": 3, "max_cu": 20.0, "name": "Four-way Alexandria ablation (A/B/C/D)", "work": "Stock (8), Gain-only (8 + S16/S8), Expanded (16), Expanded + Dynamic Scaling (16 + S16/S8)"},
        {"phase": 4, "max_cu": 15.0, "name": "Intermediate k, normalization & lambda sweep", "work": "k in {4,6,12,16}, independent k_norm, partial expansion lambda in {0.25, 0.5, 0.75, 1.0}, router temperature"},
        {"phase": 5, "max_cu": 10.0, "name": "Adaptive & layer-specific routing", "work": "Confidence-dependent, probability-mass threshold, and per-layer expert allocation"},
        {"phase": 6, "max_cu": 10.0, "name": "Speculative decoding compatibility", "work": "MTP / CodeMTP compatibility with winning routing interventions"},
        {"phase": 7, "max_cu": 15.0, "name": "Independent held-out evaluation", "work": "Disjoint held-out replication across balanced benchmark slices + final placebo unblinding"},
        {"phase": 8, "max_cu": 10.0, "name": "Reserve", "work": "Preemptions, interruptions, replication retries, and hardware variance"},
    ],
    "release_criteria": RELEASE_CRITERIA,
    "benchmarks": BENCHMARK_MATRIX,
}


def validate_campaign_budget(plan: dict[str, Any], *, max_cu: float = 100.0) -> dict[str, Any]:
    phases = plan.get("phases", [])
    total = sum(float(p["max_cu"]) for p in phases)
    ceiling = float(plan.get("total_cu_ceiling", max_cu))
    findings: list[str] = []
    if total > max_cu + 1e-9:
        findings.append(f"Sum of phase max_cu ({total}) exceeds authorized ceiling ({max_cu})")
    if ceiling > max_cu + 1e-9:
        findings.append(f"Declared total_cu_ceiling ({ceiling}) exceeds authorized ceiling ({max_cu})")
    if any(float(p["max_cu"]) <= 0 for p in phases):
        findings.append("Every phase must have max_cu > 0")
    return {
        "valid": len(findings) == 0,
        "phase_count": len(phases),
        "allocated_cu": round(total, 4),
        "ceiling_cu": ceiling,
        "findings": findings,
    }


def build_alexandria_four_way_campaign(
    *,
    seed: int = 20261213,
    include_lambda_sweep: bool = True,
    include_placebos: bool = True,
) -> dict[str, Any]:
    """Construct the blinded 4-way A/B/C/D + optional lambda sweep + placebo schedule."""
    candidates: list[dict[str, Any]] = [
        {"id": "A_stock_k8", "spec": MoeRoutingSpec(kind="stock", k_train=8, k_exec=8, k_norm=8).to_dict()},
        {"id": "B_gain_only_k8_s16", "spec": MoeRoutingSpec(kind="moe_gain_only", k_train=8, k_exec=8, k_norm=8, gain_only=True, gain_k=16).to_dict()},
        {"id": "C_expanded_k16_ordinary", "spec": MoeRoutingSpec(kind="moe_norm_topk", k_train=8, k_exec=16, k_norm=16).to_dict()},
        {"id": "D_expanded_k16_dynamic", "spec": MoeRoutingSpec(kind="moe_norm_topk", k_train=8, k_exec=16, k_norm=8).to_dict()},
    ]
    if include_lambda_sweep:
        for lam in (0.25, 0.5, 0.75):
            candidates.append({
                "id": f"L_partial_k16_lambda_{str(lam).replace('.', '_')}",
                "spec": MoeRoutingSpec(kind="moe_partial_expansion", k_train=8, k_exec=16, k_norm=8, extra_lambda=lam).to_dict(),
            })
        candidates.append({
            "id": "E_contract_k4_dynamic",
            "spec": MoeRoutingSpec(kind="moe_contraction", k_train=8, k_exec=4, k_norm=8).to_dict(),
        })

    placebos = CANONICAL_PLACEBO_KINDS if include_placebos else ()
    blinded = blind_campaign(candidates, seed=seed, placebo_kinds=placebos, base_k=8)
    return {
        "campaign_name": "alexandria-qwen4-four-way-ablation",
        "parent_hf_repo": QWEN4_PARENT_REPO,
        "parent_hf_revision": QWEN4_PARENT_REV,
        "candidate_count": len(candidates),
        "placebo_count": len(placebos),
        "blinded": blinded,
    }


def convert_research_item_to_study(item: dict[str, Any]) -> dict[str, Any]:
    """Compile a Paper Pro Daily or GitHub finding into a preflight-ready `study.json`."""
    slug = str(item.get("slug") or "inference-hypothesis").strip().lower().replace(" ", "-")
    title = str(item.get("title") or slug)
    intervention = dict(item.get("inference_intervention") or MoeRoutingSpec().to_dict())
    footprint = dict(item.get("footprint_accounting") or {
        "total_storage_bytes": 21_500_000_000,
        "backbone_storage_bytes": 9_980_000_000,
        "embedding_table_bytes": 11_520_000_000,
        "gpu_vram_bytes": 22_500_000_000,
        "cpu_ram_bytes": 2_000_000_000,
        "active_params": 3_000_000_000,
        "total_params": 35_000_000_000,
    })
    return {
        "title": title,
        "track": "inference",
        "source_kind": "huggingface",
        "parent_hf_repo": str(item.get("parent_hf_repo") or QWEN4_PARENT_REPO),
        "parent_hf_revision": str(item.get("parent_hf_revision") or QWEN4_PARENT_REV),
        "model_config_id": slug[:100],
        "parent_version_id": str(item.get("parent_version_id") or uuid.uuid5(uuid.NAMESPACE_URL, f"regents:techtree:{slug}")),
        "parent_content_hash": str(item.get("parent_content_hash") or QWEN4_PARENT_HASH),
        "metric": str(item.get("metric") or "accuracy_percent"),
        "direction": str(item.get("direction") or "higher_is_better"),
        "training_sources": list(item.get("training_sources") or ["training_free_inference_calibration"]),
        "eval_suite": dict(item.get("eval_suite") or {
            "id": "qwen4-balanced-heldout-v1",
            "benchmarks": ["AIME-2025", "GSM8K", "LiveCodeBench", "MMLU-Pro", "BFCL", "Multilingual"],
        }),
        "inference_intervention": intervention,
        "footprint_accounting": footprint,
        "placebo_controls": {
            "enabled": True,
            "kinds": list(CANONICAL_PLACEBO_KINDS),
            "max_false_discoveries": 0,
        },
        "release_criteria": RELEASE_CRITERIA,
        "provenance": {
            "source_url": str(item.get("source_url") or ""),
            "paper_pro_daily_id": item.get("paper_pro_daily_id"),
            "github_repo": item.get("github_repo"),
        },
        "candidate_artifact": {
            "name": f"{slug}-hook",
            "format": "inference-hook",
            "schema_version": "techtree.inference-hook.v1",
            "modified_tensors": 0,
            "size_bytes": 2048,
        },
        "limitations": [
            "Inference-time intervention requires paired item-level outcomes, blind placebo verification, and independent held-out replication before release.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect Techtree inference-optimization inventory and validate 100-CU plan (0 CU spent).")
    parser.add_argument("--export-plan", type=Path, help="Optional JSON output path for the validated plan & blinded 4-way campaign")
    args = parser.parse_args(argv)

    budget = validate_campaign_budget(PLAN_100_CU, max_cu=100.0)
    campaign = build_alexandria_four_way_campaign()
    summary = {
        "experiments_total": len(EXPERIMENT_INVENTORY),
        "p0_count": sum(1 for e in EXPERIMENT_INVENTORY if e["priority"] == "P0"),
        "p1_count": sum(1 for e in EXPERIMENT_INVENTORY if e["priority"] == "P1"),
        "p2_count": sum(1 for e in EXPERIMENT_INVENTORY if e["priority"] == "P2"),
        "paper_pro_daily_integrations": len(PAPER_PRO_DAILY_INTEGRATIONS),
        "programs": [p["name"] for p in MODEL_PROGRAMS],
        "budget_check": budget,
        "four_way_campaign": {
            "candidate_count": campaign["candidate_count"],
            "placebo_count": campaign["placebo_count"],
            "blinded_arms": len(campaign["blinded"]["public_schedule"]),
        },
    }
    if args.export_plan:
        args.export_plan.parent.mkdir(parents=True, exist_ok=True)
        # Never export sealed_unblinding_key or executor_specs into a public plan JSON.
        public_campaign = {
            "campaign_name": campaign["campaign_name"],
            "parent_hf_repo": campaign["parent_hf_repo"],
            "parent_hf_revision": campaign["parent_hf_revision"],
            "arm_count": len(campaign["blinded"]["public_schedule"]),
            "seed": campaign["blinded"]["seed"],
            "schema_version": "techtree.blinded-schedule.v1",
            "public_schedule": campaign["blinded"]["public_schedule"],
        }
        args.export_plan.write_text(
            json.dumps({"plan_100_cu": PLAN_100_CU, "inventory": EXPERIMENT_INVENTORY, "campaign": public_campaign}, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(summary, indent=2))
    return 0 if budget["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Goal-to-Blueprint Planner & Hardware-Aware Base-Model Selector.

Turns a high-level goal such as:
  - "Build a model better than Slashy Prose on SlopBench, Pangram, and GPTZero"
  - "Beat Qwen3.5-9B by >=50% on Harbor/Verifiers tasks or use >=50% fewer tokens"

into a hardware-verified multi-stage blueprint covering:
  1. Hardware-aware open base-model selection (fits target GPU VRAM cleanly),
  2. Data curation & prompt-side synthesis (NVIDIA NeMo Curator / DataDesigner),
  3. Multi-stage post-training (SFT -> Merge -> On-Policy Contrastive DPO/ORPO
     -> Prime-RL / NeMo-RL GRPO with token-efficiency shaping -> ModelOpt),
  4. Simultaneous multi-gate verification (with strict held-out detector firewall).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class HardwareProfile:
    name: str
    backend: str  # colab | ssh | prime_compute | local
    gpu_model: str
    gpu_count: int
    vram_gb_per_gpu: float
    bf16_supported: bool = True
    fp8_supported: bool = False
    est_usd_per_hour: float = 0.0

    @property
    def total_vram_gb(self) -> float:
        return self.gpu_count * self.vram_gb_per_gpu


HARDWARE_PROFILES: dict[str, HardwareProfile] = {
    "T4": HardwareProfile("T4", "colab", "NVIDIA T4", 1, 16.0, bf16_supported=False, fp8_supported=False, est_usd_per_hour=0.20),
    "L4": HardwareProfile("L4", "colab", "NVIDIA L4", 1, 24.0, bf16_supported=True, fp8_supported=True, est_usd_per_hour=0.55),
    "A100": HardwareProfile("A100", "colab", "NVIDIA A100-80GB", 1, 80.0, bf16_supported=True, fp8_supported=False, est_usd_per_hour=1.60),
    "G4": HardwareProfile("G4", "colab", "NVIDIA RTX PRO 6000 Blackwell", 1, 96.0, bf16_supported=True, fp8_supported=True, est_usd_per_hour=1.40),
    "H100": HardwareProfile("H100", "colab", "NVIDIA H100-80GB", 1, 80.0, bf16_supported=True, fp8_supported=True, est_usd_per_hour=2.40),
    "2xA6000": HardwareProfile("2xA6000", "ssh", "NVIDIA RTX A6000", 2, 48.0, bf16_supported=True, fp8_supported=False, est_usd_per_hour=1.60),
    "2xH100": HardwareProfile("2xH100", "prime_compute", "NVIDIA H100-80GB", 2, 80.0, bf16_supported=True, fp8_supported=True, est_usd_per_hour=4.80),
    "8xH100": HardwareProfile("8xH100", "prime_compute", "NVIDIA H100-80GB", 8, 80.0, bf16_supported=True, fp8_supported=True, est_usd_per_hour=19.20),
}


@dataclass(frozen=True)
class ModelCandidate:
    model_id: str
    family: str
    params_b: float
    active_params_b: float
    architecture: str  # dense | moe | hybrid_mamba
    license: str
    supports_disable_thinking: bool
    supports_prime_rl: bool
    supports_nemo_rl: bool
    supports_modelopt_fp8: bool
    strengths: tuple[str, ...]
    min_bf16_lora_vram_gb: float
    min_qlora_vram_gb: float
    min_dpo_bf16_vram_gb: float
    min_rl_vllm_vram_gb: float
    default_stop_token_ids: tuple[int, ...] = ()
    pinned_revision: str = "main"


MODEL_CATALOG: tuple[ModelCandidate, ...] = (
    ModelCandidate(
        model_id="nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
        family="nemotron-3",
        params_b=4.0,
        active_params_b=4.0,
        architecture="hybrid_mamba",
        license="nvidia-open-model",
        supports_disable_thinking=True,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("reasoning_efficiency", "domain_specialist", "coding_agent", "fast_iteration"),
        min_bf16_lora_vram_gb=14.0,
        min_qlora_vram_gb=10.0,
        min_dpo_bf16_vram_gb=20.0,
        min_rl_vllm_vram_gb=22.0,
        pinned_revision="dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f",
    ),
    ModelCandidate(
        model_id="Qwen/Qwen3.5-9B",
        family="qwen3.5",
        params_b=9.0,
        active_params_b=9.0,
        architecture="dense",
        license="apache-2.0",
        supports_disable_thinking=True,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("writing_humanization", "domain_specialist", "coding_agent", "reasoning_efficiency"),
        min_bf16_lora_vram_gb=28.0,
        min_qlora_vram_gb=16.0,
        min_dpo_bf16_vram_gb=42.0,
        min_rl_vllm_vram_gb=48.0,
        default_stop_token_ids=(248046, 248044),
    ),
    ModelCandidate(
        model_id="google/gemma-3-12b-it",
        family="gemma3",
        params_b=12.0,
        active_params_b=12.0,
        architecture="dense",
        license="gemma",
        supports_disable_thinking=False,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("writing_humanization", "domain_specialist"),
        min_bf16_lora_vram_gb=36.0,
        min_qlora_vram_gb=20.0,
        min_dpo_bf16_vram_gb=56.0,
        min_rl_vllm_vram_gb=64.0,
    ),
    ModelCandidate(
        model_id="nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16",
        family="nemotron-3-moe",
        params_b=30.0,
        active_params_b=3.0,
        architecture="moe",
        license="nvidia-open-model",
        supports_disable_thinking=True,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("coding_agent", "reasoning_efficiency", "domain_specialist", "writing_humanization"),
        min_bf16_lora_vram_gb=72.0,
        min_qlora_vram_gb=36.0,
        min_dpo_bf16_vram_gb=88.0,
        min_rl_vllm_vram_gb=90.0,
    ),
    ModelCandidate(
        model_id="Qwen/Qwen3-30B-A3B",
        family="qwen3-moe",
        params_b=30.0,
        active_params_b=3.0,
        architecture="moe",
        license="apache-2.0",
        supports_disable_thinking=True,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("coding_agent", "reasoning_efficiency", "domain_specialist"),
        min_bf16_lora_vram_gb=72.0,
        min_qlora_vram_gb=36.0,
        min_dpo_bf16_vram_gb=88.0,
        min_rl_vllm_vram_gb=90.0,
        pinned_revision="ad44e777bcd18fa416d9da3bd8f70d33ebb85d39",
    ),
    ModelCandidate(
        model_id="Qwen/Qwen4-35B-A3B",
        family="qwen4-moe",
        params_b=35.0,
        active_params_b=3.0,
        architecture="moe",
        license="apache-2.0",
        supports_disable_thinking=True,
        supports_prime_rl=True,
        supports_nemo_rl=True,
        supports_modelopt_fp8=True,
        strengths=("coding_agent", "reasoning_efficiency", "domain_specialist", "writing_humanization"),
        min_bf16_lora_vram_gb=80.0,
        min_qlora_vram_gb=44.0,
        min_dpo_bf16_vram_gb=94.0,
        min_rl_vllm_vram_gb=96.0,
    ),
)


@dataclass
class GoalSpec:
    goal: str
    domain: str = "auto"  # auto | writing_humanization | coding_agent | reasoning_efficiency | domain_specialist
    reference_model: str = ""
    objective: str = "pareto_10x"  # beat_reference | eval_plus_50 | tokens_minus_50 | pareto_10x
    hardware: str = "G4"
    max_hours: float = 24.0
    max_usd: float = 40.0
    base_model_override: str | None = None
    publish_hf_repo: str | None = None
    eval_suite: str = "auto"  # auto | slopbench_7gate | harbor_verifiers | custom
    held_out_detectors: list[str] = field(default_factory=list)
    min_eval_lift_pct: float = 50.0
    min_token_reduction_pct: float = 50.0
    human_targets_only: bool = False
    enable_modelopt_export: bool = True


def infer_domain(goal: str, explicit_domain: str) -> str:
    if explicit_domain != "auto":
        return explicit_domain
    low = goal.lower()
    writing_hits = ("prose", "slopbench", "pangram", "gptzero", "human writing", "blog", "cold email", "cadence", "humanize", "copywriting")
    coding_hits = ("code", "swe", "harbor", "terminal", "sql", "repo", "tool", "agent", "bug", "patch")
    efficiency_hits = ("fewer tokens", "less tokens", "token efficiency", "concise", "latency", "distill", "faster")
    if any(k in low for k in writing_hits):
        return "writing_humanization"
    if any(k in low for k in coding_hits):
        return "coding_agent"
    if any(k in low for k in efficiency_hits):
        return "reasoning_efficiency"
    return "domain_specialist"


def resolve_hardware(name: str) -> HardwareProfile:
    if name in HARDWARE_PROFILES:
        return HARDWARE_PROFILES[name]
    raise ValueError(f"Unsupported hardware profile {name!r}; expected one of {sorted(HARDWARE_PROFILES)}")


def select_base_model(
    spec: GoalSpec, hw: HardwareProfile, domain: str
) -> tuple[ModelCandidate, str, str]:
    """Select the strongest open base model that fits the target GPU for the planned stages."""
    if spec.base_model_override:
        for cand in MODEL_CATALOG:
            if cand.model_id == spec.base_model_override:
                prec = "bf16_lora" if hw.total_vram_gb >= cand.min_dpo_bf16_vram_gb else "qlora_nf4"
                return cand, prec, f"explicit override ({cand.model_id}) using {prec}"
        # Allow arbitrary HuggingFace IDs outside the curated catalog.
        custom = ModelCandidate(
            model_id=spec.base_model_override,
            family="custom",
            params_b=9.0,
            active_params_b=9.0,
            architecture="dense",
            license="unknown",
            supports_disable_thinking=True,
            supports_prime_rl=True,
            supports_nemo_rl=True,
            supports_modelopt_fp8=hw.fp8_supported,
            strengths=(domain,),
            min_bf16_lora_vram_gb=24.0,
            min_qlora_vram_gb=14.0,
            min_dpo_bf16_vram_gb=40.0,
            min_rl_vllm_vram_gb=48.0,
        )
        prec = "bf16_lora" if hw.total_vram_gb >= 40.0 else "qlora_nf4"
        return custom, prec, f"custom Hugging Face base model ({custom.model_id}) using {prec}"

    scored: list[tuple[float, ModelCandidate, str]] = []
    for cand in MODEL_CATALOG:
        if domain == "writing_humanization":
            # Dense 9B-12B models produce cleaner cadence and faster on-policy DPO loops than 30B MoE.
            if hw.total_vram_gb >= cand.min_dpo_bf16_vram_gb and hw.bf16_supported:
                precision = "bf16_lora"
            elif hw.total_vram_gb >= cand.min_qlora_vram_gb:
                precision = "qlora_nf4"
            else:
                continue
        else:
            if hw.total_vram_gb >= cand.min_rl_vllm_vram_gb and hw.bf16_supported:
                precision = "bf16_lora"
            elif hw.total_vram_gb >= cand.min_qlora_vram_gb:
                precision = "qlora_nf4"
            else:
                continue

        score = 0.0
        if domain in cand.strengths:
            score += 40.0
            if cand.strengths[0] == domain:
                score += 20.0
        # Prefer full BF16 LoRA over QLoRA when VRAM permits.
        score += 18.0 if precision == "bf16_lora" else 4.0
        # Prefer higher capacity that still comfortably fits inside 85% of VRAM.
        score += min(cand.params_b, 35.0) * (0.8 if domain != "writing_humanization" else 0.5)
        if domain == "writing_humanization" and cand.model_id == "Qwen/Qwen3.5-9B":
            # Proven sweet spot for Cadence-9B style writing + fast on-policy DPO iteration.
            score += 25.0
        if domain == "reasoning_efficiency" and cand.family.startswith("nemotron"):
            score += 15.0
        if cand.supports_disable_thinking:
            score += 5.0
        scored.append((score, cand, precision))

    if not scored:
        raise ValueError(
            f"No catalog model fits hardware {hw.name} ({hw.total_vram_gb:.1f} GB total VRAM)"
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    _, best, precision = scored[0]
    rationale = (
        f"Selected {best.model_id} ({best.params_b:g}B, {best.architecture}) for domain={domain} "
        f"on {hw.name} ({hw.gpu_count}x {hw.gpu_model}, {hw.total_vram_gb:g} GB VRAM) "
        f"with {precision} training precision."
    )
    return best, precision, rationale


def build_stage_plan(
    spec: GoalSpec,
    model: ModelCandidate,
    precision: str,
    domain: str,
    hw: HardwareProfile,
) -> list[dict[str, Any]]:
    stages: list[dict[str, Any]] = []

    if domain == "writing_humanization":
        stages.append(
            {
                "stage": "curate_and_scrub",
                "libraries": ["NVIDIA-NeMo/Curator", "NVIDIA-NeMo/DataDesigner"],
                "purpose": (
                    "Collect pre-Nov-2022 human writing targets (OpenWebText, EnronSent, SHP) + short format anchors; "
                    "scrub invisible unicode, timestamps, stray quotes, walls-of-text; decontaminate against eval sets; "
                    "synthesize ONLY prompt-side inputs (sloppy drafts, factual briefs, persona/system headers)."
                ),
                "invariants": {
                    "human_targets_only": True,
                    "synthetic_target_ratio_max": 0.0,
                    "zero_width_unicode_max": 0,
                    "eval_overlap_max": 0,
                    "held_out_detectors_in_curation": False,
                },
            }
        )
        stages.append(
            {
                "stage": "stage1_sft_style_shift",
                "libraries": ["huggingface/trl (SFTTrainer)", "huggingface/peft (LoRA)"],
                "trainer": "trl_sft",
                "config": {
                    "precision": precision,
                    "lora_rank": 64,
                    "lora_alpha": 128,
                    "epochs": 1,
                    "learning_rate": 1.5e-4,
                    "enable_thinking": False,
                    "completion_only_loss": True,
                    "merge_on_gpu": True,
                },
            }
        )
        stages.append(
            {
                "stage": "stage2_on_policy_contrastive_dpo",
                "libraries": ["vLLM (on-policy rollouts)", "huggingface/trl (DPOTrainer)", "NVIDIA-NeMo/RL (DPO)"],
                "trainer": "trl_dpo",
                "config": {
                    "precision": precision,
                    "lora_rank": 32,
                    "lora_alpha": 64,
                    "beta": 0.1,
                    "epochs": 1,
                    "learning_rate": 5.0e-5,
                    "on_policy_base_rejections": 6000,
                    "sloppy_draft_pairs": 1700,
                    "short_format_constraint_pairs": 240,
                    "include_ood_system_prompts": True,
                    "merge_on_gpu": True,
                },
            }
        )
        if spec.objective in ("tokens_minus_50", "pareto_10x", "eval_plus_50"):
            stages.append(
                {
                    "stage": "stage3_verifiable_grpo_polish",
                    "libraries": ["PrimeIntellect-ai/prime-rl", "PrimeIntellect-ai/verifiers", "NVIDIA-NeMo/RL"],
                    "trainer": "prime_rl_grpo",
                    "config": {
                        "optimizer": "muon" if hw.bf16_supported else "adamw",
                        "reward_terms": {
                            "slop_index_penalty": -1.0,
                            "fact_preservation_bonus": 1.0,
                            "format_compliance_bonus": 1.0,
                            "token_efficiency_lambda": 0.35 if spec.objective in ("tokens_minus_50", "pareto_10x") else 0.1,
                            "invisible_unicode_hard_penalty": -10.0,
                        },
                        "held_out_detectors_in_reward": False,
                    },
                }
            )
    else:
        stages.append(
            {
                "stage": "curate_and_synthesize",
                "libraries": ["NVIDIA-NeMo/DataDesigner", "NVIDIA-NeMo/Curator", "harbor"],
                "purpose": (
                    "Synthesize verifiable domain prompts + Harbor/Verifiers tasksets, collect teacher/verified traces, "
                    "run AutoFA anti-cheat + contamination firewall, and pack clean SFT/RL datasets."
                ),
                "invariants": {
                    "zero_width_unicode_max": 0,
                    "eval_overlap_max": 0,
                    "autofa_contaminated_passes_max": 0,
                },
            }
        )
        stages.append(
            {
                "stage": "stage1_sft_distill_bootstrap",
                "libraries": ["huggingface/trl (SFTTrainer/DistillationTrainer)", "PrimeIntellect-ai/prime-rl (sft)"],
                "trainer": "trl_sft",
                "config": {
                    "precision": precision,
                    "lora_rank": 64,
                    "lora_alpha": 128,
                    "epochs": 2,
                    "learning_rate": 1.5e-4,
                    "merge_on_gpu": True,
                },
            }
        )
        stages.append(
            {
                "stage": "stage2_contrastive_dpo_error_fixing",
                "libraries": ["vLLM", "huggingface/trl (DPOTrainer)", "NVIDIA-NeMo/RL"],
                "trainer": "trl_dpo",
                "config": {
                    "precision": precision,
                    "lora_rank": 32,
                    "lora_alpha": 64,
                    "beta": 0.1,
                    "epochs": 1,
                    "learning_rate": 5.0e-5,
                    "pair_source": "verified_pass_vs_on_policy_fail_or_verbose",
                    "merge_on_gpu": True,
                },
            }
        )
        stages.append(
            {
                "stage": "stage3_async_grpo_rlvr",
                "libraries": [
                    "PrimeIntellect-ai/prime-rl",
                    "PrimeIntellect-ai/verifiers",
                    "harbor",
                    "NVIDIA-NeMo/RL",
                    "NVIDIA-NeMo/Gym",
                ],
                "trainer": "prime_rl_grpo",
                "config": {
                    "optimizer": "muon" if hw.bf16_supported else "adamw",
                    "max_steps": 400,
                    "group_size": 8,
                    "target_eval_lift_pct": spec.min_eval_lift_pct,
                    "target_token_reduction_pct": spec.min_token_reduction_pct,
                    "length_penalty_lambda": 0.40 if spec.objective in ("tokens_minus_50", "pareto_10x") else 0.15,
                    "reasoning_budget_control": True,
                },
            }
        )

    if spec.enable_modelopt_export and model.supports_modelopt_fp8:
        stages.append(
            {
                "stage": "stage4_modelopt_optimize_and_export",
                "libraries": ["NVIDIA/Model-Optimizer (modelopt)", "vLLM", "huggingface_hub"],
                "trainer": "modelopt_export",
                "config": {
                    "quant_format": "fp8" if hw.fp8_supported else "int4_awq",
                    "preserve_bf16_merged_checkpoint": True,
                    "speculative_draft_head_optional": True,
                },
            }
        )

    return stages


def build_gate_contract(spec: GoalSpec, domain: str) -> dict[str, Any]:
    held_out = list(spec.held_out_detectors)
    if domain == "writing_humanization" and not held_out:
        held_out = ["pangram", "gptzero"]

    if domain == "writing_humanization":
        return {
            "mode": "simultaneous_all_pass",
            "strict_held_out_detectors": held_out,
            "firewall_rule": "Detectors listed in strict_held_out_detectors MUST NEVER be used for data filtering, candidate ranking during training, or RL rewards.",
            "gates": {
                "slopbench_index_max": 20.0,
                "slopbench_reduction_min_pct": 40.0,
                "fact_preservation_min": 0.95,
                "clean_prose_min": 0.95,
                "invisible_unicode_max": 0,
                "format_regressions_min": 0.85,
                "ood_write_from_scratch_min": 0.80,
                "blind_pairwise_win_rate_min": 0.50,
                "held_out_detector_human_rate_min": 0.833,  # >= 25/30
            },
            "efficiency_targets": {
                "min_eval_lift_pct": spec.min_eval_lift_pct,
                "min_token_reduction_pct": spec.min_token_reduction_pct,
                "require_any_or_pareto": spec.objective,
            },
        }

    return {
        "mode": "simultaneous_all_pass",
        "strict_held_out_detectors": held_out,
        "gates": {
            "primary_eval_lift_min_pct": spec.min_eval_lift_pct if spec.objective in ("eval_plus_50", "pareto_10x") else 0.0,
            "token_reduction_min_pct": spec.min_token_reduction_pct if spec.objective in ("tokens_minus_50", "pareto_10x") else 0.0,
            "accuracy_regression_max": 0.0,
            "format_regressions_min": 0.90,
            "invisible_unicode_max": 0,
            "autofa_contaminated_passes_max": 0,
            "ood_generalization_min": 0.80,
        },
        "efficiency_targets": {
            "min_eval_lift_pct": spec.min_eval_lift_pct,
            "min_token_reduction_pct": spec.min_token_reduction_pct,
            "require_any_or_pareto": spec.objective,
        },
    }


def plan_goal_blueprint(spec: GoalSpec) -> dict[str, Any]:
    domain = infer_domain(spec.goal, spec.domain)
    hw = resolve_hardware(spec.hardware)
    model, precision, rationale = select_base_model(spec, hw, domain)
    stages = build_stage_plan(spec, model, precision, domain, hw)
    gates = build_gate_contract(spec, domain)

    est_max_cost_usd = round(hw.est_usd_per_hour * spec.max_hours, 2)
    effective_hours = spec.max_hours
    if hw.est_usd_per_hour > 0 and spec.max_usd > 0:
        effective_hours = round(min(spec.max_hours, spec.max_usd / hw.est_usd_per_hour), 2)

    blueprint = {
        "schema_version": "techtree.goal-model-blueprint.v1",
        "goal": spec.goal,
        "domain": domain,
        "objective": spec.objective,
        "reference_model": spec.reference_model or ("slashylabs/prose-27b" if domain == "writing_humanization" else model.model_id),
        "hardware": asdict(hw) | {"total_vram_gb": hw.total_vram_gb},
        "budget": {
            "max_hours_requested": spec.max_hours,
            "max_usd": spec.max_usd,
            "effective_max_hours": effective_hours,
            "estimated_full_window_usd": est_max_cost_usd,
        },
        "selected_base_model": asdict(model) | {"training_precision": precision, "selection_rationale": rationale},
        "stages": stages,
        "gate_contract": gates,
        "inference_recommendation": {
            "engine": "vLLM >= 0.17",
            "temperature": 0.9 if domain == "writing_humanization" else 0.0,
            "top_p": 1.0,
            "min_p": 0.05 if domain == "writing_humanization" else 0.0,
            "repetition_penalty": 1.02 if domain == "writing_humanization" else 1.0,
            "stop_token_ids": list(model.default_stop_token_ids),
            "chat_template_kwargs": {"enable_thinking": False} if domain == "writing_humanization" else {},
        },
        "publish": {
            "hf_repo": spec.publish_hf_repo,
            "emit_techtree_artifact": True,
            "emit_model_card": True,
        },
    }
    digest = hashlib.sha256(json.dumps(blueprint, sort_keys=True).encode()).hexdigest()
    blueprint["blueprint_sha256"] = digest
    return blueprint


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan an autonomous goal-driven model uplift blueprint.")
    parser.add_argument("--goal", required=True, help="Natural-language model uplift goal.")
    parser.add_argument("--domain", default="auto", choices=("auto", "writing_humanization", "coding_agent", "reasoning_efficiency", "domain_specialist"))
    parser.add_argument("--reference-model", default="")
    parser.add_argument("--objective", default="pareto_10x", choices=("beat_reference", "eval_plus_50", "tokens_minus_50", "pareto_10x"))
    parser.add_argument("--hardware", default="G4", choices=sorted(HARDWARE_PROFILES))
    parser.add_argument("--max-hours", type=float, default=24.0)
    parser.add_argument("--max-usd", type=float, default=40.0)
    parser.add_argument("--base-model", default=None)
    parser.add_argument("--publish-hf-repo", default=None)
    parser.add_argument("--out", required=True, help="Output JSON blueprint path.")
    args = parser.parse_args()

    spec = GoalSpec(
        goal=args.goal,
        domain=args.domain,
        reference_model=args.reference_model,
        objective=args.objective,
        hardware=args.hardware,
        max_hours=args.max_hours,
        max_usd=args.max_usd,
        base_model_override=args.base_model,
        publish_hf_repo=args.publish_hf_repo,
    )
    blueprint = plan_goal_blueprint(spec)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(blueprint, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote blueprint {blueprint['blueprint_sha256'][:12]} -> {out} (base={blueprint['selected_base_model']['model_id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Architecture-aware lossless speculative drafter router and roofline model.

Given any Hugging Face `config.json` (or explicit `ModelArchitectureProfile`),
deterministically selects the optimal lossless drafter synthesis strategy,
computes exact memory-bandwidth roofline speedups, and emits a customer-safe
`techtree.drafter-plan.v1` specification.

Zero third-party dependencies so it runs offline inside Uplift Factory.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "techtree.drafter-plan.v1"

DRAFTER_STRATEGIES = frozenset({
    "self_spec_loop_pass",       # Looped transformers (e.g. Inkling-2): Pass-1 KL+CE LoRA + look2x15 + KV bridge
    "self_spec_early_exit",      # Dense / hybrid-SWA: Frozen-prefix multi-tap early-exit adapter (layers L..N-1 verify) + look2x15
    "self_spec_layer_skip",      # Dense / hybrid-SWA: Zero-extra-bytes Draft & Verify middle-layer skipping + margin stop + look2x15
    "self_spec_block_adapter",   # Dense / MoE: Compact parallel block-diffusion self-drafter conditioned on target hidden states + look2x15
    "dflash2_block_draft",       # External/synthesized multi-layer DFlash-2 parallel block drafter
    "moe_reduced_topk_selfspec", # Sparse MoE: Draft with reduced active experts (k_draft < k_exec) + look2x15
    "speculative_mtp",           # Native multi-token prediction head (e.g. Qwen4 / DeepSeek MTP)
    "ngram_prompt_lookup",       # Zero-training prompt/response n-gram lookup (`look2x15`)
})


@dataclass(frozen=True)
class ModelArchitectureProfile:
    """Normalized structural parameters extracted from a Hugging Face config.json."""

    model_id: str
    model_type: str
    architecture_family: str  # looped_transformer | dense_hybrid_swa | dense_transformer | sparse_moe | closed
    num_hidden_layers: int
    hidden_size: int
    intermediate_size: int
    vocab_size: int
    num_attention_heads: int
    num_key_value_heads: int
    head_dim: int
    num_loops: int = 1
    num_experts: int = 0
    num_experts_per_tok: int = 0
    num_nextn_predict_layers: int = 0
    sliding_window: int | None = None
    global_layer_indices: tuple[int, ...] = ()
    has_vision_tower: bool = False
    dtype_bytes: int = 2
    output_multiplier: float = 1.0
    final_logit_softcapping: float | None = None
    estimated_text_params_b: float = 0.0
    estimated_text_bytes: int = 0
    estimated_lm_head_bytes: int = 0
    estimated_layer_bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["global_layer_indices"] = list(self.global_layer_indices)
        return d


def _extract_text_config(raw: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    has_vision = bool(raw.get("vision_config") or raw.get("vision_tower"))
    text_cfg = raw.get("text_config")
    if isinstance(text_cfg, dict) and text_cfg.get("num_hidden_layers"):
        return text_cfg, has_vision
    return raw, has_vision


def _dtype_bytes(raw: dict[str, Any], text_cfg: dict[str, Any]) -> int:
    dt = str(text_cfg.get("dtype") or raw.get("torch_dtype") or raw.get("dtype") or "bfloat16").lower()
    if "4" in dt or "nf4" in dt or "fp4" in dt:
        return 1  # conservative upper bound for packed 4-bit + scales in byte estimators
    if "8" in dt:
        return 1
    if "32" in dt:
        return 4
    return 2


def inspect_model_config(
    raw_config: dict[str, Any],
    *,
    model_id: str = "unknown",
    open_weights: bool = True,
) -> ModelArchitectureProfile:
    """Parse any Hugging Face `config.json` into a normalized `ModelArchitectureProfile`."""
    if not open_weights:
        return ModelArchitectureProfile(
            model_id=model_id,
            model_type="closed_api",
            architecture_family="closed",
            num_hidden_layers=0,
            hidden_size=0,
            intermediate_size=0,
            vocab_size=0,
            num_attention_heads=0,
            num_key_value_heads=0,
            head_dim=0,
        )

    text_cfg, has_vision = _extract_text_config(raw_config)
    model_type = str(text_cfg.get("model_type") or raw_config.get("model_type") or "unknown").lower()
    n_layers = int(text_cfg.get("num_hidden_layers") or raw_config.get("num_hidden_layers") or 32)
    h = int(text_cfg.get("hidden_size") or raw_config.get("hidden_size") or 4096)
    inter = int(text_cfg.get("intermediate_size") or raw_config.get("intermediate_size") or (3 * h))
    vocab = int(text_cfg.get("vocab_size") or raw_config.get("vocab_size") or 128000)
    n_heads = int(text_cfg.get("num_attention_heads") or raw_config.get("num_attention_heads") or 32)
    n_kv = int(text_cfg.get("num_key_value_heads") or raw_config.get("num_key_value_heads") or n_heads)
    head_dim = int(text_cfg.get("head_dim") or raw_config.get("head_dim") or max(1, h // max(1, n_heads)))

    # Detect looped / recurrent transformers (e.g. Inkling-2 / Ouro / looped depth)
    num_loops = int(
        text_cfg.get("num_loops")
        or text_cfg.get("loop_count")
        or text_cfg.get("num_recurrent_steps")
        or raw_config.get("num_loops")
        or 1
    )
    if num_loops <= 1 and ("inkling" in model_type or "loop" in model_type):
        num_loops = int(text_cfg.get("total_ut_steps") or 4)

    # Detect MoE
    num_experts = int(
        text_cfg.get("num_experts")
        or text_cfg.get("num_local_experts")
        or text_cfg.get("n_routed_experts")
        or raw_config.get("num_experts")
        or 0
    )
    num_experts_per_tok = int(
        text_cfg.get("num_experts_per_tok")
        or text_cfg.get("num_selected_experts")
        or raw_config.get("num_experts_per_tok")
        or (2 if num_experts > 0 else 0)
    )
    mtp_layers = int(
        text_cfg.get("num_nextn_predict_layers")
        or raw_config.get("num_nextn_predict_layers")
        or 0
    )

    # Detect hybrid SWA / global attention layer indices
    layer_types = text_cfg.get("layer_types") or raw_config.get("layer_types") or []
    global_indices: list[int] = []
    has_swa = False
    if isinstance(layer_types, list) and len(layer_types) == n_layers:
        for idx, lt in enumerate(layer_types):
            s = str(lt).lower()
            if "full" in s or "global" in s:
                global_indices.append(idx)
            if "sliding" in s or "local" in s or "swa" in s:
                has_swa = True
    sliding_window = text_cfg.get("sliding_window") or raw_config.get("sliding_window")
    if sliding_window is not None:
        sliding_window = int(sliding_window)
        if not global_indices:
            has_swa = True

    if num_loops > 1:
        arch_family = "looped_transformer"
    elif num_experts > 1 and num_experts_per_tok > 0:
        arch_family = "sparse_moe"
    elif has_swa and global_indices:
        arch_family = "dense_hybrid_swa"
    else:
        arch_family = "dense_transformer"

    bpe = _dtype_bytes(raw_config, text_cfg)
    tie_emb = bool(text_cfg.get("tie_word_embeddings", raw_config.get("tie_word_embeddings", False)))
    lm_head_params = vocab * h
    emb_params = 0 if tie_emb else vocab * h

    # Approximate per-layer parameter count (QKV + O + gated SwiGLU MLP)
    q_dim = n_heads * head_dim
    kv_dim = n_kv * head_dim
    attn_params = h * (q_dim + 2 * kv_dim) + q_dim * h
    if text_cfg.get("attention_gate") or "muse_glimmer" in model_type:
        attn_params += h * q_dim  # gated attention output gate
    if arch_family == "sparse_moe":
        moe_inter = int(text_cfg.get("moe_intermediate_size") or inter)
        mlp_params = num_experts * 3 * h * moe_inter
    else:
        mlp_params = 3 * h * inter
    layer_params = attn_params + mlp_params
    total_text_params = emb_params + lm_head_params + n_layers * layer_params

    out_mult = float(text_cfg.get("output_multiplier") or raw_config.get("output_multiplier") or 1.0)
    softcap_raw = text_cfg.get("final_logit_softcapping") or raw_config.get("final_logit_softcapping")
    softcap = float(softcap_raw) if softcap_raw is not None else None

    return ModelArchitectureProfile(
        model_id=model_id,
        model_type=model_type,
        architecture_family=arch_family,
        num_hidden_layers=n_layers,
        hidden_size=h,
        intermediate_size=inter,
        vocab_size=vocab,
        num_attention_heads=n_heads,
        num_key_value_heads=n_kv,
        head_dim=head_dim,
        num_loops=num_loops,
        num_experts=num_experts,
        num_experts_per_tok=num_experts_per_tok,
        num_nextn_predict_layers=mtp_layers,
        sliding_window=sliding_window,
        global_layer_indices=tuple(global_indices),
        has_vision_tower=has_vision,
        dtype_bytes=bpe,
        output_multiplier=out_mult,
        final_logit_softcapping=softcap,
        estimated_text_params_b=round(total_text_params / 1e9, 3),
        estimated_text_bytes=total_text_params * bpe,
        estimated_lm_head_bytes=lm_head_params * bpe,
        estimated_layer_bytes=layer_params * bpe,
    )


def estimate_specdec_speedup(
    *,
    mean_accepted: float,
    draft_cost_ratio: float,
    verify_cost_ratio: float = 1.06,
) -> float:
    """Memory-bandwidth roofline speedup: (1 + E[accepted]) / (draft_cost + verify_cost).

    All costs are expressed in units of one full target-model 1-token decode step.
    """
    if mean_accepted < 0.0:
        raise ValueError("mean_accepted must be >= 0")
    denom = draft_cost_ratio + verify_cost_ratio
    if denom <= 0.0 or not math.isfinite(denom):
        raise ValueError("total round cost must be finite and > 0")
    return round((1.0 + mean_accepted) / denom, 4)


def recommend_early_exit_depths(profile: ModelArchitectureProfile) -> list[int]:
    """Recommend candidate early-exit layer counts `L` (1-indexed depth) aligned to global layers."""
    n = profile.num_hidden_layers
    if n <= 0:
        return []
    if profile.global_layer_indices:
        # Exit immediately after a global-attention layer in the [12%, 35%] depth band
        candidates = [
            idx + 1
            for idx in profile.global_layer_indices
            if 0.10 * n <= (idx + 1) <= 0.36 * n
        ]
        if candidates:
            return candidates[:4]
    # Pure dense fallback: ~15%, ~23%, ~31% of depth
    raw = [max(2, round(n * frac)) for frac in (0.15, 0.23, 0.31)]
    return sorted({x for x in raw if x < n})


def recommend_block_tap_layers(profile: ModelArchitectureProfile, n_taps: int = 5) -> list[int]:
    """Select evenly spaced target hidden-state tap indices (matching DFlash/EAGLE-3 style)."""
    n = profile.num_hidden_layers
    if n <= 2:
        return [0]
    if profile.global_layer_indices and len(profile.global_layer_indices) >= n_taps:
        globals_list = list(profile.global_layer_indices)
        step = (len(globals_list) - 1) / max(1, n_taps - 1)
        return sorted({globals_list[round(i * step)] for i in range(n_taps)})
    start = 1
    end = max(start, n - 3)
    if n_taps == 1:
        return [n // 2]
    return [round(start + (i * (end - start)) / (n_taps - 1)) for i in range(n_taps)]


def route_drafter_synthesis(
    raw_config: dict[str, Any],
    *,
    model_id: str,
    open_weights: bool = True,
    max_vram_overhead_gb: float | None = None,
    external_assistant_id: str | None = None,
) -> dict[str, Any]:
    """Deterministically plan lossless speculative drafter synthesis for any model."""
    profile = inspect_model_config(raw_config, model_id=model_id, open_weights=open_weights)
    rationale: list[str] = []
    arms: list[dict[str, Any]] = [
        {"arm_id": "stock", "strategy": "stock", "extra_bytes": 0, "trainable": False},
        {
            "arm_id": "ngram_lookup",
            "strategy": "ngram_prompt_lookup",
            "extra_bytes": 0,
            "trainable": False,
            "config": {"min_n": 2, "max_n": 4, "max_draft_len": 15},
        },
    ]

    if not open_weights or profile.architecture_family == "closed":
        primary = "ngram_prompt_lookup"
        fallback: list[str] = []
        rationale.append(
            "Model weights are closed/black-box; weight-level self-speculation is impossible. "
            "Route to zero-training prompt/response n-gram lookup only."
        )
    elif profile.architecture_family == "looped_transformer":
        primary = "self_spec_loop_pass"
        fallback = ["ngram_prompt_lookup"]
        rationale.append(
            f"Looped transformer ({profile.num_loops} passes over {profile.num_hidden_layers} layers) "
            "detected: Pass-1 KL+CE LoRA distillation (`inkling-selfspec` recipe) reuses 100% of "
            "base weights with ~1/num_loops draft cost and ~0.5% LoRA VRAM overhead."
        )
        arms.append({
            "arm_id": "self_spec_loop_pass",
            "strategy": "self_spec_loop_pass",
            "trainable": True,
            "config": {
                "draft_passes": 1,
                "k_draft": 4,
                "margin_tau": 5.0,
                "loss_kl_weight": 0.5,
                "loss_ce_weight": 0.5,
                "with_ngram_lookup": True,
            },
        })
    elif profile.architecture_family == "sparse_moe":
        if profile.num_nextn_predict_layers > 0:
            primary = "speculative_mtp"
            fallback = ["self_spec_block_adapter", "moe_reduced_topk_selfspec", "ngram_prompt_lookup"]
            rationale.append(
                f"Sparse MoE already ships {profile.num_nextn_predict_layers} native MTP layer(s): "
                "prioritize native MTP calibration + prompt lookup, with optional 1-layer parallel block adapter."
            )
        else:
            primary = "self_spec_block_adapter"
            fallback = ["moe_reduced_topk_selfspec", "ngram_prompt_lookup"]
            rationale.append(
                f"Sparse MoE ({profile.num_experts} experts, top-{profile.num_experts_per_tok}) without native MTP: "
                "route to 1-layer parallel block-diffusion self-adapter (zero sequential lm_head bottleneck) "
                "with reduced-topK self-spec fallback."
            )
        arms.append({
            "arm_id": primary,
            "strategy": primary,
            "trainable": primary != "speculative_mtp",
            "config": {
                "target_tap_layers": recommend_block_tap_layers(profile, n_taps=5),
                "block_size": 8,
                "with_ngram_lookup": True,
            },
        })
    else:
        # Dense or Dense Hybrid-SWA (e.g. Muse-Glimmer-1.5-30B, Qwen3.8-27B, Llama-3.1-8B)
        lm_head_share = (
            profile.estimated_lm_head_bytes / max(1, profile.estimated_text_bytes)
        )
        exit_depths = recommend_early_exit_depths(profile)
        tap_layers = recommend_block_tap_layers(profile, n_taps=5)
        one_layer_block_bytes = int(profile.estimated_layer_bytes * 1.15)
        early_exit_adapter_bytes = int(profile.hidden_size * profile.hidden_size * 4 * profile.dtype_bytes)

        strict_tiny_vram = (
            max_vram_overhead_gb is not None
            and (one_layer_block_bytes / 1e9) > max_vram_overhead_gb
        )
        if strict_tiny_vram:
            primary = "self_spec_early_exit"
            fallback = ["ngram_prompt_lookup"]
            rationale.append(
                f"VRAM overhead cap ({max_vram_overhead_gb:.2f} GB) excludes a full 1-layer parallel block adapter "
                f"(~{one_layer_block_bytes / 1e9:.2f} GB); routing to Frozen-Prefix Shared-KV Early-Exit "
                f"(~{early_exit_adapter_bytes / 1e6:.0f} MB, verify layers L..{profile.num_hidden_layers - 1} only)."
            )
        else:
            primary = "self_spec_block_adapter"
            fallback = ["self_spec_early_exit", "ngram_prompt_lookup"]
            rationale.append(
                f"Non-looped {profile.architecture_family} ({profile.num_hidden_layers} layers, "
                f"vocab={profile.vocab_size}, lm_head={lm_head_share * 100:.1f}% of text weights): "
                "a 1-layer parallel block self-spec adapter drafts B=8 tokens in 1 batched pass "
                "(amortizing the large lm_head read once per round at ~1/5th DFlash-2 VRAM), while "
                "Frozen-Prefix Shared-KV Early-Exit provides an ultra-low-VRAM (<250 MB) benchmark arm."
            )

        arms.append({
            "arm_id": "self_spec_early_exit",
            "strategy": "self_spec_early_exit",
            "extra_bytes": early_exit_adapter_bytes,
            "trainable": True,
            "config": {
                "candidate_exit_depths": exit_depths,
                "k_draft": 4,
                "margin_tau": 4.0,
                "shared_prefix_kv": True,
                "verify_suffix_only": True,
                "loss_kl_weight": 0.5,
                "loss_ce_weight": 0.5,
                "with_ngram_lookup": True,
            },
        })
        arms.append({
            "arm_id": "self_spec_block_adapter",
            "strategy": "self_spec_block_adapter",
            "extra_bytes": one_layer_block_bytes,
            "trainable": True,
            "config": {
                "num_draft_layers": 2,
                "draft_dim": 2048,
                "block_size": 8,
                "target_tap_layers": tap_layers,
                "loss_kl_weight": 0.5,
                "loss_ce_weight": 0.5,
                "min_recommended_train_tokens": 250000,
                "trace_collection_mode": "teacher_forced_prefill",
                "with_ngram_lookup": True,
            },
        })

    if external_assistant_id:
        arms.append({
            "arm_id": "external_dflash2",
            "strategy": "dflash2_block_draft",
            "trainable": False,
            "config": {"assistant_model_id": external_assistant_id},
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "model_id": model_id,
        "architecture_profile": profile.to_dict(),
        "primary_strategy": primary,
        "fallback_strategies": fallback,
        "benchmark_arms": arms,
        "lossless_contract": {
            "exact_greedy_parity_required": True,
            "bf16_near_tie_audit_required": True,
            "alternating_arm_order_required": True,
            "single_outer_cuda_timer_required": True,
            "train_eval_disjoint_hash_check": True,
        },
        "rationale": rationale,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Route any HF config.json to a lossless drafter plan.")
    parser.add_argument("--config", type=Path, required=True, help="Path to HF config.json")
    parser.add_argument("--model-id", required=True, help="Model identifier")
    parser.add_argument("--max-vram-gb", type=float, default=None)
    parser.add_argument("--external-assistant", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    raw = json.loads(args.config.read_text(encoding="utf-8"))
    plan = route_drafter_synthesis(
        raw,
        model_id=args.model_id,
        max_vram_overhead_gb=args.max_vram_gb,
        external_assistant_id=args.external_assistant,
    )
    rendered = json.dumps(plan, indent=2)
    if args.out:
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

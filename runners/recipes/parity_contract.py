"""Explicit Train–Serve Numerical & Parser Parity Contract (`runners/recipes/parity_contract.py`).

Encodes Lesson 3 from Prime Intellect Model Factory + Uplift Factory's Experimental Procedures Paper:
validates EVERY composed recipe BEFORE training starts so silent precision drift, unpinned parsers,
VLM vision-tower OOMs, and MoE all2all corruption (`deepep_low_latency`) fail closed at 0 CU.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable


@dataclass
class ParityCheckReport:
    passed: bool
    architecture: str
    model_name: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    enforced_settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TrainServeParityContract:
    """Frozen parity contract attached to every `EpistemicContract` and `uplift-package/2`."""

    model_name: str
    architecture: str
    renderer_name: str
    tool_call_parser: str
    reasoning_parser: str
    mamba_cache_dtype: str | None = None
    fp32_lm_head: bool = False
    fp32_router_logits: bool = False
    vlm_text_only_skip_vision: bool = False
    fp8_exact_fp32_scales: bool = False
    flatten_system_role: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_HYBRID_RECURRENT_HINTS = ("deltanet", "mamba", "nemotron_h", "qwen3.5", "qwen3.8", "inkling")
_VLM_HINTS = ("vlm", "qwen3.5", "qwen3.8-flash-next", "nemotron-3.5-super")
_DEEPSEEK_V4_HINTS = ("deepseek_v4", "deepseek-v4")
_GEMMA_HINTS = ("gemma2", "gemma-2", "gemma-3")


def _detect_arch(composed: dict[str, Any]) -> tuple[str, str]:
    meta = composed.get("meta") or {}
    model_name = str((composed.get("model") or {}).get("name") or meta.get("name") or "")
    arch = str(meta.get("architecture") or "").lower()
    low_name = model_name.lower()
    if not arch:
        if any(h in low_name for h in ("deepseek-v4", "deepseek_v4")):
            arch = "deepseek_v4_moe"
        elif "qwen3.5" in low_name or "qwen3.8" in low_name:
            arch = "hybrid_deltanet_vlm"
        elif "nemotron" in low_name:
            arch = "nemotron_h_mamba2"
        elif "gemma-2" in low_name or "gemma2" in low_name:
            arch = "gemma2"
        elif "inkling" in low_name:
            arch = "inkling2_moe"
        else:
            arch = "transformer"
    return model_name, arch


def validate_train_serve_parity(
    composed: dict[str, Any],
    *,
    require_tool_parser: bool = False,
    text_only: bool = True,
) -> ParityCheckReport:
    """Fail-closed static validation of train–serve numerical, parser, and layout parity."""
    model_name, arch = _detect_arch(composed)
    low = f"{arch} {model_name.lower()}"
    errors: list[str] = []
    warnings: list[str] = []
    enforced: dict[str, Any] = {}

    trainer = composed.get("trainer") or {}
    t_model = trainer.get("model") or {}
    t_quant = t_model.get("quantization") or {}
    t_moe = t_model.get("moe") or {}
    orch = composed.get("orchestrator") or {}
    renderer = orch.get("renderer") or {}
    infer = composed.get("inference") or {}
    vllm = infer.get("vllm") or {}
    infer_env = infer.get("env_vars") or {}

    # 1. Explicit renderer & parser pinning (never rely on HF repo-id auto-detection on fine-tuned checkpoints!)
    r_name = str(renderer.get("name") or "").strip()
    if not r_name:
        errors.append("Missing explicit [orchestrator.renderer].name (fine-tuned checkpoints break repo-ID auto-detection).")
    else:
        enforced["renderer"] = r_name

    tp_orch = str(renderer.get("tool_call_parser") or renderer.get("tool_parser") or "")
    tp_vllm = str(vllm.get("tool_call_parser") or "")
    if require_tool_parser and not (tp_orch or tp_vllm):
        errors.append("Tool-use recipe requires explicit tool_call_parser in renderer and inference.vllm.")
    if tp_orch and tp_vllm and tp_orch != tp_vllm:
        errors.append(f"Train/serve tool_call_parser mismatch: renderer={tp_orch!r} vs inference.vllm={tp_vllm!r}.")
    if tp_vllm:
        enforced["tool_call_parser"] = tp_vllm

    # 2. Hybrid Mamba / Gated DeltaNet recurrent cache must stay float32 in vLLM!
    if any(h in low for h in _HYBRID_RECURRENT_HINTS):
        mc_dtype = str(vllm.get("mamba_cache_dtype") or "").lower()
        if mc_dtype != "float32":
            errors.append(
                f"Hybrid recurrent model {model_name!r} ({arch}) must set inference.vllm.mamba_cache_dtype='float32' "
                f"(got {mc_dtype!r}) to prevent bf16 recurrent state drift vs trainer."
            )
        else:
            enforced["mamba_cache_dtype"] = "float32"

    # 3. Text-only VLM memory hygiene: skip vision encoder on text-only RL/DPO/SFT!
    if text_only and any(h in low for h in _VLM_HINTS):
        mm = vllm.get("limit_mm_per_prompt") or {}
        if mm.get("image") != 0 or mm.get("video") != 0:
            errors.append(
                f"Text-only VLM recipe for {model_name!r} must set inference.vllm.limit_mm_per_prompt = {{image=0, video=0}} "
                "to avoid loading unused vision encoder weights."
            )
        else:
            enforced["limit_mm_per_prompt"] = {"image": 0, "video": 0}

    # 4. Gemma-2/3 chat template compatibility (system role unsupported -> must flatten!)
    if any(h in low for h in _GEMMA_HINTS):
        if not renderer.get("flatten_system_role", False):
            errors.append(
                f"Gemma model {model_name!r} requires orchestrator.renderer.flatten_system_role=true "
                "(Jinja template raises TemplateError on system role)."
            )
        else:
            enforced["flatten_system_role"] = True

    # 5. DeepSeek V4 / FP8 blockwise train-serve bit-exactness checks
    t_quant_str = str(t_quant.get("type") or "") if isinstance(t_quant, dict) else str(t_quant or "")
    t_moe_compute = (t_moe.get("compute") or {}) if isinstance(t_moe, dict) else {}
    t_moe_compute_str = (
        str(t_moe_compute.get("type") or "") if isinstance(t_moe_compute, dict) else str(t_moe_compute or "")
    )
    uses_fp8_trainer = "fp8" in t_quant_str.lower() or "fp8" in t_moe_compute_str.lower()
    uses_fp8_vllm = "fp8" in str(vllm.get("quantization") or "").lower()
    if uses_fp8_trainer or uses_fp8_vllm or any(h in low for h in _DEEPSEEK_V4_HINTS):
        if str(vllm.get("all2all_backend") or "").lower() == "deepep_low_latency":
            errors.append(
                "Forbidden inference.vllm.all2all_backend='deepep_low_latency': corrupts ~0.1% of MoE tokens and spikes "
                "trainer/inference mismatch KL 8x (0.004 -> 0.03). Use 'default' or 'allgather_reducescatter'."
            )
        if any(h in low for h in _DEEPSEEK_V4_HINTS):
            if str(infer_env.get("VLLM_USE_DEEP_GEMM_E8M0", "")) != "0":
                errors.append(
                    "DeepSeek V4 FP8 parity requires inference.env_vars.VLLM_USE_DEEP_GEMM_E8M0='0' "
                    "(match trainer exact FP32 block scales instead of UE8M0 power-of-two scales)."
                )
            if str(trainer.get("matmul_precision", "")).lower() != "highest" or str(
                infer_env.get("VLLM_FLOAT32_MATMUL_PRECISION", "")
            ).lower() != "highest":
                errors.append(
                    "DeepSeek V4 requires matmul_precision='highest' and VLLM_FLOAT32_MATMUL_PRECISION='highest' "
                    "on both trainer and vLLM for hyper-connection parity."
                )
            qcfg = vllm.get("quantization_config") or {}
            ignores = " ".join(str(x) for x in (qcfg.get("ignore") or []))
            if "indexer" not in ignores:
                errors.append(
                    "DeepSeek V4 must keep top-k indexer projections in BF16 (add 're:.*indexer.*' to inference.vllm.quantization_config.ignore)."
                )
            enforced["fp8_parity_contract"] = "exact_fp32_scales_bf16_indexer"

    # 6. RL mismatch loss check: warn if ratio-based icepop is selected over IPO
    loss_cfg = trainer.get("loss") or {}
    if str(loss_cfg.get("type") or "").lower() == "icepop":
        warnings.append(
            "trainer.loss.type='icepop' (ratio masking) risks KL explosion after ~1,200 async RL steps; "
            "prefer type='ipo' with eps=0.3 (total-variation |pi_train - pi_infer| > eps)."
        )
    elif str(loss_cfg.get("type") or "").lower() == "ipo":
        eps = float(loss_cfg.get("eps", 0.3))
        if eps <= 0.0 or eps >= 1.0:
            errors.append(f"Invalid IPO eps={eps}; expected 0 < eps < 1 (recommended 0.2..0.3).")
        enforced["mismatch_loss"] = {"type": "ipo", "eps": eps}

    return ParityCheckReport(
        passed=len(errors) == 0,
        architecture=arch,
        model_name=model_name,
        errors=errors,
        warnings=warnings,
        enforced_settings=enforced,
    )


def run_tool_call_smoke_check(
    *,
    sample_model_output: str,
    parser_fn: Callable[[str], list[dict[str, Any]]],
    executor_fn: Callable[[dict[str, Any]], dict[str, Any]],
    expected_tool_name: str,
) -> dict[str, Any]:
    """Cheap pre-training gate: confirm model output -> parser -> tool exec -> observation round-trip works!"""
    calls = parser_fn(sample_model_output)
    if not calls:
        return {"passed": False, "stage": "parse", "error": "Parser extracted 0 tool calls from known-good sample."}
    matched = [c for c in calls if c.get("name") == expected_tool_name]
    if not matched:
        return {
            "passed": False,
            "stage": "match_tool",
            "error": f"Expected tool {expected_tool_name!r}, parsed {[c.get('name') for c in calls]}.",
        }
    obs = executor_fn(matched[0])
    if not isinstance(obs, dict) or obs.get("error"):
        return {"passed": False, "stage": "execute", "error": f"Tool execution returned error: {obs!r}"}
    return {"passed": True, "stage": "complete", "tool_name": expected_tool_name, "observation": obs}

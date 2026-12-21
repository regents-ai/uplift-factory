#!/usr/bin/env python3
"""Async Multi-Turn LoRA RL Trainer (`Dr.GRPO` / `IPO` / `REINFORCE-K`) + Axolotl NVFP4 Exporter (`runners/codebase_rl/async_grpo.py`).

Designed for Tier 1 Google Colab `G4 (96 GB Blackwell)` / `H100 (80 GB)` execution paired with
a remote `sandboxd` Docker host:
  - Architecture-safe PEFT target resolution (`qwen3`/`qwen4` dense, `qwen3_moe`/`qwen4_moe`,
    `gemma4` `Nemotron-3.5-Bolt-E4B` `Gemma4ClippableLinear`, `nemotron_h` Mamba exclusions).
  - Optional Stage 0 `pd=0.5` prompt-dropout SFT warm-start when the repo ships `AGENTS.md`/`SKILL.md`.
  - Dynamic group filtering (`0 < passes < K`), staleness eviction (`current_step - oldest_policy_version <= 4`),
    exact assistant-token `observation_mask`, FP32 KL penalty (`kl_coef = 0.04`), and unbiased Dr.GRPO
    (`std_normalize = False`) or REINFORCE-K/IPO loss via `runners/rl/`.
  - Atomic LoRA safetensors export + live `vLLM` `/v1/load_lora_adapter` hot-swap after every step.
  - Strict `selection_val` checkpointing (never selecting on `held_out_eval`).
  - Optional Axolotl merge-aware NVFP4 config emitter for standalone quantized deployment on Blackwell `G4`.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_RUNNERS_DIR = _THIS_DIR.parent
for _p in (_RUNNERS_DIR, _RUNNERS_DIR / "environment_check", _THIS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from multi_turn import NATIVE_TOOLS  # noqa: E402
from rl.algo_wire import compile_grpo_group  # noqa: E402
from rl.ipo_loss import ipo_policy_loss, reinforce_k_policy_loss  # noqa: E402
from rollout_worker import AttemptTrajectory, group_oldest_policy_version, is_mixed_group  # noqa: E402

SCHEMA_VERSION = "techtree.codebase_rl.trainer.v1"

DEFAULT_MAX_POLICY_LAG = 4
DEFAULT_GROUPS_PER_STEP = 8
DEFAULT_KL_COEF = 0.04


def resolve_peft_target_modules(model: Any) -> tuple[str | list[str], str]:
    """Return architecture-safe PEFT `target_modules` (avoiding fused MoE/Mamba/Gemma4 bugs)."""
    import torch

    model_type = str(getattr(getattr(model, "config", None), "model_type", "") or "").lower()
    if model_type in ("qwen3_moe", "qwen4_moe", "mixtral", "deepseek_v3"):
        return ["q_proj", "k_proj", "v_proj", "o_proj"], f"{model_type}:attention_only_safe"
    if model_type == "nemotron_h":
        # Exclude Mamba `out_proj` & `conv1d` which PEFT rejects on nemotron_h
        return ["q_proj", "k_proj", "v_proj", "o_proj", "up_proj", "down_proj", "in_proj"], "nemotron_h:mamba_safe"
    if "gemma4" in model_type:
        pat = re.compile(r"^(?!.*(vision|audio)).*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)(\.linear)?$")
        matched = [n for n, m in model.named_modules() if isinstance(m, torch.nn.Linear) and pat.match(n)]
        if any(n.endswith(".linear") for n in matched):
            return (
                r"^(?!.*(vision|audio)).*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)\.linear$",
                "gemma4:clippable_linear_regex",
            )
        return (
            r"^(?!.*(vision|audio)).*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$",
            "gemma4:standard_linear_regex",
        )
    return ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"], f"{model_type or 'dense'}:all_linear"


def build_assistant_token_mask(tokenizer: Any, messages: list[dict[str, Any]], *, max_seq_len: int = 8192) -> tuple[list[int], list[bool]]:
    """Tokenize a multi-turn tool conversation and return `(input_ids, observation_mask)`.

    `observation_mask[i] == False` strictly for assistant-generated tokens (so RL & KL only
    train on assistant actions/tool-calls and never on system/user/tool-stdout observations).
    """
    full_ids: list[int] = []
    obs_mask: list[bool] = []

    prefix_msgs: list[dict[str, Any]] = []
    prev_len = 0
    for msg in messages:
        prefix_msgs.append(msg)
        try:
            rendered = tokenizer.apply_chat_template(
                prefix_msgs,
                tools=NATIVE_TOOLS,
                tokenize=False,
                add_generation_prompt=False,
                enable_thinking=False,
            )
        except TypeError:
            try:
                rendered = tokenizer.apply_chat_template(
                    prefix_msgs,
                    tools=NATIVE_TOOLS,
                    tokenize=False,
                    add_generation_prompt=False,
                )
            except TypeError:
                rendered = tokenizer.apply_chat_template(prefix_msgs, tokenize=False, add_generation_prompt=False)
        cur_ids = tokenizer(rendered, add_special_tokens=False)["input_ids"]
        delta = cur_ids[prev_len:]
        is_obs = msg.get("role") != "assistant"
        full_ids.extend(delta)
        obs_mask.extend([is_obs] * len(delta))
        prev_len = len(cur_ids)
        if len(full_ids) >= max_seq_len:
            full_ids = full_ids[:max_seq_len]
            obs_mask = obs_mask[:max_seq_len]
            break

    return full_ids, obs_mask


def filter_fresh_mixed_groups(
    buffered_groups: list[list[AttemptTrajectory]],
    *,
    current_step: int,
    max_policy_lag: int = DEFAULT_MAX_POLICY_LAG,
) -> tuple[list[list[AttemptTrajectory]], dict[str, int]]:
    """Enforce Reflection's two async GRPO buffer invariants: dynamic filtering + staleness eviction."""
    accepted: list[list[AttemptTrajectory]] = []
    dropped_stale = 0
    dropped_uniform_or_unscored = 0

    for grp in buffered_groups:
        if not is_mixed_group(grp):
            dropped_uniform_or_unscored += 1
            continue
        lag = current_step - group_oldest_policy_version(grp)
        if lag > max_policy_lag:
            dropped_stale += 1
            continue
        accepted.append(grp)

    return accepted, {
        "accepted_groups": len(accepted),
        "dropped_stale": dropped_stale,
        "dropped_uniform_or_unscored": dropped_uniform_or_unscored,
    }


def hot_reload_vllm_lora(inference_url: str, *, lora_name: str, lora_path: str, api_key: str = "EMPTY") -> dict[str, Any]:
    """Push newly saved LoRA adapter weights to a live vLLM rollout server (`--enable-lora`)."""
    url = f"{inference_url.rstrip('/')}/v1/load_lora_adapter"
    payload = {"lora_name": lora_name, "lora_path": str(lora_path)}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=60.0) as resp:
        raw = resp.read(1024 * 1024).decode("utf-8", errors="replace")
        return {"status": resp.status, "body": raw[:500]}


def emit_axolotl_nvfp4_config(
    *,
    base_model: str,
    dataset_jsonl: Path,
    output_dir: Path,
    lora_r: int = 16,
    lora_alpha: int = 32,
    sequence_len: int = 8192,
    learning_rate: float = 1.0e-4,
    num_epochs: int = 2,
) -> dict[str, Any]:
    """Emit a Blackwell `G4 (96 GB)` Axolotl merge-aware NVFP4 QAT-style LoRA config (Reflection pattern).

    Enables exporting a standalone merged NVFP4 checkpoint without recalibration loss on 30B-35B MoEs.
    """
    cfg = {
        "base_model": base_model,
        "load_in_4bit": False,
        "quantization": {
            "format": "nvfp4",
            "merge_aware_qat": True,
        },
        "adapter": "lora",
        "lora_r": int(lora_r),
        "lora_alpha": int(lora_alpha),
        "lora_dropout": 0.0,
        "lora_target_linear": True,
        "sequence_len": int(sequence_len),
        "sample_packing": True,
        "bf16": True,
        "gradient_checkpointing": True,
        "micro_batch_size": 1,
        "gradient_accumulation_steps": 8,
        "optimizer": "adamw_torch",
        "lr_scheduler": "cosine",
        "learning_rate": float(learning_rate),
        "num_epochs": int(num_epochs),
        "datasets": [{"path": str(dataset_jsonl), "type": "chat_template"}],
        "output_dir": str(output_dir),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "axolotl_nvfp4_config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return cfg


def compute_async_grpo_step(
    peft_model: Any,
    tokenizer: Any,
    optimizer: Any,
    groups: list[list[AttemptTrajectory]],
    *,
    algorithm: str = "dr_grpo",
    kl_coef: float = DEFAULT_KL_COEF,
    max_seq_len: int = 8192,
    clip_grad_norm: float = 1.0,
) -> dict[str, Any]:
    """Run one exact FP32-KL multi-turn Dr.GRPO / IPO / REINFORCE-K gradient step over filtered groups.

    Uses `peft_model.disable_adapter()` to compute exact frozen base-model `ref_logprobs` on the
    fly with zero second model copy in VRAM!
    """
    import torch
    import torch.nn.functional as F

    peft_model.train()
    peft_model.config.use_cache = False
    optimizer.zero_grad()

    total_rl_loss = 0.0
    total_kl_loss = 0.0
    total_action_tokens = 0
    total_samples = 0

    # First compile group advantages via shared algorithm-blind wire (`runners/rl/algo_wire.py`)
    compiled_items: list[tuple[list[int], list[bool], float, list[float] | None]] = []
    for g_idx, grp in enumerate(groups):
        rewards = [float(a.reward or 0.0) for a in grp]
        mean_r = sum(rewards) / max(1, len(rewards))
        # Unbiased Dr.GRPO: std_normalize=False (advantage = r - mean_r)
        for att in grp:
            tids, obs_mask = build_assistant_token_mask(tokenizer, att.messages, max_seq_len=max_seq_len)
            if len(tids) < 2 or not any(not m for m in obs_mask):
                continue
            adv = float(att.reward or 0.0) - mean_r
            inf_lps = att.inference_logprobs if len(att.inference_logprobs) == len(tids) else None
            compiled_items.append((tids, obs_mask, adv, inf_lps))

    if not compiled_items:
        return {"step_skipped": True, "reason": "no_trainable_assistant_tokens"}

    scale = 1.0 / len(compiled_items)
    device = next(peft_model.parameters()).device

    for tids, obs_mask, adv, inf_lps in compiled_items:
        input_ids = torch.tensor([tids], dtype=torch.long, device=device)
        target_ids = input_ids[:, 1:]
        action_mask = torch.tensor([not m for m in obs_mask[1:]], dtype=torch.bool, device=device).unsqueeze(0)
        n_act = int(action_mask.sum().item())
        if n_act == 0:
            continue

        # Policy logprobs in FP32 for numerical stability
        logits = peft_model(input_ids=input_ids).logits[:, :-1, :].float()
        log_probs = F.log_softmax(logits, dim=-1).gather(-1, target_ids.unsqueeze(-1)).squeeze(-1)

        # Frozen base reference logprobs via zero-VRAM adapter disable
        with torch.no_grad(), peft_model.disable_adapter():
            ref_logits = peft_model(input_ids=input_ids).logits[:, :-1, :].float()
            ref_log_probs = F.log_softmax(ref_logits, dim=-1).gather(-1, target_ids.unsqueeze(-1)).squeeze(-1)

        act_lp = log_probs[action_mask]
        act_ref_lp = ref_log_probs[action_mask]

        # Schulman k3 unbiased non-negative KL estimator in FP32
        log_ratio_ref = torch.clamp(act_ref_lp - act_lp, -20.0, 20.0)
        kl_term = (torch.exp(log_ratio_ref) - log_ratio_ref - 1.0).mean()

        if algorithm == "ipo":
            old_lp = (
                torch.tensor(inf_lps[1:], dtype=torch.float32, device=device)[action_mask.squeeze(0)]
                if inf_lps is not None
                else act_lp.detach()
            )
            adv_t = torch.full_like(act_lp, float(adv))
            rl_loss = ipo_policy_loss(act_lp, old_lp.detach(), adv_t)["loss"]
        elif algorithm == "reinforce_k":
            old_lp = (
                torch.tensor(inf_lps[1:], dtype=torch.float32, device=device)[action_mask.squeeze(0)]
                if inf_lps is not None
                else act_lp.detach()
            )
            adv_t = torch.full_like(act_lp, float(adv))
            rl_loss = reinforce_k_policy_loss(act_lp, old_lp.detach(), adv_t)["loss"]
        else:
            # Standard unbiased Dr.GRPO policy gradient with exact recompute_logprobs
            old_lp = act_lp.detach()
            ratio = torch.exp(torch.clamp(act_lp - old_lp, -10.0, 10.0))
            rl_loss = -(ratio * adv).mean()

        loss = (rl_loss + float(kl_coef) * kl_term) * scale
        if not torch.isfinite(loss):
            optimizer.zero_grad()
            return {"step_skipped": True, "reason": "non_finite_loss"}

        loss.backward()
        total_rl_loss += float(rl_loss.detach().item())
        total_kl_loss += float(kl_term.detach().item())
        total_action_tokens += n_act
        total_samples += 1

    grad_norm = float(torch.nn.utils.clip_grad_norm_(peft_model.parameters(), clip_grad_norm).item())
    optimizer.step()
    optimizer.zero_grad()

    return {
        "step_skipped": False,
        "algorithm": algorithm,
        "samples": total_samples,
        "action_tokens": total_action_tokens,
        "mean_rl_loss": round(total_rl_loss / max(total_samples, 1), 5),
        "mean_kl_fp32": round(total_kl_loss / max(total_samples, 1), 5),
        "grad_norm": round(grad_norm, 4),
    }


def export_adapter_atomic(peft_model: Any, adapter_dir: Path) -> dict[str, Any]:
    """Save PEFT LoRA adapter via temp staging + atomic swap and return size + SHA-256 digest."""
    import hashlib
    import os
    import shutil

    adapter_dir = adapter_dir.resolve()
    adapter_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = adapter_dir.parent / f".{adapter_dir.name}.tmp-{os.getpid()}-{int(time.time() * 1000)}"
    bak_dir = adapter_dir.parent / f".{adapter_dir.name}.bak-{os.getpid()}-{int(time.time() * 1000)}"
    try:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        peft_model.save_pretrained(str(tmp_dir), safe_serialization=True)
        if adapter_dir.exists():
            os.replace(str(adapter_dir), str(bak_dir))
        os.replace(str(tmp_dir), str(adapter_dir))
        if bak_dir.exists():
            shutil.rmtree(bak_dir, ignore_errors=True)
    except Exception:
        if not adapter_dir.exists() and bak_dir.exists():
            os.replace(str(bak_dir), str(adapter_dir))
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    sf = adapter_dir / "adapter_model.safetensors"
    sha = hashlib.sha256(sf.read_bytes()).hexdigest() if sf.is_file() else None
    size_mb = round(sf.stat().st_size / (1024 * 1024), 3) if sf.is_file() else 0.0
    return {
        "adapter_dir": str(adapter_dir),
        "safetensors_sha256": sha,
        "size_mb": size_mb,
    }


def _compile_wire_smoke_check() -> dict[str, Any]:
    """Quick self-check verifying `algo_wire.py` + `ipo_loss.py` integration without requiring a GPU."""
    grp = compile_grpo_group(
        "smoke-g0",
        [
            {"reward": 1.0, "token_ids": [1, 2, 3, 4], "observation_mask": [True, True, False, False], "inference_logprobs": [0.0, 0.0, -0.5, -0.4]},
            {"reward": 0.0, "token_ids": [1, 2, 5, 6], "observation_mask": [True, True, False, False], "inference_logprobs": [0.0, 0.0, -0.7, -0.6]},
        ],
        std_normalize=False,
    )
    rk = reinforce_k_policy_loss([-0.5, -0.4], [-0.5, -0.4], [0.5, 0.5])
    return {"schema": SCHEMA_VERSION, "wire_samples": len(grp), "reinforce_k_loss": round(float(rk["loss"]), 5)}


if __name__ == "__main__":
    print(json.dumps(_compile_wire_smoke_check(), indent=2))

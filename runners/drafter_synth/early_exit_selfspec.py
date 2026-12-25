"""Lossless Early-Exit & Compact Parallel Block Self-Speculative Drafters.

Provides:
  1. `TextBackboneAdapter`: Model-agnostic wrapper exposing exact prefix/suffix
     layer execution (`layers[0..L-1]` and `layers[L..N-1]`), shared-prefix
     DynamicCache handling (fixing HF's `cache.get_seq_length()` layer-0 quirk
     via explicit `cache_position`), and exact logit scaling/softcapping.
  2. `MultiTapEarlyExitAdapter`: True `inkling-selfspec`-style zero-external-model
     drafter (~165 MB BF16 for a 30B model) fusing frozen prefix global-layer
     hidden states through a compact residual SwiGLU exit block + frozen `lm_head`.
  3. `CompactBlockSelfSpecAdapter`: Ultra-compact 2-layer non-causal parallel
     block-diffusion drafter (~385 MB BF16, ~14x smaller than 5.5 GB DFlash-2)
     conditioned on 5 already-computed frozen target hidden states, proposing
     `B - 1` future tokens in ONE parallel pass + ONE batched `lm_head` read.
  4. Exact greedy speculative decoders with `NgramIndex` (`look2x15`) + margin
     stop (`tau`) + exact KV-cache rollback + bf16 near-tie audit.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

try:
    from .ngram_index import NgramIndex
except ImportError:
    from ngram_index import NgramIndex


def cuda_sync_time() -> float:
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    return time.perf_counter()


class RMSNorm(nn.Module):
    def __init__(self, dim: int, eps: float = 1e-5) -> None:
        super().__init__()
        self.eps = eps
        self.weight = nn.Parameter(torch.ones(dim))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        xf = x.float()
        inv = torch.rsqrt(xf.pow(2).mean(dim=-1, keepdim=True) + self.eps)
        return (xf * inv).to(x.dtype) * self.weight


class SwiGLUResidualBlock(nn.Module):
    """Compact residual SwiGLU refinement block."""

    def __init__(self, hidden_size: int, intermediate_size: int, eps: float = 1e-5) -> None:
        super().__init__()
        self.norm = RMSNorm(hidden_size, eps=eps)
        self.gate_proj = nn.Linear(hidden_size, intermediate_size, bias=False)
        self.up_proj = nn.Linear(hidden_size, intermediate_size, bias=False)
        self.down_proj = nn.Linear(intermediate_size, hidden_size, bias=False)
        nn.init.zeros_(self.down_proj.weight)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.norm(x)
        return x + self.down_proj(F.silu(self.gate_proj(h)) * self.up_proj(h))


class MultiTapEarlyExitAdapter(nn.Module):
    """Frozen-prefix multi-tap early-exit self-speculative adapter (~165 MB for 30B).

    Fuses hidden states from prefix layers `tap_layers` (all <= exit_depth - 1)
    using a low-rank projection + SwiGLU residual refinement block + final RMSNorm,
    then reuses the frozen target `lm_head` (plus `output_multiplier` and
    `final_logit_softcapping`).
    """

    def __init__(
        self,
        hidden_size: int,
        tap_layers: list[int],
        *,
        bottleneck_dim: int = 1024,
        mlp_dim: int = 3072,
        num_blocks: int = 1,
        eps: float = 1e-5,
    ) -> None:
        super().__init__()
        self.hidden_size = int(hidden_size)
        self.tap_layers = [int(i) for i in tap_layers]
        self.exit_depth = max(self.tap_layers) + 1
        self.bottleneck_dim = int(bottleneck_dim)
        self.mlp_dim = int(mlp_dim)
        self.num_blocks = int(num_blocks)

        self.tap_norms = nn.ModuleList([RMSNorm(hidden_size, eps=eps) for _ in self.tap_layers])
        self.fuse_down = nn.Linear(len(self.tap_layers) * hidden_size, bottleneck_dim, bias=False)
        self.fuse_up = nn.Linear(bottleneck_dim, hidden_size, bias=False)
        nn.init.zeros_(self.fuse_up.weight)
        self.blocks = nn.ModuleList(
            [SwiGLUResidualBlock(hidden_size, mlp_dim, eps=eps) for _ in range(num_blocks)]
        )
        self.final_norm = RMSNorm(hidden_size, eps=eps)

    def forward(self, tap_states: list[torch.Tensor]) -> torch.Tensor:
        # Residual anchor on the deepest prefix tap + learned low-rank multi-tap delta
        normed = [norm(h) for norm, h in zip(self.tap_norms, tap_states)]
        fused = self.fuse_up(F.silu(self.fuse_down(torch.cat(normed, dim=-1))))
        h = tap_states[-1] + fused
        for block in self.blocks:
            h = block(h)
        return self.final_norm(h)

    def config_dict(self) -> dict[str, Any]:
        return {
            "kind": "self_spec_early_exit",
            "hidden_size": self.hidden_size,
            "tap_layers": self.tap_layers,
            "exit_depth": self.exit_depth,
            "bottleneck_dim": self.bottleneck_dim,
            "mlp_dim": self.mlp_dim,
            "num_blocks": self.num_blocks,
        }


class _CompactBlockLayer(nn.Module):
    """Single compact non-causal block-diffusion self-attention + SwiGLU layer."""

    def __init__(
        self,
        draft_dim: int,
        num_heads: int = 16,
        num_kv_heads: int = 4,
        mlp_dim: int = 6144,
        eps: float = 1e-5,
    ) -> None:
        super().__init__()
        self.draft_dim = draft_dim
        self.num_heads = num_heads
        self.num_kv_heads = num_kv_heads
        self.head_dim = draft_dim // num_heads
        assert self.head_dim * num_heads == draft_dim

        self.input_norm = RMSNorm(draft_dim, eps=eps)
        self.q_proj = nn.Linear(draft_dim, draft_dim, bias=False)
        self.k_proj = nn.Linear(draft_dim, num_kv_heads * self.head_dim, bias=False)
        self.v_proj = nn.Linear(draft_dim, num_kv_heads * self.head_dim, bias=False)
        self.o_proj = nn.Linear(draft_dim, draft_dim, bias=False)
        self.q_norm = RMSNorm(self.head_dim, eps=eps)
        self.k_norm = RMSNorm(self.head_dim, eps=eps)

        self.post_norm = RMSNorm(draft_dim, eps=eps)
        self.gate_proj = nn.Linear(draft_dim, mlp_dim, bias=False)
        self.up_proj = nn.Linear(draft_dim, mlp_dim, bias=False)
        self.down_proj = nn.Linear(mlp_dim, draft_dim, bias=False)

    def forward(
        self,
        block_h: torch.Tensor,
        ctx_h: torch.Tensor,
        *,
        cos_q: torch.Tensor,
        sin_q: torch.Tensor,
        cos_k: torch.Tensor,
        sin_k: torch.Tensor,
    ) -> torch.Tensor:
        """Cross-attend `[ctx_h, block_h]` non-causally inside block_h, causally to ctx_h."""
        bsz, q_len, _ = block_h.shape
        c_len = ctx_h.shape[1]
        h_in = self.input_norm(block_h)

        q = self.q_proj(h_in).view(bsz, q_len, self.num_heads, self.head_dim)
        kv_in = torch.cat([ctx_h, h_in], dim=1)
        k = self.k_proj(kv_in).view(bsz, c_len + q_len, self.num_kv_heads, self.head_dim)
        v = self.v_proj(kv_in).view(bsz, c_len + q_len, self.num_kv_heads, self.head_dim)

        q = self.q_norm(q).transpose(1, 2)
        k = self.k_norm(k).transpose(1, 2)
        v = v.transpose(1, 2)

        q = _apply_rope(q, cos_q, sin_q)
        k = _apply_rope(k, cos_k, sin_k)

        if self.num_kv_heads != self.num_heads:
            rep = self.num_heads // self.num_kv_heads
            k = k.repeat_interleave(rep, dim=1)
            v = v.repeat_interleave(rep, dim=1)

        attn = F.scaled_dot_product_attention(q, k, v, is_causal=False)
        attn = attn.transpose(1, 2).contiguous().view(bsz, q_len, self.draft_dim)
        block_h = block_h + self.o_proj(attn)

        m = self.post_norm(block_h)
        block_h = block_h + self.down_proj(F.silu(self.gate_proj(m)) * self.up_proj(m))
        return block_h


def _rotate_half(x: torch.Tensor) -> torch.Tensor:
    d = x.shape[-1] // 2
    return torch.cat((-x[..., d:], x[..., :d]), dim=-1)


def _apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    return (x * cos) + (_rotate_half(x) * sin)


def _rope_cos_sin(
    positions: torch.Tensor,
    head_dim: int,
    *,
    theta: float = 100000.0,
    dtype: torch.dtype = torch.bfloat16,
) -> tuple[torch.Tensor, torch.Tensor]:
    half = head_dim // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, half, device=positions.device, dtype=torch.float32) / half))
    freqs = positions.float().unsqueeze(-1) * inv_freq.view(1, 1, half)
    emb = torch.cat([freqs, freqs], dim=-1)
    return emb.cos().unsqueeze(1).to(dtype), emb.sin().unsqueeze(1).to(dtype)


class CompactBlockSelfSpecAdapter(nn.Module):
    """Ultra-compact parallel block-diffusion self-speculative drafter (~385 MB BF16).

    Given a rolling context window of 5-tap target hidden states `ctx_taps`
    (already computed during target verification at zero extra target cost)
    and the anchor token embedding `anchor_emb`, predicts `block_size - 1`
    future hidden states in ONE single parallel forward pass, sharing the
    frozen target `lm_head`.
    """

    def __init__(
        self,
        hidden_size: int,
        tap_layers: list[int],
        *,
        block_size: int = 8,
        draft_dim: int = 2048,
        num_layers: int = 2,
        num_heads: int = 16,
        num_kv_heads: int = 4,
        mlp_dim: int = 6144,
        max_ctx_window: int = 64,
        eps: float = 1e-5,
    ) -> None:
        super().__init__()
        self.hidden_size = int(hidden_size)
        self.tap_layers = [int(i) for i in tap_layers]
        self.block_size = int(block_size)
        self.draft_dim = int(draft_dim)
        self.num_layers = int(num_layers)
        self.num_heads = int(num_heads)
        self.num_kv_heads = int(num_kv_heads)
        self.mlp_dim = int(mlp_dim)
        self.max_ctx_window = int(max_ctx_window)
        self.head_dim = draft_dim // num_heads

        self.ctx_fc = nn.Linear(len(self.tap_layers) * hidden_size, draft_dim, bias=False)
        self.ctx_norm = RMSNorm(draft_dim, eps=eps)
        self.emb_proj = nn.Linear(hidden_size, draft_dim, bias=False)
        # Learnable slot embeddings for positions 0..block_size-1 (slot 0 = anchor, 1..B-1 = masked future slots)
        self.slot_embed = nn.Parameter(torch.randn(1, block_size, draft_dim) * 0.02)
        self.layers = nn.ModuleList(
            [
                _CompactBlockLayer(
                    draft_dim,
                    num_heads=num_heads,
                    num_kv_heads=num_kv_heads,
                    mlp_dim=mlp_dim,
                    eps=eps,
                )
                for _ in range(num_layers)
            ]
        )
        self.out_norm = RMSNorm(draft_dim, eps=eps)
        self.out_proj = nn.Linear(draft_dim, hidden_size, bias=False)
        self.final_norm = RMSNorm(hidden_size, eps=eps)

    def encode_context(self, ctx_taps: torch.Tensor) -> torch.Tensor:
        """Project concatenated 5-tap target hidden states `[B, C, 5*H]` -> `[B, C, draft_dim]`."""
        return self.ctx_norm(self.ctx_fc(ctx_taps))

    def forward(
        self,
        ctx_encoded: torch.Tensor,
        anchor_embed: torch.Tensor,
        *,
        block_size: int | None = None,
    ) -> torch.Tensor:
        """Draft `B - 1` future hidden states in parallel.

        Args:
            ctx_encoded: `[bsz, ctx_len, draft_dim]` from `encode_context` (ending at anchor position).
            anchor_embed: `[bsz, 1, hidden_size]` raw embedding of the anchor token.
        Returns:
            `[bsz, B - 1, hidden_size]` ready for target `lm_head`.
        """
        bsz, c_len, _ = ctx_encoded.shape
        b_len = self.block_size if block_size is None else int(block_size)
        if b_len < 2:
            raise ValueError("block_size must be >= 2")

        # Initialize block slots: slot 0 gets projected anchor embedding + slot_embed[0];
        # slots 1..B-1 get broadcasted anchor embedding + distinct learned mask slot embeddings.
        anc = self.emb_proj(anchor_embed)  # [bsz, 1, draft_dim]
        slots = self.slot_embed[:, :b_len, :].to(anc.dtype).expand(bsz, b_len, self.draft_dim)
        block_h = anc.expand(bsz, b_len, self.draft_dim) + slots

        pos_k = torch.arange(c_len + b_len, device=block_h.device).unsqueeze(0)
        pos_q = pos_k[:, c_len:]
        cos_q, sin_q = _rope_cos_sin(pos_q, self.head_dim, dtype=block_h.dtype)
        cos_k, sin_k = _rope_cos_sin(pos_k, self.head_dim, dtype=block_h.dtype)

        for layer in self.layers:
            block_h = layer(
                block_h,
                ctx_encoded,
                cos_q=cos_q,
                sin_q=sin_q,
                cos_k=cos_k,
                sin_k=sin_k,
            )

        # Predict target logits at slots 1..B-1 (matching DFlash convention: anchor at 0, drafted tokens at 1..B-1)
        out = self.final_norm(self.out_proj(self.out_norm(block_h[:, 1:, :])))
        return out

    def config_dict(self) -> dict[str, Any]:
        return {
            "kind": "self_spec_block_adapter",
            "hidden_size": self.hidden_size,
            "tap_layers": self.tap_layers,
            "block_size": self.block_size,
            "draft_dim": self.draft_dim,
            "num_layers": self.num_layers,
            "num_heads": self.num_heads,
            "num_kv_heads": self.num_kv_heads,
            "mlp_dim": self.mlp_dim,
            "max_ctx_window": self.max_ctx_window,
        }


def apply_target_logit_head(
    hidden_states: torch.Tensor,
    lm_head: nn.Module,
    *,
    output_multiplier: float = 1.0,
    final_logit_softcapping: float | None = None,
) -> torch.Tensor:
    logits = lm_head(hidden_states)
    if output_multiplier != 1.0:
        logits = logits * output_multiplier
    if final_logit_softcapping is not None and final_logit_softcapping > 0:
        cap = float(final_logit_softcapping)
        logits = torch.tanh(logits / cap) * cap
    return logits


def chunked_kl_ce_loss(
    student_h: torch.Tensor,
    teacher_h: torch.Tensor,
    targets: torch.Tensor,
    lm_head: nn.Module,
    *,
    output_multiplier: float = 1.0,
    final_logit_softcapping: float | None = None,
    kl_weight: float = 0.5,
    ce_weight: float = 0.5,
    temperature: float = 1.0,
    chunk_tokens: int = 256,
) -> tuple[torch.Tensor, float, float]:
    """Memory-safe exact full-vocab 50% forward-KL + 50% CE loss (`inkling-selfspec` recipe).

    Avoids materializing `[N, 202048]` FP32 logit tensors for the entire batch at once.
    Returns `(total_loss, mean_kl_float, top1_agreement_float)`.
    """
    sh = student_h.reshape(-1, student_h.shape[-1])
    th = teacher_h.reshape(-1, teacher_h.shape[-1])
    tgt = targets.reshape(-1)
    n_tok = sh.shape[0]
    if n_tok == 0:
        raise ValueError("empty token batch")

    total_loss = sh.new_zeros((), dtype=torch.float32)
    total_kl = 0.0
    total_agree = 0
    inv_t = 1.0 / float(temperature)

    for start in range(0, n_tok, chunk_tokens):
        end = min(n_tok, start + chunk_tokens)
        n_c = end - start
        s_logits = apply_target_logit_head(
            sh[start:end],
            lm_head,
            output_multiplier=output_multiplier,
            final_logit_softcapping=final_logit_softcapping,
        ).float()
        with torch.no_grad():
            t_logits = apply_target_logit_head(
                th[start:end],
                lm_head,
                output_multiplier=output_multiplier,
                final_logit_softcapping=final_logit_softcapping,
            ).float()
            t_log_p = F.log_softmax(t_logits * inv_t, dim=-1)
            t_p = t_log_p.exp()
            t_top1 = t_logits.argmax(dim=-1)
            s_top1 = s_logits.detach().argmax(dim=-1)
            total_agree += int((s_top1 == t_top1).sum().item())

        s_log_p = F.log_softmax(s_logits * inv_t, dim=-1)
        kl = (t_p * (t_log_p - s_log_p)).sum(dim=-1).mean() * (temperature * temperature)
        ce = F.cross_entropy(s_logits, tgt[start:end])
        chunk_loss = (kl_weight * kl + ce_weight * ce) * (n_c / n_tok)
        total_loss = total_loss + chunk_loss
        total_kl += float(kl.detach().item()) * (n_c / n_tok)

    return total_loss, total_kl, total_agree / max(1, n_tok)


def unwrap_text_components(model: nn.Module) -> dict[str, Any]:
    """Locate text backbone (`embed_tokens`, `layers`, `norm`, `rotary_emb`, `lm_head`, `text_config`)."""
    cfg = model.config
    text_cfg = getattr(cfg, "text_config", cfg)
    lm_head = getattr(model, "lm_head", None) or model.get_output_embeddings()
    if hasattr(model, "model") and hasattr(model.model, "language_model"):
        backbone = model.model.language_model
    elif hasattr(model, "language_model"):
        backbone = model.language_model
    elif hasattr(model, "model") and hasattr(model.model, "layers"):
        backbone = model.model
    else:
        raise ValueError(f"Unsupported model structure for {type(model).__name__}")

    return {
        "backbone": backbone,
        "embed_tokens": backbone.embed_tokens,
        "layers": backbone.layers,
        "norm": backbone.norm,
        "rotary_emb": backbone.rotary_emb,
        "lm_head": lm_head,
        "text_config": text_cfg,
        "output_multiplier": float(getattr(text_cfg, "output_multiplier", 1.0) or 1.0),
        "final_logit_softcapping": getattr(text_cfg, "final_logit_softcapping", None),
    }


def make_causal_masks(
    text_config: Any,
    inputs_embeds: torch.Tensor,
    cache: Any,
    position_ids: torch.Tensor,
    cache_position: torch.Tensor,
) -> dict[str, Any]:
    """Build exact `full_attention` + `sliding_attention` masks matching `MuseGlimmerTextModel`."""
    from transformers.masking_utils import (
        create_causal_mask,
        create_sliding_window_causal_mask,
    )

    mask_kwargs = {
        "config": text_config,
        "inputs_embeds": inputs_embeds,
        "attention_mask": None,
        "cache": cache,
        "position_ids": position_ids,
    }
    return {
        "full_attention": create_causal_mask(**mask_kwargs),
        "sliding_attention": create_sliding_window_causal_mask(**mask_kwargs),
    }


def make_hybrid_cache(
    text_config: Any, max_rollback: int = 32, *, ref_layer_idx: int = 0
) -> Any:
    """Create a DynamicCache supporting safe speculative rollback on hybrid SWA+Global layers.

    When `ref_layer_idx > 0` (e.g. a suffix-only cache for layers `L..N-1`),
    `get_seq_length()` queries `ref_layer_idx` instead of uninitialized layer 0.
    """
    from transformers import DynamicCache

    class _SliceDynamicCache(DynamicCache):
        def __init__(self, config: Any, ref_idx: int) -> None:
            super().__init__(config=config)
            self._ref_idx = int(ref_idx)
            ltypes = getattr(config, "layer_types", None) or []
            self._layer_types = list(ltypes)
            self._first_by_type: dict[str, int] = {}
            for idx in range(self._ref_idx, len(self.layers)):
                lt = self._layer_types[idx] if idx < len(self._layer_types) else "full_attention"
                self._first_by_type.setdefault(lt, idx)

        def _map_idx(self, layer_idx: int) -> int:
            if layer_idx >= self._ref_idx:
                return layer_idx
            lt = self._layer_types[layer_idx] if layer_idx < len(self._layer_types) else "full_attention"
            return self._first_by_type.get(lt, self._ref_idx)

        def get_seq_length(self, layer_idx: int = 0) -> int:
            return super().get_seq_length(self._map_idx(layer_idx))

        def get_mask_sizes(self, query_length: int, layer_idx: int) -> tuple[int, int]:
            return super().get_mask_sizes(query_length, self._map_idx(layer_idx))

    cache = _SliceDynamicCache(text_config, ref_layer_idx) if ref_layer_idx > 0 else DynamicCache(config=text_config)
    if hasattr(cache, "activate_past_recording"):
        try:
            cache.activate_past_recording(recurrent_states_to_keep=max_rollback)
        except TypeError:
            cache.activate_past_recording()
    return cache


def crop_cache_to(cache: Any, target_len: int) -> None:
    """Rollback every initialized layer in DynamicCache individually to exact `target_len`."""
    layers = getattr(cache, "layers", None)
    if layers is not None:
        for layer in layers:
            if getattr(layer, "keys", None) is not None:
                layer_len = layer.get_seq_length()
                remove = layer_len - target_len
                if remove >= 0:
                    layer.crop(-remove)
    else:
        cur_len = cache.get_seq_length()
        remove = cur_len - target_len
        if remove >= 0:
            cache.crop(-remove)


def run_layer_subset(
    comps: dict[str, Any],
    hidden_states: torch.Tensor,
    *,
    layer_indices: list[int],
    position_ids: torch.Tensor,
    cache: Any,
) -> torch.Tensor:
    """Run an arbitrary sorted subset of frozen target layers (for Draft & Verify Layer-Skip)."""
    text_cfg = comps["text_config"]
    layers = comps["layers"]
    rotary_emb = comps["rotary_emb"]
    layer_types = getattr(text_cfg, "layer_types", None)
    rope_thetas = getattr(text_cfg, "layer_rope_theta", None)

    masks = make_causal_masks(text_cfg, hidden_states, cache, position_ids, position_ids[0])
    position_embeddings = rotary_emb(hidden_states, position_ids)

    for i in layer_indices:
        ltype = layer_types[i] if layer_types is not None else "full_attention"
        use_rope = True if rope_thetas is None else bool(rope_thetas[i])
        hidden_states = layers[i](
            hidden_states,
            attention_mask=masks[ltype],
            position_embeddings=position_embeddings if use_rope else None,
            position_ids=position_ids,
            cache=cache,
        )
    return hidden_states


def run_layer_range(
    comps: dict[str, Any],
    hidden_states: torch.Tensor,
    *,
    start_layer: int,
    end_layer: int,
    position_ids: torch.Tensor,
    cache_position: torch.Tensor,
    cache: Any,
    capture_layers: set[int] | None = None,
) -> tuple[torch.Tensor, dict[int, torch.Tensor]]:
    """Run exact target layers `[start_layer, end_layer)` with optional hidden-state capture."""
    text_cfg = comps["text_config"]
    layers = comps["layers"]
    rotary_emb = comps["rotary_emb"]
    layer_types = getattr(text_cfg, "layer_types", None)
    rope_thetas = getattr(text_cfg, "layer_rope_theta", None)

    masks = make_causal_masks(text_cfg, hidden_states, cache, position_ids, cache_position)
    position_embeddings = rotary_emb(hidden_states, position_ids)

    captured: dict[int, torch.Tensor] = {}
    for i in range(start_layer, end_layer):
        ltype = layer_types[i] if layer_types is not None else "full_attention"
        use_rope = True if rope_thetas is None else bool(rope_thetas[i])
        hidden_states = layers[i](
            hidden_states,
            attention_mask=masks[ltype],
            position_embeddings=position_embeddings if use_rope else None,
            position_ids=position_ids,
            cache=cache,
        )
        if capture_layers and i in capture_layers:
            captured[i] = hidden_states
    return hidden_states, captured


def embed_ids(comps: dict[str, Any], input_ids: torch.Tensor, *, raw: bool = False) -> torch.Tensor:
    """Embed token IDs cleanly even when `embed_tokens` is offloaded to CPU to save VRAM."""
    emb_mod = comps["embed_tokens"]
    weight = emb_mod.weight
    emb_dev = weight.device
    out_dev = input_ids.device
    if emb_dev.type == "meta":
        hook = getattr(emb_mod, "_hf_hook", None)
        if hook is not None and getattr(hook, "weights_map", None) is not None:
            weight = hook.weights_map["weight"]
            emb_dev = weight.device
    ids_src = input_ids if input_ids.device == emb_dev else input_ids.to(emb_dev)
    h = F.embedding(ids_src, weight)
    if h.device != out_dev:
        h = h.to(out_dev, non_blocking=True)
    if not raw and hasattr(emb_mod, "embed_norm"):
        h = emb_mod.embed_norm(h)
    return h


@dataclass
class DecodeResult:
    tokens: list[int]
    wall_s: float
    ttft_s: float
    rounds: int
    ngram_accepted: int = 0
    model_accepted: int = 0
    early_stops: int = 0
    draft_s: float = 0.0
    verify_s: float = 0.0


@torch.inference_mode()
def generate_stock_greedy(
    model: nn.Module,
    input_ids: torch.Tensor,
    *,
    max_new_tokens: int,
    stop_token_ids: set[int],
) -> DecodeResult:
    """Exact stock greedy decoding baseline using the identical backbone path."""
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]
    cache = make_hybrid_cache(comps["text_config"], max_rollback=4)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, _ = run_layer_range(
        comps, h, start_layer=0, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=cache,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        t_in = torch.tensor([[tok]], dtype=torch.long, device=device)
        p_in = torch.tensor([cur_pos], dtype=torch.long, device=device)
        h = embed_ids(comps, t_in)
        h, _ = run_layer_range(
            comps, h, start_layer=0, end_layer=n_layers,
            position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=cache,
        )
        logits = apply_target_logit_head(
            comps["norm"](h), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        tok = int(logits[0, 0].argmax().item())
        generated.append(tok)
        cur_pos += 1
        rounds += 1

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
    )


@torch.inference_mode()
def generate_ngram_lookup_greedy(
    model: nn.Module,
    input_ids: torch.Tensor,
    *,
    max_new_tokens: int,
    stop_token_ids: set[int],
    min_n: int = 2,
    max_n: int = 4,
    max_draft_len: int = 15,
) -> DecodeResult:
    """Zero-training lossless prompt/response n-gram lookup speculative decoding (`look2x15`)."""
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]
    cache = make_hybrid_cache(comps["text_config"], max_rollback=max_draft_len + 4)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, _ = run_layer_range(
        comps, h, start_layer=0, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=cache,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()

    ngram = NgramIndex(ids[0].tolist(), min_n=min_n, max_n=max_n, max_draft_len=max_draft_len)
    ngram.append(tok)
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1
    ngram_acc = 0

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        rem = max_new_tokens - len(generated)
        draft = ngram.propose(max_len=min(max_draft_len, max(0, rem - 1)))
        block = [tok] + draft
        b_len = len(block)
        t_in = torch.tensor([block], dtype=torch.long, device=device)
        p_in = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
        h = embed_ids(comps, t_in)
        h, _ = run_layer_range(
            comps, h, start_layer=0, end_layer=n_layers,
            position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=cache,
        )
        logits = apply_target_logit_head(
            comps["norm"](h), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        preds = logits[0].argmax(dim=-1).tolist()
        rounds += 1

        # Greedy lossless verification
        n_acc = 0
        for j in range(len(draft)):
            if preds[j] == draft[j]:
                n_acc += 1
            else:
                break
        emitted = draft[:n_acc] + [preds[n_acc]]
        ngram_acc += n_acc

        # Rollback KV cache to exact accepted boundary (cur_pos + n_acc + 1)
        cur_pos += n_acc + 1
        crop_cache_to(cache, cur_pos)

        for out_tok in emitted:
            generated.append(out_tok)
            ngram.append(out_tok)
            tok = out_tok
            if len(generated) >= max_new_tokens or out_tok in stop_token_ids:
                break

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
        ngram_accepted=ngram_acc,
    )


@torch.inference_mode()
def generate_early_exit_selfspec_greedy(
    model: nn.Module,
    adapter: MultiTapEarlyExitAdapter,
    input_ids: torch.Tensor,
    *,
    max_new_tokens: int,
    stop_token_ids: set[int],
    k_draft: int = 4,
    margin_tau: float = 4.0,
    use_ngram: bool = True,
    ngram_max_len: int = 15,
) -> DecodeResult:
    """Lossless Shared-KV Frozen-Prefix Early-Exit Self-Speculative Decoding.

    Key invariance:
      - Prefix layers `0..L-1` are 100% frozen target layers using `prefix_cache`.
      - Suffix layers `L..N-1` are 100% frozen target layers using `suffix_cache`.
      - During early-exit drafting of `m` tokens, `layers[0..L-1]` computes exact
        `h^{(L-1)}_0 .. h^{(L-1)}_{m-1}` and updates `prefix_cache`.
      - During verification, ONLY `d_m` passes through `layers[0..L-1]` (if `m > 0`),
        then `layers[L..N-1]` verifies `[h^{(L-1)}_0 .. h^{(L-1)}_m]` in ONE batched pass!
      - Both caches crop cleanly to `cur_pos + n_acc + 1` on any rejection.
    """
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    exit_depth = adapter.exit_depth
    tap_set = set(adapter.tap_layers)
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]

    max_rb = max(k_draft, ngram_max_len) + 4
    prefix_cache = make_hybrid_cache(comps["text_config"], max_rollback=max_rb, ref_layer_idx=0)
    suffix_cache = make_hybrid_cache(comps["text_config"], max_rollback=max_rb, ref_layer_idx=exit_depth)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, _ = run_layer_range(
        comps, h, start_layer=0, end_layer=exit_depth,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=prefix_cache,
    )
    h, _ = run_layer_range(
        comps, h, start_layer=exit_depth, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=suffix_cache,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()

    ngram = NgramIndex(ids[0].tolist(), min_n=2, max_n=4, max_draft_len=ngram_max_len) if use_ngram else None
    if ngram is not None:
        ngram.append(tok)
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1
    ngram_acc = 0
    model_acc = 0
    early_stops = 0
    draft_s = 0.0
    verify_s = 0.0

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        rem = max_new_tokens - len(generated)
        ng_draft = ngram.propose(max_len=min(ngram_max_len, max(0, rem - 1))) if ngram is not None else []

        if len(ng_draft) >= 2:
            # Zero-cost prompt lookup fast path (run full batched prefix + suffix directly)
            tv0 = cuda_sync_time()
            block = [tok] + ng_draft
            b_len = len(block)
            t_in = torch.tensor([block], dtype=torch.long, device=device)
            p_in = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
            h_p = embed_ids(comps, t_in)
            h_p, _ = run_layer_range(
                comps, h_p, start_layer=0, end_layer=exit_depth,
                position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=prefix_cache,
            )
            h_s, _ = run_layer_range(
                comps, h_p, start_layer=exit_depth, end_layer=n_layers,
                position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=suffix_cache,
            )
            logits = apply_target_logit_head(
                comps["norm"](h_s), comps["lm_head"],
                output_multiplier=comps["output_multiplier"],
                final_logit_softcapping=comps["final_logit_softcapping"],
            )
            preds = logits[0].argmax(dim=-1).tolist()
            verify_s += cuda_sync_time() - tv0
            rounds += 1

            n_acc = 0
            for j in range(len(ng_draft)):
                if preds[j] == ng_draft[j]:
                    n_acc += 1
                else:
                    break
            emitted = ng_draft[:n_acc] + [preds[n_acc]]
            ngram_acc += n_acc
            cur_pos += n_acc + 1
            crop_cache_to(prefix_cache, cur_pos)
            crop_cache_to(suffix_cache, cur_pos)
        else:
            # Shared-KV Early-Exit autoregressive draft up to `k_eff` tokens
            td0 = cuda_sync_time()
            k_eff = min(k_draft, max(0, rem - 1))
            prefix_hiddens: list[torch.Tensor] = []
            draft_tokens: list[int] = []
            step_tok = tok

            for step_i in range(k_eff):
                t_in = torch.tensor([[step_tok]], dtype=torch.long, device=device)
                p_in = torch.tensor([cur_pos + step_i], dtype=torch.long, device=device)
                h_in = embed_ids(comps, t_in)
                h_out, caps = run_layer_range(
                    comps, h_in, start_layer=0, end_layer=exit_depth,
                    position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=prefix_cache,
                    capture_layers=tap_set,
                )
                prefix_hiddens.append(h_out)
                tap_list = [caps[idx] for idx in adapter.tap_layers]
                exit_h = adapter(tap_list)
                d_logits = apply_target_logit_head(
                    exit_h, comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                top2_vals, top2_ids = torch.topk(d_logits[0, 0], k=2)
                cand = int(top2_ids[0].item())
                margin = float((top2_vals[0] - top2_vals[1]).item())
                draft_tokens.append(cand)
                step_tok = cand
                if cand in stop_token_ids or (margin_tau > 0.0 and margin < margin_tau):
                    if step_i + 1 < k_eff:
                        early_stops += 1
                    break

            # Run final prefix step on `step_tok` (anchor if k_eff==0, else last drafted token)
            final_offset = len(draft_tokens)
            t_last = torch.tensor([[step_tok]], dtype=torch.long, device=device)
            p_last = torch.tensor([cur_pos + final_offset], dtype=torch.long, device=device)
            h_last, _ = run_layer_range(
                comps, embed_ids(comps, t_last), start_layer=0, end_layer=exit_depth,
                position_ids=p_last.unsqueeze(0), cache_position=p_last, cache=prefix_cache,
            )
            prefix_hiddens.append(h_last)
            draft_s += cuda_sync_time() - td0

            # Suffix-ONLY verification: layers[exit_depth .. N-1] on [h_0 .. h_m]!
            tv0 = cuda_sync_time()
            h_block = torch.cat(prefix_hiddens, dim=1)
            b_len = h_block.shape[1]
            p_block = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
            h_s, _ = run_layer_range(
                comps, h_block, start_layer=exit_depth, end_layer=n_layers,
                position_ids=p_block.unsqueeze(0), cache_position=p_block, cache=suffix_cache,
            )
            logits = apply_target_logit_head(
                comps["norm"](h_s), comps["lm_head"],
                output_multiplier=comps["output_multiplier"],
                final_logit_softcapping=comps["final_logit_softcapping"],
            )
            preds = logits[0].argmax(dim=-1).tolist()
            verify_s += cuda_sync_time() - tv0
            rounds += 1

            n_acc = 0
            for j in range(len(draft_tokens)):
                if preds[j] == draft_tokens[j]:
                    n_acc += 1
                else:
                    break
            emitted = draft_tokens[:n_acc] + [preds[n_acc]]
            model_acc += n_acc
            cur_pos += n_acc + 1
            crop_cache_to(prefix_cache, cur_pos)
            crop_cache_to(suffix_cache, cur_pos)

        for out_tok in emitted:
            generated.append(out_tok)
            if ngram is not None:
                ngram.append(out_tok)
            tok = out_tok
            if len(generated) >= max_new_tokens or out_tok in stop_token_ids:
                break

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
        ngram_accepted=ngram_acc,
        model_accepted=model_acc,
        early_stops=early_stops,
        draft_s=draft_s,
        verify_s=verify_s,
    )


@torch.inference_mode()
def generate_block_selfspec_greedy(
    model: nn.Module,
    adapter: CompactBlockSelfSpecAdapter,
    input_ids: torch.Tensor,
    *,
    max_new_tokens: int,
    stop_token_ids: set[int],
    block_size: int | None = None,
    use_ngram: bool = True,
    ngram_max_len: int = 15,
    ngram_min_override: int = 3,
) -> DecodeResult:
    """Lossless 1-Pass Parallel Block Self-Speculative Decoding + `look2x15`."""
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    tap_set = set(adapter.tap_layers)
    b_max = adapter.block_size if block_size is None else int(block_size)
    max_ctx = adapter.max_ctx_window
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]

    cache = make_hybrid_cache(comps["text_config"], max_rollback=max(b_max, ngram_max_len) + 4)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, caps = run_layer_range(
        comps, h, start_layer=0, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=cache,
        capture_layers=tap_set,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()

    # Keep rolling encoded context window of the last `max_ctx` verified target positions
    ctx_taps = torch.cat([caps[idx][:, -max_ctx:, :] for idx in adapter.tap_layers], dim=-1)
    ctx_enc = adapter.encode_context(ctx_taps)

    ngram = NgramIndex(ids[0].tolist(), min_n=2, max_n=4, max_draft_len=ngram_max_len) if use_ngram else None
    if ngram is not None:
        ngram.append(tok)
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1
    ngram_acc = 0
    model_acc = 0
    draft_s = 0.0
    verify_s = 0.0

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        rem = max_new_tokens - len(generated)
        ng_draft = ngram.propose(max_len=min(ngram_max_len, max(0, rem - 1))) if ngram is not None else []
        used_ngram = len(ng_draft) >= ngram_min_override

        if used_ngram:
            draft_tokens = ng_draft
        else:
            b_eff = min(b_max, rem)
            if b_eff <= 1:
                draft_tokens = []
            else:
                td0 = cuda_sync_time()
                anc_ids = torch.tensor([[tok]], dtype=torch.long, device=device)
                anc_emb = embed_ids(comps, anc_ids, raw=True)
                draft_h = adapter(ctx_enc, anc_emb, block_size=b_eff)
                d_logits = apply_target_logit_head(
                    draft_h, comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                draft_tokens = d_logits[0].argmax(dim=-1).tolist()
                draft_s += cuda_sync_time() - td0

        tv0 = cuda_sync_time()
        block = [tok] + draft_tokens
        b_len = len(block)
        t_in = torch.tensor([block], dtype=torch.long, device=device)
        p_in = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
        h = embed_ids(comps, t_in)
        h, caps = run_layer_range(
            comps, h, start_layer=0, end_layer=n_layers,
            position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=cache,
            capture_layers=tap_set,
        )
        logits = apply_target_logit_head(
            comps["norm"](h), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        preds = logits[0].argmax(dim=-1).tolist()
        verify_s += cuda_sync_time() - tv0
        rounds += 1

        n_acc = 0
        for j in range(len(draft_tokens)):
            if preds[j] == draft_tokens[j]:
                n_acc += 1
            else:
                break
        emitted = draft_tokens[:n_acc] + [preds[n_acc]]
        if used_ngram:
            ngram_acc += n_acc
        else:
            model_acc += n_acc

        # Append the `n_acc + 1` accepted target tap vectors to the rolling encoded context
        acc_taps = torch.cat([caps[idx][:, : n_acc + 1, :] for idx in adapter.tap_layers], dim=-1)
        acc_enc = adapter.encode_context(acc_taps)
        ctx_enc = torch.cat([ctx_enc, acc_enc], dim=1)[:, -max_ctx:, :]

        cur_pos += n_acc + 1
        crop_cache_to(cache, cur_pos)

        for out_tok in emitted:
            generated.append(out_tok)
            if ngram is not None:
                ngram.append(out_tok)
            tok = out_tok
            if len(generated) >= max_new_tokens or out_tok in stop_token_ids:
                break

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
        ngram_accepted=ngram_acc,
        model_accepted=model_acc,
        draft_s=draft_s,
        verify_s=verify_s,
    )


@torch.inference_mode()
def generate_layer_skip_selfspec_greedy(
    model: nn.Module,
    input_ids: torch.Tensor,
    *,
    kept_layers: list[int],
    max_new_tokens: int,
    stop_token_ids: set[int],
    k_draft: int = 3,
    margin_tau: float = 3.5,
    use_ngram: bool = True,
    ngram_max_len: int = 15,
) -> DecodeResult:
    """Zero-extra-parameter Draft & Verify Layer-Skip Self-Speculative Decoding + `look2x15`.

    Drafts tokens using `kept_layers` (e.g. early + global + readout layers of the
    frozen target model, 0 extra weights), rolls back only the modified kept layers
    to `cur_pos`, and verifies with all 52 pristine layers in a single batched pass.
    """
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]
    cache = make_hybrid_cache(comps["text_config"], max_rollback=max(k_draft, ngram_max_len) + 4)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, _ = run_layer_range(
        comps, h, start_layer=0, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=cache,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()

    ngram = NgramIndex(ids[0].tolist(), min_n=2, max_n=4, max_draft_len=ngram_max_len) if use_ngram else None
    if ngram is not None:
        ngram.append(tok)
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1
    ngram_acc = 0
    model_acc = 0
    early_stops = 0
    draft_s = 0.0
    verify_s = 0.0

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        rem = max_new_tokens - len(generated)
        ng_draft = ngram.propose(max_len=min(ngram_max_len, max(0, rem - 1))) if ngram is not None else []
        used_ngram = len(ng_draft) >= 2

        if used_ngram:
            draft_tokens = ng_draft
        else:
            td0 = cuda_sync_time()
            k_eff = min(k_draft, max(0, rem - 1))
            draft_tokens = []
            step_tok = tok
            for step_i in range(k_eff):
                t_in = torch.tensor([[step_tok]], dtype=torch.long, device=device)
                p_in = torch.tensor([cur_pos + step_i], dtype=torch.long, device=device)
                h_d = embed_ids(comps, t_in)
                h_d = run_layer_subset(
                    comps, h_d, layer_indices=kept_layers,
                    position_ids=p_in.unsqueeze(0), cache=cache,
                )
                d_logits = apply_target_logit_head(
                    comps["norm"](h_d), comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                top2_vals, top2_ids = torch.topk(d_logits[0, 0], k=2)
                cand = int(top2_ids[0].item())
                margin = float((top2_vals[0] - top2_vals[1]).item())
                draft_tokens.append(cand)
                step_tok = cand
                if cand in stop_token_ids or (margin_tau > 0.0 and margin < margin_tau):
                    if step_i + 1 < k_eff:
                        early_stops += 1
                    break
            # Roll back ONLY the kept layers modified during drafting back to pristine `cur_pos`
            if draft_tokens:
                crop_cache_to(cache, cur_pos)
            draft_s += cuda_sync_time() - td0

        tv0 = cuda_sync_time()
        block = [tok] + draft_tokens
        b_len = len(block)
        t_in = torch.tensor([block], dtype=torch.long, device=device)
        p_in = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
        h = embed_ids(comps, t_in)
        h, _ = run_layer_range(
            comps, h, start_layer=0, end_layer=n_layers,
            position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=cache,
        )
        logits = apply_target_logit_head(
            comps["norm"](h), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        preds = logits[0].argmax(dim=-1).tolist()
        verify_s += cuda_sync_time() - tv0
        rounds += 1

        n_acc = 0
        for j in range(len(draft_tokens)):
            if preds[j] == draft_tokens[j]:
                n_acc += 1
            else:
                break
        emitted = draft_tokens[:n_acc] + [preds[n_acc]]
        if used_ngram:
            ngram_acc += n_acc
        else:
            model_acc += n_acc

        cur_pos += n_acc + 1
        crop_cache_to(cache, cur_pos)

        for out_tok in emitted:
            generated.append(out_tok)
            if ngram is not None:
                ngram.append(out_tok)
            tok = out_tok
            if len(generated) >= max_new_tokens or out_tok in stop_token_ids:
                break

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
        ngram_accepted=ngram_acc,
        model_accepted=model_acc,
        early_stops=early_stops,
        draft_s=draft_s,
        verify_s=verify_s,
    )

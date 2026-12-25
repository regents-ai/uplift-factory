#!/usr/bin/env python3
"""End-to-end GPU runner for Techtree + Uplift Factory Drafter Synthesis.

Executes four disciplined, auditable stages on a single GPU:
  - Stage 0 (`probe`): Load frozen target model, verify 0-divergence split-layer
    KV-cache parity (`layers[0..L-1]` + `layers[L..N-1]` + rollback), and profile
    per-layer latency & zero-shot early-exit agreement to pick optimal `L*`.
  - Stage 1 (`traces`): Generate greedy teacher completions on the disjoint
    training + calibration prompt banks, caching compact prefix taps, 5-layer
    block taps, and exact `h_final` teacher states in host RAM / disk.
  - Stage 2 (`train`): Distill BOTH:
      (a) `MultiTapEarlyExitAdapter` (Arm 3, ~165 MB, `inkling-selfspec` 50% KL + 50% CE)
      (b) `CompactBlockSelfSpecAdapter` (Arm 4, ~385 MB, 2-layer parallel block drafter)
    using FP32 AdamW master weights/states, validating & calibrating `(K, tau)`
    and `block_size` strictly on the held-out calibration split (never eval).
  - Stage 3 (`bench`): Run the pre-registered 5-arm paired lossless benchmark
    on the sealed held-out evaluation prompts (alternating arm order, outer
    CUDA-synced timer, exact greedy parity + near-tie margin audit):
      1. `stock`
      2. `ngram_lookup` (`look2x15`)
      3. `self_spec_early_exit` (Early-Exit + `look2x15`)
      4. `self_spec_block_adapter` (Compact 2-Layer Block + `look2x15`)
      5. `meta_dflash2` (Optional external DFlash-2 assistant, e.g. Meta's 5.5 GB drafter)

Emits customer-safe `benchmark_report.json` (`techtree.drafter-benchmark.v1`),
adapter `.safetensors`, and SHA-256 artifact manifests. Zero internal COGS/CU keys.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file as load_safetensors
from safetensors.torch import save_file as save_safetensors

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from early_exit_selfspec import (
    CompactBlockSelfSpecAdapter,
    DecodeResult,
    MultiTapEarlyExitAdapter,
    apply_target_logit_head,
    chunked_kl_ce_loss,
    crop_cache_to,
    cuda_sync_time,
    embed_ids,
    generate_block_selfspec_greedy,
    generate_early_exit_selfspec_greedy,
    generate_layer_skip_selfspec_greedy,
    generate_ngram_lookup_greedy,
    generate_stock_greedy,
    make_hybrid_cache,
    run_layer_range,
    run_layer_subset,
    unwrap_text_components,
)
from paired_bench import audit_lossless_parity, summarize_paired_benchmark
from prompts import (
    CALIBRATION_PROMPTS,
    SEALED_EVAL_PROMPTS,
    build_training_prompts,
    verify_disjoint_splits,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(4 << 20):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def format_prompt_ids(tokenizer: Any, prompt: str, reasoning: str = "low") -> torch.Tensor:
    messages = [{"role": "user", "content": prompt}]
    tpl = str(getattr(tokenizer, "chat_template", "") or "")
    kwargs: dict[str, Any] = {"tokenize": False, "add_generation_prompt": True}
    if "reasoning_effort" in tpl:
        kwargs["reasoning_effort"] = reasoning
    elif "reasoning_strength" in tpl:
        kwargs["reasoning_strength"] = reasoning
    elif "enable_thinking" in tpl:
        kwargs["enable_thinking"] = False
    try:
        rendered = tokenizer.apply_chat_template(messages, **kwargs)
    except Exception:
        rendered = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    return tokenizer.encode(rendered, return_tensors="pt", add_special_tokens=False)


def get_stop_token_ids(model: nn.Module, tokenizer: Any) -> set[int]:
    ids: set[int] = set()
    for src in (getattr(model.generation_config, "eos_token_id", None), tokenizer.eos_token_id):
        if isinstance(src, int):
            ids.add(src)
        elif isinstance(src, (list, tuple, set)):
            ids.update(int(x) for x in src if x is not None)
    text_cfg = getattr(model.config, "text_config", model.config)
    cfg_eos = getattr(text_cfg, "eos_token_id", None)
    if isinstance(cfg_eos, int):
        ids.add(cfg_eos)
    elif isinstance(cfg_eos, (list, tuple)):
        ids.update(int(x) for x in cfg_eos if x is not None)
    return ids


def load_target_model(model_id: str, *, quant4: bool = True, offload_embed_cpu: bool = True) -> tuple[nn.Module, Any]:
    from transformers import (
        AutoConfig,
        AutoModelForCausalLM,
        AutoModelForImageTextToText,
        AutoTokenizer,
        BitsAndBytesConfig,
    )

    cfg = AutoConfig.from_pretrained(model_id)
    is_vlm = hasattr(cfg, "vision_config") and cfg.vision_config is not None

    load_kwargs: dict[str, Any] = {
        "attn_implementation": "sdpa",
        "dtype": torch.bfloat16,
        "low_cpu_mem_usage": True,
    }
    if quant4:
        load_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
            llm_int8_enable_fp32_cpu_offload=True,
            llm_int8_skip_modules=[
                "lm_head",
                "embed_tokens",
                "vision_tower",
                "vision_adapter",
                "vision_projection",
            ],
        )
        if is_vlm:
            dev_map: dict[str, Any] = {
                "model.vision_tower": "cpu",
                "model.vision_adapter": "cpu",
                "model.vision_projection": "cpu",
                "model.language_model.embed_tokens": "cpu" if offload_embed_cpu else 0,
                "model.language_model.layers": 0,
                "model.language_model.norm": 0,
                "model.language_model.rotary_emb": 0,
                "lm_head": 0,
            }
        else:
            dev_map = {
                "model.embed_tokens": "cpu" if offload_embed_cpu else 0,
                "model.layers": 0,
                "model.norm": 0,
                "model.rotary_emb": 0,
                "lm_head": 0,
            }
        load_kwargs["device_map"] = dev_map
    else:
        load_kwargs["device_map"] = "cuda:0"

    t0 = time.time()
    print(f"[load] Loading {model_id} (quant4={quant4}, offload_embed_cpu={offload_embed_cpu})...", flush=True)
    if is_vlm:
        model = AutoModelForImageTextToText.from_pretrained(model_id, **load_kwargs)
        # Drop unused vision modules for text-only speculative synthesis to reclaim host RAM
        for attr in ("vision_tower", "vision_adapter", "vision_projection"):
            if hasattr(model.model, attr):
                setattr(model.model, attr, None)
        gc.collect()
    else:
        model = AutoModelForCausalLM.from_pretrained(model_id, **load_kwargs)
    # Detach Accelerate's CPU-offload hook on embed_tokens so lookups slice rows on CPU (13 KB)
    # instead of copying the entire 2.69 GB embedding table over PCIe every forward step.
    emb_mod = unwrap_text_components(model)["embed_tokens"]
    hook = getattr(emb_mod, "_hf_hook", None)
    if hook is not None and getattr(hook, "weights_map", None) is not None:
        from accelerate.hooks import remove_hook_from_module

        real_w = hook.weights_map["weight"].detach().to(device="cpu", dtype=torch.bfloat16).contiguous()
        remove_hook_from_module(emb_mod, recurse=True)
        emb_mod.weight = nn.Parameter(real_w, requires_grad=False)
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    torch.cuda.empty_cache()
    alloc_gb = torch.cuda.memory_allocated() / 1e9
    res_gb = torch.cuda.memory_reserved() / 1e9
    print(f"[load] Ready in {time.time() - t0:.1f}s | VRAM alloc={alloc_gb:.2f} GB, reserved={res_gb:.2f} GB", flush=True)
    tok = AutoTokenizer.from_pretrained(model_id)
    return model, tok


def stage0_probe_and_parity(model: nn.Module, tokenizer: Any, out_dir: Path) -> dict[str, Any]:
    """Verify exact split-layer + rollback parity and profile layer latencies & zero-shot agreement."""
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    stop_ids = get_stop_token_ids(model, tokenizer)

    probe_text = CALIBRATION_PROMPTS[0]["prompt"]
    input_ids = format_prompt_ids(tokenizer, probe_text).to(device)
    print(f"[stage0] Probe prompt len={input_ids.shape[1]} tokens, n_layers={n_layers}", flush=True)

    # 1. Exact split-layer + KV rollback parity check against stock serial decoding
    stock_res = generate_stock_greedy(model, input_ids, max_new_tokens=64, stop_token_ids=stop_ids)
    # Use a zero-initialized MultiTapEarlyExitAdapter at L=8 to exercise full split-prefix + suffix + rollback!
    dummy_adapter = MultiTapEarlyExitAdapter(
        comps["text_config"].hidden_size, [3, 7], bottleneck_dim=256, mlp_dim=512
    ).to(device=device, dtype=torch.bfloat16).eval()
    split_res = generate_early_exit_selfspec_greedy(
        model, dummy_adapter, input_ids, max_new_tokens=64, stop_token_ids=stop_ids,
        k_draft=4, margin_tau=0.0, use_ngram=False,
    )
    ng_res = generate_ngram_lookup_greedy(model, input_ids, max_new_tokens=64, stop_token_ids=stop_ids)
    del dummy_adapter
    torch.cuda.empty_cache()

    split_parity = audit_lossless_parity(stock_res.tokens, split_res.tokens)
    ng_parity = audit_lossless_parity(stock_res.tokens, ng_res.tokens)
    print(
        f"[stage0] Stock 64-tok: {len(stock_res.tokens)/stock_res.wall_s:.2f} tok/s ({stock_res.wall_s:.2f}s) | "
        f"split_exact={split_parity['exact_match']} (first_diff={split_parity['first_diff_pos']}) | "
        f"ngram_exact={ng_parity['exact_match']} (first_diff={ng_parity['first_diff_pos']})",
        flush=True,
    )

    # 2. Micro-benchmark full 52-layer verify latency across batch widths 1, 2, 4, 8, 16
    batch_timings_ms: dict[int, float] = {}
    for b_w in (1, 2, 4, 8, 16):
        c = make_hybrid_cache(comps["text_config"], max_rollback=24)
        p0 = torch.arange(32, device=device)
        with torch.inference_mode():
            run_layer_range(
                comps, embed_ids(comps, input_ids[:, :32]),
                start_layer=0, end_layer=n_layers,
                position_ids=p0.unsqueeze(0), cache_position=p0, cache=c,
            )
            # Warmup 2x then time 5x
            times = []
            for rep in range(7):
                crop_cache_to(c, 32)
                toks = torch.full((1, b_w), 100, dtype=torch.long, device=device)
                pb = torch.arange(32, 32 + b_w, device=device)
                ts = cuda_sync_time()
                h, _ = run_layer_range(
                    comps, embed_ids(comps, toks),
                    start_layer=0, end_layer=n_layers,
                    position_ids=pb.unsqueeze(0), cache_position=pb, cache=c,
                )
                _ = apply_target_logit_head(
                    comps["norm"](h), comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                dt = (cuda_sync_time() - ts) * 1000.0
                if rep >= 2:
                    times.append(dt)
        batch_timings_ms[b_w] = round(sum(times) / len(times), 2)

    # 3. Profile prefix(0..L) + lm_head vs suffix(L..N) timings & zero-shot top-1 agreement
    depth_profiles: dict[int, dict[str, Any]] = {}
    full_seq = torch.cat([input_ids, torch.tensor([stock_res.tokens], device=device)], dim=1)
    cap_all = {3, 7, 11, 15, 23, 31, n_layers - 1}
    with torch.inference_mode():
        c_zs = make_hybrid_cache(comps["text_config"], max_rollback=4)
        p_all = torch.arange(full_seq.shape[1], device=device)
        h_fin, caps = run_layer_range(
            comps, embed_ids(comps, full_seq),
            start_layer=0, end_layer=n_layers,
            position_ids=p_all.unsqueeze(0), cache_position=p_all, cache=c_zs,
            capture_layers=cap_all,
        )
        t_logits = apply_target_logit_head(
            comps["norm"](h_fin[:, input_ids.shape[1] :, :]), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        t_top1 = t_logits.argmax(dim=-1)
        for L in (4, 8, 12, 16, 24, 32):
            if L - 1 not in caps:
                continue
            z_logits = apply_target_logit_head(
                comps["norm"](caps[L - 1][:, input_ids.shape[1] :, :]), comps["lm_head"],
                output_multiplier=comps["output_multiplier"],
                final_logit_softcapping=comps["final_logit_softcapping"],
            )
            zs_agree = float((z_logits.argmax(dim=-1) == t_top1).float().mean().item())
            # Time 1-token prefix + lm_head vs 5-token suffix
            c_p = make_hybrid_cache(comps["text_config"], max_rollback=8, ref_layer_idx=0)
            c_s = make_hybrid_cache(comps["text_config"], max_rollback=8, ref_layer_idx=L)
            p0 = torch.arange(32, device=device)
            hp0, _ = run_layer_range(comps, embed_ids(comps, input_ids[:, :32]), start_layer=0, end_layer=L, position_ids=p0.unsqueeze(0), cache_position=p0, cache=c_p)
            run_layer_range(comps, hp0, start_layer=L, end_layer=n_layers, position_ids=p0.unsqueeze(0), cache_position=p0, cache=c_s)
            p_ms, s_ms = [], []
            for rep in range(6):
                crop_cache_to(c_p, 32)
                crop_cache_to(c_s, 32)
                t1 = torch.full((1, 1), 100, dtype=torch.long, device=device)
                p1 = torch.tensor([32], device=device)
                ts = cuda_sync_time()
                hp, _ = run_layer_range(comps, embed_ids(comps, t1), start_layer=0, end_layer=L, position_ids=p1.unsqueeze(0), cache_position=p1, cache=c_p)
                _ = apply_target_logit_head(comps["norm"](hp), comps["lm_head"], output_multiplier=comps["output_multiplier"], final_logit_softcapping=comps["final_logit_softcapping"])
                dt_p = (cuda_sync_time() - ts) * 1000.0
                # 5-token suffix verify
                h5 = hp.expand(1, 5, -1).contiguous()
                p5 = torch.arange(32, 37, device=device)
                ts2 = cuda_sync_time()
                hs, _ = run_layer_range(comps, h5, start_layer=L, end_layer=n_layers, position_ids=p5.unsqueeze(0), cache_position=p5, cache=c_s)
                _ = apply_target_logit_head(comps["norm"](hs), comps["lm_head"], output_multiplier=comps["output_multiplier"], final_logit_softcapping=comps["final_logit_softcapping"])
                dt_s = (cuda_sync_time() - ts2) * 1000.0
                if rep >= 2:
                    p_ms.append(dt_p)
                    s_ms.append(dt_s)
            depth_profiles[L] = {
                "zero_shot_top1_agree": round(zs_agree, 4),
                "prefix_plus_lmhead_1tok_ms": round(sum(p_ms) / len(p_ms), 2),
                "suffix_5tok_ms": round(sum(s_ms) / len(s_ms), 2),
            }

    # Measure lm_head alone (batch 1 vs batch 8)
    lm_head_ms: dict[int, float] = {}
    with torch.inference_mode():
        for bw in (1, 8):
            dummy_h = torch.randn(1, bw, comps["text_config"].hidden_size, device=device, dtype=torch.bfloat16)
            times = []
            for rep in range(10):
                ts = cuda_sync_time()
                _ = apply_target_logit_head(dummy_h, comps["lm_head"], output_multiplier=comps["output_multiplier"], final_logit_softcapping=comps["final_logit_softcapping"])
                dt = (cuda_sync_time() - ts) * 1000.0
                if rep >= 3:
                    times.append(dt)
            lm_head_ms[bw] = round(sum(times) / len(times), 2)

    probe = {
        "split_parity": split_parity,
        "ngram_parity": ng_parity,
        "batch_verify_ms": batch_timings_ms,
        "lm_head_ms": lm_head_ms,
        "depth_profiles": depth_profiles,
        "vram_allocated_gb": round(torch.cuda.memory_allocated() / 1e9, 3),
    }
    (out_dir / "stage0_probe.json").write_text(json.dumps(probe, indent=2) + "\n")
    print("[stage0] Probe summary:", json.dumps(probe, indent=2), flush=True)
    return probe


def stage1_collect_teacher_traces(
    model: nn.Module,
    tokenizer: Any,
    *,
    early_exit_taps: list[int],
    block_taps: list[int],
    out_dir: Path,
    train_limit: int = 80,
    max_new_tokens: int = 224,
) -> dict[str, Any]:
    """Generate teacher completions and cache compact hidden-state tensors for fast KL+CE distillation."""
    cache_path = out_dir / "teacher_cache.pt"
    if cache_path.exists():
        print(f"[stage1] Reusing existing teacher cache at {cache_path}", flush=True)
        return torch.load(cache_path, map_location="cpu", weights_only=False)

    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    stop_ids = get_stop_token_ids(model, tokenizer)
    all_taps = set(early_exit_taps) | set(block_taps)

    train_prompts = build_training_prompts()
    # Balanced selection across all 4 families up to train_limit
    by_fam: dict[str, list[dict[str, str]]] = {}
    for p in train_prompts:
        by_fam.setdefault(p["family"], []).append(p)
    selected_train: list[dict[str, str]] = []
    per_fam = max(1, train_limit // len(by_fam))
    for fam in sorted(by_fam):
        selected_train.extend(by_fam[fam][:per_fam])

    def _collect(items: list[dict[str, str]], split_name: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        tot_toks = 0
        t_start = time.time()
        for idx, item in enumerate(items, 1):
            in_ids = format_prompt_ids(tokenizer, item["prompt"]).to(device)
            # Use lossless prompt-lookup greedy (exact same teacher tokens, faster trace generation!)
            res = generate_ngram_lookup_greedy(
                model, in_ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids
            )
            gen_ids = res.tokens
            if len(gen_ids) < 16:
                continue
            full_ids = torch.cat([in_ids, torch.tensor([gen_ids], dtype=torch.long, device=device)], dim=1)
            prompt_len = in_ids.shape[1]
            seq_len = full_ids.shape[1]

            # Single teacher-forced prefill to extract exact target hidden states at every token position
            with torch.inference_mode():
                c = make_hybrid_cache(comps["text_config"], max_rollback=4)
                pos = torch.arange(seq_len, device=device)
                h_fin, caps = run_layer_range(
                    comps, embed_ids(comps, full_ids),
                    start_layer=0, end_layer=n_layers,
                    position_ids=pos.unsqueeze(0), cache_position=pos, cache=c,
                    capture_layers=all_taps,
                )
                h_final_norm = comps["norm"](h_fin)[0].to(dtype=torch.bfloat16, device="cpu")
                # Keep full sequence for block_taps (context includes prompt) and response slice for early_exit_taps
                ee_stack = torch.stack(
                    [caps[l][0, prompt_len - 1 : seq_len - 1].to(dtype=torch.bfloat16, device="cpu") for l in early_exit_taps],
                    dim=0,
                )  # [n_ee_taps, L_gen, H]
                blk_concat = torch.cat(
                    [caps[l][0].to(dtype=torch.bfloat16, device="cpu") for l in block_taps],
                    dim=-1,
                )  # [seq_len, 5*H]
                del c, h_fin, caps
            rows.append({
                "id": item["id"],
                "family": item["family"],
                "prompt_len": prompt_len,
                "full_ids": full_ids[0].cpu(),
                "ee_taps": ee_stack,
                "ee_h_final": h_final_norm[prompt_len - 1 : seq_len - 1].contiguous(),
                "ee_targets": full_ids[0, prompt_len : seq_len].cpu().contiguous(),
                "blk_taps": blk_concat,
                "h_final_all": h_final_norm,
            })
            tot_toks += len(gen_ids)
            if idx % 10 == 0 or idx == len(items):
                print(
                    f"[stage1:{split_name}] {idx}/{len(items)} prompts | {tot_toks} gen tokens | {time.time() - t_start:.1f}s",
                    flush=True,
                )
        return rows

    train_rows = _collect(selected_train, "train")
    cal_rows = _collect(CALIBRATION_PROMPTS, "cal")
    bundle = {
        "early_exit_taps": early_exit_taps,
        "block_taps": block_taps,
        "train": train_rows,
        "cal": cal_rows,
    }
    torch.save(bundle, cache_path)
    print(f"[stage1] Saved teacher cache ({len(train_rows)} train, {len(cal_rows)} cal) to {cache_path}", flush=True)
    return bundle


def stage2a_train_early_exit(
    model: nn.Module,
    cache_bundle: dict[str, Any],
    out_dir: Path,
    *,
    steps: int = 450,
    batch_tokens: int = 256,
    lr: float = 3e-4,
) -> tuple[MultiTapEarlyExitAdapter, dict[str, Any]]:
    """Train MultiTapEarlyExitAdapter with FP32 AdamW + 50% forward-KL + 50% CE."""
    comps = unwrap_text_components(model)
    device = comps["lm_head"].weight.device
    hidden_size = comps["text_config"].hidden_size
    tap_layers = cache_bundle["early_exit_taps"]

    adapter = MultiTapEarlyExitAdapter(
        hidden_size, tap_layers, bottleneck_dim=1024, mlp_dim=3072, num_blocks=1
    ).to(device=device, dtype=torch.float32)  # FP32 master weights + optimizer states!
    n_params = sum(p.numel() for p in adapter.parameters())
    print(f"[stage2a] Training MultiTapEarlyExitAdapter (taps={tap_layers}, params={n_params/1e6:.2f}M, ~{n_params*2/1e6:.1f} MB bf16)", flush=True)

    # Concatenate flat token arrays on CPU for fast random minibatch sampling
    train_rows = cache_bundle["train"]
    cal_rows = cache_bundle["cal"]
    n_taps = len(tap_layers)
    tr_taps = [torch.cat([r["ee_taps"][k] for r in train_rows], dim=0) for k in range(n_taps)]
    tr_hfin = torch.cat([r["ee_h_final"] for r in train_rows], dim=0)
    tr_tgt = torch.cat([r["ee_targets"] for r in train_rows], dim=0)
    cal_taps = [torch.cat([r["ee_taps"][k] for r in cal_rows], dim=0) for k in range(n_taps)]
    cal_hfin = torch.cat([r["ee_h_final"] for r in cal_rows], dim=0)
    cal_tgt = torch.cat([r["ee_targets"] for r in cal_rows], dim=0)
    n_tr = tr_tgt.shape[0]
    print(f"[stage2a] Dataset: {n_tr} train tokens, {cal_tgt.shape[0]} cal tokens", flush=True)

    opt = torch.optim.AdamW(adapter.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.05)

    def _eval_cal() -> tuple[float, float]:
        adapter.eval()
        with torch.no_grad():
            n_c = cal_tgt.shape[0]
            tot_kl, tot_acc = 0.0, 0.0
            for s in range(0, n_c, 256):
                e = min(n_c, s + 256)
                xs = [t[s:e].to(device=device, dtype=torch.bfloat16) for t in cal_taps]
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    sh = adapter(xs)
                _, kl, acc = chunked_kl_ce_loss(
                    sh.to(torch.bfloat16),
                    cal_hfin[s:e].to(device=device, dtype=torch.bfloat16),
                    cal_tgt[s:e].to(device=device),
                    comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                    chunk_tokens=128,
                )
                w = (e - s) / n_c
                tot_kl += kl * w
                tot_acc += acc * w
        adapter.train()
        return tot_kl, tot_acc

    t0 = time.time()
    init_kl, init_acc = _eval_cal()
    print(f"[stage2a] step 0/{steps} | cal KL={init_kl:.4f}, cal top1_agree={init_acc*100:.2f}%", flush=True)
    best_acc = -1.0
    best_state = None

    rng = torch.Generator().manual_seed(20261222)
    for step in range(1, steps + 1):
        idx = torch.randint(0, n_tr, (batch_tokens,), generator=rng)
        xs = [t[idx].to(device=device, dtype=torch.bfloat16) for t in tr_taps]
        th = tr_hfin[idx].to(device=device, dtype=torch.bfloat16)
        yt = tr_tgt[idx].to(device=device)

        opt.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            sh = adapter(xs)
        loss, kl, acc = chunked_kl_ce_loss(
            sh.to(torch.bfloat16), th, yt, comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
            kl_weight=0.5, ce_weight=0.5, chunk_tokens=128,
        )
        loss.backward()
        torch.nn.utils.clip_grad_norm_(adapter.parameters(), 1.0)
        opt.step()
        sched.step()

        if step % 90 == 0 or step == steps:
            c_kl, c_acc = _eval_cal()
            print(
                f"[stage2a] step {step}/{steps} ({time.time()-t0:.1f}s) | "
                f"train loss={loss.item():.4f} agree={acc*100:.1f}% | "
                f"cal KL={c_kl:.4f} agree={c_acc*100:.2f}%",
                flush=True,
            )
            if c_acc > best_acc:
                best_acc = c_acc
                best_state = {k: v.detach().to(dtype=torch.bfloat16, device="cpu") for k, v in adapter.state_dict().items()}

    if best_state is not None:
        adapter.load_state_dict(best_state)
    adapter = adapter.to(device=device, dtype=torch.bfloat16).eval()

    save_dir = out_dir / "early_exit_adapter"
    save_dir.mkdir(parents=True, exist_ok=True)
    wt_path = save_dir / "adapter.safetensors"
    save_safetensors({k: v.detach().cpu().contiguous() for k, v in adapter.state_dict().items()}, str(wt_path))
    meta = {
        **adapter.config_dict(),
        "params": n_params,
        "size_bytes": wt_path.stat().st_size,
        "sha256": sha256_file(wt_path),
        "init_cal_agree": round(init_acc, 4),
        "best_cal_agree": round(best_acc, 4),
        "train_seconds": round(time.time() - t0, 1),
    }
    (save_dir / "config.json").write_text(json.dumps(meta, indent=2) + "\n")
    return adapter, meta


def stage2b_train_block_adapter(
    model: nn.Module,
    cache_bundle: dict[str, Any],
    out_dir: Path,
    *,
    block_size: int = 8,
    draft_dim: int = 2048,
    num_layers: int = 2,
    steps: int = 600,
    batch_anchors: int = 24,
    lr: float = 3e-4,
) -> tuple[CompactBlockSelfSpecAdapter, dict[str, Any]]:
    """Train CompactBlockSelfSpecAdapter (2-layer parallel block drafter) via 50% KL + 50% CE."""
    comps = unwrap_text_components(model)
    device = comps["lm_head"].weight.device
    hidden_size = comps["text_config"].hidden_size
    tap_layers = cache_bundle["block_taps"]

    adapter = CompactBlockSelfSpecAdapter(
        hidden_size,
        tap_layers,
        block_size=block_size,
        draft_dim=draft_dim,
        num_layers=num_layers,
        num_heads=16,
        num_kv_heads=4,
        mlp_dim=draft_dim * 3,
        max_ctx_window=64,
    ).to(device=device, dtype=torch.float32)
    n_params = sum(p.numel() for p in adapter.parameters())
    print(
        f"[stage2b] Training CompactBlockSelfSpecAdapter (B={block_size}, layers={num_layers}, "
        f"dim={draft_dim}, taps={tap_layers}, params={n_params/1e6:.2f}M, ~{n_params*2/1e6:.1f} MB bf16)",
        flush=True,
    )

    train_rows = cache_bundle["train"]
    cal_rows = cache_bundle["cal"]
    max_ctx = adapter.max_ctx_window
    pred_len = block_size - 1

    # Build valid (row_idx, anchor_pos) indices where anchor_pos is inside generated tokens
    # and has at least `pred_len` following tokens.
    def _build_anchors(rows: list[dict[str, Any]]) -> list[tuple[int, int]]:
        anchors: list[tuple[int, int]] = []
        for r_idx, r in enumerate(rows):
            seq_len = int(r["full_ids"].shape[0])
            p_len = int(r["prompt_len"])
            # Include anchor at p_len (first gen token) through seq_len - block_size
            for s in range(max(1, p_len), seq_len - pred_len):
                anchors.append((r_idx, s))
        return anchors

    tr_anchors = _build_anchors(train_rows)
    cal_anchors = _build_anchors(cal_rows)
    print(f"[stage2b] Anchors: {len(tr_anchors)} train, {len(cal_anchors)} cal", flush=True)

    # Geometric offset weights favoring earlier draft tokens (matching DFlash: 0.85^k)
    offset_weights = torch.tensor(
        [0.85**k for k in range(pred_len)], device=device, dtype=torch.float32
    )
    offset_weights = offset_weights / offset_weights.mean()

    opt = torch.optim.AdamW(adapter.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.05)

    def _sample_batch(rows: list[dict[str, Any]], anchor_list: list[tuple[int, int]], chosen: list[int]):
        # Pad ctx to fixed `max_ctx` (left-padded with zeros if shorter, though prompts are >= 40 toks)
        ctx_list, anc_ids_list, th_list, tgt_list = [], [], [], []
        for idx in chosen:
            r_idx, s = anchor_list[idx]
            r = rows[r_idx]
            c_start = max(0, s - max_ctx)
            c_slice = r["blk_taps"][c_start:s]  # strictly < s!
            if c_slice.shape[0] < max_ctx:
                pad = torch.zeros(max_ctx - c_slice.shape[0], c_slice.shape[1], dtype=c_slice.dtype)
                c_slice = torch.cat([pad, c_slice], dim=0)
            ctx_list.append(c_slice)
            anc_ids_list.append(r["full_ids"][s : s + 1])
            th_list.append(r["h_final_all"][s : s + pred_len])
            tgt_list.append(r["full_ids"][s + 1 : s + 1 + pred_len])
        ctx_t = torch.stack(ctx_list, dim=0).to(device=device, dtype=torch.bfloat16)
        anc_ids = torch.stack(anc_ids_list, dim=0).to(device=device)
        anc_emb = embed_ids(comps, anc_ids, raw=True).to(dtype=torch.bfloat16)
        th = torch.stack(th_list, dim=0).to(device=device, dtype=torch.bfloat16)
        tgt = torch.stack(tgt_list, dim=0).to(device=device)
        return ctx_t, anc_emb, th, tgt

    def _eval_cal() -> dict[str, Any]:
        adapter.eval()
        rng_c = random.Random(2026)
        sample_idx = rng_c.sample(range(len(cal_anchors)), min(128, len(cal_anchors)))
        per_pos_hits = [0] * pred_len
        tot_n = 0
        expected_acc_sum = 0.0
        with torch.no_grad():
            for s0 in range(0, len(sample_idx), 16):
                batch_idx = sample_idx[s0 : s0 + 16]
                ctx_t, anc_emb, th, tgt = _sample_batch(cal_rows, cal_anchors, batch_idx)
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    ctx_enc = adapter.encode_context(ctx_t)
                    sh = adapter(ctx_enc, anc_emb, block_size=block_size)
                s_logits = apply_target_logit_head(
                    sh.to(torch.bfloat16), comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                t_logits = apply_target_logit_head(
                    th, comps["lm_head"],
                    output_multiplier=comps["output_multiplier"],
                    final_logit_softcapping=comps["final_logit_softcapping"],
                )
                s_top1 = s_logits.argmax(dim=-1)
                t_top1 = t_logits.argmax(dim=-1)
                matches = (s_top1 == t_top1).cpu()
                for k in range(pred_len):
                    per_pos_hits[k] += int(matches[:, k].sum().item())
                # Exact consecutive accepted length per anchor!
                consec = matches.to(torch.int32).cumprod(dim=-1).sum(dim=-1)
                expected_acc_sum += float(consec.sum().item())
                tot_n += matches.shape[0]
        adapter.train()
        per_pos_rate = [round(h / max(1, tot_n), 4) for h in per_pos_hits]
        return {
            "per_offset_agree": per_pos_rate,
            "mean_consec_accepted": round(expected_acc_sum / max(1, tot_n), 3),
        }

    t0 = time.time()
    init_cal = _eval_cal()
    print(f"[stage2b] step 0/{steps} | cal mean_consec={init_cal['mean_consec_accepted']:.3f}, offsets={init_cal['per_offset_agree']}", flush=True)

    rng = random.Random(20261222)
    best_consec = -1.0
    best_state = None
    best_cal = init_cal

    for step in range(1, steps + 1):
        chosen = [rng.randrange(len(tr_anchors)) for _ in range(batch_anchors)]
        ctx_t, anc_emb, th, tgt = _sample_batch(train_rows, tr_anchors, chosen)

        opt.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            ctx_enc = adapter.encode_context(ctx_t)
            sh = adapter(ctx_enc, anc_emb, block_size=block_size)  # [B, pred_len, H]

        # Compute offset-weighted chunked 50% forward-KL + 50% CE across all `pred_len` positions
        loss_total = sh.new_zeros((), dtype=torch.float32)
        for k in range(pred_len):
            lk, _, _ = chunked_kl_ce_loss(
                sh[:, k, :].to(torch.bfloat16),
                th[:, k, :],
                tgt[:, k],
                comps["lm_head"],
                output_multiplier=comps["output_multiplier"],
                final_logit_softcapping=comps["final_logit_softcapping"],
                kl_weight=0.5,
                ce_weight=0.5,
                chunk_tokens=batch_anchors,
            )
            loss_total = loss_total + (offset_weights[k] / pred_len) * lk

        loss_total.backward()
        torch.nn.utils.clip_grad_norm_(adapter.parameters(), 1.0)
        opt.step()
        sched.step()

        if step % 100 == 0 or step == steps:
            c_eval = _eval_cal()
            print(
                f"[stage2b] step {step}/{steps} ({time.time()-t0:.1f}s) | "
                f"loss={loss_total.item():.4f} | cal mean_consec={c_eval['mean_consec_accepted']:.3f} | "
                f"offsets={c_eval['per_offset_agree']}",
                flush=True,
            )
            if c_eval["mean_consec_accepted"] > best_consec:
                best_consec = c_eval["mean_consec_accepted"]
                best_cal = c_eval
                best_state = {k: v.detach().to(dtype=torch.bfloat16, device="cpu") for k, v in adapter.state_dict().items()}

    if best_state is not None:
        adapter.load_state_dict(best_state)
    adapter = adapter.to(device=device, dtype=torch.bfloat16).eval()

    save_dir = out_dir / "block_selfspec_adapter"
    save_dir.mkdir(parents=True, exist_ok=True)
    wt_path = save_dir / "adapter.safetensors"
    save_safetensors({k: v.detach().cpu().contiguous() for k, v in adapter.state_dict().items()}, str(wt_path))
    meta = {
        **adapter.config_dict(),
        "params": n_params,
        "size_bytes": wt_path.stat().st_size,
        "sha256": sha256_file(wt_path),
        "init_cal": init_cal,
        "best_cal": best_cal,
        "train_seconds": round(time.time() - t0, 1),
    }
    (save_dir / "config.json").write_text(json.dumps(meta, indent=2) + "\n")
    return adapter, meta


@torch.inference_mode()
def generate_dflash2_greedy(
    model: nn.Module,
    draft_model: nn.Module,
    input_ids: torch.Tensor,
    *,
    max_new_tokens: int,
    stop_token_ids: set[int],
    block_size: int | None = None,
) -> DecodeResult:
    """Lossless greedy DFlash-2 speculative decoder sharing our identical target forward path."""
    comps = unwrap_text_components(model)
    n_layers = len(comps["layers"])
    device = comps["lm_head"].weight.device
    ids = input_ids.to(device)
    prompt_len = ids.shape[1]
    b_max = draft_model.block_size if block_size is None else int(block_size)
    tap_ids = list(draft_model.target_layer_ids)
    tap_set = set(tap_ids)
    mask_token_id = int(draft_model.mask_token_id)
    emb_scale = float(getattr(draft_model.config, "dflash_config", {}).get("input_embedding_scale", 1.0))

    target_cache = make_hybrid_cache(comps["text_config"], max_rollback=b_max + 4)
    draft_cache = make_hybrid_cache(draft_model.config, max_rollback=b_max + 4)

    t0 = cuda_sync_time()
    pos = torch.arange(prompt_len, device=device)
    h = embed_ids(comps, ids)
    h, caps = run_layer_range(
        comps, h, start_layer=0, end_layer=n_layers,
        position_ids=pos.unsqueeze(0), cache_position=pos, cache=target_cache,
        capture_layers=tap_set,
    )
    logits = apply_target_logit_head(
        comps["norm"](h[:, -1:, :]), comps["lm_head"],
        output_multiplier=comps["output_multiplier"],
        final_logit_softcapping=comps["final_logit_softcapping"],
    )
    tok = int(logits[0, 0].argmax().item())
    t_first = cuda_sync_time()

    target_hidden = torch.cat([caps[l] for l in tap_ids], dim=-1)
    generated = [tok]
    cur_pos = prompt_len
    rounds = 1
    model_acc = 0
    draft_s = 0.0
    verify_s = 0.0

    while len(generated) < max_new_tokens and tok not in stop_token_ids:
        rem = max_new_tokens - len(generated)
        verify_size = min(b_max, rem)
        if verify_size > 1:
            td0 = cuda_sync_time()
            block_ids = torch.full((1, verify_size), mask_token_id, dtype=torch.long, device=device)
            block_ids[0, 0] = tok
            noise_emb = embed_ids(comps, block_ids, raw=True) * emb_scale
            ctx_len = target_hidden.shape[1]
            d_pos = torch.arange(cur_pos - ctx_len, cur_pos + verify_size, device=device).unsqueeze(0)
            draft_hidden = draft_model(
                target_hidden=target_hidden,
                noise_embedding=noise_emb,
                position_ids=d_pos,
                past_key_values=draft_cache,
                use_cache=True,
            )[:, 1 - verify_size :, :]
            crop_cache_to(draft_cache, cur_pos)
            draft_tokens_t, _, _ = draft_model.propose(
                draft_hidden,
                block_ids[:, 0],
                comps["lm_head"],
                0.0,
            )
            draft_tokens = draft_tokens_t[0].tolist()
            draft_s += cuda_sync_time() - td0
        else:
            draft_tokens = []

        tv0 = cuda_sync_time()
        block = [tok] + draft_tokens
        b_len = len(block)
        t_in = torch.tensor([block], dtype=torch.long, device=device)
        p_in = torch.arange(cur_pos, cur_pos + b_len, dtype=torch.long, device=device)
        h = embed_ids(comps, t_in)
        h, caps = run_layer_range(
            comps, h, start_layer=0, end_layer=n_layers,
            position_ids=p_in.unsqueeze(0), cache_position=p_in, cache=target_cache,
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
        model_acc += n_acc
        target_hidden = torch.cat([caps[l][:, : n_acc + 1, :] for l in tap_ids], dim=-1)

        cur_pos += n_acc + 1
        crop_cache_to(target_cache, cur_pos)

        for out_tok in emitted:
            generated.append(out_tok)
            tok = out_tok
            if len(generated) >= max_new_tokens or out_tok in stop_token_ids:
                break

    t1 = cuda_sync_time()
    return DecodeResult(
        tokens=generated,
        wall_s=t1 - t0,
        ttft_s=t_first - t0,
        rounds=rounds,
        model_accepted=model_acc,
        draft_s=draft_s,
        verify_s=verify_s,
    )


def compute_divergence_margin(
    model: nn.Module, input_ids: torch.Tensor, stock_tokens: list[int], pos_idx: int
) -> float:
    """Measure stock target's exact top1 - top2 logit margin at the first divergence token."""
    comps = unwrap_text_components(model)
    device = comps["lm_head"].weight.device
    prefix = torch.cat(
        [input_ids.to(device), torch.tensor([stock_tokens[:pos_idx]], dtype=torch.long, device=device)],
        dim=1,
    )
    with torch.inference_mode():
        c = make_hybrid_cache(comps["text_config"], max_rollback=4)
        p = torch.arange(prefix.shape[1], device=device)
        h, _ = run_layer_range(
            comps, embed_ids(comps, prefix),
            start_layer=0, end_layer=len(comps["layers"]),
            position_ids=p.unsqueeze(0), cache_position=p, cache=c,
        )
        logits = apply_target_logit_head(
            comps["norm"](h[:, -1:, :]), comps["lm_head"],
            output_multiplier=comps["output_multiplier"],
            final_logit_softcapping=comps["final_logit_softcapping"],
        )
        top2 = torch.topk(logits[0, 0].float(), k=2).values
        return float((top2[0] - top2[1]).item())


def stage3_paired_benchmark(
    model: nn.Module,
    tokenizer: Any,
    *,
    ee_adapter: MultiTapEarlyExitAdapter,
    ee_meta: dict[str, Any],
    blk_adapter: CompactBlockSelfSpecAdapter,
    blk_meta: dict[str, Any],
    assistant_model_id: str | None,
    out_dir: Path,
    eval_limit: int = 24,
    max_new_tokens: int = 256,
    quant4: bool = True,
) -> dict[str, Any]:
    """Run 5-way paired lossless benchmark on sealed held-out eval prompts with alternating arm order."""
    comps = unwrap_text_components(model)
    device = comps["lm_head"].weight.device
    stop_ids = get_stop_token_ids(model, tokenizer)

    # Calibrate best Layer-Skip subset (0 extra weights!) on 2 calibration prompts
    n_layers = len(comps["layers"])
    skip_candidates: list[tuple[str, list[int]]] = []
    if n_layers == 52:
        skip_candidates = [
            ("keep16_global", [0, 1, 2, 3, 7, 11, 15, 19, 23, 27, 35, 43, 48, 49, 50, 51]),
            ("keep19_all_global", [0, 1, 2, 3, 7, 11, 15, 19, 23, 27, 31, 35, 39, 43, 47, 48, 49, 50, 51]),
            ("keep26_half", sorted(set(list(range(0, 8)) + list(range(11, 48, 3)) + [47, 48, 49, 50, 51]))),
        ]
    else:
        step = max(2, n_layers // 12)
        skip_candidates = [
            ("keep_third", sorted(set([0, 1, 2, 3] + list(range(3, n_layers - 4, step)) + [n_layers - 4, n_layers - 3, n_layers - 2, n_layers - 1]))),
        ]

    best_skip_name, best_skip_layers = skip_candidates[0]
    best_skip_cfg = (3, 3.0)
    best_skip_tps = -1.0
    cal_skip_sample = CALIBRATION_PROMPTS[:2]
    for s_name, s_layers in skip_candidates:
        for k_try, tau_try in ((2, 3.0), (3, 3.5)):
            tot_toks, tot_s, tot_acc = 0, 0.0, 0
            for item in cal_skip_sample:
                ids = format_prompt_ids(tokenizer, item["prompt"]).to(device)
                r = generate_layer_skip_selfspec_greedy(
                    model, ids, kept_layers=s_layers, max_new_tokens=64,
                    stop_token_ids=stop_ids, k_draft=k_try, margin_tau=tau_try, use_ngram=False,
                )
                tot_toks += len(r.tokens)
                tot_s += r.wall_s
                tot_acc += r.model_accepted
            tps = tot_toks / max(tot_s, 1e-9)
            print(f"[cal:layer_skip] {s_name} ({len(s_layers)}L) K={k_try} tau={tau_try} -> {tps:.2f} tok/s (model_acc={tot_acc}/{tot_toks})", flush=True)
            if tps > best_skip_tps:
                best_skip_tps = tps
                best_skip_name = s_name
                best_skip_layers = s_layers
                best_skip_cfg = (k_try, tau_try)

    # Calibrate best (k_draft, margin_tau) for Early-Exit on 2 calibration prompts ONLY
    cal_sample = CALIBRATION_PROMPTS[:2]
    best_ee_cfg = (2, 2.5)
    best_ee_tps = -1.0
    for k_try, tau_try in ((1, 2.0), (2, 2.5), (3, 3.5)):
        tot_toks, tot_s = 0, 0.0
        for item in cal_sample:
            ids = format_prompt_ids(tokenizer, item["prompt"]).to(device)
            r = generate_early_exit_selfspec_greedy(
                model, ee_adapter, ids, max_new_tokens=64, stop_token_ids=stop_ids,
                k_draft=k_try, margin_tau=tau_try, use_ngram=True,
            )
            tot_toks += len(r.tokens)
            tot_s += r.wall_s
        tps = tot_toks / max(tot_s, 1e-9)
        print(f"[cal:early_exit] K={k_try}, tau={tau_try} -> {tps:.2f} tok/s", flush=True)
        if tps > best_ee_tps:
            best_ee_tps = tps
            best_ee_cfg = (k_try, tau_try)

    # Calibrate best block_size for CompactBlockSelfSpecAdapter on same 2 calibration prompts
    best_blk_size = blk_adapter.block_size
    best_blk_tps = -1.0
    for b_try in (4, blk_adapter.block_size):
        tot_toks, tot_s = 0, 0.0
        for item in cal_sample:
            ids = format_prompt_ids(tokenizer, item["prompt"]).to(device)
            r = generate_block_selfspec_greedy(
                model, blk_adapter, ids, max_new_tokens=64, stop_token_ids=stop_ids,
                block_size=b_try, use_ngram=True,
            )
            tot_toks += len(r.tokens)
            tot_s += r.wall_s
        tps = tot_toks / max(tot_s, 1e-9)
        print(f"[cal:block_adapter] B={b_try} -> {tps:.2f} tok/s", flush=True)
        if tps > best_blk_tps:
            best_blk_tps = tps
            best_blk_size = b_try

    # Load optional Meta official DFlash-2 assistant cleanly (4-bit if VRAM headroom < 6.5 GB, else full BF16)
    dflash_model = None
    dflash_meta: dict[str, Any] = {}
    if assistant_model_id:
        try:
            from dflash.model import DFlash2DraftModel
            from transformers import BitsAndBytesConfig

            torch.cuda.empty_cache()
            free_gb = (torch.cuda.mem_get_info()[0]) / 1e9
            use_4bit_draft = free_gb < 6.5
            print(f"[stage3] Free VRAM={free_gb:.2f} GB -> loading {assistant_model_id} (quant4={use_4bit_draft})", flush=True)
            d_kwargs: dict[str, Any] = {"attn_implementation": "sdpa", "dtype": torch.bfloat16}
            if use_4bit_draft:
                d_kwargs["quantization_config"] = BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=torch.bfloat16,
                    llm_int8_skip_modules=["candidate_selector"],
                )
                d_kwargs["device_map"] = {"": 0}
            vram_before = torch.cuda.memory_allocated()
            dflash_model = DFlash2DraftModel.from_pretrained(assistant_model_id, **d_kwargs)
            if not use_4bit_draft:
                dflash_model = dflash_model.to(device)
            dflash_model.eval()
            vram_delta = max(0, torch.cuda.memory_allocated() - vram_before)
            dflash_meta = {
                "assistant_model_id": assistant_model_id,
                "dtype": "nf4_4bit" if use_4bit_draft else "bfloat16",
                "vram_bytes": vram_delta,
                "block_size": int(dflash_model.block_size),
            }
            print(f"[stage3] DFlash-2 loaded | VRAM delta={vram_delta/1e9:.2f} GB, free={(torch.cuda.mem_get_info()[0])/1e9:.2f} GB", flush=True)
            # Smoke-test 16 tokens before adding to timed arm list
            warm_check = format_prompt_ids(tokenizer, CALIBRATION_PROMPTS[0]["prompt"]).to(device)
            _ = generate_dflash2_greedy(model, dflash_model, warm_check, max_new_tokens=16, stop_token_ids=stop_ids)
            print("[stage3] DFlash-2 smoke-test PASSED!", flush=True)
        except Exception as exc:
            print(f"[stage3] WARNING: DFlash-2 assistant failed to initialize/run ({exc!r}); continuing with Arms 1-4.", flush=True)
            dflash_model = None
            torch.cuda.empty_cache()

    # Select balanced subset of SEALED_EVAL_PROMPTS (6 per family for 24, or all 32)
    by_fam: dict[str, list[dict[str, str]]] = {}
    for p in SEALED_EVAL_PROMPTS:
        by_fam.setdefault(p["family"], []).append(p)
    eval_prompts: list[dict[str, str]] = []
    per_fam = max(1, eval_limit // len(by_fam))
    for fam in sorted(by_fam):
        eval_prompts.extend(by_fam[fam][:per_fam])

    arm_order = [
        "stock",
        "ngram_lookup",
        "self_spec_early_exit",
        "self_spec_layer_skip",
        "self_spec_block_adapter",
    ]
    if dflash_model is not None:
        arm_order.append("meta_dflash2")

    # Warmup 1 prompt on every arm before starting timed sealed evaluation
    warm_ids = format_prompt_ids(tokenizer, CALIBRATION_PROMPTS[0]["prompt"]).to(device)
    _ = generate_stock_greedy(model, warm_ids, max_new_tokens=16, stop_token_ids=stop_ids)
    _ = generate_ngram_lookup_greedy(model, warm_ids, max_new_tokens=16, stop_token_ids=stop_ids)
    _ = generate_early_exit_selfspec_greedy(model, ee_adapter, warm_ids, max_new_tokens=16, stop_token_ids=stop_ids, k_draft=best_ee_cfg[0], margin_tau=best_ee_cfg[1])
    _ = generate_layer_skip_selfspec_greedy(model, warm_ids, kept_layers=best_skip_layers, max_new_tokens=16, stop_token_ids=stop_ids, k_draft=best_skip_cfg[0], margin_tau=best_skip_cfg[1])
    _ = generate_block_selfspec_greedy(model, blk_adapter, warm_ids, max_new_tokens=16, stop_token_ids=stop_ids, block_size=best_blk_size)
    if dflash_model is not None:
        _ = generate_dflash2_greedy(model, dflash_model, warm_ids, max_new_tokens=16, stop_token_ids=stop_ids)

    records: list[dict[str, Any]] = []
    t_bench0 = time.time()

    for idx, item in enumerate(eval_prompts):
        ids = format_prompt_ids(tokenizer, item["prompt"]).to(device)
        # Rotate arm order every prompt to eliminate thermal/clock-drift bias!
        shift = idx % len(arm_order)
        run_order = arm_order[shift:] + arm_order[:shift]
        prompt_results: dict[str, DecodeResult] = {}

        for arm_id in run_order:
            if arm_id == "stock":
                res = generate_stock_greedy(model, ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids)
            elif arm_id == "ngram_lookup":
                res = generate_ngram_lookup_greedy(model, ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids)
            elif arm_id == "self_spec_early_exit":
                res = generate_early_exit_selfspec_greedy(
                    model, ee_adapter, ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids,
                    k_draft=best_ee_cfg[0], margin_tau=best_ee_cfg[1], use_ngram=True,
                )
            elif arm_id == "self_spec_layer_skip":
                res = generate_layer_skip_selfspec_greedy(
                    model, ids, kept_layers=best_skip_layers, max_new_tokens=max_new_tokens,
                    stop_token_ids=stop_ids, k_draft=best_skip_cfg[0], margin_tau=best_skip_cfg[1], use_ngram=True,
                )
            elif arm_id == "self_spec_block_adapter":
                res = generate_block_selfspec_greedy(
                    model, blk_adapter, ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids,
                    block_size=best_blk_size, use_ngram=True,
                )
            elif arm_id == "meta_dflash2":
                assert dflash_model is not None
                res = generate_dflash2_greedy(
                    model, dflash_model, ids, max_new_tokens=max_new_tokens, stop_token_ids=stop_ids,
                )
            else:
                raise ValueError(arm_id)
            prompt_results[arm_id] = res

        stock_toks = prompt_results["stock"].tokens
        line_parts = [f"{item['id']} ({item['family']})"]
        for arm_id in arm_order:
            r = prompt_results[arm_id]
            if arm_id == "stock":
                parity = {"exact_match": True, "lossless_verified": True, "status": "exact_match"}
            else:
                # NF4 bitsandbytes dispatches gemv (seq=1) vs dequant+cuBLAS gemm (seq>=2),
                # producing up to ~0.3125 (5 BF16 ULPs) logit jitter vs <0.08 in pure BF16.
                tie_thresh = 0.35 if quant4 else 0.08
                p0 = audit_lossless_parity(stock_toks, r.tokens, near_tie_margin_threshold=tie_thresh)
                if not p0["exact_match"] and p0["first_diff_pos"] is not None:
                    margin = compute_divergence_margin(model, ids, stock_toks, int(p0["first_diff_pos"]))
                    parity = audit_lossless_parity(
                        stock_toks, r.tokens,
                        near_tie_margin_threshold=tie_thresh,
                        divergence_margin=margin,
                    )
                else:
                    parity = p0

            records.append({
                "prompt_id": item["id"],
                "family": item["family"],
                "arm_id": arm_id,
                "wall_s": round(r.wall_s, 4),
                "ttft_s": round(r.ttft_s, 4),
                "generated_tokens": len(r.tokens),
                "rounds": r.rounds,
                "mean_accepted_per_round": round((len(r.tokens) / max(1, r.rounds)) - 1.0, 4),
                "ngram_accepted_tokens": r.ngram_accepted,
                "model_accepted_tokens": r.model_accepted,
                "draft_s": round(r.draft_s, 4),
                "verify_s": round(r.verify_s, 4),
                "exact_match": parity["exact_match"],
                "lossless_verified": parity["lossless_verified"],
                "parity_status": parity["status"],
                "first_diff_pos": parity.get("first_diff_pos"),
                "divergence_margin": parity.get("divergence_margin"),
            })
            sp = prompt_results["stock"].wall_s / max(r.wall_s, 1e-9)
            line_parts.append(f"{arm_id}={sp:.2f}x({'OK' if parity['lossless_verified'] else 'FAIL'})")

        print(f"[stage3] [{idx+1}/{len(eval_prompts)}] ({time.time()-t_bench0:.0f}s) " + " | ".join(line_parts), flush=True)

    gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
    arm_meta = {
        "stock": {"extra_bytes": 0, "strategy": "stock"},
        "ngram_lookup": {"extra_bytes": 0, "strategy": "ngram_prompt_lookup", "config": "look2x15"},
        "self_spec_early_exit": {
            "extra_bytes": ee_meta["size_bytes"],
            "strategy": "self_spec_early_exit",
            "exit_depth": ee_meta["exit_depth"],
            "tap_layers": ee_meta["tap_layers"],
            "k_draft": best_ee_cfg[0],
            "margin_tau": best_ee_cfg[1],
            "adapter_sha256": ee_meta["sha256"],
        },
        "self_spec_layer_skip": {
            "extra_bytes": 0,
            "strategy": "self_spec_layer_skip",
            "schedule_name": best_skip_name,
            "kept_layers": best_skip_layers,
            "num_kept_layers": len(best_skip_layers),
            "k_draft": best_skip_cfg[0],
            "margin_tau": best_skip_cfg[1],
        },
        "self_spec_block_adapter": {
            "extra_bytes": blk_meta["size_bytes"],
            "strategy": "self_spec_block_adapter",
            "block_size": best_blk_size,
            "num_layers": blk_meta["num_layers"],
            "draft_dim": blk_meta["draft_dim"],
            "tap_layers": blk_meta["tap_layers"],
            "adapter_sha256": blk_meta["sha256"],
        },
    }
    if dflash_model is not None:
        arm_meta["meta_dflash2"] = {
            "extra_bytes": dflash_meta["vram_bytes"],
            "strategy": "dflash2_block_draft",
            **dflash_meta,
        }

    report = summarize_paired_benchmark(
        records,
        model_id=model.config._name_or_path,
        hardware_label=f"{gpu_name} (4-bit NF4 target, BF16 lm_head)",
        arm_metadata=arm_meta,
    )
    (out_dir / "paired_records.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )
    (out_dir / "benchmark_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("[stage3] FINAL BENCHMARK REPORT:\n" + json.dumps(report, indent=2), flush=True)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Synthesize & benchmark lossless speculative drafters on GPU.")
    parser.add_argument("--model-id", default="meta-models/Muse-Glimmer-1.5-30B")
    parser.add_argument("--assistant-id", default="meta-models/Muse-Glimmer-1.5-30B-assistant")
    parser.add_argument("--out-dir", type=Path, default=Path("/content/work/drafter_run"))
    parser.add_argument("--quant4", action="store_true", default=True)
    parser.add_argument("--no-quant4", action="store_false", dest="quant4")
    parser.add_argument("--train-prompts", type=int, default=64)
    parser.add_argument("--train-max-tokens", type=int, default=200)
    parser.add_argument("--eval-prompts", type=int, default=24)
    parser.add_argument("--eval-max-tokens", type=int, default=256)
    parser.add_argument("--ee-steps", type=int, default=450)
    parser.add_argument("--blk-steps", type=int, default=600)
    parser.add_argument("--stage", choices=("all", "probe", "train", "bench"), default="all")
    args = parser.parse_args(argv)

    os.environ.setdefault("HF_HOME", "/content/hf_cache")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    split_info = verify_disjoint_splits()
    print(f"[init] Disjoint split check passed: {split_info}", flush=True)

    model, tokenizer = load_target_model(args.model_id, quant4=args.quant4, offload_embed_cpu=True)

    probe = stage0_probe_and_parity(model, tokenizer, args.out_dir)
    if args.stage == "probe":
        return 0

    if args.stage == "bench":
        device = unwrap_text_components(model)["lm_head"].weight.device
        ee_dir = args.out_dir / "early_exit_adapter"
        ee_meta = json.loads((ee_dir / "config.json").read_text(encoding="utf-8"))
        ee_adapter = MultiTapEarlyExitAdapter(
            ee_meta["hidden_size"],
            ee_meta["tap_layers"],
            bottleneck_dim=ee_meta["bottleneck_dim"],
            mlp_dim=ee_meta["mlp_dim"],
            num_blocks=ee_meta["num_blocks"],
        )
        ee_adapter.load_state_dict(load_safetensors(str(ee_dir / "adapter.safetensors")))
        ee_adapter = ee_adapter.to(device=device, dtype=torch.bfloat16).eval()

        blk_dir = args.out_dir / "block_selfspec_adapter"
        blk_meta = json.loads((blk_dir / "config.json").read_text(encoding="utf-8"))
        blk_adapter = CompactBlockSelfSpecAdapter(
            blk_meta["hidden_size"],
            blk_meta["tap_layers"],
            block_size=blk_meta["block_size"],
            draft_dim=blk_meta["draft_dim"],
            num_layers=blk_meta["num_layers"],
            num_heads=blk_meta["num_heads"],
            num_kv_heads=blk_meta["num_kv_heads"],
            mlp_dim=blk_meta["mlp_dim"],
            max_ctx_window=blk_meta["max_ctx_window"],
        )
        blk_adapter.load_state_dict(load_safetensors(str(blk_dir / "adapter.safetensors")))
        blk_adapter = blk_adapter.to(device=device, dtype=torch.bfloat16).eval()

        stage3_paired_benchmark(
            model,
            tokenizer,
            ee_adapter=ee_adapter,
            ee_meta=ee_meta,
            blk_adapter=blk_adapter,
            blk_meta=blk_meta,
            assistant_model_id=args.assistant_id or None,
            out_dir=args.out_dir,
            eval_limit=args.eval_prompts,
            max_new_tokens=args.eval_max_tokens,
            quant4=args.quant4,
        )
        return 0

    # Pick Early-Exit tap layers from Stage 0 (default L=8 global layers [3, 7] for 52-layer Muse-Glimmer,
    # keeping prefix cost low while preserving global attention context)
    n_layers = len(unwrap_text_components(model)["layers"])
    early_exit_taps = [3, 7] if n_layers >= 40 else [max(1, n_layers // 6 - 1), max(2, n_layers // 4 - 1)]
    block_taps = [1, 13, 25, 37, 49] if n_layers == 52 else [
        round(1 + i * (n_layers - 4) / 4) for i in range(5)
    ]

    cache_bundle = stage1_collect_teacher_traces(
        model,
        tokenizer,
        early_exit_taps=early_exit_taps,
        block_taps=block_taps,
        out_dir=args.out_dir,
        train_limit=args.train_prompts,
        max_new_tokens=args.train_max_tokens,
    )

    ee_adapter, ee_meta = stage2a_train_early_exit(
        model, cache_bundle, args.out_dir, steps=args.ee_steps
    )
    ee_adapter = ee_adapter.to("cpu")
    gc.collect()
    torch.cuda.empty_cache()

    blk_adapter, blk_meta = stage2b_train_block_adapter(
        model, cache_bundle, args.out_dir, steps=args.blk_steps, batch_anchors=16
    )
    # Release host RAM teacher cache before loading external DFlash-2 assistant
    del cache_bundle
    gc.collect()
    torch.cuda.empty_cache()
    ee_adapter = ee_adapter.to(device=unwrap_text_components(model)["lm_head"].weight.device, dtype=torch.bfloat16).eval()

    if args.stage == "train":
        return 0

    stage3_paired_benchmark(
        model,
        tokenizer,
        ee_adapter=ee_adapter,
        ee_meta=ee_meta,
        blk_adapter=blk_adapter,
        blk_meta=blk_meta,
        assistant_model_id=args.assistant_id or None,
        out_dir=args.out_dir,
        eval_limit=args.eval_prompts,
        max_new_tokens=args.eval_max_tokens,
        quant4=args.quant4,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

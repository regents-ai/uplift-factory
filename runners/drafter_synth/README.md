# Uplift Factory — Architecture-Aware Lossless Drafter Synthesis (`runners/drafter_synth`)

Synthesizes, distills, calibrates, and certifies lossless speculative decoding drafters for **any open-weight model** (and zero-training n-gram lookup for closed or ultra-tight-VRAM targets), inspired by [`inkling-selfspec`](https://github.com/TarunTomar122/inkling-selfspec) and [`DFlash-2`](https://github.com/z-lab/dflash).

## Strategy Router (`router.py`)

Given any Hugging Face `config.json`, `route_drafter_synthesis(...)` inspects depth, attention layout (hybrid SWA vs global), recurrence/loops, MoE routing, native MTP heads, vocabulary size (`lm_head` bandwidth share), and any VRAM overhead cap:

| Model Family | Primary Strategy | Fallback / Companion Arms |
|---|---|---|
| Looped Transformer (e.g. `Inkling-2`) | `self_spec_loop_pass` (Pass-1 KL+CE LoRA + `look2x15` + margin stop `tau`) | `ngram_prompt_lookup` |
| Dense / Hybrid-SWA (e.g. `Muse-Glimmer-1.5-30B`, `Qwen3.8-27B`, `Llama-3.1-8B`) | `self_spec_block_adapter` (2-layer compact parallel block-diffusion self-drafter, ~14x smaller than 5-layer DFlash-2, + `look2x15`) | `self_spec_early_exit` (Frozen-Prefix Shared-KV Multi-Tap Early-Exit, ~165 MB, suffix-only verify) → `ngram_prompt_lookup` |
| Sparse MoE (with native MTP, e.g. `Qwen4-35B-A3B`) | `speculative_mtp` (native MTP calibration + `look2x15`) | `self_spec_block_adapter`, `moe_reduced_topk_selfspec` |
| Sparse MoE (without native MTP) | `self_spec_block_adapter` | `moe_reduced_topk_selfspec`, `ngram_prompt_lookup` |
| Closed API / Black-box | `ngram_prompt_lookup` (`look2x15`, zero training, zero extra VRAM) | — |

## Lossless Verification Contract (`paired_bench.py`)

Every synthesized drafter must clear all six certification gates before promotion:
1. **Strict split disjointness**: SHA-256 check across training, calibration, and sealed evaluation prompts (`prompts.py`).
2. **Exact greedy parity + near-tie margin audit**: 100% token identity against stock serial decoding on the identical GPU; any divergence is audited against the stock target's own top-1 vs top-2 logit margin (`< 0.08` for BF16/FP16; `< 0.35` for NF4/INT4 `gemv`-vs-`gemm` quantized targets) to reject genuine decoder defects.
3. **Alternating arm order + single outer CUDA-synced timer**: eliminates thermal throttling and GPU clock-ramp bias across arms.
4. **Mandatory `ngram_lookup` (`look2x15`) control bar**: every trained neural drafter must beat **both** stock decoding and zero-training `look2x15` before earning promotion.
5. **Family-stratified paired bootstrap 95% CI + paired sign-flip & McNemar tests**: requires the lower 95% CI bound on wall-clock speedup to clear the minimum speedup bar (`>= 1.10x`, `p < 0.05`).
6. **Customer-safe receipts**: emits `techtree.drafter-benchmark.v1` with SHA-256 artifact digests and blocks internal compute/COGS fields.

## Reference Benchmark: `meta-models/Muse-Glimmer-1.5-30B` (NVIDIA L4 24 GB, 16 Sealed Prompts × 160 Tokens)

| Arm | Extra VRAM | Tok/s | Wall Speedup (95% CI) | Tok / Round | NF4 Parity (`≤ 0.35` margin) |
|---|---:|---:|---:|---:|---:|
| `stock` (4-bit NF4, BF16 `lm_head`) | `0 MB` | `6.17` | `1.00×` | `1.00` | `16/16` |
| `ngram_lookup` (`look2x15`) | `0 MB` | `8.01` | **`1.30×`** `[1.24, 1.36]` | `1.32` | `16/16` (max margin `0.2500`) |
| `self_spec_early_exit` (`L=8`, `164 MB`, 7.7k tok) | `163.6 MB` | `7.29` | `1.18×` `[1.13, 1.24]` | `1.54` | `16/16` (max margin `0.3125`) |
| `self_spec_layer_skip` (`25/52L` frozen) | `0 MB` | `6.33` | `1.03×` `[0.98, 1.08]` | `1.58` | `16/16` (max margin `0.3125`) |
| `self_spec_block_adapter` (`2L`, `384 MB`, 7.3k anchors) | `383.9 MB` | `7.44` | `1.21×` `[1.15, 1.27]` | `1.42` | `16/16` (max margin `0.2500`) |
| `meta_dflash2` (`Muse-Glimmer-1.5-30B-assistant`, BF16) | `5,571.8 MB` | **`19.21`** | **`3.11×`** `[2.85, 3.45]` | **`4.27`** | `16/16` (max margin `0.3125`) |

## Quick Verification (Offline)

```bash
python3 runners/verify_drafter_synth.py
```

## Full GPU Synthesis & Multi-Arm Paired Benchmark

```bash
python3 runners/drafter_synth/train_and_bench.py \
  --model-id meta-models/Muse-Glimmer-1.5-30B \
  --assistant-id meta-models/Muse-Glimmer-1.5-30B-assistant \
  --out-dir ./glimmer_run
```

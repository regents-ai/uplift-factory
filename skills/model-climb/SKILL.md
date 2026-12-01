---
name: model-climb
description: Run a leaderboard-grade Model-Climb research loop through Uplift Factory and Techtree. Covers the Neon-orchestrator + Astra-xhigh-moonshot workflow, pre-GPU soundness & leakage gates, CU-capped Colab GPU execution with SHA-256 chunked transfers, surgical null-space RLVR (`delta.submission.v1` dense-diff), capacity-packing STE-W8A8 calibration (`delta.submission.v2` bundle), dead-end hypothesis tracking, and signed `techtree.model-climb.proof.v1alpha1` + `techtree.experiments.v1` proof emission.
---

# Model Climb (Uplift Factory + Techtree)

Use this workflow whenever hill-climbing a model on an external or internal benchmark
competition (such as Delta League `1b-arch` or `qwen35-08b-v1`) so every winning run,
ablation, and disproven hypothesis is executed, budgeted, verified, and attested through
Uplift Factory and Techtree.

## 1. Dual-Model Orchestration (Neon + Astra `xhigh`)

Split judgment from raw optimization:
- **Orchestrator (Gemini 4 Neon / main session):** Owns evaluation soundness, leakage
  hygiene, budget ceilings (`max_cu`), mechanistic failure autopsies, integration, and
  final verification. Never trusts an unverified report.
- **Moonshot Workers (GPT 6.2 Astra `model_reasoning_effort="xhigh"`):** Assigned bounded,
  measurable objectives with explicit acceptance gates and asked directly to propose
  unorthodox hypotheses (e.g., frequency-weighted hybrid quantization, absorbed
  SmoothQuant, null-space projected surgical RLVR) alongside CPU smoke tests.

## 2. Mandatory Pre-GPU Gates (0 CU Before Passing)

Never allocate a Colab GPU until all four checks pass locally:
1. **Eval Soundness & Parity:** Confirm local evaluation matches the official baseline
   harness and metric direction (`lower_is_better` vs `higher_is_better`).
2. **Mechanistic Autopsy:** Before training weights, inspect per-item failures of the
   current leader (format mismatches, truncation rates, precision-sensitive gates,
   out-of-domain drift).
3. **Pre-GPU Intake Gate:** Open the study through Uplift Factory so `preflight.py`
   verifies pinned `parent_version_id`, 64-hex `parent_content_hash`, zero overlap
   between `training_sources` and `eval_suite`, and track invariants:
   ```sh
   mix uplift_factory.model_climb_check <project> <study_folder> \
     --title "<title>" --company "<company>" --contact-name "<name>" --contact-email "<email>"
   ```
4. **Verifier & CPU Smoke Tests:** Run synthetic/WASI verifier checks and unit checks
   locally at `0 CU`.

## 3. Execution Tracks

Agree terms once the intake step reports `usable: yes`:

```sh
mix uplift_factory.agree <job_id> \
  --statement "<falsifiable hypothesis>" \
  --track weights|architecture \
  --backend local|colab \
  [--gpu auto|L4|G4|A100|H100 --max-cu 60.0 --rollout-max-tokens 4096] \
  --improvement-bar <bar> --level 0.05 --agreed-by "<operator>"
```

### Track A: `weights` (`runners/colab_gpu/train_nullspace_rlvr.py`)
- **Rollouts:** Batched `vLLM` `processed_logprobs` on-policy RLVR at `max_tokens >= 4096`
  (never train 8K-thinking models at cramped `<= 768` or `2048` caps that censor hard math).
- **Surgical Parameterization:** Update only mid-to-late output projections (e.g.,
  `layers.11..22` `mlp.down_proj`, `self_attn.o_proj`, `linear_attn.out_proj`). Keep
  readout layers (`layers.23.*`), `embed_tokens`, final `norm.weight`, and vision towers
  **bit-for-bit frozen**.
- **Null-Space Projection:** Project gradients orthogonal to top-24 ARC-train + MMLU-train
  activation directions so multiple-choice / log-likelihood benchmarks stay intact.
- **Multi-Seed Variance Cancellation & Shrinkage:** Train >= 2 seeds and evaluate both
  multi-seed soups and anchor shrinkage blends against the pinned parent.
- **Deliverable:** Emit `delta.submission.v1` `dense-diff` (5x smaller than `sparse-diff`
  on dense updates), assert `0` frozen-prefix violations, verify bit-for-bit
  `reconstruct()` equality across every tensor, and run `delta validate`.

### Track B: `architecture` (`runners/colab_gpu/pack_arch_bundle.py`)
- **Native W8A8 FP8 + Hybrid Gate Shielding:** Pack higher-capacity base weights under the
  exact byte cap with U8-safe safetensors bit storage (retagged `U8 -> F8_E4M3` in `/tmp`
  tmpfs at `materialize()` so CPU `check_safetensors(finite=True)` passes) and keep
  sensitive hybrid recurrence gates (`linear_attn.in_proj_a`, `in_proj_b`) in BF16.
- **Frequency-Weighted Hybrid Embedding Packing:** Allocate higher precision (INT6) to
  high-importance tokens covering >99% of multi-domain calibration mass and INT5 to tail
  rows to hit the byte cap tightly.
- **Pure-CE STE-W8A8 Scalar Calibration:** Freeze dense matrices and embedding codes;
  calibrate only the unquantized norm and decay scalars (`RMSNorm`, `A_log`, `dt_bias`)
  on balanced all-domain tokens with pure cross-entropy (avoiding top-K truncated KL tail
  collapse and small-data dense linear overfitting).
- **Hard Gates:** Enforce `bundle_bytes <= bundle_byte_cap`, 1,000-position Phase B audit
  (`0` failures, `penalty_nats_per_token == 0`), exact UTF-8 roundtrip, speed ratio below
  cap, and `delta validate`.

## 4. Colab Hygiene, Chunked Transfers & Dead-End Ledger

- Always run Colab GPUs through `ColabSession(gpu=..., max_cu=...)`: write-ahead
  `spend.json`, periodic live `max_cu` hard-brake checks, guaranteed `colab stop` on
  exit/SIGTERM/breach, and `download_chunked()` / `upload_chunked()` (`85 MB` SHA-256
  chunks) for weight bundles.
- Record every disproven hypothesis in `dead_ends.json` (`id`, `hypothesis`,
  `metric_delta`, `failure_mode`) so downstream agents never repeat failed lines.

## 5. Signed Techtree Proof & Customer Package

Every finished Model-Climb step automatically emits:
- `proof.model-climb.v1alpha1.json` — canonical RFC 8785 + pure-stdlib Ed25519 proof
  passing all 8 checks of `Regents.Techtree.ModelClimb.Proof.verify/1`.
- `experiment.catalog-entry.json` — schema-valid `techtree.experiments.v1` entry for
  `regents.sh/techtree/experiments`.
- `dead_ends.json` + `report.md`.

Re-verify or re-emit proofs anytime via `mix uplift_factory.emit_proof <job_id>` and
build the deterministic `uplift-package/2` archive via `mix uplift_factory.package <job_id>`.
Verify the offline customer package with `uv run --frozen python customer_model_climb_test.py`
inside the unpacked `rerun/` directory.

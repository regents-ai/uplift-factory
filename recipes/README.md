# Uplift Factory Recipes (Composable 3-Layer Overlays)

Inspired by Prime Intellect's `prime-rl/recipes` architecture and extended with `UpliftFactory.Epistemic`
frozen-contract receipts and train–serve numerical/parser parity checks.

Every runnable configuration composes three orthogonal TOML layers:

```text
recipes/
├── <model>/
│   ├── sft.toml              # Model-layer SFT settings (model ID, parsers, precision guards)
│   ├── dpo.toml              # Model-layer DPO settings
│   ├── rl.toml               # Model-layer RL settings (IPO mismatch guard, FP32 sensitive heads)
│   └── gpu/<mode>/<hw>.toml  # Compute overlay (L4, A100-40GB, A100-80GB, G4-96GB, H100, H200)
└── data/
    ├── sft/<domain>.toml     # SFT domain overlay (or fake.toml preflight fit gate)
    ├── dpo/<domain>.toml     # DPO domain overlay
    └── rl/<domain>.toml      # RL domain overlay (length penalty, timeout, eval interval, fake.toml)
```

## Composition

```bash
python3 -m runners.recipes.composer compose \
  @ recipes/qwen3.5-9b/rl.toml \
  @ recipes/qwen3.5-9b/gpu/rl/g4_96gb.toml \
  @ recipes/data/rl/writing_9b.toml
```

## Status Semantics (Honest Promotion Contract)

- **`tested`**: Verified end-to-end on real weights, real data, and held-out evaluation (with artifact receipts).
- **`fit_only`**: Passed the `fake.toml` trainer-fit preflight (memory ceiling + `>= 10%` MoE routing headroom + non-empty `completion_only_loss` check), not yet end-to-end evaluated.
- **`untested`**: Hardware overlay derived from an adjacent tested recipe; requires preflight fit before launching a full wave.
- **`community`**: Contributed or reference parity configuration.

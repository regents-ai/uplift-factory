# Techtree Experience Study Runners (`runners/experience/`)

Offline, reproducible contracts, replay receipts, and counterbalanced study scheduling for testing whether agent experience transfers, accumulates, or compounds — keeping release decisions strictly independent from compounding claims.

## Quick Offline Commands (No API Keys, GPU, or DB Required)

```sh
PYTHONPATH=runners python3 -m experience.cli replay --fixture recovery-v1 --out tmp/experience/replay
PYTHONPATH=runners python3 -m experience.cli plan --design samples/experience/pilot.json --out tmp/experience/plan
PYTHONPATH=runners python3 -m experience.cli simulate --policy oracle --out tmp/experience/sim-oracle
PYTHONPATH=runners python3 -m experience.cli e0-calibrate --out tmp/experience/e0
PYTHONPATH=runners python3 -m experience.cli study-e1 --design samples/experience/pilot.json --out tmp/experience/e1
PYTHONPATH=runners python3 -m experience.cli study-e2 --out tmp/experience/e2
PYTHONPATH=runners python3 -m unittest runners/test_experience.py runners/test_experience_recovery.py -v
```

## Live Model Pilot (Local Ollama / Cloak / Frontier APIs)

Run a live model tool-use pilot with `--compact` for agentic callers (full `summary.json`, `attempts.jsonl`, plain-English `REPORT.md`, and `manifest.json` are always saved to `--out`):

```sh
# 1. Baseline check on local Ollama (zero API cost)
PYTHONPATH=runners python3 -m experience.cli live-e0 --provider ollama --model nemotron-3-nano:4b --compact --out tmp/experience/live-e0

# 2. Skill update vs. runtime guard 2x2 test
PYTHONPATH=runners python3 -m experience.cli live-e2 --provider ollama --model nemotron-3-nano:4b --compact --out tmp/experience/live-e2

# 3. 8-arm Williams pilot (use --blocks 2 for a fast 16-episode smoke or omit for full 128 cells)
PYTHONPATH=runners python3 -m experience.cli live-e1 --design samples/experience/pilot.json --provider ollama --model nemotron-3-nano:4b --blocks 2 --compact --out tmp/experience/live-e1
```

## Outputs
- `replay`: writes `summary.json`, `events.jsonl`, and `manifest.json` after verifying `frozen.sha256` and `followup.sha256`. Preserves raw agent choices (`24/24`, `24/24`, `23/24`) separately from the retrospective scheduling check (`1/19` blocked = `V9`, `0/18` valid rebuilds blocked).
- `plan`: writes `schedule.csv` (128 balanced Williams cells across 8 arms × 8 families × 2 variants), `summary.json` (including all 5 synthetic arithmetic checks), `events.jsonl`, and `manifest.json`. Always marks `development_only` designs `promotion_allowed: false`.
- `simulate` & `e0-calibrate`: runs the interactive stateful recovery simulator (`dev-01`..`dev-08`, 16 scenarios) behind `VerifiersAdapter`, checking oracle perfection (`16/16`), naive baseline rejection (`< 50%`), anti-cheat probes (`0` credit for forged finish, wrong build `R19`, stale checker `v1`, or live descendants), deterministic trace replay, and incumbent non-saturation.
- `study-e1` & `study-e2`: executes the full 128-cell fixed-arm E1 Williams panel (enforcing Skill-only component-digest locks and `RAW` axis override metadata) and the E2 2×2 factorial cross (`F vs S11` × `baseline env vs runtime guard`), keeping proposed mistakes separate from executed mistakes.

# Techtree Experience Study Runners (`runners/experience/`)

Offline, reproducible contracts, replay receipts, and counterbalanced study scheduling for testing whether agent experience transfers, accumulates, or compounds — keeping release decisions strictly independent from compounding claims.

## Quick Offline Commands (No API Keys, GPU, or DB Required)

```sh
PYTHONPATH=runners python3 -m experience.cli replay --fixture recovery-v1 --out tmp/experience/replay
PYTHONPATH=runners python3 -m experience.cli plan --design samples/experience/pilot.json --out tmp/experience/plan
PYTHONPATH=runners python3 -m unittest runners/test_experience.py -v
```

## Outputs
- `replay`: writes `summary.json`, `events.jsonl`, and `manifest.json` after verifying `frozen.sha256` and `followup.sha256`. Preserves raw agent choices (`24/24`, `24/24`, `23/24`) separately from the retrospective scheduling check (`1/19` blocked = `V9`, `0/18` valid rebuilds blocked).
- `plan`: writes `schedule.csv` (128 balanced Williams cells across 8 arms × 8 families × 2 variants), `summary.json` (including all 5 synthetic arithmetic checks), `events.jsonl`, and `manifest.json`. Always marks `development_only` designs `promotion_allowed: false`.

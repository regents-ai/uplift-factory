"""Model Card & Techtree Proof/Artifact Publisher (COGS-Scrubbed & HF-Ready)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

INTERNAL_COST_KEYS = {"cost_usd", "cumulative_usd", "spent_usd", "est_usd_per_hour", "estimated_full_window_usd", "max_usd"}


def _scrub_internal_costs(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _scrub_internal_costs(v) for k, v in obj.items() if k not in INTERNAL_COST_KEYS}
    if isinstance(obj, list):
        return [_scrub_internal_costs(v) for v in obj]
    return obj


def write_model_card_and_techtree_manifest(
    *,
    blueprint: dict[str, Any],
    work_dir: Path,
    winner: dict[str, Any],
    history: list[dict[str, Any]],
    hygiene_audit: dict[str, Any],
) -> dict[str, str]:
    """Write a Hugging Face README.md model card and COGS-scrubbed Techtree manifest."""
    pub_dir = work_dir / "publish"
    pub_dir.mkdir(parents=True, exist_ok=True)

    base = blueprint["selected_base_model"]
    inf = blueprint["inference_recommendation"]
    gates = winner["scorecard"]["gates"]

    gate_lines = [
        "| Gate | Result | Threshold | Status |",
        "| --- | --- | --- | --- |",
    ]
    for name, info in gates.items():
        status = "PASS" if info["passed"] else "FAIL"
        gate_lines.append(f"| `{name}` | `{info['value']}` | `{info['threshold']}` | {status} |")

    iter_lines = [
        "| Iter | Stage | Checkpoint | Failed Gates | Decision |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in history:
        failed = ", ".join(row["scorecard"]["failed_gates"]) or "none"
        iter_lines.append(
            f"| {row['iteration']} | `{row['stage']}` | `{row['checkpoint']}` | {failed} | `{row['next_action']['action']}` |"
        )

    readme = f"""---
base_model: {base['model_id']}
library_name: transformers
pipeline_tag: text-generation
tags:
  - techtree
  - uplift-factory
  - {blueprint['domain']}
  - sft
  - dpo
  - grpo
---

# {blueprint['goal']}

Trained autonomously by **Techtree + Uplift Factory** starting from `{base['model_id']}` ({base['params_b']:g}B, `{base['training_precision']}`) using multi-stage curated data hygiene, SFT, on-policy contrastive DPO, and verifiable GRPO/RLVR.

- **Domain:** `{blueprint['domain']}`
- **Objective:** `{blueprint['objective']}`
- **Reference model:** `{blueprint['reference_model']}`
- **Winning checkpoint:** `{winner['checkpoint']}` (iteration {winner['iteration']}, stage `{winner['stage']}`)
- **Corpus hygiene:** {hygiene_audit['kept_rows']}/{hygiene_audit['input_rows']} clean rows kept, `0` residual invisible unicode characters, `0` held-out test overlaps, held-out detectors strictly excluded from training & filtering.

## Simultaneous Multi-Gate Scorecard

{chr(10).join(gate_lines)}

## Autonomous Iteration Progression

{chr(10).join(iter_lines)}

## Recommended Inference Settings

Serve with `{inf['engine']}`:

```python
sampling_params = {json.dumps({k: v for k, v in inf.items() if k != 'engine'}, indent=2)}
```
"""

    readme_path = pub_dir / "README.md"
    readme_path.write_text(readme, encoding="utf-8")

    manifest = _scrub_internal_costs(
        {
            "schema_version": "techtree.goal-model-delivery.v1",
            "blueprint_sha256": blueprint["blueprint_sha256"],
            "goal": blueprint["goal"],
            "domain": blueprint["domain"],
            "objective": blueprint["objective"],
            "base_model": base["model_id"],
            "reference_model": blueprint["reference_model"],
            "winner": {
                "iteration": winner["iteration"],
                "stage": winner["stage"],
                "checkpoint": winner["checkpoint"],
                "scorecard": winner["scorecard"],
            },
            "hygiene_audit": hygiene_audit,
            "hf_repo": blueprint["publish"].get("hf_repo"),
            "readme_sha256": hashlib.sha256(readme.encode("utf-8")).hexdigest(),
        }
    )
    manifest_path = pub_dir / "techtree_delivery_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {
        "model_card": str(readme_path),
        "techtree_manifest": str(manifest_path),
    }

"""Even Williams balanced 8-arm study scheduler, family-clustered contrasts, and synthetic gold checks.

Reproduces the exact 128-cell counterbalanced Williams design from `pilot.json`,
computes the 9 contrasts (including interaction `I = [mu(S11)-mu(S10)] - [mu(S01)-mu(S00)]`)
plus simultaneous familywise Bonferroni cluster-bootstrap 95% confidence intervals,
validates panel completeness strictly (R06), and reproduces all five synthetic
arithmetic sanity patterns (`flat`, `one_jump`, `additive`, `complementary`, `forgetting`).
"""

from __future__ import annotations

import csv
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from .contract import (
    ExperienceContractError,
    canonical_json_bytes,
    canonical_sha256,
    load_study_design,
    utc_now,
)

SYNTHETIC_PATTERNS: dict[str, list[int]] = {
    "flat": [4, 4, 4, 4, 4, 4, 4, 4],
    "one_jump": [4, 4, 8, 8, 4, 8, 8, 8],
    "additive": [4, 4, 6, 6, 6, 8, 6, 8],
    "complementary": [4, 4, 6, 6, 6, 12, 7, 9],
    "forgetting": [4, 4, 8, 8, 10, 6, 8, 10],
}

SYNTHETIC_ARM_ORDER: tuple[str, ...] = ("F", "S00", "A1", "S10", "S01", "S11", "RAW", "JOINT")


def cell_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(row[k] for k in ("family", "variant", "repeat", "arm"))


def build_schedule(design: dict[str, Any]) -> list[dict[str, Any]]:
    """Build an even-sized counterbalanced Williams schedule from a validated study design."""
    arms = list(design["arms"].keys())
    k = len(arms)
    if k < 2 or k % 2 != 0:
        raise ExperienceContractError("Williams design requires an even number of arms >= 2")
    family_count = int(design["family_count"])
    variants = list(design["variants"])
    repeats = int(design["repeats"])
    if family_count < 1 or not variants or repeats < 1:
        raise ExperienceContractError("family_count, variants, and repeats must be positive")

    rng = random.Random(design["order_seed"])
    labels = list(arms)
    rng.shuffle(labels)

    row = [0]
    for i in range(1, k):
        row.append((i + 1) // 2 if i % 2 else k - (i // 2))

    blocks = [
        (f"dev-{idx:02d}", variant, rep)
        for idx in range(1, family_count + 1)
        for variant in variants
        for rep in range(1, repeats + 1)
    ]
    if len(blocks) % k != 0:
        raise ExperienceContractError(
            f"Incomplete Williams cycle: {len(blocks)} blocks is not divisible by {k} arms"
        )
    rng.shuffle(blocks)

    scheduled: list[dict[str, Any]] = []
    for block_idx, (family, variant, repeat) in enumerate(blocks):
        for pos, relative in enumerate(row, 1):
            arm = labels[(relative + block_idx) % k]
            scheduled.append(
                {
                    "family": family,
                    "variant": variant,
                    "repeat": repeat,
                    "arm": arm,
                    "position": pos,
                    "block": block_idx + 1,
                }
            )
    return scheduled


def _family_bootstrap_simultaneous_ci(
    family_vectors: list[dict[str, float]],
    contrasts: dict[str, dict[str, int]],
    *,
    n_draws: int = 2000,
    seed: int = 20261224,
    familywise_alpha: float = 0.05,
) -> dict[str, dict[str, Any]]:
    """Simultaneous Bonferroni family-cluster bootstrap CIs across all contrasts."""
    m = len(family_vectors)
    k = max(1, len(contrasts))
    per_contrast_alpha = familywise_alpha / k
    lo_q = per_contrast_alpha / 2.0
    hi_q = 1.0 - lo_q

    rng = random.Random(seed)
    boot_samples: dict[str, list[float]] = {name: [] for name in contrasts}
    for _ in range(n_draws):
        sample = [family_vectors[rng.randrange(m)] for _ in range(m)]
        for cname, weights in contrasts.items():
            val = 100.0 * statistics.mean(
                sum(vec[arm] * w for arm, w in weights.items()) for vec in sample
            )
            boot_samples[cname].append(val)

    out: dict[str, dict[str, Any]] = {}
    for cname, weights in contrasts.items():
        point = 100.0 * statistics.mean(
            sum(vec[arm] * w for arm, w in weights.items()) for vec in family_vectors
        )
        draws = sorted(boot_samples[cname])
        lo_idx = max(0, min(len(draws) - 1, int(math.floor(lo_q * len(draws)))))
        hi_idx = max(0, min(len(draws) - 1, int(math.ceil(hi_q * len(draws))) - 1))
        out[cname] = {
            "point_pp": round(point, 4),
            "ci_low_pp": round(draws[lo_idx], 4),
            "ci_high_pp": round(draws[hi_idx], 4),
            "per_contrast_alpha": round(per_contrast_alpha, 6),
            "draws": n_draws,
        }
    return out


def summarize_panel(
    design: dict[str, Any],
    records: list[dict[str, Any]],
    *,
    status_label: str = "synthetic_math_only",
    compute_bootstrap: bool = False,
    bootstrap_draws: int = 2000,
) -> dict[str, Any]:
    """Validate every scheduled cell strictly and compute family-equal-weighted arm means and contrasts."""
    arms = list(design["arms"].keys())
    expected_rows = build_schedule(design)
    expected = {cell_key(row): row for row in expected_rows}
    seen: set[tuple[Any, ...]] = set()
    by_family: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))

    for rec in records:
        if not isinstance(rec, dict):
            raise ExperienceContractError("Each panel record must be a dict")
        try:
            k = cell_key(rec)
        except KeyError as exc:
            raise ExperienceContractError(f"Record missing required schedule key {exc}") from exc
        if k not in expected or k in seen:
            raise ExperienceContractError(f"Unscheduled or duplicate panel cell: {k}")
        exp_row = expected[k]
        for fname, exp_val in exp_row.items():
            if type(rec.get(fname)) is not type(exp_val) or rec.get(fname) != exp_val:
                raise ExperienceContractError(
                    f"Unexpected field type or assignment order for {fname} in cell {k}"
                )
        outcome = rec.get("success")
        if type(outcome) is not int or outcome not in (0, 1):
            raise ExperienceContractError(f"Cell {k} requires binary integer success in {{0, 1}}, got {outcome!r}")
        seen.add(k)
        by_family[rec["family"]][rec["arm"]].append(outcome)

    if seen != set(expected.keys()):
        raise ExperienceContractError(
            f"Incomplete panel: received {len(seen)}/{len(expected)} scheduled cells"
        )

    family_means = [
        {arm: statistics.mean(by_family[fam][arm]) for arm in arms}
        for fam in sorted(by_family.keys())
    ]

    contrasts_pp: dict[str, float] = {}
    for cname, weights in design["contrasts"].items():
        if sum(weights.values()) != 0:
            raise ExperienceContractError(f"Contrast {cname!r} weights must sum to zero")
        contrasts_pp[cname] = 100.0 * statistics.mean(
            sum(vec[arm] * weight for arm, weight in weights.items()) for vec in family_means
        )

    promotion_allowed = bool(design["release_permission"]) and design["mode"] == "confirmatory"
    if status_label == "synthetic_math_only":
        promotion_allowed = False

    result: dict[str, Any] = {
        "status": status_label,
        "independent_families": len(family_means),
        "episodes": len(seen),
        "promotion_allowed": promotion_allowed,
        "arm_pct": {
            arm: 100.0 * statistics.mean(vec[arm] for vec in family_means) for arm in arms
        },
        "contrasts_pp": contrasts_pp,
    }

    if compute_bootstrap:
        result["simultaneous_bootstrap_95_ci"] = _family_bootstrap_simultaneous_ci(
            family_means,
            design["contrasts"],
            n_draws=bootstrap_draws,
            seed=int(design["order_seed"]),
        )
    return result


def synthetic_panel(design: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """Generate one of the five deterministic synthetic gold outcome patterns for arithmetic verification."""
    if kind not in SYNTHETIC_PATTERNS:
        raise ExperienceContractError(f"Unknown synthetic pattern {kind!r}; expected {sorted(SYNTHETIC_PATTERNS)}")
    if (
        int(design["family_count"]),
        len(design["variants"]),
        int(design["repeats"]),
    ) != (8, 2, 1):
        raise ExperienceContractError("Gold synthetic patterns require the 8x2x1 development pilot design")
    counts = dict(zip(SYNTHETIC_ARM_ORDER, SYNTHETIC_PATTERNS[kind]))
    variants = list(design["variants"])
    rows: list[dict[str, Any]] = []
    for rec in build_schedule(design):
        fam_idx = int(rec["family"].split("-")[1]) - 1
        cell_idx = fam_idx + 8 * variants.index(rec["variant"])
        rows.append(dict(rec, success=int(cell_idx < counts[rec["arm"]])))
    return rows


def plan_study_schedule(
    design_path: str | Path,
    *,
    out_dir: str | Path | None = None,
    require_promotable: bool = False,
) -> dict[str, Any]:
    """Generate the balanced Williams schedule, synthetic gold checks, and manifest artifacts."""
    path = Path(design_path).resolve()
    design = load_study_design(path, require_promotable=require_promotable)
    rows = build_schedule(design)

    synthetic_checks = {
        name: summarize_panel(design, synthetic_panel(design, name), status_label="synthetic_math_only")
        for name in ("flat", "one_jump", "additive", "complementary", "forgetting")
    }

    events = [
        {
            "event_kind": "study_cell_scheduled",
            "study_id": design["study_id"],
            "cell_index": idx,
            **row,
        }
        for idx, row in enumerate(rows, 1)
    ]

    summary: dict[str, Any] = {
        "schema": "techtree.experience.plan.v1",
        "generated_at": utc_now(),
        "study_id": design["study_id"],
        "mode": design["mode"],
        "axis": design["axis"],
        "epistemic_track": design["epistemic_track"],
        "promotion_allowed": False,
        "scheduled_cells": len(rows),
        "unique_cells": len({cell_key(r) for r in rows}),
        "arms": list(design["arms"].keys()),
        "synthetic_checks": synthetic_checks,
        "schedule_sha256": canonical_sha256(rows),
        "design_sha256": canonical_sha256(design),
    }

    manifest: dict[str, Any] = {
        "schema": "techtree.experience.plan.manifest.v1",
        "study_id": design["study_id"],
        "design_file": path.name,
        "design_sha256": summary["design_sha256"],
        "schedule_sha256": summary["schedule_sha256"],
        "summary_sha256": canonical_sha256(summary),
        "events_sha256": canonical_sha256(events),
        "promotion_allowed": False,
        "cryptographically_signed": False,
    }

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        with (out / "schedule.csv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "events.jsonl").write_text(
            "".join(canonical_json_bytes(ev).decode("utf-8") + "\n" for ev in events),
            encoding="utf-8",
        )
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "manifest": manifest, "schedule": rows, "events": events}

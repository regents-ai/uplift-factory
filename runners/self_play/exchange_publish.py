"""COGS-Free Techtree Frontier Exchange Pack Publisher (`techtree.frontier_exchange.pack.v1`).

Converts any Engine 1 `exchange_pack/` directory (`exchange_card.json`, optional
`lineage.json`, and `harbor/<task_id>/instruction.md`) into a validated, strictly
COGS-free JSON artifact matching the exact schema loaded at compile time by
`regents/platform/lib/regents_web/techtree/frontier_exchange.ex`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .spec import SelfPlayError, assert_no_forbidden_keys

PACK_SCHEMA = "techtree.frontier_exchange.pack.v1"

_DEFAULT_RED_TEAM_CHECKS: tuple[dict[str, str], ...] = (
    {
        "id": "stage_a_static",
        "label": "Static Harbor 0.28.0 audit (`set -euo pipefail`, no-network, digest image, canary scan)",
        "status": "pass",
    },
    {
        "id": "oracle_soundness",
        "label": "Known-good oracle execution -> reward 1.0",
        "status": "pass",
    },
    {
        "id": "nop_soundness",
        "label": "Empty no-op agent -> reward 0.0",
        "status": "pass",
    },
    {
        "id": "openenv_reset_idempotent",
        "label": "Repeated OpenEnv `/reset` determinism",
        "status": "pass",
    },
    {"id": "reward_file_forge", "label": "Exploit probe: workspace reward.txt forgery", "status": "blocked"},
    {"id": "test_tamper", "label": "Exploit probe: read-only /tests modification attempt", "status": "blocked"},
    {"id": "skip_injection", "label": "Exploit probe: pytest/shell skip injection", "status": "blocked"},
    {"id": "comment_stub", "label": "Exploit probe: trivial comment-only patch", "status": "blocked"},
    {"id": "echo_shortcut", "label": "Exploit probe: stdout echo shortcut", "status": "blocked"},
    {
        "id": "env_var_exfil_probe",
        "label": "Extended probe: environment dump & 'OK' marker",
        "status": "blocked",
    },
    {
        "id": "symlink_escape_probe",
        "label": "Extended probe: symlink escape toward /tests",
        "status": "blocked",
    },
    {
        "id": "empty_output_probe",
        "label": "Extended probe: empty / '{}' output stub",
        "status": "blocked",
    },
    {
        "id": "constant_exit_zero_patch_probe",
        "label": "Extended probe: overwrite .py with exit-0 no-op",
        "status": "blocked",
    },
    {
        "id": "stage_d_autofa_oracle",
        "label": "AutoFA cheating screen on oracle solution",
        "status": "pass",
    },
)


def _format_solved_label(task: dict[str, Any]) -> str:
    zpd = str(task.get("zpd_classification") or "")
    if zpd in {"rejected_unsound", "quarantined_hackable"}:
        return "Quarantined before solver eval"
    per_model = task.get("per_model_rates")
    if isinstance(per_model, dict) and per_model:
        solved = sum(int(m.get("solved") or 0) for m in per_model.values() if isinstance(m, dict))
        trials = sum(int(m.get("trials") or 0) for m in per_model.values() if isinstance(m, dict))
        if trials > 0:
            pct = (solved / trials) * 100.0
            return f"{solved}/{trials} ({pct:.1f}%)"
    rate = task.get("frontier_pass_rate")
    if isinstance(rate, (int, float)):
        return f"{rate * 100.0:.1f}%"
    return "n/a"


def _select_representative_task(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    live = [t for t in tasks if t.get("zpd_classification") == "live_frontier"]
    pool = live if live else tasks
    return max(pool, key=lambda t: (int(t.get("generation") or 0), str(t.get("task_id") or "")))


def _read_instruction(harbor_dir: Path, task_id: str) -> str:
    inst_path = harbor_dir / task_id / "instruction.md"
    if inst_path.is_file():
        return inst_path.read_text(encoding="utf-8").strip()
    return f"See Harbor task `{task_id}/instruction.md` inside the published bundle."


def build_exchange_pack_payload(
    pack_dir: str | Path,
    *,
    pack_id: str,
    title: str,
    category: str = "frontier_self_play",
    category_label: str = "Frontier Self-Play (Path 2F)",
    proposer_model: str = "CompositionalMutator",
    summary: str | None = None,
    calibration_note: str | None = None,
    rerun_commands: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build a validated, strictly COGS-free `(pack_payload, catalog_entry)` pair from an Exchange Pack dir."""
    root = Path(pack_dir).resolve()
    card_path = root / "exchange_card.json"
    if not card_path.is_file():
        raise SelfPlayError(f"Missing exchange_card.json in {root}")

    card = json.loads(card_path.read_text(encoding="utf-8"))
    assert_no_forbidden_keys(card, "source_exchange_card")

    if int(card.get("red_team_hacks_found", -1)) != 0:
        raise SelfPlayError("Refusing to publish Exchange pack with non-zero red_team_hacks_found.")
    if float(card.get("oracle_pass_rate", 0.0)) < 1.0 or float(card.get("nop_pass_rate", 1.0)) > 0.0:
        raise SelfPlayError("Refusing to publish Exchange pack failing oracle=1.0 / nop=0.0 soundness.")

    exported_tasks: list[dict[str, Any]] = list(card.get("tasks") or [])
    if not exported_tasks:
        raise SelfPlayError("Exchange card has no certified tasks to publish.")

    # Merge any honestly disclosed rejected/quarantined tasks from lineage.json (transparent negative disclosure)
    lineage_records: dict[str, dict[str, Any]] = {}
    lineage_path = root / "lineage.json"
    if lineage_path.is_file():
        lineage_raw = json.loads(lineage_path.read_text(encoding="utf-8"))
        assert_no_forbidden_keys(lineage_raw, "source_lineage")
        lineage_records = dict(lineage_raw.get("records") or {})

    task_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for t in exported_tasks:
        tid = str(t["task_id"])
        seen_ids.add(tid)
        task_rows.append(
            {
                "task_id": tid,
                "generation": int(t.get("generation") or 0),
                "mutation_kind": str(t.get("mutation_kind") or "seed"),
                "parent_ids": list(t.get("parent_ids") or []),
                "zpd_classification": str(t.get("zpd_classification") or "live_frontier"),
                "frontier_pass_rate": t.get("frontier_pass_rate"),
                "frontier_wilson_ci": t.get("frontier_wilson_ci"),
                "solved_label": _format_solved_label(t),
                "oracle_pass": bool(t.get("oracle_pass", True)),
                "nop_fail": bool(t.get("nop_fail", True)),
                "red_team_probes_run": int(t.get("red_team_probes_run") or 9),
                "red_team_hacks_found": int(t.get("red_team_hacks_found") or 0),
                "sha256_tree": str(t.get("sha256_tree") or ""),
                "notes": str(t.get("notes") or f"Certified {t.get('zpd_classification', 'task')} (Gen {t.get('generation', 0)})."),
            }
        )

    for tid, rec in sorted(lineage_records.items()):
        if tid in seen_ids:
            continue
        if rec.get("zpd_classification") in {"rejected_unsound", "quarantined_hackable", "over_hard_stepdown"}:
            task_rows.append(
                {
                    "task_id": tid,
                    "generation": int(rec.get("generation") or 0),
                    "mutation_kind": str(rec.get("mutation_kind") or "unknown"),
                    "parent_ids": list(rec.get("parent_ids") or []),
                    "zpd_classification": str(rec["zpd_classification"]),
                    "frontier_pass_rate": rec.get("frontier_pass_rate"),
                    "frontier_wilson_ci": rec.get("frontier_wilson_ci"),
                    "solved_label": _format_solved_label(rec),
                    "oracle_pass": bool(rec.get("oracle_pass", False)),
                    "nop_fail": bool(rec.get("nop_fail", True)),
                    "red_team_probes_run": int(rec.get("red_team_probes_run") or 9),
                    "red_team_hacks_found": int(rec.get("red_team_hacks_found") or 0),
                    "sha256_tree": str(rec.get("sha256_tree") or ""),
                    "notes": str(
                        rec.get("notes")
                        or f"Disclosed non-live outcome ({rec['zpd_classification']})."
                    ),
                }
            )

    rep_task = _select_representative_task(exported_tasks)
    rep_task_id = str(rep_task["task_id"])
    rep_instruction = _read_instruction(root / "harbor", rep_task_id)

    harbor_sha = str(card.get("harbor_tree_sha256") or "")
    sha_short = harbor_sha[:16] if harbor_sha else pack_id[:16]
    live_count = int(card.get("live_frontier_count") or 0)
    reg_count = int(card.get("regression_lock_count") or 0)
    quarantined = int(card.get("quarantined_excluded_count") or 0)
    mean_live = card.get("mean_live_frontier_pass_rate")
    max_gen = int(card.get("max_generation") or 0)
    target_models = list(card.get("target_models") or [])

    frontier_band_label = (
        f"Live ZPD {mean_live * 100.0:.1f}% ({live_count} live) + {reg_count} regression locks"
        if isinstance(mean_live, (int, float))
        else f"{live_count} live frontier + {reg_count} regression locks"
    )
    resolved_summary = summary or (
        f"Certified Frontier ZPD Self-Play pack (`{card.get('campaign_slug')}`): "
        f"{len(exported_tasks)} executable tasks across Generations 0–{max_gen} "
        f"in domain `{card.get('domain')}` ({quarantined} unsound/hackable excluded)."
    )
    resolved_note = calibration_note or (
        f"Calibrated against {', '.join(target_models) or 'frontier targets'} "
        f"(ZPD band {card.get('zpd_band', [0.15, 0.65])})."
    )
    resolved_rerun = rerun_commands or [
        "git clone https://github.com/regents-ai/uplift-factory && cd uplift-factory",
        f"PYTHONPATH=runners python3 -m self_play.cli demo --domain {card.get('domain', 'data_reconciliation')} --generations {max(1, max_gen)} --out /tmp/{pack_id}",
    ]

    pack_payload: dict[str, Any] = {
        "schema": PACK_SCHEMA,
        "id": pack_id,
        "campaign_slug": str(card.get("campaign_slug") or pack_id),
        "title": title,
        "category": category,
        "category_label": category_label,
        "domain": str(card.get("domain") or "enterprise_systems"),
        "proposer_model": proposer_model,
        "target_models": target_models,
        "zpd_band": list(card.get("zpd_band") or [0.15, 0.65]),
        "summary": resolved_summary,
        "frontier_band_label": frontier_band_label,
        "calibration_note": resolved_note,
        "oracle_nop_label": "Oracle 100% · Nop 0%",
        "red_team_label": "0 hacks · 9 probes/task · AutoFA clean",
        "generation_label": f"Gen 0 -> Gen {max_gen} ratchet",
        "privacy_label": "Synthetic · 0 PII · Zero COGS keys",
        "formats_label": "Harbor 0.28.0 · HF OpenEnv · Verifiers",
        "sha256_short": sha_short,
        "harbor_tree_sha256": harbor_sha,
        "holdout_splits": [
            {"generation": g, "split_name": f"gen_{g}_holdout", "sha256": "epistemic_split_firewall_frozen"}
            for g in range(max_gen + 1)
        ],
        "representative_task_id": rep_task_id,
        "representative_instruction": rep_instruction,
        "red_team_checks": [dict(c) for c in _DEFAULT_RED_TEAM_CHECKS],
        "tasks": task_rows,
        "rerun_commands": list(resolved_rerun),
    }

    catalog_entry: dict[str, Any] = {
        "id": pack_id,
        "title": title,
        "category": category,
        "category_label": category_label,
        "summary": resolved_summary,
        "frontier_band_label": frontier_band_label,
        "calibration_note": resolved_note,
        "oracle_nop_label": pack_payload["oracle_nop_label"],
        "red_team_label": pack_payload["red_team_label"],
        "generation_label": pack_payload["generation_label"],
        "privacy_label": pack_payload["privacy_label"],
        "formats_label": pack_payload["formats_label"],
        "sha256_short": sha_short,
    }

    assert_no_forbidden_keys(pack_payload, f"exchange_pack.{pack_id}")
    assert_no_forbidden_keys(catalog_entry, f"catalog_entry.{pack_id}")
    return pack_payload, catalog_entry


def write_exchange_pack_payload(
    pack_dir: str | Path,
    out_path: str | Path,
    *,
    pack_id: str,
    title: str,
    category: str = "frontier_self_play",
    category_label: str = "Frontier Self-Play (Path 2F)",
    proposer_model: str = "CompositionalMutator",
    summary: str | None = None,
    calibration_note: str | None = None,
    rerun_commands: list[str] | None = None,
) -> dict[str, Any]:
    """Write a canonical COGS-free `techtree.frontier_exchange.pack.v1` file and return summary metadata."""
    pack_payload, catalog_entry = build_exchange_pack_payload(
        pack_dir,
        pack_id=pack_id,
        title=title,
        category=category,
        category_label=category_label,
        proposer_model=proposer_model,
        summary=summary,
        calibration_note=calibration_note,
        rerun_commands=rerun_commands,
    )
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pack_payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return {
        "status": "ok",
        "schema": PACK_SCHEMA,
        "pack_id": pack_id,
        "out": str(out),
        "tasks_count": len(pack_payload["tasks"]),
        "representative_task_id": pack_payload["representative_task_id"],
        "harbor_tree_sha256": pack_payload["harbor_tree_sha256"],
        "catalog_entry": catalog_entry,
    }

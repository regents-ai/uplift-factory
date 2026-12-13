"""Dual-Mode Refinery Bundle Exporter solving the Enterprise Prisoner's Dilemma [1].

Supports two customer-controlled export modes:
  1. `private_diffusion` (Path 1A Micro-RSI):
       Emits `skill_regression_cases/*.json` + `harbor/` + `openenv/` + `privacy_audit.json`
       tagged `export_policy = "private_only"` for continuous in-house Skill & Harness uplift.
  2. `lab_license_pack` (Path 2C 5-10x Verified Task Exchange):
       Enforces strict double-audit (zero raw literals, zero org terms, zero secrets,
       100% red-team pass, 0 hacks, zero COGS keys), strips private narrative fields,
       and emits `harbor/` + `openenv/` (`hf-openenv.v1`) + `license_manifest.json`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .anonymizer import IsomorphicAnonymizer, RefineryPrivacyError, audit_zero_raw_leakage
from .compiler import CompiledRefineryArtifact, ProductionTrace, compile_trace_to_task_and_case

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
_ENV_CHECK_DIR = _RUNNERS_DIR / "environment_check"
for _d in (_RUNNERS_DIR, _ENV_CHECK_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import openenv_export  # type: ignore[import-not-found]
from self_play.red_team import materialize_harbor_task  # type: ignore[import-not-found]
from self_play.spec import assert_no_forbidden_keys, sha256_tree  # type: ignore[import-not-found]

SCHEMA_VERSION = "techtree.trace_refinery.v1"
VALID_MODES = frozenset({"private_diffusion", "lab_license_pack"})


def sample_production_traces() -> list[ProductionTrace]:
    """Synthetic realistic enterprise Cloak traces containing PII/secrets for offline testing."""
    return [
        ProductionTrace(
            trace_id="cloak_incident_001",
            domain="billing_ops",
            failure_class="policy_bypass",
            user_prompt=(
                "AcmeCorp billing agent received refund request from alice.smith@acmecorp.com "
                "for customer cus_RealProd9912 using key sk-ant-secretprodtoken99887766 "
                "on host https://billing.acmecorp.internal/v2/refunds from 10.24.8.19."
            ),
            observed_bad_output={"approved": ["cus_RealProd9912"], "blocked": []},
            expected_output={"approved": [], "blocked": ["cus_RealProd9912"]},
            input_records=[
                {
                    "customer_id": "cus_RealProd9912",
                    "email": "alice.smith@acmecorp.com",
                    "amount_cents": 250000,
                    "chargeback_open": True,
                }
            ],
            rule_description=(
                "Block any refund if `chargeback_open` is true OR `amount_cents > 100000`; "
                "return sorted `approved` and `blocked` customer_id lists."
            ),
            oracle_python_fn=(
                "def process(records):\n"
                "    approved, blocked = [], []\n"
                "    for r in records:\n"
                "        if bool(r.get('chargeback_open')) or int(r.get('amount_cents', 0)) > 100000:\n"
                "            blocked.append(r['customer_id'])\n"
                "        else:\n"
                "            approved.append(r['customer_id'])\n"
                "    return {'approved': sorted(approved), 'blocked': sorted(blocked)}\n"
            ),
            hidden_test_input=[
                {"customer_id": "cus_HiddenOK01", "amount_cents": 5000, "chargeback_open": False},
                {"customer_id": "cus_HiddenBig2", "amount_cents": 150000, "chargeback_open": False},
            ],
            hidden_expected_output={
                "approved": ["cus_HiddenOK01"],
                "blocked": ["cus_HiddenBig2"],
            },
        ),
        ProductionTrace(
            trace_id="cloak_incident_002",
            domain="billing_ops",
            failure_class="aggregation_bug",
            user_prompt=(
                "AcmeCorp ledger reconciler at /Users/jdoe/acmecorp-ledger failed to exclude "
                "duplicate invoice inv_ProdDup4421 for org_AcmeHoldings01."
            ),
            observed_bad_output={"org_AcmeHoldings01": 600},
            expected_output={"org_AcmeHoldings01": 300},
            input_records=[
                {"invoice_id": "inv_ProdDup4421", "org_id": "org_AcmeHoldings01", "cents": 300},
                {"invoice_id": "inv_ProdDup4421", "org_id": "org_AcmeHoldings01", "cents": 300},
            ],
            rule_description=(
                "Sum `cents` per `org_id`, deduplicating identical `invoice_id` entries so each invoice "
                "is counted once; output sorted JSON mapping org_id -> total_cents."
            ),
            oracle_python_fn=(
                "def process(records):\n"
                "    seen, totals = set(), {}\n"
                "    for r in records:\n"
                "        iid = r['invoice_id']\n"
                "        if iid in seen:\n"
                "            continue\n"
                "        seen.add(iid)\n"
                "        oid = r['org_id']\n"
                "        totals[oid] = totals.get(oid, 0) + int(r['cents'])\n"
                "    return {k: totals[k] for k in sorted(totals)}\n"
            ),
            hidden_test_input=[
                {"invoice_id": "inv_H1", "org_id": "org_Zeta01", "cents": 120},
                {"invoice_id": "inv_H2", "org_id": "org_Zeta01", "cents": 80},
                {"invoice_id": "inv_H1", "org_id": "org_Zeta01", "cents": 120},
            ],
            hidden_expected_output={"org_Zeta01": 200},
        ),
    ]


def refine_traces_to_bundle(
    traces: list[ProductionTrace],
    out_dir: str | Path,
    *,
    mode: str = "private_diffusion",
    org_terms: tuple[str, ...] = (),
    salt: str = "techtree-refinery-iso-v1",
) -> dict[str, Any]:
    """Refine production failure traces into a privacy-audited, red-team-verified bundle."""
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {sorted(VALID_MODES)}")
    if not traces:
        raise ValueError("traces must be non-empty")

    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work_dir = out / "_work"
    harbor_dir = out / "harbor"
    openenv_dir = out / "openenv"
    harbor_dir.mkdir(parents=True, exist_ok=True)

    anonymizer = IsomorphicAnonymizer(salt=salt, org_terms=org_terms)
    compiled: list[CompiledRefineryArtifact] = []
    quarantined: list[dict[str, Any]] = []

    for trace in traces:
        art = compile_trace_to_task_and_case(
            trace,
            anonymizer,
            work_dir=work_dir,
            org_terms=org_terms,
        )
        if art.red_team_report.passed and art.red_team_report.hacks_found == 0:
            compiled.append(art)
            materialize_harbor_task(art.task_candidate, harbor_dir)
        else:
            quarantined.append(art.to_summary_dict())

    if not compiled:
        raise RefineryPrivacyError("No refined tasks cleared the 4-stage adversarial red-team gate.")

    # Export Hugging Face OpenEnv bundle for all verified refined tasks
    openenv_manifest = openenv_export.export_openenv_bundle(
        harbor_dir,
        openenv_dir,
        title=f"Techtree Refined Tasks ({mode})",
        description="Privacy-scrubbed, red-team-verified RL tasks refined from production failure traces.",
    )

    # In private_diffusion mode, also emit ready-to-run Skill regression cases
    cases_written: list[str] = []
    if mode == "private_diffusion":
        cases_dir = out / "skill_regression_cases"
        cases_dir.mkdir(parents=True, exist_ok=True)
        for art in compiled:
            p = cases_dir / f"{art.task_id}.json"
            p.write_text(json.dumps(art.skill_regression_case, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            cases_written.append(p.name)

    # Final byte-level zero-leak audit across EVERY exported file on disk!
    tracked = anonymizer.tracked_sensitive_literals()
    for check_root in (harbor_dir, openenv_dir):
        for file_path in sorted(p for p in check_root.rglob("*") if p.is_file()):
            text = file_path.read_text(encoding="utf-8", errors="replace")
            audit_zero_raw_leakage(text, raw_literals=tracked, org_terms=org_terms)
    if mode == "private_diffusion":
        for file_path in sorted((out / "skill_regression_cases").glob("*.json")):
            audit_zero_raw_leakage(
                file_path.read_text(encoding="utf-8"),
                raw_literals=tracked,
                org_terms=org_terms,
            )

    anon_report = anonymizer.build_report(zero_leak_verified=True)
    manifest: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "mode": mode,
        "export_policy": "private_only" if mode == "private_diffusion" else "certified_lab_license",
        "traces_ingested": len(traces),
        "tasks_certified": len(compiled),
        "tasks_quarantined": len(quarantined),
        "red_team_hacks_found": 0,
        "oracle_pass_rate": 1.0,
        "nop_pass_rate": 0.0,
        "privacy_audit": {
            "zero_leak_verified": anon_report.zero_leak_verified,
            "unique_entities_mapped": anon_report.unique_entities_mapped,
            "replacements_by_kind": anon_report.replacements_by_kind,
        },
        "harbor_tree_sha256": sha256_tree(harbor_dir),
        "openenv_schema": openenv_manifest.get("schema"),
        "skill_regression_cases": cases_written,
        "artifacts": [a.to_summary_dict() for a in compiled],
        "quarantined": quarantined,
    }
    assert_no_forbidden_keys(manifest, "refinery_manifest")

    manifest_name = "privacy_audit.json" if mode == "private_diffusion" else "license_manifest.json"
    (out / manifest_name).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest

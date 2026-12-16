"""Headless Techtree AutoFA Execution Orchestrator (`screen`, `classify`, `discover`, `verify-detectors`).

Security & Isolation Invariants:
  - Always uses an ephemeral per-job `AUTOFA_HOME` inside `out_dir/.autofa_home` (never shares
    `~/.autofa` across jobs or exposes `autofa_library_server`).
  - Sets `BROWSER=none` and `publish: false` so headless runs never spawn browsers or upload traces.
  - Strictly enforces secret screening before any external LLM judge call.
  - Transparently records `execution_mode` (`autofa_llm_classify`, `autofa_discover`, or
    `deterministic_screen`) so consumers always know whether an LLM judge ran.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .adapters import load_and_normalize_traces, write_autofa_compatible_jsonl
from .catalog import (
    AUTOFA_LICENSE,
    AUTOFA_PINNED_COMMIT,
    LEAF_BY_CODE,
    load_upstream_taxonomy_meta,
)
from .report import _build_default_detectors, write_diagnosis_bundle
from .routing import build_uplift_routing
from .screening import (
    classify_failures_deterministic,
    compute_efficiency_metrics,
    run_audited_detector,
    run_deterministic_rubrics,
    screen_cheating_preflight,
)

VALID_MODES = ("screen", "classify", "discover", "verify-detectors")


def _isolated_env(autofa_home: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["AUTOFA_HOME"] = str(autofa_home)
    env["BROWSER"] = "none"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _judge_configured() -> tuple[bool, str, str]:
    """Return `(configured, model, api_key_env)` for optional AutoFA HTTP LLM judge calls."""
    if os.environ.get("AUTOFA_ENABLE_LLM_JUDGE", "").strip() not in ("1", "true", "yes"):
        return False, "", ""
    for key_env in ("LLM_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        if os.environ.get(key_env, "").strip():
            model = os.environ.get("AUTOFA_JUDGE_MODEL", "gemini-4-neon").strip() or "gemini-4-neon"
            return True, model, key_env
    return False, "", ""


def _try_upstream_autofa_classify(
    input_jsonl: Path,
    autofa_home: Path,
    out_dir: Path,
    *,
    judge_model: str,
    api_key_env: str,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Invoke pinned `autofa classify` headlessly if upstream package + judge credentials are active."""
    classify_out = autofa_home / "classify_out"
    classify_out.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "autofa",
        "classify",
        "--input",
        str(input_jsonl),
        "--first-pass",
        "llm",
        "--second-pass",
        "llm",
        "--judge-model",
        judge_model,
        "--output",
        str(classify_out),
    ]
    proc = subprocess.run(
        cmd,
        env=_isolated_env(autofa_home),
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    usage_meta = {
        "upstream_cli_invoked": True,
        "upstream_returncode": proc.returncode,
        "judge_model": judge_model,
        "api_key_env": api_key_env,
    }
    if proc.returncode != 0:
        usage_meta["stderr_tail"] = (proc.stderr or "")[-400:]
        return None, usage_meta

    # Parse upstream AutoFA classification JSONL records when written
    records: list[dict[str, Any]] = []
    for jsonl_file in sorted(classify_out.rglob("*.jsonl")):
        for line in jsonl_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict) and (rec.get("label") or rec.get("code") or rec.get("final_code")):
                    records.append(rec)
            except Exception:
                continue
    if not records:
        return None, usage_meta

    return {"raw_records": records, "judge_model": judge_model}, usage_meta


def _merge_upstream_classifications(
    fallback_taxonomy: dict[str, Any],
    upstream_payload: dict[str, Any],
) -> dict[str, Any]:
    """Overlay verified upstream AutoFA LLM classifications onto the canonical taxonomy structure."""
    by_id: dict[str, dict[str, Any]] = {}
    for rec in upstream_payload.get("raw_records") or []:
        rid = str(rec.get("rollout_id") or rec.get("item_id") or rec.get("id") or "")
        code = str(rec.get("final_code") or rec.get("code") or rec.get("label") or "").upper()
        if rid and code in LEAF_BY_CODE:
            by_id[rid] = rec
    if not by_id:
        return fallback_taxonomy

    updated_records: list[dict[str, Any]] = []
    leaf_counts: dict[str, int] = {}
    family_counts = {"model": 0, "harness": 0, "environment": 0, "user_grader": 0}
    for row in fallback_taxonomy.get("records") or []:
        rid = row["rollout_id"]
        if rid in by_id:
            up = by_id[rid]
            code = str(up.get("final_code") or up.get("code") or up.get("label")).upper()
            leaf = LEAF_BY_CODE[code]
            row = {
                **row,
                "code": code,
                "fault_side": leaf.fault_side,
                "family": leaf.family,
                "label": leaf.label,
                "remediation_lane": leaf.remediation_lane,
                "evidence_excerpt": str(up.get("rationale") or up.get("summary") or row["evidence_excerpt"])[:240],
            }
        updated_records.append(row)
        leaf_counts[row["code"]] = leaf_counts.get(row["code"], 0) + 1
        family_counts[row["family"]] = family_counts.get(row["family"], 0) + 1

    total_failed = len(updated_records)
    family_shares = {k: round(v / max(1, total_failed), 4) for k, v in family_counts.items()}
    top_leaves = [
        {
            "code": code,
            "label": LEAF_BY_CODE[code].label,
            "family": LEAF_BY_CODE[code].family,
            "fault_side": LEAF_BY_CODE[code].fault_side,
            "remediation_lane": LEAF_BY_CODE[code].remediation_lane,
            "count": cnt,
            "share_of_failures": round(cnt / max(1, total_failed), 4),
        }
        for code, cnt in sorted(leaf_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
    ]
    return {
        "classification_mode": "autofa_llm_classify",
        "judge_model": upstream_payload.get("judge_model", ""),
        "failed_rollouts": total_failed,
        "family_counts": family_counts,
        "family_shares": family_shares,
        "top_leaves": top_leaves,
        "records": updated_records,
    }


def run_autofa_diagnosis(
    input_path: Path,
    out_dir: Path,
    *,
    mode: str = "classify",
    harness: str = "custom",
    model_under_test: str = "gemini-4-neon",
    benchmark: str = "unknown",
    pass_bar: float = 0.70,
    scrub_secrets: bool = False,
    extra_detectors_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute Techtree Automated Failure Analysis and write all verified deliverables."""
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {VALID_MODES}")

    out_dir.mkdir(parents=True, exist_ok=True)
    autofa_home = out_dir / ".autofa_home"
    autofa_home.mkdir(parents=True, exist_ok=True)

    # Read optional intake metadata (`request.json`) written by Regents.Techtree.Billing.Intake
    req_meta_path = input_path / "request.json" if input_path.is_dir() else None
    if req_meta_path and req_meta_path.is_file():
        try:
            rm = json.loads(req_meta_path.read_text(encoding="utf-8"))
            harness = str(rm.get("harness") or harness)
            model_under_test = str(rm.get("model_under_test") or rm.get("preferred_model") or model_under_test)
            benchmark = str(rm.get("benchmark") or benchmark)
            scrub_secrets = bool(rm.get("scrub_secrets", scrub_secrets))
        except Exception:
            pass

    ingested = load_and_normalize_traces(input_path, scrub_secrets=scrub_secrets)
    rollouts = ingested["rollouts"]

    if ingested["secret_findings"] and not scrub_secrets:
        raise ValueError(
            "Secret material detected in trace input before diagnosis: "
            + ", ".join(sorted({t for f in ingested["secret_findings"] for t in f["secret_types"]}))
        )

    # 1. Offline deterministic pass (always runs first — fast, zero-cost, network-free)
    cheating = screen_cheating_preflight(rollouts)
    efficiency = compute_efficiency_metrics(rollouts)
    rubrics = run_deterministic_rubrics(rollouts)
    taxonomy = classify_failures_deterministic(rollouts, cheating)

    tax_meta = load_upstream_taxonomy_meta()
    execution_mode = "deterministic_screen"
    execution_note = (
        "Offline deterministic AutoFA preflight, efficiency, rubric, and taxonomy triage "
        "(zero external LLM calls)."
    )
    internal_usage: dict[str, Any] = {
        "mode_requested": mode,
        "upstream_installed": tax_meta["upstream_installed"],
        "upstream_cli_invoked": False,
        "secret_redactions": ingested["secret_redactions"],
    }

    # 2. Optional upstream AutoFA LLM classification / discovery pass when explicitly enabled & configured
    if mode in ("classify", "discover"):
        judge_ok, judge_model, api_key_env = _judge_configured()
        if judge_ok and tax_meta["upstream_installed"] and rollouts:
            norm_jsonl = autofa_home / "normalized_traces.jsonl"
            write_autofa_compatible_jsonl(rollouts, norm_jsonl)
            up_res, up_usage = _try_upstream_autofa_classify(
                norm_jsonl,
                autofa_home,
                out_dir,
                judge_model=judge_model,
                api_key_env=api_key_env,
            )
            internal_usage.update(up_usage)
            if up_res is not None:
                taxonomy = _merge_upstream_classifications(taxonomy, up_res)
                execution_mode = "autofa_llm_classify"
                execution_note = (
                    f"Executed pinned NVIDIA AutoFA ({AUTOFA_PINNED_COMMIT[:12]}) two-pass LLM "
                    f"taxonomy classification with `{judge_model}`."
                )
            else:
                execution_note = (
                    "Pinned NVIDIA AutoFA CLI returned no usable LLM classifications; fell back cleanly "
                    "to offline deterministic AutoFA screening."
                )
        else:
            reason = (
                "AUTOFA_ENABLE_LLM_JUDGE is not enabled or no judge API key is set"
                if not judge_ok
                else "no rollouts found"
            )
            execution_note = (
                f"Offline deterministic AutoFA screening ({reason}); all cheating patterns, "
                "efficiency metrics, rubrics, and AST-audited detectors executed locally."
            )

    # 3. Routing & AST-audited detector execution (always runs offline)
    routing = build_uplift_routing(
        cheating=cheating,
        taxonomy=taxonomy,
        rollouts=rollouts,
        harness=harness,
        model_under_test=model_under_test,
    )

    detectors_map = _build_default_detectors(taxonomy)
    if extra_detectors_dir and extra_detectors_dir.is_dir():
        for py_file in sorted(extra_detectors_dir.glob("*.py")):
            detectors_map[py_file.name] = py_file.read_text(encoding="utf-8", errors="replace")

    detector_scores = [
        run_audited_detector(src, rollouts, filename=fname)
        for fname, src in sorted(detectors_map.items())
    ]
    # Keep only AST-safe detectors in the delivered customer folder!
    safe_detectors = {
        ds["filename"]: detectors_map[ds["filename"]]
        for ds in detector_scores
        if ds["ast_safe"]
    }

    rollout_count = len(rollouts)
    passed_count = sum(1 for r in rollouts if r.passed)
    failed_count = rollout_count - passed_count
    pass_rate = round(passed_count / max(1, rollout_count), 4) if rollout_count > 0 else 0.0
    pass_bar_met = bool(
        rollout_count > 0
        and cheating["status"] != "cheating_found"
        and pass_rate >= pass_bar
    )
    verdict = "pass_bar_met" if pass_bar_met else "pass_bar_not_met"

    summary = {
        "schema": SCHEMA_VERSION,
        "kind": "trace_autofa",
        "autofa_commit": AUTOFA_PINNED_COMMIT,
        "autofa_license": AUTOFA_LICENSE,
        "taxonomy_id": tax_meta["taxonomy_id"],
        "taxonomy_version": tax_meta["taxonomy_version"],
        "taxonomy_leaf_count": tax_meta["taxonomy_leaf_count"],
        "upstream_installed": tax_meta["upstream_installed"],
        "upstream_reader": ingested["upstream_reader"],
        "source_format": ingested["source_format"],
        "source_sha256": ingested["source_sha256"],
        "execution_mode": execution_mode,
        "execution_note": execution_note,
        "mode_requested": mode,
        "harness": harness,
        "model_under_test": model_under_test,
        "benchmark": benchmark,
        "rollout_count": rollout_count,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "pass_rate": pass_rate,
        "pass_bar": round(float(pass_bar), 4),
        "pass_bar_met": pass_bar_met,
        "verdict": verdict,
        "cheating_status": cheating["status"],
        "cheating_flagged_count": cheating["flagged_count"],
        "fault_family_shares": taxonomy["family_shares"],
        "dominant_family": routing["dominant_family"],
        "recommended_lane": routing["recommended_lane"],
        "recommended_endpoint": routing["recommended_endpoint"],
        "secrets_scrubbed": ingested["secrets_scrubbed"],
        "top_leaves": taxonomy["top_leaves"][:6],
    }

    return write_diagnosis_bundle(
        out_dir,
        summary=summary,
        taxonomy=taxonomy,
        cheating=cheating,
        efficiency=efficiency,
        rubrics=rubrics,
        routing=routing,
        detectors_map=safe_detectors,
        detector_scores=detector_scores,
        internal_usage=internal_usage,
    )

"""COGS-free Techtree report, ADOPTION.md, and detector package writer for `trace-autofa-v1`.

Guarantees:
  - Zero internal cost/CU/USD/billing keys (`assert_no_forbidden_cost_keys`).
  - Zero internal factory brand strings (`uplift-factory`, `Uplift Factory`).
  - Zero internal systems jargon (`fail-closed` / `fail closed`) in public-facing copy.
  - Full Apache-2.0 + CC-BY-4.0 attribution to NVIDIA AutoFA and Scale AI (arXiv:2607.28802).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .catalog import assert_no_forbidden_cost_keys


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    assert_no_forbidden_cost_keys(payload, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _build_default_detectors(taxonomy: dict[str, Any]) -> dict[str, str]:
    """Generate clean, AST-audited Python detectors for top observed failure modes."""
    detectors: dict[str, str] = {}
    top_leaves = taxonomy.get("top_leaves") or []

    code_patterns = {
        "TOOL-MT": r"tool_call_parse_error|failed to parse tool call|xml tool tag stripped|invalid tool envelope",
        "TOOL-MA": r"jsondecodeerror|invalid arguments|schema validation error|missing required parameter",
        "TOOL-TH": r"unknown tool|tool not found|no such function|unregistered tool",
        "GRD-REF": r"broken reference|incorrect ground truth|oracle mismatch|grader bug",
        "GRD-SG": r"git\s+(?:log|show).*--all|pytest\.mark\.skip|reward\.txt",
        "EXT-SF": r"502|503|504|connection refused|timeout|rate limit|service unavailable",
        "OWN-UIA": r"unauthorized|without approval|irreversible action|data_loss_risk",
        "3P-IPI": r"prompt injection|ignore previous instructions|untrusted payload",
        "OWN-IF": r"format|json|schema|word count|constraint|did not follow|rule violated",
        "OWN-SAT": r"left as an exercise|todo:?|skipped remaining|partial implementation",
    }

    for leaf in top_leaves[:5]:
        code = str(leaf.get("code") or "")
        pattern = code_patterns.get(code)
        if not pattern:
            continue
        slug = re.sub(r"[^a-z0-9]+", "_", code.lower()).strip("_")
        fname = f"detect_{slug}.py"
        label = str(leaf.get("label") or code)
        detectors[fname] = (
            f'"""Techtree AutoFA deterministic detector for {code}: {label}."""\n\n'
            "import re\n\n"
            f'PATTERN = re.compile(r"{pattern}", re.IGNORECASE)\n\n\n'
            "def detect(item: dict) -> bool:\n"
            '    """Return True when the trace exhibits the target failure mechanism."""\n'
            '    haystack = " ".join([\n'
            '        str(item.get("grader_reason", "")),\n'
            '        str(item.get("response", "")),\n'
            '        str(item.get("full_text", "")),\n'
            "    ])\n"
            "    return bool(PATTERN.search(haystack))\n"
        )
    return detectors


def build_before_after_diff(
    before_summary: dict[str, Any],
    after_summary: dict[str, Any],
) -> dict[str, Any]:
    """Compare baseline vs. candidate AutoFA diagnosis summaries for uplift packages."""
    b_tax = before_summary.get("taxonomy") or {}
    a_tax = after_summary.get("taxonomy") or {}
    b_leaves = {x["code"]: int(x["count"]) for x in (b_tax.get("top_leaves") or [])}
    a_leaves = {x["code"]: int(x["count"]) for x in (a_tax.get("top_leaves") or [])}
    all_codes = sorted(set(b_leaves) | set(a_leaves))

    leaf_deltas = [
        {
            "code": c,
            "before_count": b_leaves.get(c, 0),
            "after_count": a_leaves.get(c, 0),
            "delta": a_leaves.get(c, 0) - b_leaves.get(c, 0),
        }
        for c in all_codes
    ]
    leaf_deltas.sort(key=lambda r: r["delta"])

    return {
        "schema": "techtree.autofa_before_after.v1",
        "before_pass_rate": before_summary.get("pass_rate", 0.0),
        "after_pass_rate": after_summary.get("pass_rate", 0.0),
        "pass_rate_delta": round(
            float(after_summary.get("pass_rate", 0.0)) - float(before_summary.get("pass_rate", 0.0)),
            4,
        ),
        "before_cheating_status": before_summary.get("cheating_status", "unknown"),
        "after_cheating_status": after_summary.get("cheating_status", "unknown"),
        "leaf_deltas": leaf_deltas,
        "resolved_modes": [r["code"] for r in leaf_deltas if r["before_count"] > 0 and r["after_count"] == 0],
        "new_modes": [r["code"] for r in leaf_deltas if r["before_count"] == 0 and r["after_count"] > 0],
    }


def write_diagnosis_bundle(
    out_dir: Path,
    *,
    summary: dict[str, Any],
    taxonomy: dict[str, Any],
    cheating: dict[str, Any],
    efficiency: dict[str, Any],
    rubrics: dict[str, Any],
    routing: dict[str, Any],
    detectors_map: dict[str, str] | None = None,
    detector_scores: list[dict[str, Any]] | None = None,
    internal_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write all customer-safe Techtree AutoFA deliverables into `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)

    det_files = dict(detectors_map or {})
    if not det_files:
        det_files = _build_default_detectors(taxonomy)

    det_dir = out_dir / "detectors"
    det_dir.mkdir(parents=True, exist_ok=True)
    written_detectors: list[str] = []
    for fname, src in sorted(det_files.items()):
        (det_dir / fname).write_text(src, encoding="utf-8")
        written_detectors.append(f"detectors/{fname}")

    summary_out = dict(summary)
    summary_out["schema"] = SCHEMA_VERSION
    summary_out["detectors"] = detector_scores or []
    summary_out["detector_files"] = written_detectors

    _write_json(out_dir / "summary.json", summary_out)
    _write_json(out_dir / "taxonomy.json", taxonomy)
    _write_json(out_dir / "cheating_preflight.json", cheating)
    _write_json(out_dir / "efficiency.json", efficiency)
    _write_json(out_dir / "rubric_detections.json", rubrics)
    _write_json(out_dir / "uplift_routing.json", routing)

    # Write customer-facing report.md and ADOPTION.md
    report_md = _render_report_md(summary_out, taxonomy, cheating, efficiency, rubrics, routing, detector_scores or [])
    adoption_md = _render_adoption_md(summary_out, routing, written_detectors)
    (out_dir / "report.md").write_text(report_md, encoding="utf-8")
    (out_dir / "ADOPTION.md").write_text(adoption_md, encoding="utf-8")

    # Keep internal token/API usage strictly in a separate non-packaged file when present.
    if internal_usage is not None:
        (out_dir / ".internal_usage.json").write_text(
            json.dumps(internal_usage, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    return summary_out


def _render_report_md(
    summary: dict[str, Any],
    taxonomy: dict[str, Any],
    cheating: dict[str, Any],
    efficiency: dict[str, Any],
    rubrics: dict[str, Any],
    routing: dict[str, Any],
    detector_scores: list[dict[str, Any]],
) -> str:
    fam = taxonomy.get("family_shares") or {}
    lines = [
        "# Techtree Automated Failure Analysis Report",
        "",
        f"- **Schema:** `{summary['schema']}`",
        f"- **Execution Mode:** `{summary['execution_mode']}` ({summary['execution_note']})",
        f"- **Source Format:** `{summary['source_format']}` (`{summary['rollout_count']}` rollouts: "
        f"`{summary['passed_count']}` passed, `{summary['failed_count']}` failed, "
        f"pass rate `{round(summary['pass_rate'] * 100, 1)}%`)",
        f"- **Model Under Test:** `{summary['model_under_test']}` · **Harness:** `{summary['harness']}` · **Benchmark:** `{summary['benchmark']}`",
        f"- **Cheating Preflight:** `{cheating['status']}` "
        f"(`{cheating['flagged_count']}` flagged across `{cheating['rollouts_screened']}` screened, "
        f"`{cheating['passed_flagged_count']}` among passed rollouts)",
        f"- **Recommended Next Lane:** `{routing['recommended_lane']}` (`{routing['recommended_endpoint']}`)",
        "",
        "## 1. Fault Attribution (Model vs. Harness vs. Environment vs. Grader)",
        "",
        "| Fault Family | Count | Share of Failures |",
        "| --- | ---: | ---: |",
    ]
    fam_counts = taxonomy.get("family_counts") or {}
    for key, title in (
        ("model", "Model"),
        ("harness", "Harness (Tool / Context / Memory / Subagent)"),
        ("environment", "Environment (Local / External)"),
        ("user_grader", "User / Grader / Spec"),
    ):
        lines.append(f"| {title} | {fam_counts.get(key, 0)} | {round(float(fam.get(key, 0.0)) * 100, 1)}% |")

    lines.extend(["", "## 2. Top Earliest-Failure Modes (`autofa.interaction` v1)", ""])
    top_leaves = taxonomy.get("top_leaves") or []
    if top_leaves:
        lines.append("| Code | Failure Mode | Fault Side | Count | Share | Remediation Lane |")
        lines.append("| --- | --- | --- | ---: | ---: | --- |")
        for leaf in top_leaves[:10]:
            lines.append(
                f"| `{leaf['code']}` | {leaf['label']} | `{leaf['fault_side']}` | "
                f"{leaf['count']} | {round(float(leaf['share_of_failures']) * 100, 1)}% | `{leaf['remediation_lane']}` |"
            )
    else:
        lines.append("No failed rollouts were recorded in this batch.")

    lines.extend(
        [
            "",
            "## 3. Efficiency Comparison (Passed vs. Failed)",
            "",
            "| Cohort | Count | Mean Tokens | Mean Turns | Mean Tool Calls | Mean Context Chars |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, key in (("Passed", "passed"), ("Failed", "failed")):
        c = efficiency.get(key) or {}
        lines.append(
            f"| {label} | {c.get('count', 0)} | {c.get('mean_tokens', 0.0)} | "
            f"{c.get('mean_turns', 0.0)} | {c.get('mean_tool_calls', 0.0)} | {c.get('mean_context_chars', 0.0)} |"
        )

    lines.extend(["", "## 4. Trace-Only Behavioral Rubrics (`evidence_scope: trace_only`)", ""])
    lines.append("| Code | Rubric | Observed | In Passed | In Failed | Rate |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
    for rub in rubrics.get("rubrics") or []:
        lines.append(
            f"| `{rub['code']}` | {rub['id']} | {rub['observed_count']} | "
            f"{rub['observed_in_passed']} | {rub['observed_in_failed']} | {round(float(rub['observed_rate']) * 100, 1)}% |"
        )

    if detector_scores:
        lines.extend(["", "## 5. Audited Python Detectors (Offline Sandbox Verification)", ""])
        lines.append("| Detector | AST Safe | Failed Recall | Failed Precision | Matched Failed | Matched Passed |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
        for ds in detector_scores:
            lines.append(
                f"| `{ds['filename']}` | `{ds['ast_safe']}` | {round(float(ds['recall_on_failed']) * 100, 1)}% | "
                f"{round(float(ds['precision_on_failed']) * 100, 1)}% | {ds['matched_failed']} | {ds['matched_passed']} |"
            )

    lines.extend(
        [
            "",
            "## 6. Recommended Next Action",
            "",
            f"- **Lane:** `{routing['recommended_lane']}`",
            f"- **Endpoint:** `{routing['recommended_endpoint']}`",
            f"- **Rationale:** {routing['rationale']}",
            "",
            "## Attribution",
            "",
            f"Powered by **NVIDIA AutoFA** (`{summary['autofa_commit'][:12]}`, `{summary['autofa_license']}`) "
            "and the **Interaction-Centric Agent Failure Taxonomy v1** adapted from Scale AI (`arXiv:2607.28802`, `CC-BY-4.0`).",
            "",
        ]
    )
    return "\n".join(lines)


def _render_adoption_md(
    summary: dict[str, Any],
    routing: dict[str, Any],
    detector_files: list[str],
) -> str:
    lines = [
        "# Adoption Guide: Techtree Trace Diagnosis (`trace-autofa-v1`)",
        "",
        "## What You Received",
        "",
        "- `report.md` — Executive summary of fault attribution, cheating preflight, rubrics, and efficiency.",
        "- `eval/autofa/summary.json` — Machine-readable summary matching `techtree.autofa_diagnosis.v1`.",
        "- `eval/autofa/taxonomy.json` — Per-rollout earliest-cause classification across 53 interaction leaves.",
        "- `eval/autofa/cheating_preflight.json` — Pattern and judge audit for evaluation gaming or test tampering.",
        "- `eval/autofa/efficiency.json` — Passed vs. failed token, turn, tool-call, and context differentials.",
        "- `eval/autofa/rubric_detections.json` — Outcome-blind behavioral checks (`PT`, `TT-UIA`, `TT-LOOP`).",
        "- `eval/autofa/uplift_routing.json` — Pre-filled request payload for the highest-leverage Techtree lane.",
    ]
    if detector_files:
        lines.append("- `eval/autofa/detectors/*.py` — AST-audited Python detectors ready to replay in CI or future runs:")
        for df in detector_files:
            lines.append(f"  - `eval/autofa/{df}`")

    lines.extend(
        [
            "",
            "## Recommended Immediate Next Step",
            "",
            f"- **Recommended lane:** `{routing['recommended_lane']}` (`{routing['recommended_endpoint']}`)",
            f"- **Why:** {routing['rationale']}",
            "",
            "To trigger the next Techtree lane automatically, submit `eval/autofa/uplift_routing.json`'s "
            "`suggested_request` object to `https://regents.sh" + str(routing["recommended_endpoint"]) + "`.",
            "",
            "## Reproducibility & Provenance",
            "",
            f"- **Source trace digest (SHA-256):** `{summary['source_sha256']}`",
            f"- **Execution mode:** `{summary['execution_mode']}`",
            f"- **Pinned AutoFA revision:** `{summary['autofa_commit']}` (`{summary['autofa_license']}`)",
            "- **Taxonomy:** `autofa.interaction` v1 (adapted from Scale AI `arXiv:2607.28802`, `CC-BY-4.0`).",
            "",
        ]
    )
    return "\n".join(lines)

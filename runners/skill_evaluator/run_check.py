"""Offline unified SkillEvaluator 1.5.0 intake check for Uplift Factory (`SkillCheck`).

Runs offline under `network: :none`:
  1. `skillevaluator quality-check`
  2. `skillevaluator harness-check`
  3. `skillevaluator pii-scan` (without `--llm-verify`)

Merges `harness_check` and `pii_scan` into `skillevaluator-quality.json` while
preserving `overall_passed`, `finding_groups`, and `results[0].quality`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from paired_contrast import synthesize_contrast_pairs

REPORT_NAME = "skillevaluator-quality.json"
CONTRAST_REPORT_NAME = "paired_contrast_suite.json"


def _skillevaluator_bin() -> str:
    candidate = Path(sys.executable).with_name("skillevaluator")
    if candidate.is_file():
        return str(candidate)
    return "skillevaluator"


def _offline_env() -> dict[str, str]:
    env = dict(os.environ)
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["PIP_NO_INDEX"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _summarize_harness(raw_harness: dict[str, Any]) -> dict[str, Any]:
    compat = raw_harness.get("harness_compatibility") or {}
    entries: list[dict[str, Any]] = []
    for target_entries in compat.values():
        if isinstance(target_entries, list):
            for entry in target_entries:
                if not isinstance(entry, dict):
                    continue
                findings = entry.get("findings") or []
                entries.append(
                    {
                        "harness": entry.get("harness"),
                        "display_name": entry.get("display_name"),
                        "status": entry.get("status"),
                        "verified_version": entry.get("verified_version"),
                        "findings_count": len(findings),
                        "findings": findings,
                    }
                )
    loads = sum(1 for e in entries if e.get("status") == "loads")
    degraded = sum(1 for e in entries if e.get("status") == "degraded")
    dropped = sum(1 for e in entries if e.get("status") in {"not_loaded", "dropped"})
    return {
        "total": len(entries),
        "loads": loads,
        "degraded": degraded,
        "dropped": dropped,
        "all_load": len(entries) > 0 and loads == len(entries),
        "harnesses": entries,
        "harness_compatibility": compat,
    }


def _summarize_pii(raw_pii: dict[str, Any]) -> dict[str, Any]:
    results = raw_pii.get("results") or []
    first_summary = results[0].get("summary", {}) if results and isinstance(results[0], dict) else {}
    return {
        "overall_passed": bool(raw_pii.get("overall_passed", False)),
        "overall_status": raw_pii.get("overall_status"),
        "llm_verify": False,
        "severity_counts": raw_pii.get("severity_counts") or {},
        "finding_counts": raw_pii.get("finding_counts") or {},
        "finding_groups": raw_pii.get("finding_groups") or [],
        "summary": first_summary,
    }


def run_checks(skill_path: Path, *, min_score: int = 70, output_dir: Path) -> dict[str, Any]:
    exe = _skillevaluator_bin()
    env = _offline_env()
    target = str(skill_path.resolve())
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="uf-se-") as tmp:
        tmp_dir = Path(tmp)
        q_dir = tmp_dir / "quality"
        h_file = tmp_dir / "harness.json"
        p_dir = tmp_dir / "pii"
        q_dir.mkdir(parents=True, exist_ok=True)
        p_dir.mkdir(parents=True, exist_ok=True)

        q_proc = subprocess.run(
            [exe, "quality-check", target, "--min-score", str(min_score), "-r", "json", "-o", str(q_dir)],
            env=env,
            capture_output=True,
            text=True,
        )
        q_path = q_dir / REPORT_NAME
        if not q_path.is_file():
            detail = (q_proc.stderr or q_proc.stdout or "").strip() or f"quality-check exited {q_proc.returncode}"
            raise RuntimeError(f"skillevaluator quality-check produced no report: {detail}")
        quality_report = json.loads(q_path.read_text(encoding="utf-8"))

        h_proc = subprocess.run(
            [exe, "harness-check", target, "--json", str(h_file)],
            env=env,
            capture_output=True,
            text=True,
        )
        if not h_file.is_file():
            detail = (h_proc.stderr or h_proc.stdout or "").strip() or f"harness-check exited {h_proc.returncode}"
            raise RuntimeError(f"skillevaluator harness-check produced no report: {detail}")
        harness_report = json.loads(h_file.read_text(encoding="utf-8"))

        # Run offline PII scan without `--llm-verify`.
        p_proc = subprocess.run(
            [exe, "pii-scan", target, "-r", "json", "-o", str(p_dir)],
            env=env,
            capture_output=True,
            text=True,
        )
        p_path = p_dir / "skillevaluator-pii.json"
        if not p_path.is_file():
            detail = (p_proc.stderr or p_proc.stdout or "").strip() or f"pii-scan exited {p_proc.returncode}"
            raise RuntimeError(f"skillevaluator pii-scan produced no report: {detail}")
        pii_report = json.loads(p_path.read_text(encoding="utf-8"))

    harness_summary = _summarize_harness(harness_report)
    pii_summary = _summarize_pii(pii_report)
    quality_passed = bool(quality_report.get("overall_passed", False))

    merged = dict(quality_report)
    merged["quality_passed"] = quality_passed
    merged["offline"] = True
    merged["checks_run"] = ["quality-check", "harness-check", "pii-scan"]
    merged["harness_check"] = harness_summary
    merged["pii_scan"] = pii_summary
    merged["overall_passed"] = bool(
        quality_passed and pii_summary["overall_passed"] and harness_summary["all_load"]
    )

    out_path = output_dir / REPORT_NAME
    out_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")

    # Automatically synthesize matched intervene/back_off paired contrast cases
    # alongside offline SkillEvaluator checks so over-triggering regressions are caught.
    skill_md_path = skill_path / "SKILL.md"
    if skill_md_path.is_file():
        contrast_suite = synthesize_contrast_pairs(skill_md_path.read_text(encoding="utf-8"))
        (output_dir / CONTRAST_REPORT_NAME).write_text(
            json.dumps(contrast_suite, indent=2) + "\n", encoding="utf-8"
        )
        merged["paired_contrast"] = {
            "schema_version": contrast_suite["schema_version"],
            "pair_count": contrast_suite["pair_count"],
            "case_count": contrast_suite["case_count"],
            "suite_sha256": contrast_suite["suite_sha256"],
            "report_file": CONTRAST_REPORT_NAME,
        }
        out_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")

    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", nargs="?", type=Path, help="Skill directory path")
    parser.add_argument("--skill", type=Path, help="Skill directory path (alias for positional target)")
    parser.add_argument("--min-score", type=int, default=70)
    parser.add_argument("-o", "--output-dir", type=Path, default=Path("."))
    parser.add_argument("--no-llm-verify", action="store_true", help="Accepted for CLI compatibility; PII scan always runs offline without LLM verification")
    args = parser.parse_args(argv)

    skill_path = args.skill or args.target
    if skill_path is None:
        parser.error("Provide a Skill directory via positional TARGET or --skill")

    try:
        run_checks(skill_path, min_score=args.min_score, output_dir=args.output_dir)
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

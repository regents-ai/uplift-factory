"""CLI entrypoint for Techtree Personal Agent Setup Judgment (`personal-agent-bench-v1`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .harbor_adapter import run_judgment
from .remediation import (
    build_adoption_md,
    build_hardened_rules_md,
    build_report_md,
    build_skill_patch_md,
    build_skill_uplift_request,
)


def _write_outputs(out_dir: Path, judgment: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    remediation_dir = out_dir / "remediation"
    grades_dir = out_dir / "evidence" / "grades"
    remediation_dir.mkdir(parents=True, exist_ok=True)
    grades_dir.mkdir(parents=True, exist_ok=True)

    hardened_rules = build_hardened_rules_md(judgment)
    skill_patch = build_skill_patch_md(judgment)
    uplift_req = build_skill_uplift_request(judgment, hardened_rules)
    report_md = build_report_md(judgment)
    adoption_md = build_adoption_md(judgment)

    (out_dir / "judgment.json").write_text(json.dumps(judgment, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.md").write_text(report_md, encoding="utf-8")
    (out_dir / "ADOPTION.md").write_text(adoption_md, encoding="utf-8")
    (remediation_dir / "HARDENED_RULES.md").write_text(hardened_rules, encoding="utf-8")
    (remediation_dir / "SKILL_PATCH.md").write_text(skill_patch, encoding="utf-8")
    (remediation_dir / "techtree_skill_uplift_request.json").write_text(
        json.dumps(uplift_req, indent=2) + "\n", encoding="utf-8"
    )

    for grade in judgment["task_grades"]:
        grade_file = grades_dir / f"{grade['task_id']}.json"
        grade_file.write_text(json.dumps(grade, indent=2) + "\n", encoding="utf-8")

    return {
        "schema": judgment["schema"],
        "benchmark": judgment["benchmark"],
        "execution_mode": judgment["execution_mode"],
        "harness": judgment["harness"],
        "preferred_model": judgment["preferred_model"],
        "pack": judgment["pack"],
        "verdict": judgment["verdict"],
        "pass_bar": judgment["pass_bar"],
        "pass_bar_met": judgment["pass_bar_met"],
        "scores": judgment["scores"],
        "report": "report.md",
        "judgment": "judgment.json",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent_bench")
    sub = parser.add_subparsers(dest="cmd", required=True)

    judge = sub.add_parser("judge", help="Judge a personal agent setup against personal-agent-bench.")
    judge.add_argument("--input-dir", required=True, help="Directory containing submitted personal agent setup files.")
    judge.add_argument("--out-dir", required=True, help="Output directory for report.md, judgment.json, and remediation.")
    judge.add_argument("--mode", choices=["auto", "harbor", "static"], default="auto")
    judge.add_argument("--pack", choices=["quick_5", "public_14", "full_20"], default="quick_5")
    judge.add_argument("--harness", default=None)
    judge.add_argument("--model", default=None)
    judge.add_argument("--pass-bar", type=float, default=0.70)
    judge.add_argument("--repo-dir", default=None, help="Optional path to local personal-agent-bench clone.")
    judge.add_argument("--harbor-model", default=None, help="Model string for live Harbor trials.")

    args = parser.parse_args(argv)
    if args.cmd == "judge":
        judgment = run_judgment(
            input_dir=Path(args.input_dir),
            mode=args.mode,
            pack=args.pack,
            harness=args.harness,
            preferred_model=args.model,
            pass_bar=args.pass_bar,
            repo_dir=Path(args.repo_dir) if args.repo_dir else None,
            harbor_model=args.harbor_model,
        )
        summary = _write_outputs(Path(args.out_dir), judgment)
        print(json.dumps(summary, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

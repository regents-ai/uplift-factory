"""CLI for Techtree Automated Failure Analysis (`runners/autofa`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .diagnose import VALID_MODES, run_autofa_diagnosis
from .report import build_before_after_diff
from .screening import verify_detector_ast


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="techtree-autofa",
        description="Headless, OS-sandboxed Automated Failure Analysis powered by NVIDIA/AutoFA.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_diag = sub.add_parser("diagnose", help="Run AutoFA diagnosis on a local trace folder or JSONL file.")
    p_diag.add_argument("--input", required=True, type=Path, help="Input directory or JSON/JSONL file.")
    p_diag.add_argument("--out-dir", required=True, type=Path, help="Output directory for verified artifacts.")
    p_diag.add_argument("--mode", default="classify", choices=VALID_MODES)
    p_diag.add_argument("--harness", default="custom")
    p_diag.add_argument("--model", default="gemini-4-neon")
    p_diag.add_argument("--benchmark", default="unknown")
    p_diag.add_argument("--pass-bar", type=float, default=0.70)
    p_diag.add_argument("--scrub-secrets", action="store_true")
    p_diag.add_argument("--detectors-dir", type=Path, default=None)

    p_diff = sub.add_parser("diff", help="Compute before/after failure-mode diff between two summary.json files.")
    p_diff.add_argument("--before", required=True, type=Path)
    p_diff.add_argument("--after", required=True, type=Path)
    p_diff.add_argument("--out", required=True, type=Path)

    p_ast = sub.add_parser("audit-detector", help="AST-audit a Python detector file for offline sandbox safety.")
    p_ast.add_argument("path", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "diagnose":
        summary = run_autofa_diagnosis(
            args.input,
            args.out_dir,
            mode=args.mode,
            harness=args.harness,
            model_under_test=args.model,
            benchmark=args.benchmark,
            pass_bar=args.pass_bar,
            scrub_secrets=args.scrub_secrets,
            extra_detectors_dir=args.detectors_dir,
        )
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0

    if args.command == "diff":
        before = json.loads(args.before.read_text(encoding="utf-8"))
        after = json.loads(args.after.read_text(encoding="utf-8"))
        diff = build_before_after_diff(before, after)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(diff, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(diff, indent=2, sort_keys=True))
        return 0

    if args.command == "audit-detector":
        src = args.path.read_text(encoding="utf-8")
        violations = verify_detector_ast(src, filename=args.path.name)
        payload = {"path": str(args.path), "ast_safe": len(violations) == 0, "violations": violations}
        print(json.dumps(payload, indent=2))
        return 0 if not violations else 2

    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

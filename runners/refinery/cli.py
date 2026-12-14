"""CLI entrypoint for Engine 2: Privacy-Preserving Trace-to-Task Refinery.

Usage:
  python3 -m refinery.cli demo --mode private_diffusion|lab_license_pack --out DIR
  python3 -m refinery.cli refine --traces FILE.jsonl --mode ... --out DIR [--org-term AcmeCorp]
  python3 -m refinery.cli refine-cloak --jsonl FILE.jsonl --mode ... --out DIR [--org-term AcmeCorp]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .cloak_ingest import ingest_cloak_jsonl
from .compiler import ProductionTrace
from .exporter import refine_traces_to_bundle, sample_production_traces


def _load_traces_jsonl(path: Path) -> list[ProductionTrace]:
    traces: list[ProductionTrace] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        traces.append(
            ProductionTrace(
                trace_id=raw["trace_id"],
                domain=raw.get("domain", "enterprise_ops"),
                failure_class=raw["failure_class"],
                user_prompt=raw["user_prompt"],
                observed_bad_output=raw["observed_bad_output"],
                expected_output=raw["expected_output"],
                input_records=list(raw["input_records"]),
                rule_description=raw["rule_description"],
                oracle_python_fn=raw["oracle_python_fn"],
                hidden_test_input=list(raw.get("hidden_test_input") or []),
                hidden_expected_output=raw.get("hidden_expected_output"),
                tool_calls=list(raw.get("tool_calls") or []),
                source=raw.get("source", "cloak_relay"),
            )
        )
    return traces


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="refinery", description="Privacy-Preserving Trace-to-Task Refinery CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo", help="Run offline sample refinery with PII/secrets -> verified Harbor+OpenEnv.")
    p_demo.add_argument("--mode", default="lab_license_pack", choices=("private_diffusion", "lab_license_pack"))
    p_demo.add_argument("--out", required=True)

    p_ref = sub.add_parser("refine", help="Refine a JSONL file of production failure traces.")
    p_ref.add_argument("--traces", required=True)
    p_ref.add_argument("--mode", default="private_diffusion", choices=("private_diffusion", "lab_license_pack"))
    p_ref.add_argument("--org-term", action="append", default=[])
    p_ref.add_argument("--out", required=True)

    p_cloak = sub.add_parser(
        "refine-cloak",
        help="Ingest a Regents Cloak / nemo-relay/1 JSONL transcript via Cloak-Shield into Harbor+OpenEnv.",
    )
    p_cloak.add_argument("--jsonl", required=True)
    p_cloak.add_argument("--mode", default="private_diffusion", choices=("private_diffusion", "lab_license_pack"))
    p_cloak.add_argument("--org-term", action="append", default=[])
    p_cloak.add_argument("--blocked-tool", action="append", default=[])
    p_cloak.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    ingest_summary = None
    if args.cmd == "demo":
        manifest = refine_traces_to_bundle(
            sample_production_traces(),
            args.out,
            mode=args.mode,
            org_terms=("AcmeCorp", "AcmeHoldings"),
        )
    elif args.cmd == "refine-cloak":
        traces, summary = ingest_cloak_jsonl(
            Path(args.jsonl),
            blocked_tools=tuple(args.blocked_tool),
        )
        ingest_summary = summary.to_dict()
        manifest = refine_traces_to_bundle(
            traces,
            args.out,
            mode=args.mode,
            org_terms=tuple(args.org_term),
        )
    else:
        traces = _load_traces_jsonl(Path(args.traces))
        manifest = refine_traces_to_bundle(
            traces,
            args.out,
            mode=args.mode,
            org_terms=tuple(args.org_term),
        )
    output_payload = {
        "status": "ok",
        "mode": manifest["mode"],
        "tasks_certified": manifest["tasks_certified"],
        "zero_leak_verified": manifest["privacy_audit"]["zero_leak_verified"],
        "red_team_hacks_found": manifest["red_team_hacks_found"],
    }
    if ingest_summary is not None:
        output_payload["cloak_ingest"] = ingest_summary
    print(json.dumps(output_payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""CLI entrypoint for Engine 4A: Continuous Micro-RSI Autopilot.

Usage:
  python3 -m micro_rsi.cli demo --out DIR [--deployment-id acme_billing]
  python3 -m micro_rsi.cli run-cloak --jsonl FILE --deployment-id ID --out DIR [--org-term AcmeCorp]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from refinery import ingest_cloak_jsonl, sample_production_traces

from .autopilot import DriftSignal, MicroRSIAutopilot, MicroRSIContract


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="micro_rsi", description="Continuous Micro-RSI Autopilot CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo", help="Run one bounded offline Micro-RSI cycle from sample traces -> PR proposal.")
    p_demo.add_argument("--deployment-id", default="acme_billing_agent")
    p_demo.add_argument("--domain", default="billing_ops")
    p_demo.add_argument("--out", required=True)

    p_cloak = sub.add_parser(
        "run-cloak",
        help="Ingest a Regents Cloak / nemo-relay/1 JSONL log through Cloak-Shield -> Refinery -> 4-Layer Harness -> Signed PR proposal.",
    )
    p_cloak.add_argument("--jsonl", required=True)
    p_cloak.add_argument("--deployment-id", default="cloak_prod_agent")
    p_cloak.add_argument("--domain", default="cloak_agent_ops")
    p_cloak.add_argument("--cycle-index", type=int, default=1)
    p_cloak.add_argument("--min-cluster-size", type=int, default=1)
    p_cloak.add_argument("--org-term", action="append", default=[])
    p_cloak.add_argument("--blocked-tool", action="append", default=[])
    p_cloak.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "run-cloak":
        traces, ingest_summary = ingest_cloak_jsonl(
            Path(args.jsonl),
            blocked_tools=tuple(args.blocked_tool),
        )
        contract = MicroRSIContract(
            deployment_id=args.deployment_id,
            domain=args.domain,
            max_cycles=max(3, int(args.cycle_index)),
            max_usd_per_cycle=5.0,
            total_usd_cap=15.0,
            min_failure_cluster_size=max(1, int(args.min_cluster_size)),
        )
        autopilot = MicroRSIAutopilot(contract, Path(args.out).resolve())
        signal = DriftSignal(
            trigger_kind="cloak_failure_cluster",
            cycle_index=max(1, int(args.cycle_index)),
            summary=(
                f"{ingest_summary.traces_emitted} failing Cloak sessions "
                f"({ingest_summary.shield_blocks_detected} Cloak-Shield blocks)"
            ),
            traces=tuple(traces),
            org_terms=tuple(args.org_term),
            estimated_cycle_usd=0.0,
        )
        receipt = autopilot.run_cycle(signal)
        print(
            json.dumps(
                {
                    "status": receipt["status"],
                    "proposal_ready": receipt["proposal_ready"],
                    "auto_deployed": receipt["auto_deployed"],
                    "harness_verdict": receipt.get("harness_verdict"),
                    "refinery_tasks_certified": (receipt.get("refinery") or {}).get("tasks_certified", 0),
                    "zero_leak_verified": (receipt.get("refinery") or {}).get("zero_leak_verified", False),
                    "red_team_hacks_found": (receipt.get("refinery") or {}).get("red_team_hacks_found", 0),
                    "proposal_sha256": receipt.get("proposal_sha256"),
                    "cloak_ingest": ingest_summary.to_dict(),
                },
                indent=2,
            )
        )
        return 0

    contract = MicroRSIContract(
        deployment_id=args.deployment_id,
        domain=args.domain,
        max_cycles=3,
        max_usd_per_cycle=5.0,
        total_usd_cap=15.0,
    )
    autopilot = MicroRSIAutopilot(contract, Path(args.out).resolve())
    signal = DriftSignal(
        trigger_kind="cloak_failure_cluster",
        cycle_index=1,
        summary="2 production Cloak billing incidents detected",
        traces=tuple(sample_production_traces()),
        org_terms=("AcmeCorp", "AcmeHoldings"),
        estimated_cycle_usd=0.0,
    )
    receipt = autopilot.run_cycle(signal)
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "proposal_ready": receipt["proposal_ready"],
                "auto_deployed": receipt["auto_deployed"],
                "harness_verdict": receipt["harness_verdict"],
                "refinery_tasks_certified": (receipt.get("refinery") or {}).get("tasks_certified", 0),
                "proposal_sha256": receipt["proposal_sha256"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

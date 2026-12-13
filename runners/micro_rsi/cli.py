"""CLI entrypoint for Engine 4A: Continuous Micro-RSI Autopilot.

Usage:
  python3 -m micro_rsi.cli demo --out DIR [--deployment-id acme_billing]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from refinery import sample_production_traces

from .autopilot import DriftSignal, MicroRSIAutopilot, MicroRSIContract


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="micro_rsi", description="Continuous Micro-RSI Autopilot CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo", help="Run one bounded offline Micro-RSI cycle from Cloak traces -> PR proposal.")
    p_demo.add_argument("--deployment-id", default="acme_billing_agent")
    p_demo.add_argument("--domain", default="billing_ops")
    p_demo.add_argument("--out", required=True)

    args = parser.parse_args(argv)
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

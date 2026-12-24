"""Offline CLI for Techtree Experience Study replay and study schedule planning.

Usage from Factory root:
  PYTHONPATH=runners python3 -m experience.cli replay --fixture recovery-v1 --out tmp/experience/replay
  PYTHONPATH=runners python3 -m experience.cli plan --design samples/experience/pilot.json --out tmp/experience/plan
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .contract import ExperienceContractError
from .receipts import replay_recovery_fixture
from .schedule import plan_study_schedule


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline Techtree Experience Study CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_replay = sub.add_parser("replay", help="Verify and replay a frozen recovery regression fixture.")
    p_replay.add_argument("--fixture", default="recovery-v1", help="Fixture name under samples/experience/ or path.")
    p_replay.add_argument("--out", type=Path, required=True, help="Output directory for summary.json, events.jsonl, manifest.json.")
    p_replay.add_argument("--response", type=Path, default=None, help="Optional single agent response JSON to score.")

    p_plan = sub.add_parser("plan", help="Build a balanced Williams schedule and verify synthetic gold patterns.")
    p_plan.add_argument("--design", type=Path, required=True, help="Path to study design JSON (e.g. samples/experience/pilot.json).")
    p_plan.add_argument("--out", type=Path, required=True, help="Output directory for schedule.csv, summary.json, events.jsonl, manifest.json.")
    p_plan.add_argument("--require-promotable", action="store_true", help="Reject development-only or non-promotable designs.")

    args = parser.parse_args(argv)
    try:
        if args.command == "replay":
            res = replay_recovery_fixture(args.fixture, out_dir=args.out, response_override=args.response)
            summary = res["summary"] if "summary" in res else res
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 0
        if args.command == "plan":
            res = plan_study_schedule(
                args.design,
                out_dir=args.out,
                require_promotable=bool(args.require_promotable),
            )
            print(json.dumps(res["summary"], indent=2, sort_keys=True))
            return 0
    except ExperienceContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

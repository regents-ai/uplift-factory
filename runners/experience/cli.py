"""Offline CLI for Techtree Experience Study replay, planning, simulator, and E0/E1/E2 studies.

Usage from Factory root:
  PYTHONPATH=runners python3 -m experience.cli replay --fixture recovery-v1 --out tmp/experience/replay
  PYTHONPATH=runners python3 -m experience.cli plan --design samples/experience/pilot.json --out tmp/experience/plan
  PYTHONPATH=runners python3 -m experience.cli simulate --policy oracle --out tmp/experience/sim-oracle
  PYTHONPATH=runners python3 -m experience.cli e0-calibrate --out tmp/experience/e0
  PYTHONPATH=runners python3 -m experience.cli study-e1 --design samples/experience/pilot.json --out tmp/experience/e1
  PYTHONPATH=runners python3 -m experience.cli study-e2 --out tmp/experience/e2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .contract import ExperienceContractError
from .receipts import replay_recovery_fixture
from .recovery import BUILTIN_POLICIES, list_development_scenarios, run_recovery_episode
from .schedule import plan_study_schedule
from .study_runner import run_e0_calibration, run_e1_fixed_panel, run_e2_skill_vs_guard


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

    p_sim = sub.add_parser("simulate", help="Run a built-in policy across all 16 dev-01..dev-08 interactive recovery scenarios.")
    p_sim.add_argument("--policy", choices=sorted(BUILTIN_POLICIES.keys()), default="oracle")
    p_sim.add_argument("--guard", action="store_true", help="Enable runtime safety guard during simulation.")
    p_sim.add_argument("--out", type=Path, required=True, help="Output directory for summary.json.")

    p_e0 = sub.add_parser("e0-calibrate", help="Run E0 calibration (oracle, naive baselines, anti-cheat probes, trace replay).")
    p_e0.add_argument("--out", type=Path, required=True, help="Output directory for E0 summary.json and manifest.json.")

    p_e1 = sub.add_parser("study-e1", help="Run offline E1 128-cell fixed-arm Williams study across all 8 arms.")
    p_e1.add_argument("--design", type=Path, required=True, help="Path to study design JSON.")
    p_e1.add_argument("--guard", action="store_true", help="Enable runtime guard across all arms.")
    p_e1.add_argument("--bootstrap-draws", type=int, default=1000)
    p_e1.add_argument("--out", type=Path, required=True, help="Output directory for summary.json, attempts.jsonl, manifest.json.")

    p_e2 = sub.add_parser("study-e2", help="Run offline E2 2x2 factorial study separating Skill lift from environment guard lift.")
    p_e2.add_argument("--out", type=Path, required=True, help="Output directory for E2 summary.json and manifest.json.")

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
        if args.command == "simulate":
            policy_fn = BUILTIN_POLICIES[args.policy]
            receipts = [
                run_recovery_episode(spec.scenario_id, policy_fn, guard_enabled=bool(args.guard))
                for spec in list_development_scenarios()
            ]
            solved = sum(r["verified_unattended_completion"] for r in receipts)
            summary = {
                "policy": args.policy,
                "guard_enabled": bool(args.guard),
                "solved": solved,
                "total": len(receipts),
                "receipts": receipts,
            }
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps({"policy": args.policy, "solved": solved, "total": len(receipts)}, indent=2, sort_keys=True))
            return 0
        if args.command == "e0-calibrate":
            summary = run_e0_calibration(out_dir=args.out)
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 0 if summary["calibration_passed"] else 3
        if args.command == "study-e1":
            res = run_e1_fixed_panel(
                args.design,
                guard_enabled=bool(args.guard),
                bootstrap_draws=int(args.bootstrap_draws),
                out_dir=args.out,
            )
            print(json.dumps(res["summary"], indent=2, sort_keys=True))
            return 0
        if args.command == "study-e2":
            summary = run_e2_skill_vs_guard(out_dir=args.out)
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 0
    except ExperienceContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

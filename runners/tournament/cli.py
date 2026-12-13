"""One-command `uf` Tournament CLI (`python3 -m tournament.cli ...`).

Supports:
  - `race`: Run a multi-arm tournament across `vrc`, `harbor`, or `cmd` adapters
    with Successive Halving (`ColabPool` or local), `ABBA` interleaving,
    `eval_rigor`, `failure_autopsy`, and versioned `dead_ends.json`.
  - `health`: Check local macOS/Linux RAM & swap pageout health before benchmarking.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adapters import CommandAdapter, HarborOpenEnvAdapter, VrcRacingAdapter
from .runner import check_host_health, run_tournament
from .vrc_sim import HELD_OUT_TRACK_IDS, RUST_DRIVER_BODIES, TRACKS, WORKING_TRACK_IDS


def _cmd_health(_args: argparse.Namespace) -> int:
    report = check_host_health()
    print(json.dumps(report, indent=2))
    return 0 if report["healthy"] else 1


def _cmd_race(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).resolve()
    if args.adapter == "vrc":
        candidates = [
            {"id": did, "driver_id": did, "family": meta["family"]}
            for did, meta in RUST_DRIVER_BODIES.items()
        ]
        working_items = [
            {"id": tid, "track_id": tid, "prompt": f"Drive 60Hz lap on {tid}: {TRACKS[tid].description}"}
            for tid in WORKING_TRACK_IDS
        ]
        held_out_items = [
            {"id": tid, "track_id": tid, "prompt": f"Drive 60Hz lap on {tid}: {TRACKS[tid].description}"}
            for tid in HELD_OUT_TRACK_IDS
        ]
        adapter = VrcRacingAdapter(use_wasm=(args.backend == "colab" or args.wasm))
        report = run_tournament(
            name=args.name or "vrc-rust-wasm-tournament",
            adapter=adapter,
            candidates=candidates,
            working_items=working_items,
            held_out_items=held_out_items,
            baseline_id=args.baseline_id or "baseline_pd",
            out_dir=out_dir,
            keep_top_k=args.keep_top_k,
            held_out_repeats=args.repeats,
            workers=args.workers,
            screen_gpu=None if args.gpu in ("CPU", "none", "") else args.gpu,
            final_gpu=None if args.gpu in ("CPU", "none", "") else args.gpu,
            high_mem=args.high_mem,
            max_cu=args.max_cu,
            backend=args.backend,
            bootstrap_profile="rust_wasm_sim" if args.backend == "colab" else None,
        )
    elif args.adapter == "cmd":
        if not args.command or not args.candidates_json or not args.working_json or not args.held_out_json:
            raise SystemExit("cmd adapter requires --command, --candidates-json, --working-json, --held-out-json")
        candidates = json.loads(Path(args.candidates_json).read_text(encoding="utf-8"))
        working_items = json.loads(Path(args.working_json).read_text(encoding="utf-8"))
        held_out_items = json.loads(Path(args.held_out_json).read_text(encoding="utf-8"))
        adapter = CommandAdapter(args.command)
        report = run_tournament(
            name=args.name or "cmd-tournament",
            adapter=adapter,
            candidates=candidates,
            working_items=working_items,
            held_out_items=held_out_items,
            baseline_id=args.baseline_id or candidates[0]["id"],
            out_dir=out_dir,
            keep_top_k=args.keep_top_k,
            held_out_repeats=args.repeats,
            workers=args.workers,
            backend="local",
        )
    elif args.adapter == "harbor":
        if not args.bundle_dir or not args.candidates_json or not args.working_json or not args.held_out_json:
            raise SystemExit("harbor adapter requires --bundle-dir, --candidates-json, --working-json, --held-out-json")
        candidates = json.loads(Path(args.candidates_json).read_text(encoding="utf-8"))
        working_items = json.loads(Path(args.working_json).read_text(encoding="utf-8"))
        held_out_items = json.loads(Path(args.held_out_json).read_text(encoding="utf-8"))
        adapter = HarborOpenEnvAdapter(Path(args.bundle_dir))
        report = run_tournament(
            name=args.name or "harbor-openenv-tournament",
            adapter=adapter,
            candidates=candidates,
            working_items=working_items,
            held_out_items=held_out_items,
            baseline_id=args.baseline_id or candidates[0]["id"],
            out_dir=out_dir,
            keep_top_k=args.keep_top_k,
            held_out_repeats=args.repeats,
            workers=args.workers,
            backend="local",
        )
    else:
        raise SystemExit(f"Unsupported adapter: {args.adapter}")

    summary = {
        "name": report["name"],
        "winner_id": report["winner_id"],
        "top_challenger_id": report["top_challenger_id"],
        "baseline_id": report["baseline_id"],
        "overall_delta_rate": report["eval_rigor"]["overall"]["delta_rate"],
        "cluster_bootstrap_95": report["eval_rigor"]["overall"]["cluster_bootstrap_95"],
        "simpson_paradox_risk": report["eval_rigor"]["simpson_paradox_risk"],
        "report_path": str(out_dir / "tournament_report.json"),
    }
    print(json.dumps(summary, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="uf-tournament", description="Pluggable Uplift Factory Tournament CLI.")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_health = sub.add_parser("health", help="Check host RAM and swap pressure.")
    p_health.set_defaults(func=_cmd_health)

    p_race = sub.add_parser("race", help="Run a 2-stage Successive Halving + ABBA tournament.")
    p_race.add_argument("--adapter", choices=("vrc", "cmd", "harbor"), default="vrc")
    p_race.add_argument("--name", default=None)
    p_race.add_argument(
        "--out-dir", required=True,
        help="Each run starts fresh. A completed run replaces tournament_report.json. Use a new directory to keep previous results.",
    )
    p_race.add_argument("--backend", choices=("local", "colab"), default="local")
    p_race.add_argument("--workers", type=int, default=4)
    p_race.add_argument("--gpu", default="CPU", help="Colab GPU tier or auto for fallback. Local runs use the CPU.")
    p_race.add_argument("--high-mem", action="store_true")
    p_race.add_argument("--max-cu", type=float, default=20.0)
    p_race.add_argument("--keep-top-k", type=int, default=2)
    p_race.add_argument("--repeats", type=int, default=2)
    p_race.add_argument("--baseline-id", default=None)
    p_race.add_argument("--wasm", action="store_true", help="Compile & run real Rust->WASM even locally")
    p_race.add_argument("--command", default=None)
    p_race.add_argument("--bundle-dir", default=None)
    p_race.add_argument("--candidates-json", default=None)
    p_race.add_argument("--working-json", default=None)
    p_race.add_argument("--held-out-json", default=None)
    p_race.set_defaults(func=_cmd_race)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

"""Live Multi-VM `ColabPool` Rust -> WASM 60 Hz Vercel Racing Tournament Runner.

Runs a bounded, real Google Colab multi-VM parallel tournament:
  - Boots up to `workers` (default 4) simultaneous isolated Colab VMs with
    per-worker `--config` files and shared atomic `spend_pool.json` + hard
    `max_cu` emergency brake (default `20.0 CU`).
  - Warms each VM ONCE (`warm_bootstrap.py`, profile `"rust_wasm_sim"`):
    installs `rustup` + `wasm32-unknown-unknown` target + `wasmtime`.
  - Stage 1 (Working Tracks: `oval_speedway`, `hairpin_circuit`):
    Compiles all 8 `#![no_std]` Rust drivers into real `.wasm` binaries and
    runs 60 Hz `wasmtime` evaluations in parallel across the warm VMs, then
    applies `8 -> 2` Successive Halving (+ retains `baseline_pd`), writing
    eliminated candidates to `dead_ends.json`.
  - Stage 2 (Strictly Held-Out Tracks: `chicane_gp`, `elevation_canyon`):
    Runs interleaved `ABBA` trials (`repeats=2`) for finalists + `baseline_pd`
    across parallel Colab VMs.
  - Emits:
      * `tournament_report.json` (strictly scrubbed via `assert_no_forbidden_keys`)
      * `dead_ends.json` (versioned dead-end memory)
      * `pool_stage1/spend_pool.json` & `pool_stage2_abba/spend_pool.json` (internal CU ledgers)
      * Verifies `colab usage` reports `Active assignments: 0` on exit!
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RUNNERS_DIR = Path(__file__).resolve().parent.parent
for _sub in (RUNNERS_DIR, RUNNERS_DIR / "colab_gpu", RUNNERS_DIR / "measure"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

from session import read_usage  # type: ignore[import-not-found]
from tournament.adapters import VrcRacingAdapter
from tournament.runner import run_tournament
from tournament.vrc_sim import HELD_OUT_TRACK_IDS, RUST_DRIVER_BODIES, TRACKS, WORKING_TRACK_IDS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Execute live multi-VM ColabPool Rust->WASM VRC tournament.")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--gpu", default="CPU", help="Colab tier: CPU, T4, L4, G4, A100, H100, auto")
    parser.add_argument("--high-mem", action="store_true")
    parser.add_argument("--max-cu", type=float, default=20.0)
    parser.add_argument("--keep-top-k", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--backend", choices=("colab", "local"), default="colab")
    args = parser.parse_args(argv)

    usage_before = read_usage() if args.backend == "colab" else None
    gpu_choice = None if args.gpu in ("CPU", "none", "") else args.gpu

    candidates = [
        {"id": did, "driver_id": did, "family": meta["family"]}
        for did, meta in RUST_DRIVER_BODIES.items()
    ]
    working_items = [
        {"id": tid, "track_id": tid, "prompt": f"Drive 60Hz deterministic lap on {tid}: {TRACKS[tid].description}"}
        for tid in WORKING_TRACK_IDS
    ]
    held_out_items = [
        {"id": tid, "track_id": tid, "prompt": f"Drive 60Hz deterministic lap on {tid}: {TRACKS[tid].description}"}
        for tid in HELD_OUT_TRACK_IDS
    ]

    adapter = VrcRacingAdapter(use_wasm=(args.backend == "colab"))
    report = run_tournament(
        name="vrc-rust-wasm-colab-pool",
        adapter=adapter,
        candidates=candidates,
        working_items=working_items,
        held_out_items=held_out_items,
        baseline_id="baseline_pd",
        out_dir=args.out_dir,
        keep_top_k=args.keep_top_k,
        held_out_repeats=args.repeats,
        workers=args.workers,
        screen_gpu=gpu_choice,
        final_gpu=gpu_choice,
        high_mem=args.high_mem,
        max_cu=args.max_cu,
        backend=args.backend,
        bootstrap_profile="rust_wasm_sim" if args.backend == "colab" else None,
    )

    usage_after = read_usage() if args.backend == "colab" else None
    cu_spent = None
    if (
        usage_before
        and usage_after
        and usage_before.get("balance_cu") is not None
        and usage_after.get("balance_cu") is not None
    ):
        cu_spent = round(max(0.0, float(usage_before["balance_cu"]) - float(usage_after["balance_cu"])), 4)

    ops_summary = {
        "backend": args.backend,
        "workers": args.workers,
        "gpu": gpu_choice or "CPU",
        "winner_id": report["winner_id"],
        "baseline_id": report["baseline_id"],
        "stage1_peak_concurrent_workers": report["stage1_working_screen"]["pool"]["peak_concurrent_workers"],
        "stage2_peak_concurrent_workers": report["stage2_held_out_abba"]["pool"]["peak_concurrent_workers"],
        "finalist_leaderboard": report["stage2_held_out_abba"]["finalist_leaderboard"],
        "overall_eval_rigor": report["eval_rigor"]["overall"],
        "simpson_paradox_risk": report["eval_rigor"]["simpson_paradox_risk"],
        "dead_ends_count": report["dead_ends_summary"]["count"],
        "usage_before": usage_before,
        "usage_after": usage_after,
        "cu_spent_total": cu_spent,
        "report_path": str(args.out_dir.resolve() / "tournament_report.json"),
    }
    print(json.dumps(ops_summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

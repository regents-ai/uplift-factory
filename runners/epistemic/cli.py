"""CLI entrypoint for UpliftFactory.Epistemic (`python3 -m epistemic.cli ...`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backend import EpistemicBackend, EpistemicContract
from .engines import (
    BasinExitEngine,
    BlindReviewRouter,
    ColabBurnAllocator,
    ControlEvolutionProbe,
    SaturationMonitor,
)


def _read_json_arg(raw: str) -> dict:
    p = Path(raw)
    if p.exists() and p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="uf-epistemic")
    parser.add_argument("--store", required=True, help="Epistemic backend store directory")
    parser.add_argument("--elixir-platform", default="", help="Optional uplift-factory/platform path for live Ash sync")
    parser.add_argument("--sync-elixir", action="store_true", help="Mirror writes into Elixir/Ash Postgres")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_freeze = sub.add_parser("freeze", help="Freeze a new EpistemicContract from JSON")
    p_freeze.add_argument("--contract", required=True)

    p_wave = sub.add_parser("spawn-wave", help="Spawn a distant-seed wave (N>=4 orthogonal families)")
    p_wave.add_argument("--slug", required=True)
    p_wave.add_argument("--seeds", required=True)
    p_wave.add_argument("--min-families", type=int, default=4)

    p_claim = sub.add_parser("submit-claim", help="Submit a surviving or sideways claim")
    p_claim.add_argument("--slug", required=True)
    p_claim.add_argument("--payload", required=True)

    p_blind = sub.add_parser("blind-prompts", help="Generate scrubbed blind failure-mode review packets")
    p_blind.add_argument("--slug", required=True)
    p_blind.add_argument("--claim-id", required=True)

    p_rev = sub.add_parser("review", help="Record a blind failure-mode review verdict")
    p_rev.add_argument("--slug", required=True)
    p_rev.add_argument("--claim-id", required=True)
    p_rev.add_argument("--payload", required=True)

    p_repro = sub.add_parser("reproduce", help="Record an independent fresh-agent reproduction")
    p_repro.add_argument("--slug", required=True)
    p_repro.add_argument("--claim-id", required=True)
    p_repro.add_argument("--payload", required=True)

    p_basin = sub.add_parser("basin-check", help="Evaluate local basin trapping & emit escape directive")
    p_basin.add_argument("--slug", required=True)

    p_resurf = sub.add_parser("resurface", help="Resurface conditional dead ends matching new triggers")
    p_resurf.add_argument("--slug", required=True)
    p_resurf.add_argument("--triggers", required=True, help="Comma-separated active triggers")

    p_sat = sub.add_parser("saturation-check", help="Evaluate wave IG and seal handover if saturated")
    p_sat.add_argument("--slug", required=True)
    p_sat.add_argument("--external-oracle-required", action="store_true")
    p_sat.add_argument("--residual", default="")

    p_alloc = sub.add_parser("allocate", help="Allocate up to 3 Colab VMs across active campaigns")
    p_alloc.add_argument("--global-cu-cap", type=float, default=1200.0)
    p_alloc.add_argument("--max-vms", type=int, default=3)

    p_status = sub.add_parser("status", help="Inspect campaign or full portfolio status")
    p_status.add_argument("--slug", default="")

    args = parser.parse_args(argv)
    backend = EpistemicBackend(
        args.store,
        elixir_platform_dir=args.elixir_platform or None,
        sync_elixir=args.sync_elixir,
    )

    if args.cmd == "freeze":
        data = _read_json_arg(args.contract)
        res = backend.freeze_contract(EpistemicContract(**data))
    elif args.cmd == "spawn-wave":
        seeds_data = _read_json_arg(args.seeds)
        seeds = seeds_data["seeds"] if isinstance(seeds_data, dict) else seeds_data
        res = backend.spawn_distant_wave(args.slug, seeds, min_distinct_families=args.min_families)
    elif args.cmd == "submit-claim":
        res = backend.submit_claim(args.slug, **_read_json_arg(args.payload))
    elif args.cmd == "blind-prompts":
        res = BlindReviewRouter(backend).build_blind_review_prompts(args.slug, args.claim_id)
    elif args.cmd == "review":
        res = backend.record_blind_review(args.slug, args.claim_id, **_read_json_arg(args.payload))
    elif args.cmd == "reproduce":
        res = backend.record_reproduction(args.slug, args.claim_id, **_read_json_arg(args.payload))
    elif args.cmd == "basin-check":
        res = BasinExitEngine(backend).evaluate_basin(args.slug)
    elif args.cmd == "resurface":
        triggers = [t.strip() for t in args.triggers.split(",") if t.strip()]
        res = BasinExitEngine(backend).resurface_dead_ends(args.slug, triggers)
    elif args.cmd == "saturation-check":
        res = SaturationMonitor(backend).evaluate_wave(
            args.slug,
            external_oracle_required=args.external_oracle_required,
            residual_uncertainty=args.residual,
        )
    elif args.cmd == "allocate":
        res = ColabBurnAllocator(
            backend,
            global_cu_cap=args.global_cu_cap,
            max_concurrent_vms=args.max_vms,
        ).allocate_slots()
    elif args.cmd == "status":
        if args.slug:
            res = backend.get_campaign(args.slug)
        else:
            res = ColabBurnAllocator(backend).portfolio_status()
    else:
        raise SystemExit(2)

    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

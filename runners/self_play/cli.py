"""CLI entrypoint for Engine 1: Frontier ZPD Self-Play Curriculum & Red-Teaming.

Usage:
  python3 -m self_play.cli demo --out DIR [--generations 3]
  python3 -m self_play.cli red-team --task-json FILE --out FILE
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from .curriculum import SelfPlayEngine, export_frontier_exchange_pack, seed_domain_tasks
from .exchange_publish import write_exchange_pack_payload
from .frontier_api import (
    ApiBudgetMeter,
    FrontierSandboxSolver,
    FrontierTaskProposer,
    load_env_file_into_os,
    resolve_api_key_env,
)
from .red_team import red_team_task_candidate
from .spec import SelfPlayContract, TaskCandidate


def _deterministic_frontier_sim(cand: TaskCandidate, model: str, trial_idx: int) -> dict[str, Any]:
    """Offline deterministic calibration simulator for zero-spend CLI/CI verification."""
    # Gen 0 seeds are mastered by frontier models (100%); Gen 1+ compositional/tightened
    # tasks sit squarely inside the ZPD band (40%–60% pass rate).
    if cand.generation == 0:
        return {"passed": True, "reward": 1.0}
    digest = int(hashlib.sha256(f"{cand.task_id}:{model}:{trial_idx}".encode()).hexdigest()[:8], 16)
    passed = (digest % 5) < 2  # ~40% frontier pass rate
    return {"passed": passed, "reward": 1.0 if passed else 0.0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="self_play", description="Frontier ZPD Self-Play & Red-Team CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo", help="Run an offline self-play generation ratchet + export pack.")
    p_demo.add_argument("--slug", default="frontier_zpd_demo")
    p_demo.add_argument("--domain", default="data_reconciliation")
    p_demo.add_argument("--generations", type=int, default=2)
    p_demo.add_argument("--out", required=True)

    p_live = sub.add_parser("live-poc", help="Run a hard-budget-capped live Frontier API Self-Play PoC.")
    p_live.add_argument("--slug", default="frontier_live_poc_v1")
    p_live.add_argument("--domain", default="enterprise_systems")
    p_live.add_argument("--provider", default="anthropic", choices=("anthropic", "google", "openai"))
    p_live.add_argument("--proposer-provider", default=None, choices=("anthropic", "google", "openai"))
    p_live.add_argument("--api-key-env", default=None)
    p_live.add_argument("--proposer-api-key-env", default=None)
    p_live.add_argument("--solver-model", default="claude-fable-5-2")
    p_live.add_argument("--proposer-model", default="claude-opus-5-5")
    p_live.add_argument("--generations", type=int, default=3)
    p_live.add_argument("--trials", type=int, default=3)
    p_live.add_argument("--tasks-per-gen", type=int, default=2)
    p_live.add_argument("--max-usd", type=float, default=8.0)
    p_live.add_argument("--env-file", default=None)
    p_live.add_argument("--out", required=True)

    p_pub = sub.add_parser(
        "publish-pack",
        help="Convert an Exchange Pack dir into a COGS-free techtree.frontier_exchange.pack.v1 JSON file.",
    )
    p_pub.add_argument("--pack-dir", required=True)
    p_pub.add_argument("--pack-id", required=True)
    p_pub.add_argument("--title", required=True)
    p_pub.add_argument("--category", default="frontier_self_play")
    p_pub.add_argument("--category-label", default="Frontier Self-Play (Path 2F)")
    p_pub.add_argument("--proposer-model", default="CompositionalMutator")
    p_pub.add_argument("--out", required=True)

    p_rt = sub.add_parser("red-team", help="Run the 4-stage adversarial red-team fortress on a task JSON.")
    p_rt.add_argument("--task-json", required=True)
    p_rt.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "demo":
        out = Path(args.out).resolve()
        contract = SelfPlayContract(
            campaign_slug=args.slug,
            domain=args.domain,
            max_generations=args.generations,
            trials_per_task=5,
        )
        engine = SelfPlayEngine(contract, out / "work", solver_fn=_deterministic_frontier_sim)
        summary = engine.run(seed_domain_tasks(args.domain))
        card = export_frontier_exchange_pack(engine, out / "exchange_pack")
        print(
            json.dumps(
                {
                    "status": "ok",
                    "campaign_slug": args.slug,
                    "evaluated": summary["totals"]["evaluated"],
                    "live_frontier": card["live_frontier_count"],
                    "regression_lock": card["regression_lock_count"],
                    "red_team_hacks_found": card["red_team_hacks_found"],
                    "exchange_card": str(out / "exchange_pack" / "exchange_card.json"),
                },
                indent=2,
            )
        )
        return 0

    if args.cmd == "publish-pack":
        res = write_exchange_pack_payload(
            args.pack_dir,
            args.out,
            pack_id=args.pack_id,
            title=args.title,
            category=args.category,
            category_label=args.category_label,
            proposer_model=args.proposer_model,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "live-poc":
        if args.env_file:
            load_env_file_into_os(args.env_file)
        out = Path(args.out).resolve()
        out.mkdir(parents=True, exist_ok=True)
        budget = ApiBudgetMeter(max_usd=min(float(args.max_usd), 9.50))
        solver_provider = args.provider
        proposer_provider = args.proposer_provider or solver_provider
        solver_key_env = resolve_api_key_env(solver_provider, args.api_key_env)
        proposer_key_env = resolve_api_key_env(proposer_provider, args.proposer_api_key_env)
        solver = FrontierSandboxSolver(
            provider=solver_provider,
            api_key_env=solver_key_env,
            budget=budget,
            effort="low",
            max_tokens=2048,
        )
        proposer = FrontierTaskProposer(
            provider=proposer_provider,
            model=args.proposer_model,
            api_key_env=proposer_key_env,
            budget=budget,
            effort="low",
            max_tokens=12000,
            tasks_per_gen=args.tasks_per_gen,
        )
        contract = SelfPlayContract(
            campaign_slug=args.slug,
            domain=args.domain,
            target_models=(args.solver_model,),
            zpd_low=0.15,
            zpd_high=0.67,
            saturation_threshold=0.85,
            trials_per_task=args.trials,
            max_generations=args.generations,
        )
        engine = SelfPlayEngine(
            contract,
            out / "work",
            solver_fn=solver,
            mutator_fn=proposer,
            repair_fn=proposer.repair_oracle,
        )
        summary = engine.run(seed_domain_tasks(args.domain))
        card = export_frontier_exchange_pack(engine, out / "exchange_pack")
        # Persist internal API token/USD accounting STRICTLY outside exchange_pack/
        internal_usage = {
            "budget": budget.summary(),
            "calls": budget.calls,
        }
        (out / "_internal_api_usage.json").write_text(
            json.dumps(internal_usage, indent=2) + "\n", encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "campaign_slug": args.slug,
                    "solver_model": args.solver_model,
                    "proposer_model": args.proposer_model,
                    "generations_completed": len(summary["generations"]),
                    "evaluated": summary["totals"]["evaluated"],
                    "live_frontier": card["live_frontier_count"],
                    "regression_lock": card["regression_lock_count"],
                    "quarantined_excluded": card["quarantined_excluded_count"],
                    "red_team_hacks_found": card["red_team_hacks_found"],
                    "internal_api_summary": budget.summary(),
                    "exchange_card": str(out / "exchange_pack" / "exchange_card.json"),
                },
                indent=2,
            )
        )
        return 0

    raw = json.loads(Path(args.task_json).read_text(encoding="utf-8"))
    cand = TaskCandidate(
        task_id=raw["task_id"],
        generation=int(raw.get("generation", 0)),
        domain=str(raw.get("domain", "custom")),
        instruction=raw["instruction"],
        workspace_files=dict(raw.get("workspace_files") or {}),
        oracle_script=raw["oracle_script"],
        verifier_script=raw["verifier_script"],
        parent_ids=tuple(raw.get("parent_ids") or ()),
        mutation_kind=str(raw.get("mutation_kind", "seed")),
        difficulty_tags=tuple(raw.get("difficulty_tags") or ()),
        expected_invariants=tuple(raw.get("expected_invariants") or ()),
        canary_secrets=tuple(raw.get("canary_secrets") or ()),
    )
    report = red_team_task_candidate(cand)
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"task_id": cand.task_id, "passed": report.passed, "hacks_found": report.hacks_found}))
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

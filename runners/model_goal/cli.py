"""CLI entrypoint for Techtree + Uplift Factory Autonomous Goal-Driven Model Campaigns.

Subcommands:
  plan      --goal ... --hardware G4 --out blueprint.json
  curate    --input raw.jsonl --out-dir data/ [--held-out eval.jsonl] [--human-targets-only]
  prepare   --goal ... --input raw.jsonl --work-dir out/ (plans + curates + materializes all 4 stages)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .campaign_loop import run_autonomous_campaign
from .curator import curate_corpus, synthesize_prompt_side_sft_rows
from .planner import HARDWARE_PROFILES, GoalSpec, plan_goal_blueprint


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(prog="model_goal", description="Autonomous goal-driven model factory CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Generate a hardware-aware multi-stage goal blueprint.")
    p_plan.add_argument("--goal", required=True)
    p_plan.add_argument("--domain", default="auto", choices=("auto", "writing_humanization", "coding_agent", "reasoning_efficiency", "domain_specialist"))
    p_plan.add_argument("--reference-model", default="")
    p_plan.add_argument("--objective", default="pareto_10x", choices=("beat_reference", "eval_plus_50", "tokens_minus_50", "pareto_10x"))
    p_plan.add_argument("--hardware", default="G4", choices=sorted(HARDWARE_PROFILES))
    p_plan.add_argument("--max-hours", type=float, default=24.0)
    p_plan.add_argument("--max-usd", type=float, default=40.0)
    p_plan.add_argument("--base-model", default=None)
    p_plan.add_argument("--publish-hf-repo", default=None)
    p_plan.add_argument("--out", required=True)

    p_prep = sub.add_parser("prepare", help="Plan, scrub/decontaminate corpus, and materialize Stage 1-4 scripts/configs.")
    p_prep.add_argument("--goal", required=True)
    p_prep.add_argument("--domain", default="auto", choices=("auto", "writing_humanization", "coding_agent", "reasoning_efficiency", "domain_specialist"))
    p_prep.add_argument("--reference-model", default="")
    p_prep.add_argument("--objective", default="pareto_10x", choices=("beat_reference", "eval_plus_50", "tokens_minus_50", "pareto_10x"))
    p_prep.add_argument("--hardware", default="G4", choices=sorted(HARDWARE_PROFILES))
    p_prep.add_argument("--max-hours", type=float, default=24.0)
    p_prep.add_argument("--max-usd", type=float, default=40.0)
    p_prep.add_argument("--base-model", default=None)
    p_prep.add_argument("--publish-hf-repo", default=None)
    p_prep.add_argument("--input", required=True, help="Raw corpus JSONL path.")
    p_prep.add_argument("--held-out", default=None, help="Optional held-out JSONL path for decontamination.")
    p_prep.add_argument("--work-dir", required=True)

    args = parser.parse_args()

    spec = GoalSpec(
        goal=args.goal,
        domain=args.domain,
        reference_model=args.reference_model,
        objective=args.objective,
        hardware=args.hardware,
        max_hours=args.max_hours,
        max_usd=args.max_usd,
        base_model_override=args.base_model,
        publish_hf_repo=args.publish_hf_repo,
    )
    blueprint = plan_goal_blueprint(spec)

    if args.cmd == "plan":
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(blueprint, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "planned", "blueprint": str(out), "base_model": blueprint["selected_base_model"]["model_id"], "domain": blueprint["domain"]}))
        return 0

    raw_rows = _load_jsonl(Path(args.input))
    held_texts: list[str] = []
    if args.held_out:
        for obj in _load_jsonl(Path(args.held_out)):
            for key in ("text", "target", "prompt", "reference"):
                if isinstance(obj.get(key), str):
                    held_texts.append(obj[key])

    state = run_autonomous_campaign(
        blueprint,
        Path(args.work_dir),
        raw_rows,
        held_out_texts=held_texts,
        executor=None,
    )
    print(json.dumps({"status": state["status"], "work_dir": args.work_dir, "kept_rows": state["hygiene_audit"]["kept_rows"], "stages": sorted(state["stage_files"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

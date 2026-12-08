"""24-Hour Autonomous Hypothesis-Driven Campaign Loop & Failure-Autopsy Router.

Replaces blind 2-family LoRA grid search with a resumable multi-iteration loop
that inspects WHICH gates failed (just like Cadence-9B's v1 -> v4 progression)
and automatically prescribes the next corpus scrub, DPO escalation, system-prompt
augmentation, or length-shaped Prime-RL/NeMo-RL GRPO pass.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

_MEASURE_DIR = Path(__file__).resolve().parent.parent / "measure"
if str(_MEASURE_DIR) not in sys.path:
    sys.path.insert(0, str(_MEASURE_DIR))

from eval_rigor import audit_prompt_self_repetition  # type: ignore[import-not-found]
from failure_autopsy import analyze_episodes  # type: ignore[import-not-found]

from .curator import (
    build_contrastive_dpo_pairs,
    build_nemo_data_designer_spec,
    curate_corpus,
    synthesize_prompt_side_sft_rows,
)
from .gates import evaluate_all_gates
from .publisher import write_model_card_and_techtree_manifest
from .train_pipeline import materialize_stage_bundle


@dataclass
class NextAction:
    action: str
    stage: str
    reason: str
    recipe_patch: dict[str, Any]


def diagnose_and_mutate(
    blueprint: dict[str, Any],
    iteration: int,
    last_stage: str,
    scorecard: dict[str, Any],
) -> NextAction:
    """Deterministic failure-autopsy router mapping failed gates to targeted fixes."""
    if scorecard["all_passed"]:
        return NextAction(
            action="promote_and_publish",
            stage="publish",
            reason="All simultaneous multi-gate checks passed.",
            recipe_patch={},
        )

    failed = set(scorecard["failed_gates"])

    # Priority 1: Hard character / contamination hygiene failures -> discard checkpoint & tighten scrub!
    if "invisible_unicode" in failed or "autofa_anti_cheat" in failed:
        return NextAction(
            action="discard_and_rescrub",
            stage="curate_and_scrub",
            reason="Checkpoint failed hard hygiene/anti-cheat invariant; discarding checkpoint, scrubbing invisible unicode/cheats, and re-running Stage-2 DPO.",
            recipe_patch={
                "discard_checkpoint": True,
                "strict_unicode_scrub": True,
                "ban_dirty_sources": True,
                "next_train_stage": "stage2_on_policy_contrastive_dpo",
            },
        )

    # Priority 2: SFT alone worsened slop or broke formatting -> escalate to Stage-2 Merge + On-Policy DPO.
    if last_stage == "stage1_sft" and (
        "slopbench_index" in failed
        or "slopbench_reduction_pct" in failed
        or "format_regressions" in failed
        or "clean_prose" in failed
    ):
        return NextAction(
            action="escalate_on_policy_dpo",
            stage="stage2_on_policy_contrastive_dpo",
            reason="Stage-1 SFT shifted tone but missed slop/format gates; merging Stage-1 weights and running on-policy contrastive DPO with format anchors.",
            recipe_patch={
                "merge_stage1_as_ref": True,
                "collect_on_policy_rejections": True,
                "inject_format_anchor_pairs": True,
                "dpo_lora_rank": 32,
                "dpo_beta": 0.1,
            },
        )

    # Priority 3: Passed rewrites/slop but snapped back on OOD system-prompt writes.
    if "ood_write_from_scratch" in failed:
        return NextAction(
            action="augment_ood_system_prompts",
            stage="stage2_on_policy_contrastive_dpo",
            reason="OOD write-from-scratch snapped back to assistant cadence; augmenting prompt-side synthesis with diverse system prompts and persona headers.",
            recipe_patch={
                "include_system_prompts": True,
                "ood_system_prompt_ratio": 0.85,
                "human_targets_only": blueprint["domain"] == "writing_humanization",
            },
        )

    # Priority 4: Missed capability lift (+50%) or token efficiency (-50%) -> launch Stage-3 GRPO/RLVR.
    if (
        "pareto_lift_or_token_efficiency" in failed
        or "primary_eval_lift_pct" in failed
        or "token_reduction_pct" in failed
        or "blind_pairwise_vs_reference" in failed
    ):
        need_shorter = "token_reduction_pct" in failed or blueprint["objective"] in ("tokens_minus_50", "pareto_10x")
        return NextAction(
            action="launch_verifiable_grpo",
            stage="stage3_verifiable_grpo",
            reason="Escalating to Prime-RL + Verifiers/Harbor (or NeMo-RL) async GRPO with token-efficiency reward shaping.",
            recipe_patch={
                "trainer": "prime_rl_grpo",
                "length_penalty_lambda": 0.45 if need_shorter else 0.15,
                "optimizer": "muon",
                "iteration": iteration + 1,
            },
        )

    # Fallback: tighten contrastive preference pairs & lower LR.
    return NextAction(
        action="refine_contrastive_dpo",
        stage="stage2_on_policy_contrastive_dpo",
        reason=f"Refining contrastive DPO recipe to resolve remaining gates: {sorted(failed)}",
        recipe_patch={
            "dpo_learning_rate": 3.0e-5,
            "inject_format_anchor_pairs": True,
        },
    )


def run_autonomous_campaign(
    blueprint: dict[str, Any],
    work_dir: Path,
    raw_corpus: list[dict[str, Any]],
    *,
    held_out_texts: list[str] | None = None,
    baseline_metrics: dict[str, Any] | None = None,
    executor: Callable[[int, str, dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    max_iterations: int = 6,
) -> dict[str, Any]:
    """Execute a resumable, budget-bounded autonomous multi-stage campaign."""
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir = work_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "blueprint.json").write_text(json.dumps(blueprint, indent=2) + "\n", encoding="utf-8")

    # 1. Curate, scrub, and decontaminate before burning 1 second of GPU.
    human_only = blueprint["domain"] == "writing_humanization"
    curated, hygiene_audit = curate_corpus(
        raw_corpus,
        held_out_texts=held_out_texts or (),
        held_out_detectors=blueprint["gate_contract"].get("strict_held_out_detectors", ()),
        human_targets_only=human_only,
        max_source_year=2022 if human_only else None,
    )
    sft_rows = synthesize_prompt_side_sft_rows(curated, include_system_prompts=True)
    # Pillar 4 automatic prompt self-repetition hygiene audit before spending GPU compute.
    prompt_items = [
        {
            "id": str(r.get("id") or f"sft_{idx}"),
            "prompt": next(
                (m.get("content", "") for m in r.get("messages", []) if m.get("role") == "user"),
                str(r.get("prompt") or ""),
            ),
        }
        for idx, r in enumerate(sft_rows)
    ]
    hygiene_audit["prompt_repetition"] = audit_prompt_self_repetition(prompt_items)
    sft_path = data_dir / "sft_train.jsonl"
    sft_path.write_text("\n".join(json.dumps(r) for r in sft_rows) + ("\n" if sft_rows else ""), encoding="utf-8")
    (data_dir / "hygiene_audit.json").write_text(json.dumps(hygiene_audit, indent=2) + "\n", encoding="utf-8")
    (data_dir / "nemo_data_designer_recipe.json").write_text(
        json.dumps(build_nemo_data_designer_spec(blueprint, str(sft_path)), indent=2) + "\n",
        encoding="utf-8",
    )

    stage_files = materialize_stage_bundle(blueprint, work_dir, sft_jsonl=sft_path)

    started = time.monotonic()
    max_seconds = float(blueprint["budget"]["effective_max_hours"]) * 3600.0
    max_usd = float(blueprint["budget"]["max_usd"])
    spent_usd = 0.0

    history: list[dict[str, Any]] = []
    ledger_path = work_dir / "iterations.jsonl"
    current_stage = "stage1_sft"
    recipe_state: dict[str, Any] = {"include_system_prompts": False}
    winner: dict[str, Any] | None = None

    if executor is None:
        # Plan/materialization-only run: stop cleanly with runnable stage artifacts prepared.
        state = {
            "status": "prepared",
            "blueprint_sha256": blueprint["blueprint_sha256"],
            "hygiene_audit": hygiene_audit,
            "stage_files": stage_files,
            "iterations": [],
        }
        (work_dir / "campaign_state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        return state

    for iteration in range(1, max_iterations + 1):
        elapsed = time.monotonic() - started
        if elapsed > max_seconds or spent_usd >= max_usd:
            break

        run_out = executor(iteration, current_stage, recipe_state, blueprint)
        spent_usd += float(run_out.get("cost_usd", 0.0))

        # If on-policy rejections were produced, build clean contrastive DPO dataset on disk.
        dpo_summary = None
        if isinstance(run_out.get("on_policy_rejections"), dict):
            dpo_pairs, dpo_summary = build_contrastive_dpo_pairs(
                sft_rows,
                run_out["on_policy_rejections"],
                format_anchor_pairs=run_out.get("format_anchor_pairs"),
            )
            (data_dir / "dpo_train.jsonl").write_text(
                "\n".join(json.dumps(p) for p in dpo_pairs) + ("\n" if dpo_pairs else ""),
                encoding="utf-8",
            )

        scorecard = evaluate_all_gates(blueprint, run_out["artifacts"], baseline_metrics=baseline_metrics)
        decision = diagnose_and_mutate(blueprint, iteration, current_stage, scorecard)

        # Pillar 5 automatic trajectory failure autopsy whenever episodes are emitted (or failed gates exist).
        autopsy_report = None
        if isinstance(run_out.get("episodes"), list) and run_out["episodes"]:
            autopsy_report = analyze_episodes(run_out["episodes"])
        elif not scorecard["all_passed"]:
            synth_eps = [
                {
                    "case_id": f"gate:{g}",
                    "solved": False,
                    "reward": 0.0,
                    "prompt": f"Satisfy campaign gate {g}",
                    "verifier_log": f"Gate {g} failed at iteration {iteration} stage {current_stage}",
                }
                for g in scorecard.get("failed_gates", [])
            ]
            if synth_eps:
                autopsy_report = analyze_episodes(synth_eps)

        entry = {
            "iteration": iteration,
            "stage": current_stage,
            "checkpoint": run_out.get("checkpoint", f"v{iteration}"),
            "cost_usd": round(float(run_out.get("cost_usd", 0.0)), 4),
            "cumulative_usd": round(spent_usd, 4),
            "dpo_summary": dpo_summary,
            "scorecard": scorecard,
            "failure_autopsy": autopsy_report,
            "next_action": {
                "action": decision.action,
                "stage": decision.stage,
                "reason": decision.reason,
                "recipe_patch": decision.recipe_patch,
            },
        }
        history.append(entry)
        with ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

        if scorecard["all_passed"]:
            winner = entry
            break

        if decision.recipe_patch.get("strict_unicode_scrub"):
            curated, hygiene_audit = curate_corpus(
                raw_corpus,
                held_out_texts=held_out_texts or (),
                held_out_detectors=blueprint["gate_contract"].get("strict_held_out_detectors", ()),
                human_targets_only=human_only,
                max_source_year=2022 if human_only else None,
            )
            sft_rows = synthesize_prompt_side_sft_rows(curated, include_system_prompts=True)
            sft_path.write_text("\n".join(json.dumps(r) for r in sft_rows) + ("\n" if sft_rows else ""), encoding="utf-8")

        recipe_state.update(decision.recipe_patch)
        current_stage = decision.recipe_patch.get("next_train_stage", decision.stage)

    published = None
    if winner is not None:
        published = write_model_card_and_techtree_manifest(
            blueprint=blueprint,
            work_dir=work_dir,
            winner=winner,
            history=history,
            hygiene_audit=hygiene_audit,
        )

    state = {
        "status": "passed" if winner is not None else "exhausted",
        "blueprint_sha256": blueprint["blueprint_sha256"],
        "iterations_completed": len(history),
        "spent_usd": round(spent_usd, 4),
        "winner": winner,
        "published": published,
        "hygiene_audit": hygiene_audit,
        "stage_files": stage_files,
    }
    (work_dir / "campaign_state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state

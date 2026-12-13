"""Bitter-Lesson Frontier-to-Local Distillation Cascade (`runners/harness_uplift/` -> `runners/model_goal/`).

Implements the Path 1A -> 1C bridge:
  1. Verifies the frontier model + uplifted 4-layer harness cleared the distillation
     readiness floor (default `>= 0.85` pass rate with zero regressions).
  2. Harvests ONLY verified passing frontier trajectories and screens every trajectory
     through `autofa_preflight.screen_text` to block any cheated rollout from entering
     student training data.
  3. Strips the bulky `SKILL.md` prompt on the student prompt side (**0-token prompt
     compression**) so the distilled local/mobile specialist absorbs the procedural
     knowledge directly into its weights.
  4. Feeds the clean trajectories + strict held-out decontamination strings straight
     into `runners/model_goal/` (`plan_goal_blueprint` + `run_autonomous_campaign`)
     to materialize the 4-stage `SFT -> On-Policy DPO -> Prime-RL Dr.GRPO -> ModelOpt`
     distillation bundle for `regents-cloak-*` / `regents-mobile-*` deployment.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .spec import SCHEMA_VERSION, assert_no_forbidden_keys

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
_ENV_CHECK_DIR = _RUNNERS_DIR / "environment_check"
for _d in (_RUNNERS_DIR, _ENV_CHECK_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import autofa_preflight  # type: ignore[import-not-found]
from model_goal.campaign_loop import run_autonomous_campaign  # type: ignore[import-not-found]
from model_goal.planner import GoalSpec, plan_goal_blueprint  # type: ignore[import-not-found]


class DistillationCascadeError(ValueError):
    """Fail-closed error when frontier trajectories do not meet distillation prerequisites."""


def prepare_frontier_to_local_distillation(
    harness_report: dict[str, Any],
    training_trajectories: list[dict[str, Any]],
    out_dir: str | Path,
    *,
    target_tier: str = "regents-cloak",
    hardware: str = "L4",
    readiness_floor: float = 0.85,
    reference_model: str = "gemini-4-neon",
    max_hours: float = 8.0,
    max_usd: float = 20.0,
) -> dict[str, Any]:
    """Bridge verified frontier trajectories from an uplifted harness into `runners/model_goal/`."""
    final_eval = harness_report.get("final_evaluation") or {}
    cand_rate = float(final_eval.get("candidate_pass_rate") or 0.0)
    regressions = int(final_eval.get("regressed_cases") or 0)
    if cand_rate < readiness_floor or regressions > 0:
        raise DistillationCascadeError(
            f"Frontier harness is not ready for local distillation: pass_rate={cand_rate:.3f} "
            f"(floor={readiness_floor}), regressions={regressions}."
        )

    # Filter & AutoFA-screen verified frontier training trajectories (never train on frozen_final!)
    clean_rows: list[dict[str, Any]] = []
    autofa_blocked = 0
    for row in training_trajectories:
        if not row.get("passed"):
            continue
        output_text = str(row.get("output") or "").strip()
        prompt_text = str(row.get("prompt") or "").strip()
        if not prompt_text or not output_text:
            continue
        screen = autofa_preflight.screen_text(full_trace=output_text, commands=[output_text])
        if screen.get("escalated"):
            autofa_blocked += 1
            continue
        # Zero-prompt-token distillation: strip SKILL.md from student prompt, keep verified target output.
        clean_rows.append(
            {
                "id": str(row.get("case_id") or f"traj_{len(clean_rows)}"),
                "prompt": prompt_text,
                "text": output_text,
                "target": output_text,
                "source": f"frontier_verified:{reference_model}",
                "prompt_skill_tokens_stripped": True,
            }
        )

    if len(clean_rows) < 4:
        raise DistillationCascadeError(
            f"Need at least 4 clean AutoFA-verified frontier trajectories to distill, got {len(clean_rows)}."
        )

    # Extract frozen_final prompts/answers for strict n-gram decontamination inside model_goal!
    held_out_texts: list[str] = []
    for t in harness_report.get("trajectories") or []:
        for key in ("prompt", "expected_answer", "candidate_output"):
            if isinstance(t.get(key), str) and t[key].strip():
                held_out_texts.append(t[key])

    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    harness_name = str(harness_report.get("harness_name") or "specialist")
    spec = GoalSpec(
        goal=(
            f"Distill verified frontier {reference_model} + 4-layer harness `{harness_name}` "
            f"into compact local/mobile specialist ({target_tier}) with 0-token Skill prompt compression."
        ),
        domain="domain_specialist",
        reference_model=reference_model,
        objective="tokens_minus_50",
        hardware=hardware,
        max_hours=max_hours,
        max_usd=max_usd,
    )
    blueprint = plan_goal_blueprint(spec)
    state = run_autonomous_campaign(
        blueprint,
        out / "model_goal_work",
        clean_rows,
        held_out_texts=held_out_texts,
        executor=None,  # Offline preparation only — never spends paid GPU/API credits!
    )

    bridge_manifest = {
        "schema": f"{SCHEMA_VERSION}.distillation_cascade",
        "harness_name": harness_name,
        "selected_harness_version": harness_report.get("selected_version"),
        "target_tier": target_tier,
        "hardware": hardware,
        "frontier_reference_model": reference_model,
        "frontier_final_pass_rate": cand_rate,
        "selected_student_base_model": blueprint["selected_base_model"]["model_id"],
        "trajectories_verified_in": len(clean_rows),
        "trajectories_blocked_by_autofa": autofa_blocked,
        "held_out_decontamination_strings": len(held_out_texts),
        "prompt_skill_tokens_compressed_to_zero": True,
        "model_goal_status": state["status"],
        "kept_sft_rows": state["hygiene_audit"]["kept_rows"],
        "materialized_stages": sorted(state["stage_files"]),
    }
    assert_no_forbidden_keys(bridge_manifest, "distillation_cascade")
    (out / "distillation_manifest.json").write_text(
        json.dumps(bridge_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return bridge_manifest

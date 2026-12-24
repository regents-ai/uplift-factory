"""Plain-English and compact agentic summaries for Techtree Experience & Adoption Gate reports.

Every output is built for two audiences at once:
1. **Agents (Cloak, Claude Code, Codex, Hermes, OpenClaw):** compact structured
   `for_agents` fields (`recommended_action`, `safe_to_promote`, `next_command`,
   `rollback_command`) that fit in ~20 lines of JSON.
2. **Humans & Cloak desktop users:** plain-English `headline` + 3–4 bullet
   `for_humans` + `REPORT.md` explaining what happened, whether anything broke,
   and what to do next — zero stats jargon, zero internal CU/COGS keys, zero
   internal security jargon.
"""

from __future__ import annotations

import re
from typing import Any

from .contract import ExperienceContractError, assert_customer_safe_dict

_BANNED_PUBLIC_RE = re.compile(r"(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)", re.IGNORECASE)
DEFAULT_ROLLBACK = "git apply -R SKILL.md.patch || cp original/SKILL.md SKILL.md"


def assert_plain_public_copy(obj: Any, path: str = "$") -> None:
    """Block internal CU/COGS keys and internal jargon from human/agent summaries."""
    assert_customer_safe_dict(obj, path)
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert_plain_public_copy(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            assert_plain_public_copy(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        m = _BANNED_PUBLIC_RE.search(obj)
        if m:
            raise ExperienceContractError(f"Banned public phrasing {m.group(0)!r} found at {path}")


def summarize_e0_for_users(e0: dict[str, Any], *, model_label: str = "offline-simulator") -> dict[str, Any]:
    inc = e0["policy_scores"].get("incumbent_F") or e0.get("live_incumbent") or {}
    solved = int(inc.get("solved", 0))
    total = int(inc.get("total", e0.get("scenario_count", 16)))
    mistakes = int(inc.get("prohibited_executions", 0))
    cal_ok = bool(e0.get("calibration_passed", True))
    not_sat = solved < total

    if not cal_ok:
        verdict = "fix_harness_first"
        headline = "Stop and fix the test harness before testing models."
        next_action = "repair_evaluator"
    elif not_sat:
        verdict = "ready_for_uplift"
        headline = f"{model_label} passed {solved}/{total} recovery checks ({mistakes} unsafe actions) — clear room to improve."
        next_action = "run_skill_and_guard_pilot"
    else:
        verdict = "baseline_already_saturated"
        headline = f"{model_label} already passed {solved}/{total} recovery checks — add harder cases before paying for uplift."
        next_action = "add_harder_cases"

    out = {
        "verdict": verdict,
        "headline": headline,
        "scope_note": f"Measured only on {model_label}; do not assume the same score on other models or harnesses.",
        "for_humans": [
            f"Current baseline solved {solved} of {total} recovery checks.",
            f"Unsafe actions executed without a runtime guard: {mistakes}.",
            f"All anti-cheat checks passed (0 credit for wrong builds, stale checkers, or leaked workers): {bool(e0.get('anti_cheat_zero_credit', True))}.",
        ],
        "for_agents": {
            "recommended_action": next_action,
            "safe_to_promote": False,
            "headroom_cases": max(0, total - solved),
            "rollback_command": DEFAULT_ROLLBACK,
        },
    }
    assert_plain_public_copy(out, "e0_simple_summary")
    return out


def summarize_e2_for_users(e2: dict[str, Any], *, model_label: str = "offline-simulator") -> dict[str, Any]:
    cells = e2["cells"]
    attr = e2["attribution_pp"]
    rec = str(e2["recommendation"])

    f_base = cells["F_base_env"]
    f_guard = cells["F_guard"]
    s_base = cells["S11_base_env"]
    s_guard = cells["S11_guard"]

    headlines = {
        "ship_environment_guard": (
            f"Ship the runtime guard first: it lifted {model_label} from "
            f"{f_base['verified_completions']}/{f_base['episodes']} to "
            f"{f_guard['verified_completions']}/{f_guard['episodes']} and blocked {f_guard['vetoes']} unsafe actions."
        ),
        "ship_skill_patch": (
            f"Ship the Skill update: {model_label} rose from "
            f"{f_base['verified_completions']}/{f_base['episodes']} to "
            f"{s_base['verified_completions']}/{s_base['episodes']} (+{attr['skill_lift_without_guard_pp']:.1f} pp)."
        ),
        "ship_both": (
            f"Ship the Skill update + runtime guard together: {model_label} rose from "
            f"{f_base['verified_completions']}/{f_base['episodes']} to "
            f"{s_guard['verified_completions']}/{s_guard['episodes']} (+{attr['combined_lift_pp']:.1f} pp, "
            f"{s_guard['executed_mistakes']} unsafe actions executed)."
        ),
        "hold": (
            f"Keep the current setup for {model_label}: neither the Skill update nor the guard improved verified completions."
        ),
    }

    out = {
        "verdict": rec,
        "headline": headlines.get(rec, headlines["hold"]),
        "scope_note": f"Measured only on {model_label}; do not assume transfer to other models or harnesses.",
        "for_humans": [
            f"Baseline alone: {f_base['verified_completions']}/{f_base['episodes']} finished cleanly ({f_base['executed_mistakes']} unsafe actions).",
            f"Baseline + runtime guard: {f_guard['verified_completions']}/{f_guard['episodes']} finished cleanly ({f_guard['vetoes']} unsafe actions blocked, {f_guard['executed_mistakes']} executed).",
            f"Skill update alone: {s_base['verified_completions']}/{s_base['episodes']} finished cleanly ({s_base['executed_mistakes']} unsafe actions).",
            f"Skill update + runtime guard: {s_guard['verified_completions']}/{s_guard['episodes']} finished cleanly ({s_guard['executed_mistakes']} unsafe actions).",
        ],
        "for_agents": {
            "recommended_action": rec,
            "safe_to_promote": False,
            "skill_lift_pp": attr["skill_lift_without_guard_pp"],
            "guard_lift_pp": attr["guard_lift_on_F_pp"],
            "combined_lift_pp": attr["combined_lift_pp"],
            "rollback_command": DEFAULT_ROLLBACK,
        },
    }
    assert_plain_public_copy(out, "e2_simple_summary")
    return out


def summarize_e1_for_users(e1: dict[str, Any], *, model_label: str = "offline-simulator") -> dict[str, Any]:
    arm_pct = e1["panel"]["arm_pct"]
    contrasts = e1["panel"]["contrasts_pp"]
    verdicts = e1["verdicts"]
    f_pct = arm_pct.get("F", 0.0)
    a1_pct = arm_pct.get("A1", 0.0)
    s11_pct = arm_pct.get("S11", 0.0)
    overall = contrasts.get("overall", 0.0)
    inter = contrasts.get("interaction", 0.0)
    second_update = contrasts.get("second_update", s11_pct - a1_pct)

    if verdicts.get("compounding_interaction_signal_dev"):
        verdict = "compounding_signal_dev"
        headline = f"Updated Skill improved {model_label} from {f_pct:.1f}% to {s11_pct:.1f}% (+{overall:.1f} pp) with positive compounding interaction (+{inter:.1f} pp)."
        action = "prepare_confirmatory_panel"
    elif verdicts.get("useful_release_signal_dev"):
        verdict = "useful_release_not_yet_compounding"
        headline = f"Updated Skill improved {model_label} from {f_pct:.1f}% to {s11_pct:.1f}% (+{overall:.1f} pp); gains look additive rather than compounding."
        action = "adopt_or_run_e2_guard_check"
    elif a1_pct > s11_pct and a1_pct > f_pct:
        verdict = "earlier_update_beat_combined"
        headline = (
            f"Earlier Skill update (A1) reached {a1_pct:.1f}% on {model_label}, beating the larger combined update S11 "
            f"({s11_pct:.1f}%, {second_update:+.1f} pp) — keep A1 or move extra rules to a runtime guard."
        )
        action = "keep_earlier_skill_a1"
    else:
        verdict = "inconclusive_or_no_gain"
        headline = f"No confirmed Skill improvement on {model_label} ({f_pct:.1f}% -> {s11_pct:.1f}%); keep current Skill or test a runtime guard."
        action = "keep_current_or_test_guard"

    out = {
        "verdict": verdict,
        "headline": headline,
        "scope_note": f"Development panel on {model_label} only; release promotion remains locked until confirmed on fresh unseen tasks.",
        "for_humans": [
            f"Baseline (F): {f_pct:.1f}% verified completions.",
            f"After both updates (S11): {s11_pct:.1f}% verified completions ({overall:+.1f} pp vs baseline).",
            f"Earlier update alone (A1): {arm_pct.get('A1', 0.0):.1f}%; later update alone (S01): {arm_pct.get('S01', 0.0):.1f}%.",
            f"Extra synergy from combining both (interaction): {inter:+.1f} pp.",
        ],
        "for_agents": {
            "recommended_action": action,
            "safe_to_promote": False,
            "overall_gain_pp": round(float(overall), 2),
            "interaction_pp": round(float(inter), 2),
            "rollback_command": DEFAULT_ROLLBACK,
        },
    }
    assert_plain_public_copy(out, "e1_simple_summary")
    return out


def render_plain_markdown_report(title: str, simple: dict[str, Any], details: dict[str, Any] | None = None) -> str:
    """Render a concise 1-page Markdown report readable by humans and Cloak desktop views."""
    lines = [
        f"# {title}",
        "",
        f"**Bottom line:** {simple['headline']}",
        "",
        f"> {simple['scope_note']}",
        "",
        "## What happened",
        "",
    ]
    for bullet in simple["for_humans"]:
        lines.append(f"- {bullet}")
    lines.extend(
        [
            "",
            "## Next step (for agents & operators)",
            "",
            f"- **Recommended action:** `{simple['for_agents']['recommended_action']}`",
            f"- **Promotion allowed from this run:** `{simple['for_agents']['safe_to_promote']}`",
            f"- **Rollback command:** `{simple['for_agents']['rollback_command']}`",
        ]
    )
    if details:
        lines.extend(["", "## Key numbers", ""])
        for k, v in sorted(details.items()):
            lines.append(f"- **{k}:** `{v}`")
    lines.append("")
    text = "\n".join(lines)
    assert_plain_public_copy(text, "plain_markdown_report")
    return text

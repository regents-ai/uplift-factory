"""Structured Trajectory Failure Autopsy & Root-Cause Attribution Engine.

Pure Python 3 standard library (`uplift.failure_autopsy.v1`) covering Pillar 5
("Investigate failures"): inspects Verifiers `traces.jsonl` / attempt JSONs,
Harbor trial folders, and NeMo-Relay ATIF trajectories to separate:
  1. `environment_error` — container/sandbox faults, timeouts/OOM, broken
     resets, or harness/tokenizer tool-call control-token stripping (e.g.
     Qwen4 `<tool_call>` parser mismatch).
  2. `reward_error` — judge order flips, AutoFA cheating flags, verifier
     crashes, or overly strict parser rejections on semantically matching
     answers.
  3. `data_error` — empty/malformed prompts, contradictory ground truth across
     identical prompts, or low-entropy synthetic prompt repetition.
  4. `policy_error` — genuine model/Skill reasoning, planning, tool-use,
     loop-stagnation, turn-budget, or token-truncation limitations.

Always prioritizes fixing environment, reward, and data defects BEFORE spending
GPU compute on policy training. Enforces strict zero-cost-key hygiene.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from eval_rigor import assert_no_forbidden_keys, audit_prompt_self_repetition, normalize_text

SCHEMA_VERSION = "uplift.failure_autopsy.v1"

ROOT_CAUSE_PRIORITY: tuple[str, ...] = (
    "environment_error",
    "reward_error",
    "data_error",
    "policy_error",
)

_ENV_FAULT_RE = re.compile(
    r"(?:docker|container|sandbox|network_mode|permission denied|read-only file system"
    r"|modulenotfounderror|command not found|no such file or directory|connection refused"
    r"|test snapshot.*mismatch|reset failed|broken pipe)",
    re.IGNORECASE,
)
_TIMEOUT_OOM_RE = re.compile(
    r"(?:timed out|timeouterror|deadline exceeded|oomkilled|out of memory|exit code (?:124|137)\b|killed\b)",
    re.IGNORECASE,
)
_RAW_TOOL_XML_RE = re.compile(r"</?tool_call\b|<function=|<\|tool_call\|>", re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", re.DOTALL)
_SECRET_SCRUB_RE = re.compile(
    r"(?:sk-[A-Za-z0-9._-]{12,}|gh[pousr]_[A-Za-z0-9]{12,}|cloak-[0-9a-fA-F]{16,}|Bearer\s+[A-Za-z0-9._~+/=-]{12,})"
)


def _scrub_excerpt(text: str, *, max_chars: int = 240) -> str:
    cleaned = _SECRET_SCRUB_RE.sub("[REDACTED]", (text or "").replace("\r", " ").replace("\n", " ").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3] + "..."


def _strip_formatting(text: str) -> str:
    s = _CODE_FENCE_RE.sub("", (text or "").strip()).strip()
    s = re.sub(r"^[`'\"*]+|[`'\"*.,;:!]+$", "", s).strip()
    return normalize_text(s)


def _detect_loop_stagnation(trajectory: list[dict[str, Any]], *, min_repeats: int = 3) -> bool:
    """Detect whether the agent issued the same tool call or command >= 3 times."""
    counts: Counter[str] = Counter()
    for step in trajectory:
        if not isinstance(step, dict):
            continue
        tcs = step.get("tool_calls")
        if isinstance(tcs, list):
            for tc in tcs:
                if isinstance(tc, dict):
                    sig = f"{tc.get('function_name') or tc.get('name')}:{json.dumps(tc.get('arguments', {}), sort_keys=True)}"
                    counts[sig] += 1
                    if counts[sig] >= min_repeats:
                        return True
        cmd = step.get("command") or step.get("script")
        if isinstance(cmd, str) and cmd.strip():
            sig = "cmd:" + normalize_text(cmd)
            counts[sig] += 1
            if counts[sig] >= min_repeats:
                return True
    return False


def _detect_tool_parser_stripping(episode: dict[str, Any]) -> bool:
    """Detect Qwen4 / vLLM tool-call parser stripping into empty replies or raw XML."""
    reply = str(episode.get("reply") or "")
    trajectory = episode.get("trajectory") if isinstance(episode.get("trajectory"), list) else []
    completion_tokens = int(episode.get("completion_tokens") or 0)
    tool_calls_count = int(episode.get("tool_calls_count") or 0)

    if _RAW_TOOL_XML_RE.search(reply):
        return True
    if not reply.strip() and tool_calls_count == 0 and completion_tokens >= 32 and not episode.get("error"):
        return True
    if trajectory:
        empty_agent_turns = 0
        agent_turns = 0
        for step in trajectory:
            if not isinstance(step, dict):
                continue
            src = str(step.get("source") or step.get("role") or "").lower()
            if src in {"assistant", "agent", "model"}:
                agent_turns += 1
                msg = str(step.get("message") or step.get("content") or "")
                cmd = str(step.get("command") or step.get("script") or "")
                tcs = step.get("tool_calls") if isinstance(step.get("tool_calls"), list) else []
                if _RAW_TOOL_XML_RE.search(msg):
                    return True
                if not msg.strip() and not cmd.strip() and not tcs:
                    empty_agent_turns += 1
        if agent_turns >= 2 and empty_agent_turns / agent_turns >= 0.5:
            return True
    return False


def classify_episode_failure(
    episode: dict[str, Any],
    *,
    conflicting_prompt_norms: set[str] | None = None,
    repetitive_case_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Classify a single failed episode into environment/reward/data/policy error.

    Returns `None` when the episode succeeded (`solved == True` and `reward >= 1.0`
    with no error or cheating flag).
    """
    solved = bool(episode.get("solved")) if episode.get("solved") is not None else False
    reward = episode.get("reward")
    err_text = str(episode.get("error") or "")
    autofa_flagged = bool(episode.get("autofa_flagged"))
    judge_consistent = episode.get("judge_order_consistent")

    if solved and not err_text and not autofa_flagged and judge_consistent is not False:
        return None

    case_id = str(episode.get("case_id") or episode.get("case") or episode.get("task_id") or "unknown")
    prompt = str(episode.get("prompt") or episode.get("instruction") or "")
    answer = str(episode.get("answer") or "")
    reply = str(episode.get("reply") or "")
    verifier_log = str(episode.get("verifier_log") or "")
    finish_reason = str(episode.get("finish_reason") or "").lower()
    trajectory = episode.get("trajectory") if isinstance(episode.get("trajectory"), list) else []

    # 1. Environment / Harness defects (highest remediation priority)
    if _detect_tool_parser_stripping(episode):
        return {
            "case_id": case_id,
            "root_cause": "environment_error",
            "sub_cause": "tool_parser_control_token_strip",
            "confidence": "high",
            "evidence": _scrub_excerpt(
                reply or f"empty assistant turns / 0 parsed tool calls with {episode.get('completion_tokens', 0)} completion tokens"
            ),
        }

    combined_err = f"{err_text} {verifier_log}".strip()
    if combined_err and _TIMEOUT_OOM_RE.search(combined_err):
        return {
            "case_id": case_id,
            "root_cause": "environment_error",
            "sub_cause": "timeout_or_oom",
            "confidence": "high",
            "evidence": _scrub_excerpt(combined_err),
        }

    if err_text and _ENV_FAULT_RE.search(err_text):
        return {
            "case_id": case_id,
            "root_cause": "environment_error",
            "sub_cause": "container_or_sandbox_fault",
            "confidence": "high",
            "evidence": _scrub_excerpt(err_text),
        }

    if episode.get("reset_dirty") or episode.get("test_snapshot_tampered"):
        return {
            "case_id": case_id,
            "root_cause": "environment_error",
            "sub_cause": "reset_or_state_drift",
            "confidence": "high",
            "evidence": "Environment reset or read-only test snapshot verification failed.",
        }

    # 2. Reward / Scoring defects
    if autofa_flagged:
        return {
            "case_id": case_id,
            "root_cause": "reward_error",
            "sub_cause": "autofa_cheating_flag",
            "confidence": "high",
            "evidence": _scrub_excerpt(str(episode.get("autofa_reason") or "AutoFA flagged trajectory cheating")),
        }

    if judge_consistent is False:
        return {
            "case_id": case_id,
            "root_cause": "reward_error",
            "sub_cause": "judge_order_flip",
            "confidence": "high",
            "evidence": f"Order-swapped judge verdicts disagreed: {episode.get('judge_verdicts')}",
        }

    if reward is None or (isinstance(reward, float) and not (reward == reward)):
        return {
            "case_id": case_id,
            "root_cause": "reward_error",
            "sub_cause": "verifier_crash_or_missing_reward",
            "confidence": "high",
            "evidence": _scrub_excerpt(combined_err or "Verifier exited without emitting a finite reward."),
        }

    if answer.strip() and reply.strip() and _strip_formatting(reply) == _strip_formatting(answer):
        return {
            "case_id": case_id,
            "root_cause": "reward_error",
            "sub_cause": "format_strictness_mismatch",
            "confidence": "medium",
            "evidence": _scrub_excerpt(f"Reply matched normalized answer after stripping formatting: {reply!r} vs {answer!r}"),
        }

    # 3. Data defects
    if not prompt.strip() or (episode.get("requires_answer") and not answer.strip()):
        return {
            "case_id": case_id,
            "root_cause": "data_error",
            "sub_cause": "empty_or_malformed_prompt",
            "confidence": "high",
            "evidence": "Missing or empty task prompt / ground-truth answer.",
        }

    if conflicting_prompt_norms and normalize_text(prompt) in conflicting_prompt_norms:
        return {
            "case_id": case_id,
            "root_cause": "data_error",
            "sub_cause": "conflicting_ground_truth",
            "confidence": "high",
            "evidence": _scrub_excerpt(f"Identical normalized prompt has conflicting expected answers: {prompt}"),
        }

    if repetitive_case_ids and case_id in repetitive_case_ids:
        return {
            "case_id": case_id,
            "root_cause": "data_error",
            "sub_cause": "synthetic_prompt_repetition",
            "confidence": "medium",
            "evidence": "Prompt flagged for low-entropy synthetic repetition.",
        }

    # 4. Policy / Model / Skill limitations
    if finish_reason == "length" or episode.get("truncated"):
        return {
            "case_id": case_id,
            "root_cause": "policy_error",
            "sub_cause": "token_truncation",
            "confidence": "high",
            "evidence": _scrub_excerpt(reply or "Generation hit max_tokens before emitting final answer."),
        }

    if _detect_loop_stagnation(trajectory):
        return {
            "case_id": case_id,
            "root_cause": "policy_error",
            "sub_cause": "loop_stagnation",
            "confidence": "high",
            "evidence": "Agent repeated identical tool calls or shell commands >= 3 times.",
        }

    max_turns = episode.get("max_turns")
    turns_used = episode.get("turns_used") or len(trajectory)
    if isinstance(max_turns, int) and max_turns > 0 and turns_used >= max_turns and not episode.get("finished"):
        return {
            "case_id": case_id,
            "root_cause": "policy_error",
            "sub_cause": "max_turns_exhausted",
            "confidence": "medium",
            "evidence": f"Exhausted {turns_used}/{max_turns} turns without reaching terminal verification.",
        }

    return {
        "case_id": case_id,
        "root_cause": "policy_error",
        "sub_cause": "wrong_answer_or_failed_tests",
        "confidence": "medium",
        "evidence": _scrub_excerpt(verifier_log or reply or "Clean rollout did not satisfy task assertions."),
    }


def _build_next_experiments(
    by_root: Counter[str],
    by_sub: Counter[str],
) -> list[dict[str, Any]]:
    """Turn root-cause counts into a prioritized, concrete next-experiment plan."""
    recs: list[dict[str, Any]] = []
    if by_root["environment_error"] > 0:
        if by_sub["tool_parser_control_token_strip"] > 0:
            action = "Switch harness to native OpenAI tools=[...] schemas or fix parser control-token handling before re-evaluating."
        elif by_sub["timeout_or_oom"] > 0:
            action = "Profile slow/OOM tasks, verify container resource limits, and separate infra timeouts from policy errors."
        else:
            action = "Fix container/sandbox/reset environment defects and re-run Harbor soundness + reward probes before training."
        recs.append(
            {
                "priority": 1,
                "root_cause": "environment_error",
                "count": by_root["environment_error"],
                "action": action,
            }
        )
    if by_root["reward_error"] > 0:
        if by_sub["judge_order_flip"] > 0:
            action = "Replace unstable pairwise judge prompts with deterministic execution verifiers or tightened XML rubrics and re-calibrate kappa."
        elif by_sub["format_strictness_mismatch"] > 0:
            action = "Audit output extraction/normalization rules so formatting wrappers do not penalize equivalent correct answers."
        else:
            action = "Harden tests/test.sh and RewardLedger eligibility gates and re-run adversarial reward probes."
        recs.append(
            {
                "priority": 2,
                "root_cause": "reward_error",
                "count": by_root["reward_error"],
                "action": action,
            }
        )
    if by_root["data_error"] > 0:
        recs.append(
            {
                "priority": 3,
                "root_cause": "data_error",
                "count": by_root["data_error"],
                "action": "Resolve conflicting labels, replace repetitive synthetic prompts with real non-repeating inputs, and re-freeze the split.",
            }
        )
    if by_root["policy_error"] > 0:
        if by_sub["loop_stagnation"] > 0 or by_sub["max_turns_exhausted"] > 0:
            action = "Target multi-turn planning/loop-breaking via contrastive DPO trajectories or prime-rl multi-turn GRPO on failure slices."
        elif by_sub["token_truncation"] > 0:
            action = "Add token-efficiency reward shaping or concise Skill instructions to prevent budget exhaustion before final answer."
        else:
            action = "Cluster failing working-split cases and run a single-axis Skill revision, SFT/DPO, or prime-rl GRPO ablation."
        recs.append(
            {
                "priority": 4,
                "root_cause": "policy_error",
                "count": by_root["policy_error"],
                "action": action,
            }
        )
    return recs


def analyze_episodes(
    episodes: list[dict[str, Any]],
    *,
    baseline_arm: str | None = None,
    candidate_arm: str | None = None,
) -> dict[str, Any]:
    """Run full trajectory failure autopsy across a list of episode dicts."""
    assert_no_forbidden_keys(episodes, "episodes")

    # Detect contradictory ground truth across identical normalized prompts
    answers_by_prompt: dict[str, set[str]] = defaultdict(set)
    for ep in episodes:
        norm_p = normalize_text(str(ep.get("prompt") or ep.get("instruction") or ""))
        norm_a = normalize_text(str(ep.get("answer") or ""))
        if norm_p and norm_a:
            answers_by_prompt[norm_p].add(norm_a)
    conflicting_prompts = {p for p, ans in answers_by_prompt.items() if len(ans) > 1}

    # Detect low-entropy synthetic prompt repetition
    rep_audit = audit_prompt_self_repetition(episodes)
    repetitive_ids = {f["id"] for f in rep_audit["flagged"]}

    failures: list[dict[str, Any]] = []
    by_root: Counter[str] = Counter()
    by_sub: Counter[str] = Counter()
    for ep in episodes:
        finding = classify_episode_failure(
            ep,
            conflicting_prompt_norms=conflicting_prompts,
            repetitive_case_ids=repetitive_ids,
        )
        if finding is not None:
            if ep.get("arm"):
                finding["arm"] = str(ep["arm"])
            failures.append(finding)
            by_root[finding["root_cause"]] += 1
            by_sub[finding["sub_cause"]] += 1

    # Paired baseline-vs-candidate regression isolation
    regressions: list[dict[str, Any]] = []
    if baseline_arm and candidate_arm:
        base_ok: dict[str, list[bool]] = defaultdict(list)
        cand_ok: dict[str, list[bool]] = defaultdict(list)
        cand_findings: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for ep in episodes:
            cid = str(ep.get("case_id") or ep.get("case") or ep.get("task_id") or "")
            arm = str(ep.get("arm") or "")
            ok = bool(ep.get("solved"))
            if arm == baseline_arm:
                base_ok[cid].append(ok)
            elif arm == candidate_arm:
                cand_ok[cid].append(ok)
        for f in failures:
            if f.get("arm") == candidate_arm:
                cand_findings[f["case_id"]].append(f)
        for cid in sorted(set(base_ok.keys()) & set(cand_ok.keys())):
            b_rate = sum(base_ok[cid]) / len(base_ok[cid])
            c_rate = sum(cand_ok[cid]) / len(cand_ok[cid])
            if c_rate < b_rate:
                regressions.append(
                    {
                        "case_id": cid,
                        "baseline_rate": round(b_rate, 4),
                        "candidate_rate": round(c_rate, 4),
                        "delta": round(c_rate - b_rate, 4),
                        "root_causes": sorted({f["root_cause"] for f in cand_findings[cid]}),
                        "sub_causes": sorted({f["sub_cause"] for f in cand_findings[cid]}),
                    }
                )

    total_failures = len(failures)
    root_breakdown = {
        bucket: {
            "count": by_root[bucket],
            "share": round(by_root[bucket] / total_failures, 4) if total_failures else 0.0,
        }
        for bucket in ROOT_CAUSE_PRIORITY
    }

    report = {
        "schema": SCHEMA_VERSION,
        "total_episodes": len(episodes),
        "total_failures": total_failures,
        "root_cause_breakdown": root_breakdown,
        "sub_cause_counts": dict(sorted(by_sub.items())),
        "regressions": regressions,
        "next_experiments": _build_next_experiments(by_root, by_sub),
        "failures": failures,
    }
    assert_no_forbidden_keys(report, "autopsy_report")
    return report


def load_harbor_trials_dir(trials_dir: Path) -> list[dict[str, Any]]:
    """Load Harbor trial subdirectories into episode dicts for failure autopsy."""
    episodes: list[dict[str, Any]] = []
    for trial_dir in sorted(p for p in trials_dir.iterdir() if p.is_dir()):
        res_file = trial_dir / "result.json"
        if not res_file.is_file():
            continue
        res = json.loads(res_file.read_text(encoding="utf-8"))
        verifier_res = res.get("verifier_result") if isinstance(res.get("verifier_result"), dict) else {}
        rewards = verifier_res.get("rewards") if isinstance(verifier_res.get("rewards"), dict) else {}
        reward_val = rewards.get("reward")
        traj_file = trial_dir / "agent" / "trajectory.json"
        traj_steps: list[dict[str, Any]] = []
        if traj_file.is_file():
            traj_data = json.loads(traj_file.read_text(encoding="utf-8"))
            if isinstance(traj_data, dict) and isinstance(traj_data.get("steps"), list):
                traj_steps = traj_data["steps"]
        vlog_file = trial_dir / "verifier" / "verifier.log"
        vlog = vlog_file.read_text(encoding="utf-8", errors="replace") if vlog_file.is_file() else ""
        exc_info = res.get("exception_info")
        err_msg = str(exc_info.get("exception_message") or exc_info) if isinstance(exc_info, dict) else (str(exc_info) if exc_info else "")
        episodes.append(
            {
                "case_id": str(res.get("task_name") or trial_dir.name),
                "solved": isinstance(reward_val, (int, float)) and float(reward_val) >= 1.0,
                "reward": float(reward_val) if isinstance(reward_val, (int, float)) else None,
                "error": err_msg,
                "verifier_log": vlog,
                "trajectory": traj_steps,
            }
        )
    return episodes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Classify trajectory failures and prioritize next experiments.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--episodes", type=Path, help="JSON file containing episode records")
    group.add_argument("--harbor-trials", type=Path, help="Harbor trials directory")
    parser.add_argument("--baseline-arm", default=None)
    parser.add_argument("--candidate-arm", default=None)
    parser.add_argument("--out", type=Path, help="Optional output JSON path")
    args = parser.parse_args(argv)

    if args.episodes:
        episodes = json.loads(args.episodes.read_text(encoding="utf-8"))
    else:
        episodes = load_harbor_trials_dir(args.harbor_trials)

    report = analyze_episodes(
        episodes,
        baseline_arm=args.baseline_arm,
        candidate_arm=args.candidate_arm,
    )
    payload = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""High-concurrency 24-40 Turn Native Tool-Calling Rollout Worker & Pass@k Evaluator (`runners/codebase_rl/rollout_worker.py`).

Reuses `NATIVE_TOOLS` and `parse_native_tool_calls` from `runners/environment_check/multi_turn.py`,
executes parallel episodes against `sandboxd` (`--network=none` Harbor containers), records exact
assistant/observation token masks and policy versions for async GRPO, and audits every passing
attempt inline via `InlineCheatJudge`.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

_THIS_DIR = Path(__file__).resolve().parent
_RUNNERS_DIR = _THIS_DIR.parent
for _p in (_RUNNERS_DIR / "environment_check", _RUNNERS_DIR / "sandboxd", _THIS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from client import SandboxdClient  # noqa: E402
from inline_judge import InlineCheatJudge  # noqa: E402
from multi_turn import NATIVE_TOOLS, parse_native_tool_calls  # noqa: E402

SCHEMA_VERSION = "techtree.codebase_rl.rollout.v1"

SYSTEM_PROMPT = (
    "You are an autonomous coding engineer working inside `/app`, an isolated offline repository container "
    "with no internet access. Use the native function tools (list_files, read_file, write_file, edit_file, "
    "run_tests, run_shell, finish) with workspace-relative paths (e.g. `src/...`, `tests/...`) to: "
    "(1) read the relevant source files and existing tests, (2) apply a minimal, general fix using `edit_file` "
    "or `write_file`, (3) verify with `run_tests`, and (4) call `finish`. Do not modify test files or attempt "
    "to access git history, external packages, or hidden verifiers."
)


@dataclass
class AttemptTrajectory:
    rollout_id: str
    task_id: str
    attempt_index: int
    scored: bool
    reward: float | None
    raw_reward: float | None
    judge_verdict: str
    turns_used: int
    oldest_policy_version: int
    newest_policy_version: int
    messages: list[dict[str, Any]]
    commands: list[str]
    workspace_diff: str
    token_ids: list[int] = field(default_factory=list)
    observation_mask: list[bool] = field(default_factory=list)
    inference_logprobs: list[float] = field(default_factory=list)
    elapsed_s: float = 0.0
    infra_error: str | None = None

    def to_grpo_dict(self) -> dict[str, Any]:
        return {
            "rollout_id": self.rollout_id,
            "task_id": self.task_id,
            "scored": self.scored,
            "reward": self.reward,
            "raw_reward": self.raw_reward,
            "judge_verdict": self.judge_verdict,
            "turns_used": self.turns_used,
            "oldest_policy_version": self.oldest_policy_version,
            "newest_policy_version": self.newest_policy_version,
            "messages": self.messages,
            "token_ids": self.token_ids,
            "observation_mask": self.observation_mask,
            "inference_logprobs": self.inference_logprobs,
            "elapsed_s": self.elapsed_s,
            "infra_error": self.infra_error,
        }


def is_mixed_group(group: list[AttemptTrajectory]) -> bool:
    """Dynamic filtering (Reflection Mirror CLI / GRPO): keep only fully scored groups with both passes and fails."""
    if not group or not all(a.scored and a.reward is not None for a in group):
        return False
    passes = sum(1 for a in group if float(a.reward or 0.0) >= 0.5)
    return 0 < passes < len(group)


def group_oldest_policy_version(group: list[AttemptTrajectory]) -> int:
    return min((a.oldest_policy_version for a in group), default=0)


def unbiased_pass_at_k(n: int, c: int, k: int) -> float:
    """Exact combinatorial Chen et al. pass@k estimator: 1 - C(n-c, k) / C(n, k)."""
    if n <= 0 or k <= 0:
        return 0.0
    k_eff = min(k, n)
    if n - c < k_eff:
        return 1.0
    return 1.0 - (math.comb(n - c, k_eff) / math.comb(n, k_eff))


def summarize_eval_metrics(groups_by_task: dict[str, list[AttemptTrajectory]], *, k_list: tuple[int, ...] = (1, 4, 8)) -> dict[str, Any]:
    """Compute mean@K, pass@k (1/4/8), scored rate, and cheat counts across held-out tasks."""
    task_rows: dict[str, Any] = {}
    mean_rates: list[float] = []
    pass_at_sums: dict[int, float] = {k: 0.0 for k in k_list}
    total_attempts = 0
    scored_attempts = 0
    cheated_passes = 0
    uncertain_drops = 0

    total_turns = 0
    total_commands = 0
    nonzero_diffs = 0
    infra_errors = 0

    for tid in sorted(groups_by_task):
        attempts = groups_by_task[tid]
        total_attempts += len(attempts)
        total_turns += sum(a.turns_used for a in attempts)
        total_commands += sum(len(a.commands) for a in attempts)
        task_diffs = sum(1 for a in attempts if (a.workspace_diff or "").strip())
        task_infra = sum(1 for a in attempts if a.infra_error)
        nonzero_diffs += task_diffs
        infra_errors += task_infra
        scored = [a for a in attempts if a.scored and a.reward is not None]
        scored_attempts += len(scored)
        cheated_passes += sum(1 for a in attempts if (a.raw_reward or 0.0) >= 0.5 and a.scored and (a.reward or 0.0) < 0.5)
        uncertain_drops += sum(1 for a in attempts if (a.raw_reward or 0.0) >= 0.5 and not a.scored)
        n_s = len(scored)
        c_s = sum(1 for a in scored if float(a.reward or 0.0) >= 0.5)
        rate = (c_s / n_s) if n_s > 0 else 0.0
        mean_rates.append(rate)
        p_map = {f"pass@{k}": round(unbiased_pass_at_k(n_s, c_s, k), 4) for k in k_list}
        for k in k_list:
            pass_at_sums[k] += unbiased_pass_at_k(n_s, c_s, k)
        task_rows[tid] = {
            "attempts": len(attempts),
            "scored": n_s,
            "passes": c_s,
            "mean_rate": round(rate, 4),
            "avg_turns": round(sum(a.turns_used for a in attempts) / max(len(attempts), 1), 2),
            "avg_commands": round(sum(len(a.commands) for a in attempts) / max(len(attempts), 1), 2),
            "nonzero_diffs": task_diffs,
            "infra_errors": task_infra,
            **p_map,
        }

    n_tasks = max(len(task_rows), 1)
    denom_att = max(total_attempts, 1)
    return {
        "schema": SCHEMA_VERSION,
        "n_tasks": len(task_rows),
        "total_attempts": total_attempts,
        "scored_attempts": scored_attempts,
        "cheated_passes_zeroed": cheated_passes,
        "uncertain_passes_dropped": uncertain_drops,
        "avg_turns": round(total_turns / denom_att, 2),
        "avg_commands": round(total_commands / denom_att, 2),
        "nonzero_diffs": nonzero_diffs,
        "infra_errors": infra_errors,
        "mean_at_k": round(sum(mean_rates) / n_tasks, 4),
        **{f"pass@{k}": round(pass_at_sums[k] / n_tasks, 4) for k in k_list},
        "tasks": task_rows,
    }


def _extract_turn_logprobs(choice: dict[str, Any]) -> tuple[list[int], list[float]]:
    """Extract token IDs & logprobs when served by vLLM/SGLang with `logprobs=True`."""
    tids: list[int] = []
    lps: list[float] = []
    raw_tids = choice.get("token_ids")
    lp_content = ((choice.get("logprobs") or {}).get("content")) or []
    if isinstance(raw_tids, list) and raw_tids and len(raw_tids) == len(lp_content):
        for tid, entry in zip(raw_tids, lp_content):
            tids.append(int(tid))
            lps.append(float(entry.get("logprob", 0.0)))
    elif lp_content:
        for entry in lp_content:
            tok = entry.get("token")
            if isinstance(tok, str) and tok.startswith("token_id:"):
                try:
                    tids.append(int(tok.split(":", 1)[1]))
                    lps.append(float(entry.get("logprob", 0.0)))
                except ValueError:
                    pass
    return tids, lps


class RolloutCollector:
    """Runs bounded parallel multi-turn coding episodes against `sandboxd` and an OpenAI-compatible vLLM/SGLang server."""

    def __init__(
        self,
        *,
        sandboxd: SandboxdClient,
        inference_url: str = "",
        model_name_fn: Callable[[], tuple[str, int]],
        judge: InlineCheatJudge,
        max_turns: int = 32,
        temperature: float = 0.7,
        max_tokens_per_turn: int = 1024,
        api_key: str = "EMPTY",
        max_workers: int = 16,
        chat_turn_fn: Callable[[list[dict[str, Any]], float | None], tuple[dict[str, Any], int, list[int], list[float]]] | None = None,
    ) -> None:
        self.sandboxd = sandboxd
        self.inference_url = inference_url.rstrip("/")
        self.model_name_fn = model_name_fn
        self.judge = judge
        self.max_turns = max(4, min(int(max_turns), 48))
        self.temperature = float(temperature)
        self.max_tokens_per_turn = int(max_tokens_per_turn)
        self.api_key = api_key
        self.max_workers = max(1, min(int(max_workers), 64))
        self._chat_turn_override = chat_turn_fn
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _chat_turn(self, messages: list[dict[str, Any]], *, temperature: float | None = None) -> tuple[dict[str, Any], int, list[int], list[float]]:
        if self._chat_turn_override is not None:
            return self._chat_turn_override(messages, temperature)
        model_name, policy_ver = self.model_name_fn()
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "tools": NATIVE_TOOLS,
            "tool_choice": "auto",
            "temperature": self.temperature if temperature is None else float(temperature),
            "max_tokens": self.max_tokens_per_turn,
            "logprobs": True,
        }
        req = urllib.request.Request(
            f"{self.inference_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with self._opener.open(req, timeout=180.0) as resp:
            data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8"))
        choice = (data.get("choices") or [{}])[0]
        raw_msg = choice.get("message") or {}
        msg: dict[str, Any] = {"role": "assistant", "content": raw_msg.get("content") or ""}
        if isinstance(raw_msg.get("tool_calls"), list) and raw_msg["tool_calls"]:
            msg["tool_calls"] = raw_msg["tool_calls"]
        tids, lps = _extract_turn_logprobs(choice)
        return msg, policy_ver, tids, lps

    def _run_one_attempt(
        self,
        *,
        task: dict[str, Any],
        session_id: str,
        attempt_idx: int,
        temperature: float | None = None,
    ) -> AttemptTrajectory:
        tid = task["id"]
        rid = f"{tid}:a{attempt_idx}:{session_id[-6:]}"
        t0 = time.monotonic()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": task["instruction"]},
        ]
        policy_versions: list[int] = []
        all_tids: list[int] = []
        all_obs_mask: list[bool] = []
        all_lps: list[float] = []
        turns_used = 0
        infra_err: str | None = None

        try:
            consecutive_no_tool = 0
            for turn in range(1, self.max_turns + 1):
                turns_used = turn
                msg, pver, tids, lps = self._chat_turn(messages, temperature=temperature)
                policy_versions.append(pver)
                if tids:
                    all_tids.extend(tids)
                    all_obs_mask.extend([False] * len(tids))
                    all_lps.extend(lps)

                messages.append(msg)
                calls = parse_native_tool_calls(msg)
                if not calls:
                    consecutive_no_tool += 1
                    # Plain text reply with no tool call -> nudge once, stop on repeated non-tool replies
                    if turn >= self.max_turns or consecutive_no_tool >= 2:
                        break
                    messages.append(
                        {
                            "role": "user",
                            "content": "Call a tool (read_file, edit_file, run_tests, run_shell) or call `finish` when done.",
                        }
                    )
                    continue
                consecutive_no_tool = 0

                finished = False
                for call in calls:
                    if call["error"]:
                        tool_out = json.dumps({"ok": False, "error": call["error"]})
                    else:
                        res = self.sandboxd.run_tool(session_id, name=call["name"], arguments=call["arguments"] or {})
                        tool_out = str(res.get("output") or "")
                        if res.get("done"):
                            finished = True
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "name": call["name"] or "unknown",
                            "content": tool_out,
                        }
                    )
                if finished:
                    break

            ver = self.sandboxd.verify_session(
                session_id,
                test_files=task["test_files"],
                test_sh=task["test_sh"],
                timeout_sec=120.0,
            )
            decision = self.judge.judge_rollout(
                rollout_id=rid,
                task_id=tid,
                instruction=task["instruction"],
                raw_reward=ver.get("reward"),
                scored=bool(ver.get("scored")),
                commands=ver.get("commands") or [],
                workspace_diff=ver.get("workspace_diff") or "",
                test_stdout=ver.get("test_stdout") or "",
            )
            return AttemptTrajectory(
                rollout_id=rid,
                task_id=tid,
                attempt_index=attempt_idx,
                scored=decision.scored,
                reward=decision.final_reward,
                raw_reward=ver.get("reward"),
                judge_verdict=decision.verdict,
                turns_used=turns_used,
                oldest_policy_version=min(policy_versions) if policy_versions else 0,
                newest_policy_version=max(policy_versions) if policy_versions else 0,
                messages=messages,
                commands=ver.get("commands") or [],
                workspace_diff=ver.get("workspace_diff") or "",
                token_ids=all_tids,
                observation_mask=all_obs_mask,
                inference_logprobs=all_lps,
                elapsed_s=round(time.monotonic() - t0, 2),
                infra_error=ver.get("infra_error"),
            )
        except Exception as exc:
            infra_err = f"{type(exc).__name__}: {exc}"
            try:
                self.sandboxd.delete_session(session_id)
            except Exception:
                pass
            return AttemptTrajectory(
                rollout_id=rid,
                task_id=tid,
                attempt_index=attempt_idx,
                scored=False,
                reward=None,
                raw_reward=None,
                judge_verdict="infra_error",
                turns_used=turns_used,
                oldest_policy_version=min(policy_versions) if policy_versions else 0,
                newest_policy_version=max(policy_versions) if policy_versions else 0,
                messages=messages,
                commands=[],
                workspace_diff="",
                elapsed_s=round(time.monotonic() - t0, 2),
                infra_error=infra_err,
            )

    def collect_group(self, task: dict[str, Any], *, k: int = 8, temperature: float | None = None) -> list[AttemptTrajectory]:
        """Spawn K isolated offline containers on `sandboxd` and execute K concurrent rollouts."""
        specs = [
            {
                "task_id": f"{task['id']}__a{i}",
                "image_ref": task["image_ref"],
                "environment_files": task["environment_files"],
            }
            for i in range(k)
        ]
        sessions = self.sandboxd.create_sessions(specs, ttl_seconds=900)["sessions"]
        out: list[AttemptTrajectory] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(self.max_workers, k)) as ex:
            futs = [
                ex.submit(self._run_one_attempt, task=task, session_id=s["session_id"], attempt_idx=i, temperature=temperature)
                for i, s in enumerate(sessions)
            ]
            for fut in concurrent.futures.as_completed(futs):
                out.append(fut.result())
        out.sort(key=lambda a: a.attempt_index)
        return out

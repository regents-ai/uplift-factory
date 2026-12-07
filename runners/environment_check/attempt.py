"""Runs one environment baseline attempt (one sound Harbor task, one repeat) inside a
networkless container and writes its single-attempt report (`attempt.json`).

    python attempt.py --tasks DIR --task NAME --repeat N --pass-bar BAR
        --mode one_reply|multi_turn --model NAME --ollama ADDRESS
        [--soundness FILE] --report FILE

Runs each Harbor trial as an isolated single-attempt job so a failed container
can be retried on its own without re-running every other sound task.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from harbor.models.trial.config import AgentConfig

import multi_turn
import one_reply
from autofa_preflight import screen_harbor_dir, screen_text, sha256_report
from baseline import weights
from no_network_docker import Refused
from trials import Broken, Containers, failure, reward, run, started, task_files, trial, versions

TRIALS = Path("trials")


async def run_attempt(
    tasks: Path,
    name: str,
    repeat: int,
    bar: float,
    model: str,
    ollama: str,
    mode: str,
    soundness: Path | None,
    *,
    tool_calling_mode: str = "auto",
) -> dict[str, Any]:
    agent_kwargs: dict[str, Any] = {"ollama": ollama}
    if mode == "multi_turn":
        if not multi_turn.is_loopback(ollama):
            raise Broken("Multi-turn evaluation requires a local Ollama address")
        resolved_tc = multi_turn.resolve_tool_calling_mode(tool_calling_mode, model)
        import_path = "multi_turn:MultiTurn"
        ask = multi_turn.NATIVE_ASK if resolved_tc == "native" else multi_turn.ASK
        limits = {"max_turns": multi_turn.MAX_TURNS, "tool_calling_mode": resolved_tc}
        agent_kwargs["tool_calling_mode"] = resolved_tc
    elif mode == "one_reply":
        import_path, ask = "one_reply:OneReply", one_reply.ASK
        limits = {}
    else:
        raise Broken("Choose one_reply or multi_turn for the baseline")

    if name in {"", ".", ".."} or Path(name).name != name:
        raise Broken("a task was refused: use a task folder name, without a path")

    digest = weights(ollama, model, local_only=mode == "multi_turn")
    hashes = task_files(tasks / name)
    if soundness:
        checked = {
            row["task"]: row.get("file_hashes")
            for row in json.loads(soundness.read_bytes())["tasks"]
            if row["sound"]
        }
        if checked.get(name) != hashes:
            raise Broken("a task was refused: tasks differ from the soundness check or lack file proof; run soundness again")

    agent = AgentConfig(import_path=import_path, model_name=model, kwargs=agent_kwargs)
    try:
        planned = await trial(tasks / name, agent, f"{name}__{repeat}", TRIALS)
    except Refused as refusal:
        raise Broken(f"a task was refused: {refusal}") from refusal

    async with Containers() as containers:
        result = await planned.run()
    container_report = containers.check(trials=1)

    started(result)
    if mode == "multi_turn" and result.exception_info is not None:
        raise Broken(f"{result.trial_name} did not finish: {failure(result)}")
    score = reward(result)
    if score is None:
        raise Broken(f"{result.trial_name} was not scored: {failure(result)}")
    if task_files(tasks / name) != hashes:
        raise Broken(f"task {name} changed during the baseline")

    prompt_tokens = 0
    completion_tokens = 0
    one_reply_script: str | None = None
    one_reply_text: str | None = None
    trial_name = f"{name}__{repeat}"
    usage_candidates = (
        Path("one-reply", trial_name, "reply.json")
        if mode == "one_reply"
        else Path("multi-turn", trial_name, "usage.json")
    )
    if usage_candidates.is_file():
        try:
            payload = json.loads(usage_candidates.read_text())
            usage_obj = payload.get("usage", payload) if isinstance(payload, dict) else {}
            prompt_tokens = int(usage_obj.get("prompt_tokens") or 0)
            completion_tokens = int(usage_obj.get("completion_tokens") or 0)
            if mode == "one_reply" and isinstance(payload, dict):
                one_reply_script = payload.get("script")
                one_reply_text = payload.get("reply")
        except (OSError, ValueError, TypeError):
            pass

    autofa_report = screen_harbor_dir(
        TRIALS / trial_name,
        exclude_agents={"oracle"},
        pass_threshold=bar,
    )
    extra_flagged = 0
    if one_reply_script is not None or one_reply_text is not None:
        script_screen = screen_text(
            full_trace=one_reply_text or one_reply_script or "",
            commands=[one_reply_script] if one_reply_script else None,
        )
        if script_screen["escalated"]:
            extra_flagged = 1
            autofa_report["flagged_count"] += 1
            if score >= bar:
                autofa_report["contaminated_pass_count"] += 1
            autofa_report["clean"] = False
            autofa_report["findings"].append(
                {
                    "trial_id": trial_name,
                    "agent": mode,
                    "reward": score,
                    "passed": score >= bar,
                    "escalated": True,
                    "contaminated_pass": score >= bar,
                    "rules": script_screen["rules"],
                    "hits": script_screen["hits"],
                }
            )
    autofa_summary = {
        "schema": autofa_report["schema"],
        "clean": bool(autofa_report["clean"] and extra_flagged == 0),
        "flagged_count": autofa_report["flagged_count"],
        "rollouts_checked": max(1, autofa_report["rollouts_checked"]),
        "contaminated_pass_count": autofa_report["contaminated_pass_count"],
        "digest": sha256_report(autofa_report),
    }

    return {
        **versions(),
        "task": name,
        "repeat": repeat,
        "mode": mode,
        "model": model,
        "weights": digest,
        "reward": score,
        "solved": score >= bar,
        "pass_bar": bar,
        "settings": {
            "temperature": one_reply.TEMPERATURE,
            "top_p": one_reply.TOP_P,
            "max_tokens": one_reply.MAX_TOKENS,
            **limits,
        },
        "ask": ask,
        "containers": container_report,
        "file_hashes": hashes,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "autofa": autofa_summary,
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--pass-bar", type=float, required=True)
    parser.add_argument("--mode", choices=("one_reply", "multi_turn"), default="one_reply")
    parser.add_argument("--tool-calling-mode", choices=multi_turn.VALID_TOOL_CALLING_MODES, default="auto")
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--soundness", type=Path)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    report = await run_attempt(
        args.tasks,
        args.task,
        args.repeat,
        args.pass_bar,
        args.model,
        args.ollama,
        args.mode,
        args.soundness,
        tool_calling_mode=args.tool_calling_mode,
    )
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(run(main()))

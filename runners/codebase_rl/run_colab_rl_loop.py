#!/usr/bin/env python3
"""Dual-Plane Colab GPU + Offline Docker `sandboxd` Tier 1 Codebase RL Loop (`runners/codebase_rl/run_colab_rl_loop.py`).

Two modes in one self-contained driver:
  1. `--mode host`: runs on the factory host / Mac. Starts local `sandboxd` (or connects to a remote
     `--sandboxd-url`), allocates an isolated `ColabSession` with a hard `max_cu` emergency brake,
     opens an OpenSSH reverse tunnel (`colab ssh --proxy-mode`) exposing `sandboxd` only on Colab's
     `127.0.0.1:8787`, uploads ONLY `train_pool` + `selection_val` during RL (keeping `held_out_eval`
     sealed on host until blind baseline/final evaluation), downloads the best `selection_val` LoRA
     adapter, stops the Colab VM unconditionally, and builds a COGS-free `codebase-rl-package/1`.
  2. `--mode remote`: runs on the Colab GPU VM (`G4`/`H100`/`A100`/`L4`). Executes multi-turn native
     tool rollouts against `sandboxd` over the reverse tunnel, audits every passing rollout via
     `InlineCheatJudge` (`AutoFA` + optional `Decision-8B` `/v1/systemone`), updates LoRA weights with
     FP32-KL `Dr.GRPO` / `IPO` / `REINFORCE-K` (`async_grpo.py`), and exports atomic safetensors.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_RUNNERS_DIR = _THIS_DIR.parent
for _p in (
    _RUNNERS_DIR / "colab_gpu",
    _RUNNERS_DIR / "sandboxd",
    _RUNNERS_DIR / "environment_check",
    _RUNNERS_DIR / "autofa",
    _RUNNERS_DIR / "measure",
    _RUNNERS_DIR,
    _THIS_DIR,
):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

SCHEMA_VERSION = "techtree.codebase_rl.colab_loop.v1"

_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
_VALID_TOOL_NAMES = frozenset({"list_files", "read_file", "write_file", "edit_file", "run_tests", "run_shell", "finish"})


def load_harbor_split_tasks(split_dir: Path, image_ref: str) -> list[dict[str, Any]]:
    """Load mined Harbor task directories from a single split folder (`train_pool`, `selection_val`, or `held_out_eval`)."""
    tasks: list[dict[str, Any]] = []
    if not split_dir.is_dir():
        return tasks
    for tdir in sorted(p for p in split_dir.iterdir() if p.is_dir()):
        inst_path = tdir / "instruction.md"
        test_sh_path = tdir / "tests" / "test.sh"
        env_dir = tdir / "environment"
        tests_dir = tdir / "tests"
        if not (inst_path.is_file() and test_sh_path.is_file() and env_dir.is_dir()):
            continue
        meta = json.loads((tdir / "metadata.json").read_text(encoding="utf-8")) if (tdir / "metadata.json").is_file() else {}
        env_files = {
            p.relative_to(env_dir).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(env_dir.rglob("*"))
            if p.is_file()
        }
        test_files = {
            p.relative_to(tests_dir).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(tests_dir.rglob("*"))
            if p.is_file() and p.name != "test.sh"
        }
        tasks.append(
            {
                "id": str(meta.get("id") or tdir.name),
                "image_ref": str(meta.get("image_ref") or image_ref),
                "instruction": inst_path.read_text(encoding="utf-8"),
                "environment_files": env_files,
                "test_files": test_files,
                "test_sh": test_sh_path.read_text(encoding="utf-8"),
            }
        )
    return tasks


def _decode_tool_obj(obj: Any, idx: int) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    name = obj.get("name")
    if not isinstance(name, str) or name not in _VALID_TOOL_NAMES:
        return None
    args = obj.get("arguments")
    if args is None:
        args_str = "{}"
    elif isinstance(args, str):
        args_str = args
    elif isinstance(args, dict):
        args_str = json.dumps(args)
    else:
        return None
    return {
        "id": f"call_{idx}",
        "type": "function",
        "function": {"name": name, "arguments": args_str},
    }


def parse_generated_tool_calls(text: str) -> list[dict[str, Any]]:
    """Parse `<tool_call>{...}</tool_call>` or balanced JSON tool calls (safe on nested `{}` code)."""
    calls: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    for m in _TOOL_CALL_TAG_RE.finditer(text):
        inner = m.group(1).strip()
        if not inner:
            continue
        try:
            obj = json.loads(inner)
        except Exception:
            pos = inner.find("{")
            if pos < 0:
                continue
            try:
                obj, _ = decoder.raw_decode(inner, pos)
            except Exception:
                continue
        entry = _decode_tool_obj(obj, len(calls) + 1)
        if entry is not None:
            calls.append(entry)
    if calls:
        return calls

    # Balanced fallback scan when `<tool_call>` XML wrappers are omitted
    cursor = 0
    while True:
        start = text.find("{", cursor)
        if start < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, start)
        except Exception:
            cursor = start + 1
            continue
        entry = _decode_tool_obj(obj, len(calls) + 1)
        if entry is not None:
            calls.append(entry)
        cursor = max(end, start + 1)
    return calls


def _render_chat_prompt(tokenizer: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> str:
    try:
        return tokenizer.apply_chat_template(
            messages,
            tools=tools,
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
    except TypeError:
        try:
            return tokenizer.apply_chat_template(
                messages,
                tools=tools,
                tokenize=False,
                add_generation_prompt=True,
            )
        except TypeError:
            return tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def _fit_prompt_tokens(
    tokenizer: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    max_prompt_tokens: int,
) -> str:
    """Budget multi-turn history middle-out so system, task instruction, latest tool output, and assistant header are never right-truncated."""
    cur = [dict(m) for m in messages]
    prompt = _render_chat_prompt(tokenizer, cur, tools)
    if len(tokenizer(prompt, add_special_tokens=False)["input_ids"]) <= max_prompt_tokens:
        return prompt

    # Pass 1: compact oldest tool observations first (preserving system, task prompt, and latest 2 messages)
    for idx in range(2, max(2, len(cur) - 2)):
        if cur[idx].get("role") == "tool" and len(str(cur[idx].get("content") or "")) > 240:
            cur[idx]["content"] = "[earlier tool output compacted; call read_file with start_line/end_line if needed]"
            prompt = _render_chat_prompt(tokenizer, cur, tools)
            if len(tokenizer(prompt, add_special_tokens=False)["input_ids"]) <= max_prompt_tokens:
                return prompt

    # Pass 2: drop oldest middle messages (never dropping messages[0..1] or the latest 2 messages)
    while len(cur) > 4:
        cur.pop(2)
        prompt = _render_chat_prompt(tokenizer, cur, tools)
        if len(tokenizer(prompt, add_special_tokens=False)["input_ids"]) <= max_prompt_tokens:
            return prompt
    return prompt


def _build_local_hf_chat_fn(
    peft_model: Any,
    tokenizer: Any,
    *,
    policy_version_box: list[int],
    max_new_tokens: int = 768,
    max_prompt_tokens: int = 12288,
    default_temp: float = 0.7,
) -> Any:
    """Thread-safe in-process HF/PEFT native tool-calling adapter for `RolloutCollector`."""
    import torch
    from multi_turn import NATIVE_TOOLS

    gen_lock = threading.Lock()

    def _chat_turn(messages: list[dict[str, Any]], temperature: float | None) -> tuple[dict[str, Any], int, list[int], list[float]]:
        temp = default_temp if temperature is None else float(temperature)
        prompt = _fit_prompt_tokens(tokenizer, messages, NATIVE_TOOLS, max_prompt_tokens=max_prompt_tokens)

        with gen_lock:
            peft_model.eval()
            prev_cache = getattr(peft_model.config, "use_cache", True)
            peft_model.config.use_cache = True
            device = next(peft_model.parameters()).device
            enc = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
            if int(enc["input_ids"].shape[1]) > max_prompt_tokens:
                # Preserve the generation tail (`<|im_start|>assistant...`) if a single message still exceeds budget
                enc = {k: v[:, -max_prompt_tokens:] for k, v in enc.items()}
            enc = {k: v.to(device) for k, v in enc.items()}
            in_len = int(enc["input_ids"].shape[1])
            do_sample = temp > 0.05
            with torch.no_grad():
                out = peft_model.generate(
                    **enc,
                    max_new_tokens=max_new_tokens,
                    do_sample=do_sample,
                    temperature=max(temp, 0.05) if do_sample else None,
                    top_p=0.95 if do_sample else None,
                    pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
                    return_dict_in_generate=True,
                    output_scores=True,
                )
            peft_model.config.use_cache = prev_cache
            gen_ids = out.sequences[0, in_len:]
            tids = [int(x) for x in gen_ids.tolist()]
            lps: list[float] = []
            for tok_id, step_logits in zip(tids, out.scores or []):
                lp = torch.log_softmax(step_logits[0].float(), dim=-1)[tok_id].item()
                lps.append(float(lp))
            text = tokenizer.decode(gen_ids, skip_special_tokens=True)
            pver = int(policy_version_box[0])

        calls = parse_generated_tool_calls(text)
        # Strip `<tool_call>...</tool_call>` from content when structured `tool_calls` are present so
        # Qwen3/Qwen4 chat templates never render every tool call twice on subsequent turns.
        clean_content = _TOOL_CALL_TAG_RE.sub("", text).strip() if calls else text
        msg: dict[str, Any] = {"role": "assistant", "content": clean_content}
        if calls:
            msg["tool_calls"] = calls
        return msg, pver, tids, lps

    return _chat_turn


def run_remote_worker(args: argparse.Namespace) -> None:
    """Execute baseline eval, async FP32-KL RL steps, selection_val checkpointing, and final eval on Colab GPU."""
    import peft
    import torch
    import transformers
    from async_grpo import (
        compute_async_grpo_step,
        emit_axolotl_nvfp4_config,
        export_adapter_atomic,
        filter_fresh_mixed_groups,
        resolve_peft_target_modules,
    )
    from client import SandboxdClient
    from inline_judge import InlineCheatJudge
    from rollout_worker import RolloutCollector, summarize_eval_metrics
    from run_tier1_job import load_bundle_hygiene_and_soundness, route_codebase_rl_strategy

    t0 = time.monotonic()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sandboxd_token = os.environ.get("TECHTREE_SANDBOXD_TOKEN", "").strip()
    if not sandboxd_token:
        raise SystemExit("TECHTREE_SANDBOXD_TOKEN is required for remote worker")

    sandboxd = SandboxdClient(args.sandboxd_url, token=sandboxd_token)
    manifest = json.loads((args.bundle_dir / "splits_manifest.json").read_text(encoding="utf-8"))
    image_ref = manifest["image_ref"]
    hygiene_report, soundness_receipt = load_bundle_hygiene_and_soundness(
        args.bundle_dir,
        max_seq_len=args.max_seq_len,
    )
    (out_dir / "data_hygiene_receipt.json").write_text(
        json.dumps(hygiene_report, indent=2) + "\n", encoding="utf-8"
    )
    if not hygiene_report["blocking_clean"]:
        raise SystemExit(
            f"Blocked before remote RL by data hygiene gate: {hygiene_report['blocking_hazard_codes']}"
        )

    train_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "train_pool", image_ref)
    val_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "selection_val", image_ref)
    eval_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "held_out_eval", image_ref)

    gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    vram_gib = (torch.cuda.get_device_properties(0).total_memory / (1024**3)) if torch.cuda.is_available() else 0.0
    cap_major = torch.cuda.get_device_capability(0)[0] if torch.cuda.is_available() else 0
    # Use native hardware BF16 only on Ampere+ (sm_80+); Turing (T4 sm_75) uses native FP16 tensor cores
    dtype = torch.bfloat16 if (cap_major >= 8 and torch.cuda.is_bf16_supported()) else torch.float16
    effective_model = args.base_model
    if torch.cuda.is_available() and vram_gib < 20.0 and any(tok in effective_model for tok in ("8B", "14B", "30B", "35B")):
        print(f"[remote] GPU {gpu_name} ({vram_gib:.1f} GiB) < 20 GiB; stepping down {effective_model} -> Qwen/Qwen3-4B to keep 100% of weights on GPU", flush=True)
        effective_model = "Qwen/Qwen3-4B"
    print(f"[remote] gpu={gpu_name} vram_gib={vram_gib:.1f} sm={cap_major}x dtype={dtype} model={effective_model} train={len(train_tasks)} val={len(val_tasks)} held_out={len(eval_tasks)}", flush=True)

    tokenizer = transformers.AutoTokenizer.from_pretrained(effective_model, trust_remote_code=True)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    base_model = transformers.AutoModelForCausalLM.from_pretrained(
        effective_model,
        dtype=dtype,
        device_map={"": 0} if torch.cuda.is_available() else "auto",
        trust_remote_code=True,
    )
    if hasattr(base_model, "gradient_checkpointing_enable"):
        base_model.gradient_checkpointing_enable()
    if hasattr(base_model, "enable_input_require_grads"):
        base_model.enable_input_require_grads()
    target_modules, peft_note = resolve_peft_target_modules(base_model)
    lora_cfg = peft.LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_r * 2,
        target_modules=target_modules,
        lora_dropout=0.0,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = peft.get_peft_model(base_model, lora_cfg)
    # Keep trainable LoRA weights in FP32 so AdamW updates never underflow on FP16 Turing GPUs
    for p in model.parameters():
        if p.requires_grad and p.dtype != torch.float32:
            p.data = p.data.float()
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)

    policy_version = [0]
    judge = InlineCheatJudge(
        decision_endpoint=args.decision_endpoint or None,
        receipt_path=out_dir / "cheat_audit_receipt.jsonl",
    )
    chat_fn = _build_local_hf_chat_fn(
        model,
        tokenizer,
        policy_version_box=policy_version,
        max_new_tokens=args.max_tokens_per_turn,
        max_prompt_tokens=8192 if (torch.cuda.is_available() and vram_gib < 20.0) else 16384,
        default_temp=args.temperature,
    )
    collector = RolloutCollector(
        sandboxd=sandboxd,
        inference_url=args.vllm_url or "",
        model_name_fn=lambda: (effective_model, policy_version[0]),
        judge=judge,
        max_turns=args.max_turns,
        temperature=args.temperature,
        max_tokens_per_turn=args.max_tokens_per_turn,
        max_workers=args.rollout_workers,
        chat_turn_fn=None if args.vllm_url else chat_fn,
    )

    accepted_jsonl = out_dir / "accepted_trajectories.jsonl"

    def _record_passing_attempts(attempts: list[Any]) -> None:
        passing = [a for a in attempts if a.scored and float(a.reward or 0.0) >= 0.5]
        if not passing:
            return
        with accepted_jsonl.open("a", encoding="utf-8") as fh:
            for att in passing:
                fh.write(json.dumps({"task_id": att.task_id, "rollout_id": att.rollout_id, "messages": att.messages}) + "\n")

    def _log_group(prefix: str, tid: str, attempts: list[Any]) -> None:
        n_att = max(len(attempts), 1)
        passes = sum(1 for a in attempts if a.scored and float(a.reward or 0.0) >= 0.5)
        diffs = sum(1 for a in attempts if (a.workspace_diff or "").strip())
        avg_turns = sum(a.turns_used for a in attempts) / n_att
        avg_cmds = sum(len(a.commands) for a in attempts) / n_att
        infra = sum(1 for a in attempts if a.infra_error)
        print(
            f"[remote]   {prefix} task={tid} passes={passes}/{len(attempts)} "
            f"diffs={diffs} avg_turns={avg_turns:.1f} avg_cmds={avg_cmds:.1f} infra={infra}",
            flush=True,
        )

    raw_eval_attempts: list[dict[str, Any]] = []

    def _eval_split(
        tasks: list[dict[str, Any]],
        k: int,
        label: str,
        *,
        record_arm: str | None = None,
    ) -> dict[str, Any]:
        groups_by_task = {}
        for task in tasks:
            grp = collector.collect_group(task, k=k, temperature=args.eval_temperature)
            groups_by_task[task["id"]] = grp
            _log_group(label, task["id"], grp)
            if record_arm is not None:
                for att in grp:
                    raw_eval_attempts.append(
                        {
                            "case_id": att.task_id,
                            "repeat": int(att.attempt_index),
                            "arm": record_arm,
                            "solved": bool(att.scored and float(att.reward or 0.0) >= 0.5),
                            "reward": float(att.reward) if (att.scored and att.reward is not None) else 0.0,
                            "error": att.infra_error or (None if att.scored else att.judge_verdict),
                        }
                    )
        metrics = summarize_eval_metrics(groups_by_task, k_list=(1, 4, 8))
        print(
            f"[remote] {label}: mean@{k}={metrics['mean_at_k']:.3f} pass@1={metrics['pass@1']:.3f} "
            f"diffs={metrics['nonzero_diffs']}/{metrics['total_attempts']} avg_cmds={metrics['avg_commands']} "
            f"cheats={metrics['cheated_passes_zeroed']}",
            flush=True,
        )
        return metrics

    baseline_eval = _eval_split(eval_tasks, args.eval_k, "baseline_held_out", record_arm="original") if eval_tasks else {}
    router_receipt = route_codebase_rl_strategy(
        target_model=effective_model,
        baseline_score=float(baseline_eval.get("mean_at_k", 0.0) or 0.0),
        train_count=len(train_tasks),
        held_out_count=len(eval_tasks),
        data_hygiene_report=hygiene_report,
    )
    (out_dir / "strategy_router_receipt.json").write_text(
        json.dumps(router_receipt, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"[remote] strategy_router: class={router_receipt['strategy_class']} "
        f"method={router_receipt['strategy_method']} blocked={router_receipt['blocked_before_compute']} "
        f"baseline_retained={router_receipt['baseline_retained']}",
        flush=True,
    )

    best_val_score = -1.0
    best_adapter_dir = out_dir / "best_adapter"
    latest_adapter_dir = out_dir / "latest_adapter"
    export_adapter_atomic(model, best_adapter_dir)

    step_logs: list[dict[str, Any]] = []
    rl_skipped_reason: str | None = None
    if router_receipt["blocked_before_compute"] or router_receipt["baseline_retained"]:
        rl_skipped_reason = str(router_receipt.get("retention_reason") or "strategy_router_retained_baseline")
        print(f"[remote] Skipping RL steps per strategy router: {rl_skipped_reason}", flush=True)
    elif train_tasks and args.steps > 0:
        for step in range(1, args.steps + 1):
            batch_tasks = [
                train_tasks[((step - 1) * args.tasks_per_step + i) % len(train_tasks)]
                for i in range(min(args.tasks_per_step, len(train_tasks)))
            ]
            raw_groups = []
            for t in batch_tasks:
                grp = collector.collect_group(t, k=args.group_k, temperature=args.temperature)
                _log_group(f"step{step}", t["id"], grp)
                _record_passing_attempts(grp)
                raw_groups.append(grp)
            mixed, fstats = filter_fresh_mixed_groups(raw_groups, current_step=policy_version[0], max_policy_lag=4)
            if mixed:
                step_res = compute_async_grpo_step(
                    model,
                    tokenizer,
                    optimizer,
                    mixed,
                    algorithm=args.algo,
                    kl_coef=args.kl_coef,
                    max_seq_len=args.max_seq_len,
                )
                if not step_res.get("step_skipped"):
                    policy_version[0] += 1
                    export_adapter_atomic(model, latest_adapter_dir)
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            else:
                step_res = {"step_skipped": True, "reason": "no_mixed_groups"}

            entry = {"step": step, "policy_version": policy_version[0], "filter": fstats, "train": step_res}
            if val_tasks and (step % max(1, args.eval_every) == 0 or step == args.steps):
                val_m = _eval_split(val_tasks, max(2, min(args.eval_k, 4)), f"selection_val_step_{step}")
                entry["selection_val"] = {"mean_at_k": val_m["mean_at_k"], "pass@1": val_m["pass@1"]}
                if val_m["mean_at_k"] >= best_val_score:
                    best_val_score = val_m["mean_at_k"]
                    export_adapter_atomic(model, best_adapter_dir)
            step_logs.append(entry)
            print(f"[remote] step={step} pver={policy_version[0]} res={step_res}", flush=True)

    # Reload best selection_val adapter before final held-out evaluation
    if (best_adapter_dir / "adapter_model.safetensors").is_file() and policy_version[0] > 0:
        model.load_adapter(str(best_adapter_dir), adapter_name="best_val")
        model.set_adapter("best_val")
    if rl_skipped_reason is not None:
        # Untuned baseline retained: mirror baseline outcomes as candidate arm without redundant eval cost
        final_eval = baseline_eval
        for rec in list(raw_eval_attempts):
            if rec["arm"] == "original":
                raw_eval_attempts.append({**rec, "arm": "candidate"})
    else:
        final_eval = _eval_split(eval_tasks, args.eval_k, "final_held_out", record_arm="candidate") if eval_tasks else {}

    if args.emit_axolotl_nvfp4:
        emit_axolotl_nvfp4_config(
            base_model=effective_model,
            dataset_jsonl=out_dir / "accepted_trajectories.jsonl",
            output_dir=out_dir / "axolotl_nvfp4",
        )

    result = {
        "schema": SCHEMA_VERSION,
        "gpu": gpu_name,
        "vram_gib": round(vram_gib, 2),
        "requested_model": args.base_model,
        "base_model": effective_model,
        "peft_profile": peft_note,
        "policy_version_final": policy_version[0],
        "rl_skipped_reason": rl_skipped_reason,
        "data_hygiene": hygiene_report,
        "strategy_router": router_receipt,
        "soundness_receipt": soundness_receipt,
        "baseline_held_out": baseline_eval,
        "final_held_out": final_eval,
        "raw_eval_attempts": raw_eval_attempts,
        "step_logs": step_logs,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    (out_dir / "remote_results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("COLAB_RL_LOOP_DONE:" + json.dumps({"policy_version": policy_version[0], "elapsed_s": result["elapsed_s"]}), flush=True)


def _start_ssh_reverse_tunnel(
    *,
    config_path: Path,
    session_name: str,
    ssh_key: Path,
    local_port: int,
    log_fh: Any,
    remote_port: int = 8787,
) -> subprocess.Popen[str]:
    """Expose host loopback `sandboxd` exclusively on Colab VM `127.0.0.1:<remote_port>` via `colab ssh --proxy-mode`."""
    colab_bin = shutil.which("colab") or "colab"
    proxy_cmd = f"{colab_bin} --config {config_path} ssh --proxy-mode -s {session_name} -i {ssh_key}"
    cmd = [
        "ssh",
        "-o",
        f"ProxyCommand={proxy_cmd}",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "LogLevel=ERROR",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ServerAliveInterval=30",
        "-i",
        str(ssh_key),
        "-N",
        "-R",
        f"127.0.0.1:{remote_port}:127.0.0.1:{local_port}",
        "root@colab-runtime",
    ]
    return subprocess.Popen(cmd, stdout=log_fh, stderr=subprocess.STDOUT, text=True)


def run_host_orchestrator(args: argparse.Namespace) -> None:
    """Coordinate local Docker `sandboxd` + isolated Colab GPU session + SSH tunnel + audited COGS-free packaging."""
    from client import mint_job_token
    from run_tier1_job import build_customer_package, load_bundle_hygiene_and_soundness
    from session import ColabSession

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ssh_key = Path(args.ssh_key).expanduser().resolve()
    if not ssh_key.is_file():
        raise SystemExit(f"Colab SSH key not found at {ssh_key}")

    # Pre-GPU Model Specializer data hygiene gate: reject leaky splits before spending 0.01 CU.
    host_hygiene, host_soundness = load_bundle_hygiene_and_soundness(
        args.bundle_dir,
        max_seq_len=args.max_seq_len,
    )
    (out_dir / "data_hygiene_receipt.json").write_text(
        json.dumps(host_hygiene, indent=2) + "\n", encoding="utf-8"
    )
    if not host_hygiene["blocking_clean"]:
        raise SystemExit(
            f"Blocked before Colab GPU allocation by data hygiene firewall: {host_hygiene['blocking_hazard_codes']}"
        )

    hmac_secret = secrets.token_hex(32)
    job_token = mint_job_token(hmac_secret, job_id=args.job_id)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        local_port = s.getsockname()[1]

    srv_env = os.environ.copy()
    srv_env["PYTHONPATH"] = str(_RUNNERS_DIR.parent)
    srv_env["TECHTREE_SANDBOXD_SECRET"] = hmac_secret
    # Redirect subprocess logs to files rather than unread PIPEs to prevent OS pipe-buffer deadlocks
    sandboxd_log_fh = (out_dir / "sandboxd.log").open("w", encoding="utf-8")
    tunnel_log_fh = (out_dir / "ssh_tunnel.log").open("w", encoding="utf-8")
    sandboxd_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "runners.sandboxd.server",
            "--host",
            "127.0.0.1",
            "--port",
            str(local_port),
            "--max-sessions",
            str(args.max_sessions),
            "--secret-env",
            "TECHTREE_SANDBOXD_SECRET",
        ],
        cwd=str(_RUNNERS_DIR.parent),
        env=srv_env,
        stdout=sandboxd_log_fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    tunnel_proc: subprocess.Popen[str] | None = None
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{local_port}/healthz", timeout=1) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                time.sleep(0.2)

        # Pack code + mined bundle for fast single-file upload
        payload_tar = out_dir / ".upload_payload.tar.gz"
        with tarfile.open(payload_tar, "w:gz") as tf:
            for rel_src in (
                _RUNNERS_DIR / "codebase_rl",
                _RUNNERS_DIR / "sandboxd" / "client.py",
                _RUNNERS_DIR / "environment_check" / "multi_turn.py",
                _RUNNERS_DIR / "environment_check" / "openenv_export.py",
                _RUNNERS_DIR / "autofa" / "techtree_autofa",
                _RUNNERS_DIR / "measure",
                _RUNNERS_DIR / "rl",
            ):
                if rel_src.exists():
                    tf.add(rel_src, arcname=f"runners/{rel_src.relative_to(_RUNNERS_DIR).as_posix()}")
            tf.add(args.bundle_dir, arcname="bundle")

        with ColabSession(
            gpu=args.gpu,
            max_cu=args.max_cu,
            prefix="t1rl",
            state_dir=out_dir,
            assign_wait_seconds=args.assign_wait_seconds,
        ) as sess:
            sess.run_shell("rm -rf /content/t1rl && mkdir -p /content/t1rl")
            sess.upload(payload_tar, "/content/t1rl/payload.tar.gz")
            sess.run_shell("tar -xzf /content/t1rl/payload.tar.gz -C /content/t1rl && rm -f /content/t1rl/payload.tar.gz")
            sess.run_shell(
                "python3 -c 'import peft, transformers, accelerate, safetensors' 2>/dev/null "
                "|| pip install -q peft transformers accelerate safetensors",
                timeout=240,
            )

            tunnel_proc = _start_ssh_reverse_tunnel(
                config_path=sess.config_path,
                session_name=sess.name,
                ssh_key=ssh_key,
                local_port=local_port,
                log_fh=tunnel_log_fh,
                remote_port=8787,
            )
            # Wait for reverse tunnel to answer /healthz from inside Colab
            sess.run_shell(
                "for i in $(seq 1 40); do curl -sf http://127.0.0.1:8787/healthz && exit 0; sleep 1; done; exit 1",
                timeout=60,
            )

            # Write token to 0600 file on VM so it never appears in shell history/argv
            token_file = out_dir / ".sandboxd_token"
            token_file.write_text(job_token, encoding="utf-8")
            sess.upload(token_file, "/content/t1rl/.sandboxd_token")
            token_file.unlink(missing_ok=True)
            sess.run_shell("chmod 600 /content/t1rl/.sandboxd_token", timeout=30)

            driver_py = out_dir / ".colab_rl_driver.py"
            driver_argv = [
                sys.executable,
                "/content/t1rl/runners/codebase_rl/run_colab_rl_loop.py",
                "--mode",
                "remote",
                "--bundle-dir",
                "/content/t1rl/bundle",
                "--out-dir",
                "/content/t1rl/out",
                "--sandboxd-url",
                "http://127.0.0.1:8787",
                "--base-model",
                args.base_model,
                "--algo",
                args.algo,
                "--steps",
                str(args.steps),
                "--tasks-per-step",
                str(args.tasks_per_step),
                "--group-k",
                str(args.group_k),
                "--eval-k",
                str(args.eval_k),
                "--eval-every",
                str(args.eval_every),
                "--max-turns",
                str(args.max_turns),
                "--max-tokens-per-turn",
                str(args.max_tokens_per_turn),
                "--max-seq-len",
                str(args.max_seq_len),
                "--lora-r",
                str(args.lora_r),
                "--lr",
                str(args.lr),
                "--kl-coef",
                str(args.kl_coef),
                "--temperature",
                str(args.temperature),
                "--eval-temperature",
                str(args.eval_temperature),
                "--rollout-workers",
                str(args.rollout_workers),
            ]
            if args.vllm_url:
                driver_argv.extend(["--vllm-url", args.vllm_url])
            if args.decision_endpoint:
                driver_argv.extend(["--decision-endpoint", args.decision_endpoint])
            if args.emit_axolotl_nvfp4:
                driver_argv.append("--emit-axolotl-nvfp4")
            driver_py.write_text(
                "import os, subprocess, sys\n"
                "from pathlib import Path\n"
                "env = os.environ.copy()\n"
                "env['TECHTREE_SANDBOXD_TOKEN'] = Path('/content/t1rl/.sandboxd_token').read_text().strip()\n"
                "env['PYTHONPATH'] = ':'.join([\n"
                "    '/content/t1rl', '/content/t1rl/runners', '/content/t1rl/runners/codebase_rl',\n"
                "    '/content/t1rl/runners/sandboxd', '/content/t1rl/runners/environment_check',\n"
                "    '/content/t1rl/runners/autofa', '/content/t1rl/runners/measure',\n"
                "])\n"
                f"argv = [sys.executable] + {driver_argv[1:]!r}\n"
                "raise SystemExit(subprocess.call(argv, env=env))\n",
                encoding="utf-8",
            )
            sess.run_driver(driver_py, "/content/t1rl/driver", poll_seconds=10.0)
            driver_py.unlink(missing_ok=True)
            sess.check_budget()

            sess.download("/content/t1rl/out/remote_results.json", out_dir / "remote_results.json")
            for opt_name in (
                "cheat_audit_receipt.jsonl",
                "accepted_trajectories.jsonl",
                "strategy_router_receipt.json",
            ):
                try:
                    sess.download(f"/content/t1rl/out/{opt_name}", out_dir / opt_name)
                except Exception:
                    pass
            sess.download_chunked("/content/t1rl/out/best_adapter", out_dir / "best_adapter")
            if (out_dir / "remote_results.json").is_file():
                rem = json.loads((out_dir / "remote_results.json").read_text(encoding="utf-8"))
                manifest = json.loads((args.bundle_dir / "splits_manifest.json").read_text(encoding="utf-8"))
                pkg = build_customer_package(
                    package_dir=out_dir / "customer_package",
                    tar_out=out_dir / "codebase-rl-package.tar.gz",
                    repo_label=args.repo_label,
                    base_model=str(rem.get("base_model") or args.base_model),
                    splits_manifest=manifest,
                    baseline_eval=rem.get("baseline_held_out") or {},
                    final_eval=rem.get("final_held_out") or {},
                    cheat_audit_summary={
                        "cheated_passes_zeroed": (rem.get("final_held_out") or {}).get("cheated_passes_zeroed", 0),
                        "uncertain_passes_dropped": (rem.get("final_held_out") or {}).get("uncertain_passes_dropped", 0),
                    },
                    adapter_dir=out_dir / "best_adapter",
                    harbor_held_out_dir=args.bundle_dir / "tasks" / "held_out_eval",
                    data_hygiene_report=rem.get("data_hygiene") or host_hygiene,
                    strategy_router_receipt=rem.get("strategy_router"),
                    raw_attempts=rem.get("raw_eval_attempts"),
                    soundness_receipt=rem.get("soundness_receipt") or host_soundness,
                    node_id=args.job_id,
                    strict_auditor_veto=True,
                )
                print("HOST_PACKAGE_READY:", json.dumps(pkg, indent=2), flush=True)
    finally:
        if tunnel_proc is not None:
            tunnel_proc.terminate()
            try:
                tunnel_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel_proc.kill()
        sandboxd_proc.terminate()
        try:
            sandboxd_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            sandboxd_proc.kill()
            sandboxd_proc.wait(timeout=5)
        sandboxd_log_fh.close()
        tunnel_log_fh.close()


def main() -> None:
    p = argparse.ArgumentParser(description="Dual-plane Colab GPU + offline Docker sandboxd Tier 1 Codebase RL loop.")
    p.add_argument("--mode", choices=["host", "remote"], required=True)
    p.add_argument("--bundle-dir", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--base-model", default="nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16")
    p.add_argument("--repo-label", default="regents-ai/regents-cli")
    p.add_argument("--job-id", default="tier1-dogfood")
    p.add_argument("--gpu", default="auto")
    p.add_argument("--max-cu", type=float, default=60.0)
    p.add_argument("--assign-wait-seconds", type=float, default=120.0)
    p.add_argument("--ssh-key", default="~/.ssh/colab_ed25519")
    p.add_argument("--max-sessions", type=int, default=24)
    p.add_argument("--remote-timeout", type=float, default=3600.0)
    p.add_argument("--sandboxd-url", default="http://127.0.0.1:8787")
    p.add_argument("--vllm-url", default="")
    p.add_argument("--decision-endpoint", default="")
    p.add_argument("--algo", choices=["dr_grpo", "ipo", "reinforce_k"], default="dr_grpo")
    p.add_argument("--steps", type=int, default=12)
    p.add_argument("--tasks-per-step", type=int, default=2)
    p.add_argument("--group-k", type=int, default=4)
    p.add_argument("--eval-k", type=int, default=4)
    p.add_argument("--eval-every", type=int, default=4)
    p.add_argument("--max-turns", type=int, default=16)
    p.add_argument("--max-tokens-per-turn", type=int, default=768)
    p.add_argument("--max-seq-len", type=int, default=6144)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--lr", type=float, default=1.0e-4)
    p.add_argument("--kl-coef", type=float, default=0.04)
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--eval-temperature", type=float, default=0.4)
    p.add_argument("--rollout-workers", type=int, default=4)
    p.add_argument("--emit-axolotl-nvfp4", action="store_true")
    args = p.parse_args()

    if args.mode == "host":
        run_host_orchestrator(args)
    else:
        run_remote_worker(args)


if __name__ == "__main__":
    main()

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
    _RUNNERS_DIR,
    _THIS_DIR,
):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

SCHEMA_VERSION = "techtree.codebase_rl.colab_loop.v1"

_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
_JSON_CALL_RE = re.compile(r'\{\s*"name"\s*:\s*"([a-z_]+)"\s*,\s*"arguments"\s*:\s*(\{.*?\})\s*\}', re.DOTALL)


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


def parse_generated_tool_calls(text: str) -> list[dict[str, Any]]:
    """Parse `<tool_call>{...}</tool_call>` or inline JSON tool invocations emitted by local HF/PEFT models."""
    calls: list[dict[str, Any]] = []
    idx = 0
    for m in _TOOL_CALL_TAG_RE.finditer(text):
        try:
            obj = json.loads(m.group(1))
        except Exception:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("name"), str):
            idx += 1
            args = obj.get("arguments")
            calls.append(
                {
                    "id": f"call_{idx}",
                    "type": "function",
                    "function": {
                        "name": obj["name"],
                        "arguments": args if isinstance(args, str) else json.dumps(args or {}),
                    },
                }
            )
    if calls:
        return calls

    for m in _JSON_CALL_RE.finditer(text):
        name, raw_args = m.group(1), m.group(2)
        try:
            parsed_args = json.loads(raw_args)
        except Exception:
            continue
        idx += 1
        calls.append(
            {
                "id": f"call_{idx}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(parsed_args)},
            }
        )
    return calls


def _build_local_hf_chat_fn(
    peft_model: Any,
    tokenizer: Any,
    *,
    policy_version_box: list[int],
    max_new_tokens: int = 768,
    max_prompt_tokens: int = 6144,
    default_temp: float = 0.7,
) -> Any:
    """Thread-safe in-process HF/PEFT native tool-calling adapter for `RolloutCollector`."""
    import torch
    from multi_turn import NATIVE_TOOLS

    gen_lock = threading.Lock()

    def _chat_turn(messages: list[dict[str, Any]], temperature: float | None) -> tuple[dict[str, Any], int, list[int], list[float]]:
        temp = default_temp if temperature is None else float(temperature)
        try:
            prompt = tokenizer.apply_chat_template(
                messages,
                tools=NATIVE_TOOLS,
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=False,
            )
        except TypeError:
            try:
                prompt = tokenizer.apply_chat_template(
                    messages,
                    tools=NATIVE_TOOLS,
                    tokenize=False,
                    add_generation_prompt=True,
                )
            except TypeError:
                prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

        with gen_lock:
            peft_model.eval()
            device = next(peft_model.parameters()).device
            enc = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=max_prompt_tokens).to(device)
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
            gen_ids = out.sequences[0, in_len:]
            tids = [int(x) for x in gen_ids.tolist()]
            lps: list[float] = []
            for tok_id, step_logits in zip(tids, out.scores or []):
                lp = torch.log_softmax(step_logits[0].float(), dim=-1)[tok_id].item()
                lps.append(float(lp))
            text = tokenizer.decode(gen_ids, skip_special_tokens=True)
            pver = int(policy_version_box[0])

        msg: dict[str, Any] = {"role": "assistant", "content": text}
        calls = parse_generated_tool_calls(text)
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

    t0 = time.monotonic()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sandboxd_token = os.environ.get("TECHTREE_SANDBOXD_TOKEN", "").strip()
    if not sandboxd_token:
        raise SystemExit("TECHTREE_SANDBOXD_TOKEN is required for remote worker")

    sandboxd = SandboxdClient(args.sandboxd_url, token=sandboxd_token)
    manifest = json.loads((args.bundle_dir / "splits_manifest.json").read_text(encoding="utf-8"))
    image_ref = manifest["image_ref"]

    train_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "train_pool", image_ref)
    val_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "selection_val", image_ref)
    eval_tasks = load_harbor_split_tasks(args.bundle_dir / "tasks" / "held_out_eval", image_ref)

    gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if (torch.cuda.is_available() and torch.cuda.is_bf16_supported()) else torch.float16
    print(f"[remote] gpu={gpu_name} dtype={dtype} model={args.base_model} train={len(train_tasks)} val={len(val_tasks)} held_out={len(eval_tasks)}", flush=True)

    tokenizer = transformers.AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    base_model = transformers.AutoModelForCausalLM.from_pretrained(
        args.base_model,
        torch_dtype=dtype,
        device_map="auto",
        trust_remote_code=True,
    )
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
        default_temp=args.temperature,
    )
    collector = RolloutCollector(
        sandboxd=sandboxd,
        inference_url=args.vllm_url or "",
        model_name_fn=lambda: (args.base_model, policy_version[0]),
        judge=judge,
        max_turns=args.max_turns,
        temperature=args.temperature,
        max_tokens_per_turn=args.max_tokens_per_turn,
        max_workers=args.rollout_workers,
        chat_turn_fn=None if args.vllm_url else chat_fn,
    )

    def _eval_split(tasks: list[dict[str, Any]], k: int, label: str) -> dict[str, Any]:
        groups_by_task = {}
        for task in tasks:
            groups_by_task[task["id"]] = collector.collect_group(task, k=k, temperature=args.eval_temperature)
        metrics = summarize_eval_metrics(groups_by_task, k_list=(1, 4, 8))
        print(f"[remote] {label}: mean@{k}={metrics['mean_at_k']:.3f} pass@1={metrics['pass@1']:.3f} cheats={metrics['cheated_passes_zeroed']}", flush=True)
        return metrics

    baseline_eval = _eval_split(eval_tasks, args.eval_k, "baseline_held_out") if eval_tasks else {}
    best_val_score = -1.0
    best_adapter_dir = out_dir / "best_adapter"
    latest_adapter_dir = out_dir / "latest_adapter"
    export_adapter_atomic(model, best_adapter_dir)

    step_logs: list[dict[str, Any]] = []
    if train_tasks and args.steps > 0:
        for step in range(1, args.steps + 1):
            batch_tasks = [train_tasks[(step - 1 + i) % len(train_tasks)] for i in range(min(args.tasks_per_step, len(train_tasks)))]
            raw_groups = [collector.collect_group(t, k=args.group_k, temperature=args.temperature) for t in batch_tasks]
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
        model.load_adapter(str(best_adapter_dir), adapter_name="default")
    final_eval = _eval_split(eval_tasks, args.eval_k, "final_held_out") if eval_tasks else {}

    if args.emit_axolotl_nvfp4:
        emit_axolotl_nvfp4_config(
            base_model=args.base_model,
            dataset_jsonl=out_dir / "accepted_trajectories.jsonl",
            output_dir=out_dir / "axolotl_nvfp4",
        )

    result = {
        "schema": SCHEMA_VERSION,
        "gpu": gpu_name,
        "base_model": args.base_model,
        "peft_profile": peft_note,
        "policy_version_final": policy_version[0],
        "baseline_held_out": baseline_eval,
        "final_held_out": final_eval,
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
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def run_host_orchestrator(args: argparse.Namespace) -> None:
    """Coordinate local Docker `sandboxd` + isolated Colab GPU session + SSH tunnel + COGS-free packaging."""
    from client import mint_job_token
    from run_tier1_job import build_customer_package
    from session import ColabSession

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ssh_key = Path(args.ssh_key).expanduser().resolve()
    if not ssh_key.is_file():
        raise SystemExit(f"Colab SSH key not found at {ssh_key}")

    hmac_secret = secrets.token_hex(32)
    job_token = mint_job_token(hmac_secret, job_id=args.job_id)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        local_port = s.getsockname()[1]

    srv_env = os.environ.copy()
    srv_env["PYTHONPATH"] = str(_RUNNERS_DIR.parent)
    srv_env["TECHTREE_SANDBOXD_SECRET"] = hmac_secret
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
        stdout=subprocess.PIPE,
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
                _RUNNERS_DIR / "autofa" / "techtree_autofa",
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
            sess.exec_bash("rm -rf /content/t1rl && mkdir -p /content/t1rl")
            sess.upload(payload_tar, "/content/t1rl/payload.tar.gz")
            sess.exec_bash("tar -xzf /content/t1rl/payload.tar.gz -C /content/t1rl && rm -f /content/t1rl/payload.tar.gz")
            sess.exec_bash(
                "python3 -c 'import peft, transformers, accelerate, safetensors' 2>/dev/null "
                "|| pip install -q peft transformers accelerate safetensors",
                timeout=240.0,
            )

            tunnel_proc = _start_ssh_reverse_tunnel(
                config_path=sess.config_path,
                session_name=sess.name,
                ssh_key=ssh_key,
                local_port=local_port,
                remote_port=8787,
            )
            # Wait for reverse tunnel to answer /healthz from inside Colab
            sess.exec_bash(
                "for i in $(seq 1 30); do curl -sf http://127.0.0.1:8787/healthz && exit 0; sleep 1; done; exit 1",
                timeout=60.0,
            )

            # Write token to 0600 file on VM so it never appears in shell history/argv
            token_file = out_dir / ".sandboxd_token"
            token_file.write_text(job_token, encoding="utf-8")
            sess.upload(token_file, "/content/t1rl/.sandboxd_token")
            token_file.unlink(missing_ok=True)
            sess.exec_bash("chmod 600 /content/t1rl/.sandboxd_token", timeout=30.0)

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
                "--group-k",
                str(args.group_k),
                "--eval-k",
                str(args.eval_k),
                "--max-turns",
                str(args.max_turns),
                "--tasks-per-step",
                str(args.tasks_per_step),
                "--lr",
                str(args.lr),
            ]
            driver_py.write_text(
                "import os, subprocess, sys\n"
                "from pathlib import Path\n"
                "env = os.environ.copy()\n"
                "env['TECHTREE_SANDBOXD_TOKEN'] = Path('/content/t1rl/.sandboxd_token').read_text().strip()\n"
                "env['PYTHONPATH'] = ':'.join([\n"
                "    '/content/t1rl', '/content/t1rl/runners', '/content/t1rl/runners/codebase_rl',\n"
                "    '/content/t1rl/runners/sandboxd', '/content/t1rl/runners/environment_check', '/content/t1rl/runners/autofa',\n"
                "])\n"
                f"argv = [sys.executable] + {driver_argv[1:]!r}\n"
                "raise SystemExit(subprocess.call(argv, env=env))\n",
                encoding="utf-8",
            )
            sess.run_driver(driver_py, "/content/t1rl/driver", poll_seconds=10.0)
            driver_py.unlink(missing_ok=True)
            sess.check_budget()

            sess.download("/content/t1rl/out/remote_results.json", out_dir / "remote_results.json")
            sess.download_chunked("/content/t1rl/out/best_adapter", out_dir / "best_adapter")
            if (out_dir / "remote_results.json").is_file():
                rem = json.loads((out_dir / "remote_results.json").read_text(encoding="utf-8"))
                manifest = json.loads((args.bundle_dir / "splits_manifest.json").read_text(encoding="utf-8"))
                pkg = build_customer_package(
                    package_dir=out_dir / "customer_package",
                    tar_out=out_dir / "codebase-rl-package.tar.gz",
                    repo_label=args.repo_label,
                    base_model=args.base_model,
                    splits_manifest=manifest,
                    baseline_eval=rem.get("baseline_held_out") or {},
                    final_eval=rem.get("final_held_out") or {},
                    cheat_audit_summary={
                        "cheated_passes_zeroed": (rem.get("final_held_out") or {}).get("cheated_passes_zeroed", 0),
                        "uncertain_passes_dropped": (rem.get("final_held_out") or {}).get("uncertain_passes_dropped", 0),
                    },
                    adapter_dir=out_dir / "best_adapter",
                    harbor_held_out_dir=args.bundle_dir / "tasks" / "held_out_eval",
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
            sandboxd_proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            sandboxd_proc.kill()
            sandboxd_proc.communicate()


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

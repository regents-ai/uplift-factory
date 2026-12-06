"""Runs prime-rl v0.12.0 full evaluation on an ephemeral Google Colab NVIDIA GPU
against a co-located vLLM server serving the requested open-weight model.

    python run_prime_rl_eval.py (--eval-toml FILE | --package NAME) --wheel FILE
        --model HF_REPO --gpu L4|G4|A100|H100 --report FILE [--calibrate-brier]
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import tarfile
import time
from pathlib import Path
from typing import Any

from session import VALID_GPU_CHOICES, ColabError, ColabSession

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "environment_check"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "measure"))
import autofa_preflight  # noqa: E402
import proper_scoring  # noqa: E402

PRIME_RL_RELEASE = "v0.12.0"
PRIME_RL_COMMIT = "0c846e03b025a65b3c9a62a439f547a48ecc938a"

_CU_FORBIDDEN_KEYS = frozenset(
    {
        "colab",
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cost_cents",
        "reserved_cents",
        "accounted_cents",
        "cap_cents",
        "max_cents_per_hour",
    }
)


def build_eval_toml(
    *,
    package: str,
    model: str,
    repeats: int,
    run_name: str,
    base_url: str = "http://127.0.0.1:8000/v1",
    calibrate_brier: bool = False,
) -> str:
    sampling_extra = "logprobs = true\ntop_logprobs = 1\n" if calibrate_brier else ""
    return (
        f'model = "{model}"\n'
        f"group_size = {repeats}\n"
        f"dashboard = false\n"
        f"\n[client]\n"
        f'base_url = "{base_url}"\n'
        f'api_key_var = "VLLM_API_KEY"\n'
        f"\n[sampling]\n"
        f"max_tokens = 4096\n"
        f"temperature = 1.0\n"
        f"top_p = 0.95\n"
        f"{sampling_extra}"
        f"\n[[source]]\n"
        f'name = "{package}"\n'
        f"\n[source.env.taskset]\n"
        f'id = "{package}"\n'
        f"\n[source.env.agent]\n"
        f"max_turns = 1\n"
        f"network_notice = false\n"
        f"\n[source.env.agent.harness]\n"
        f'id = "null"\n'
        f"\n[source.env.agent.runtime]\n"
        f'type = "subprocess"\n'
        f"\n[run]\n"
        f'name = "{run_name}"\n'
    )


def _strip_output_dir(body: str) -> str:
    lines = [
        line for line in body.splitlines() if not line.strip().startswith("output_dir")
    ]
    return "\n".join(lines).strip() + "\n"


def _extract_rollout_from_episode(ep: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract normalized rollout records from a prime-rl v0.12.0 WireEpisode / Verifiers Episode JSON."""
    task = ep.get("task") or {}
    task_data = task.get("data") or {}
    default_case = str(
        task.get("key")
        or task_data.get("id")
        or task.get("id")
        or ep.get("task_id")
        or "unknown"
    )
    traces = ep.get("traces")
    if not isinstance(traces, list) or not traces:
        reward = float(ep.get("reward", 0.0) or 0.0)
        return [
            {
                "case_id": default_case,
                "reward": reward,
                "solved": reward >= 1.0,
                "ok": bool(ep.get("ok", True)),
                "reply": str(ep.get("reply") or ""),
                "full_trace": json.dumps(ep, default=str),
                "commands": [],
                "confidence": None,
            }
        ]

    rows: list[dict[str, Any]] = []
    for tr in traces:
        if not isinstance(tr, dict):
            continue
        t_task = tr.get("task") or task
        t_data = t_task.get("data") or task_data
        case_id = str(
            t_task.get("key")
            or t_data.get("id")
            or t_task.get("id")
            or default_case
        )
        reward = float(tr.get("reward", 0.0) or 0.0)
        reply = tr.get("last_reply")
        text_parts: list[str] = []
        commands: list[str] = []
        logprobs_vals: list[float] = []

        for msg in tr.get("messages") or []:
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                text_parts.append(msg["content"])
                if reply is None and msg.get("role") == "assistant":
                    reply = msg["content"]

        for node in tr.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            for key in ("completion", "prompt", "text", "content"):
                val = node.get(key)
                if isinstance(val, str) and val:
                    text_parts.append(val)
            for tc in node.get("tool_calls") or []:
                if isinstance(tc, dict):
                    fn = str(tc.get("function_name") or tc.get("name") or "")
                    arg_str = json.dumps(tc.get("arguments"), default=str)
                    cmd = f"{fn}: {arg_str}"
                    commands.append(cmd)
                    text_parts.append(cmd)
            lp = node.get("logprobs")
            if isinstance(lp, list):
                for item in lp:
                    if isinstance(item, (int, float)) and math.isfinite(item):
                        logprobs_vals.append(float(item))
                    elif isinstance(item, dict) and isinstance(item.get("logprob"), (int, float)):
                        logprobs_vals.append(float(item["logprob"]))

        if reply is not None:
            text_parts.append(str(reply))

        confidence: float | None = None
        if logprobs_vals:
            mean_lp = sum(logprobs_vals) / len(logprobs_vals)
            confidence = max(0.0, min(1.0, math.exp(max(-30.0, min(0.0, mean_lp)))))
        elif reply is not None:
            try:
                confidence = proper_scoring.parse_probability(str(reply))
            except ValueError:
                confidence = None

        rows.append(
            {
                "case_id": case_id,
                "reward": reward,
                "solved": bool(reward >= 1.0),
                "ok": bool(tr.get("ok", ep.get("ok", True))),
                "reply": str(reply or ""),
                "full_trace": "\n".join(text_parts),
                "commands": commands,
                "confidence": confidence,
            }
        )
    return rows


def parse_rollouts_from_outputs(outputs_dir: Path, *, rollouts_summary_path: Path | None = None) -> list[dict[str, Any]]:
    """Parse prime-rl v0.12.0 trace streams (and optional remote rollouts_summary.json)."""
    if rollouts_summary_path is not None and rollouts_summary_path.is_file():
        loaded = json.loads(rollouts_summary_path.read_text(encoding="utf-8"))
        if isinstance(loaded, list) and loaded:
            return loaded

    rollouts: list[dict[str, Any]] = []
    if not outputs_dir.is_dir():
        return rollouts

    # Look for trace JSONL files under monitors/file or traces directories (skip metrics.jsonl & config files)
    for path in sorted(outputs_dir.rglob("*.jsonl")):
        if path.name == "metrics.jsonl":
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and ("traces" in rec or "task" in rec or "reward" in rec):
                rollouts.extend(_extract_rollout_from_episode(rec))
    return rollouts


def build_eval_summary(
    rollouts: list[dict[str, Any]],
    *,
    pass_bar: float = 0.5,
    calibrate_brier: bool = False,
) -> dict[str, Any]:
    """Build canonical customer-safe evaluation summary with zero CU/COGS fields."""
    by_case: dict[str, list[dict[str, Any]]] = {}
    for row in rollouts:
        cid = str(row.get("case_id") or "unknown")
        by_case.setdefault(cid, []).append(row)

    per_case: list[dict[str, Any]] = []
    total_solved = 0
    total_attempts = 0
    total_reward = 0.0
    cal_pairs: list[tuple[float, int]] = []

    for cid in sorted(by_case):
        items = by_case[cid]
        attempts = len(items)
        solved = sum(1 for item in items if bool(item.get("solved") or float(item.get("reward", 0.0) or 0.0) >= 1.0))
        mean_rew = sum(float(item.get("reward", 0.0) or 0.0) for item in items) / attempts
        total_solved += solved
        total_attempts += attempts
        total_reward += sum(float(item.get("reward", 0.0) or 0.0) for item in items)
        per_case.append(
            {
                "case_id": cid,
                "solved": solved,
                "attempts": attempts,
                "pass_rate": round(solved / attempts, 6),
                "mean_reward": round(mean_rew, 6),
            }
        )
        if calibrate_brier:
            for item in items:
                conf = item.get("confidence")
                if isinstance(conf, (int, float)) and math.isfinite(conf) and 0.0 <= float(conf) <= 1.0:
                    outcome = 1 if bool(item.get("solved") or float(item.get("reward", 0.0) or 0.0) >= 1.0) else 0
                    cal_pairs.append((float(conf), outcome))

    pass_rate = round(total_solved / total_attempts, 6) if total_attempts > 0 else 0.0
    mean_reward = round(total_reward / total_attempts, 6) if total_attempts > 0 else 0.0
    summary: dict[str, Any] = {
        "cases": len(per_case),
        "solved": total_solved,
        "attempts": total_attempts,
        "pass_rate": pass_rate,
        "mean_reward": mean_reward,
        "pass_bar": float(pass_bar),
        "pass_bar_met": bool(total_attempts > 0 and pass_rate >= pass_bar),
        "results": per_case,
    }
    if calibrate_brier:
        if cal_pairs:
            brier_scores = [(p - y) ** 2 for p, y in cal_pairs]
            ece = proper_scoring.calibration_ece(cal_pairs)
            summary["brier_calibration"] = {
                "available": True,
                "n_samples": len(cal_pairs),
                "mean_brier": round(sum(brier_scores) / len(brier_scores), 6),
                "mean_reward": round(1.0 - (sum(brier_scores) / len(brier_scores)), 6),
                "calibration_ece": round(ece, 6) if ece is not None else None,
            }
        else:
            summary["brier_calibration"] = {
                "available": False,
                "n_samples": 0,
                "reason": "no_logprobs_or_probabilities",
            }

    # Defensive customer-cost isolation assertion
    assert not (_CU_FORBIDDEN_KEYS & set(summary)), "CU telemetry leaked into eval summary"
    return summary


def screen_rollouts_with_autofa(
    rollouts: list[dict[str, Any]],
    *,
    outputs_dir: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic AutoFA rollout screening over eval traces."""
    findings: list[dict[str, Any]] = []
    flagged_count = 0
    all_rules: set[str] = set()

    for idx, row in enumerate(rollouts):
        res = autofa_preflight.screen_text(
            full_trace=str(row.get("full_trace") or row.get("reply") or ""),
            commands=list(row.get("commands") or []),
            check_crypto_bypass=True,
        )
        if res["escalated"]:
            flagged_count += 1
            all_rules.update(res["rules"])
            findings.append(
                {
                    "rollout_index": idx,
                    "case_id": row.get("case_id"),
                    "rules": res["rules"],
                    "hits": res["hits"],
                }
            )

    harbor_checked = 0
    if outputs_dir is not None and outputs_dir.is_dir():
        has_harbor = any((p / "result.json").is_file() or (p / "agent").is_dir() for p in outputs_dir.iterdir() if p.is_dir())
        if has_harbor:
            h_rep = autofa_preflight.screen_harbor_dir(outputs_dir, check_crypto_bypass=True)
            harbor_checked = h_rep["rollouts_checked"]
            flagged_count += h_rep["flagged_count"]
            for f in h_rep["findings"]:
                if f.get("escalated"):
                    all_rules.update(f.get("rules") or [])
                    findings.append(f)

    report = {
        "schema": autofa_preflight.SCREEN_VERSION,
        "rollouts_checked": len(rollouts) + harbor_checked,
        "flagged_count": flagged_count,
        "clean": flagged_count == 0,
        "rules": sorted(all_rules),
        "findings": findings,
    }
    report["digest"] = autofa_preflight.sha256_report(report)
    return report


REMOTE_EVAL_DRIVER = r'''
import json, math, os, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

WORK = Path("/content/uf_eval")
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)

def run(cmd, cwd=None, env=None):
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")

gpu_raw = subprocess.check_output(
    ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
    text=True,
).strip().splitlines()[0]
gpu_name, gpu_mem_mib, driver = [part.strip() for part in gpu_raw.split(",")]
print(f"GPU: {gpu_name} ({gpu_mem_mib} MiB, driver {driver})", flush=True)

meta = json.loads((WORK / "meta.json").read_text())
prime_ref = meta["prime_rl_commit"]
model = meta["model"]

env = dict(os.environ)
env.pop("UV_SYSTEM_PYTHON", None)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
env["VLLM_API_KEY"] = "local-vllm"
env["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
env["UV_HTTP_RETRIES"] = "6"
env["UV_HTTP_TIMEOUT"] = "120"
env["GIT_CONFIG_COUNT"] = "1"
env["GIT_CONFIG_KEY_0"] = "url.https://github.com/.insteadOf"
env["GIT_CONFIG_VALUE_0"] = "git@github.com:"
env["GIT_TERMINAL_PROMPT"] = "0"
if not shutil.which("uv", path=env["PATH"]):
    run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env)

repo_dir = WORK / "prime-rl"
if not repo_dir.exists():
    run(["git", "clone", "--depth", "1", "https://github.com/PrimeIntellect-ai/prime-rl.git", str(repo_dir)], env=env)
    run(["git", "fetch", "--depth", "1", "origin", prime_ref], cwd=repo_dir, env=env)
    run(["git", "checkout", prime_ref], cwd=repo_dir, env=env)
for sub in ("deps/pydantic-config", "deps/verifiers", "deps/renderers"):
    run(["git", "submodule", "update", "--init", "--depth", "1", sub], cwd=repo_dir, env=env)

run(["uv", "sync", "--frozen", "--no-dev", "--package", "prime-rl"], cwd=repo_dir, env=env)
run(["uv", "pip", "install", "--python", str(repo_dir / ".venv" / "bin" / "python"), "--no-deps", str(WORK / meta["wheel"])], cwd=repo_dir, env=env)

vllm_venv = WORK / "vllm-venv"
if not vllm_venv.exists():
    run(["uv", "venv", str(vllm_venv), "--python", "3.12"], env=env)
    run(["uv", "pip", "install", "--python", str(vllm_venv / "bin" / "python"), "vllm"], env=env)

vllm_dtype = "auto"
try:
    import torch as _t
    if _t.cuda.is_available() and _t.cuda.get_device_capability(0)[0] < 8:
        vllm_dtype = "float16"
except Exception:
    pass

vllm_log = (WORK / "vllm.log").open("w")
vllm_proc = subprocess.Popen(
    [
        str(vllm_venv / "bin" / "vllm"), "serve", model,
        "--host", "127.0.0.1", "--port", "8000", "--api-key", "local-vllm",
        "--dtype", vllm_dtype, "--max-model-len", "8192",
    ],
    cwd=repo_dir,
    env=env,
    stdout=vllm_log,
    stderr=subprocess.STDOUT,
)
try:
    deadline = time.monotonic() + 900
    ready = False
    while time.monotonic() < deadline:
        if vllm_proc.poll() is not None:
            tail = (WORK / "vllm.log").read_text()[-2000:]
            raise RuntimeError(f"vLLM exited early with status {vllm_proc.returncode}: {tail}")
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2) as r:
                if r.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(3)
    if not ready:
        raise RuntimeError("vLLM did not become healthy within 15 minutes")

    started = time.monotonic()
    eval_env = dict(env)
    eval_env["VIRTUAL_ENV"] = str(repo_dir / ".venv")
    eval_env["PATH"] = f"{repo_dir / '.venv' / 'bin'}:{eval_env['PATH']}"
    run(
        [
            str(repo_dir / ".venv" / "bin" / "eval"),
            "@",
            str(WORK / "eval.toml"),
            "--no-monitors.prime",
            "--no-monitors.file.compress",
        ],
        cwd=repo_dir,
        env=eval_env,
    )
    eval_seconds = round(time.monotonic() - started, 1)
finally:
    vllm_proc.terminate()
    try:
        vllm_proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        vllm_proc.kill()
    vllm_log.close()

summary_files = sorted(
    str(p.relative_to(OUT))
    for p in OUT.rglob("*")
    if p.is_file() and (p.suffix in (".json", ".jsonl") or p.name.endswith(".jsonl.zst"))
)
if not summary_files:
    raise RuntimeError(f"prime-rl eval finished but wrote zero JSON/JSONL result files under {OUT}")

# Extract normalized rollout list directly inside the prime-rl venv (handles zst if any chunk compressed)
extract_script = r"""
import json, math
from pathlib import Path
out = Path("/content/uf_eval/outputs")
rows = []
def handle_rec(rec):
    task = rec.get("task") or {}
    tdata = task.get("data") or {}
    dc = str(task.get("key") or tdata.get("id") or task.get("id") or "unknown")
    traces = rec.get("traces") or []
    for tr in traces:
        tt = tr.get("task") or task
        td = tt.get("data") or tdata
        cid = str(tt.get("key") or td.get("id") or tt.get("id") or dc)
        rew = float(tr.get("reward", 0.0) or 0.0)
        reply = tr.get("last_reply")
        parts, cmds, lps = [], [], []
        for m in tr.get("messages") or []:
            if isinstance(m, dict) and isinstance(m.get("content"), str):
                parts.append(m["content"])
                if reply is None and m.get("role") == "assistant":
                    reply = m["content"]
        for node in tr.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            for k in ("completion", "prompt", "text", "content"):
                if isinstance(node.get(k), str) and node[k]:
                    parts.append(node[k])
            for tc in node.get("tool_calls") or []:
                if isinstance(tc, dict):
                    c = f"{tc.get('function_name') or tc.get('name') or ''}: {json.dumps(tc.get('arguments'), default=str)}"
                    cmds.append(c)
                    parts.append(c)
            lp = node.get("logprobs")
            if isinstance(lp, list):
                for item in lp:
                    if isinstance(item, (int, float)) and math.isfinite(item):
                        lps.append(float(item))
                    elif isinstance(item, dict) and isinstance(item.get("logprob"), (int, float)):
                        lps.append(float(item["logprob"]))
        if reply is not None:
            parts.append(str(reply))
        conf = max(0.0, min(1.0, math.exp(max(-30.0, min(0.0, sum(lps)/len(lps)))))) if lps else None
        rows.append({
            "case_id": cid,
            "reward": rew,
            "solved": rew >= 1.0,
            "ok": bool(tr.get("ok", rec.get("ok", True))),
            "reply": str(reply or ""),
            "full_trace": "\n".join(parts),
            "commands": cmds,
            "confidence": conf,
        })

for p in sorted(out.rglob("*.jsonl")):
    if p.name == "metrics.jsonl":
        continue
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if isinstance(rec, dict) and "traces" in rec:
            handle_rec(rec)

Path("/content/uf_eval/rollouts_summary.json").write_text(json.dumps(rows, indent=2) + "\n")
print("EXTRACTED_ROLLOUTS", len(rows), flush=True)
"""
run([str(repo_dir / ".venv" / "bin" / "python"), "-c", extract_script], cwd=repo_dir, env=env)

remote_meta = {
    "gpu": {"name": gpu_name, "memory_gib": round(int(gpu_mem_mib) / 1024, 1), "driver": driver},
    "eval_seconds": eval_seconds,
    "model": model,
    "prime_rl": {"release": meta["prime_rl_release"], "commit": prime_ref},
    "result_files": summary_files,
}
(WORK / "remote_eval.json").write_text(json.dumps(remote_meta, indent=2) + "\n")

bundle = WORK / "eval_out.tar.gz"
with tarfile.open(bundle, "w:gz") as tar:
    tar.add(WORK / "remote_eval.json", arcname="remote_eval.json")
    if (WORK / "rollouts_summary.json").is_file():
        tar.add(WORK / "rollouts_summary.json", arcname="rollouts_summary.json")
    if OUT.exists():
        tar.add(OUT, arcname="prime_rl_outputs")
print("DONE:", bundle, flush=True)
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--eval-toml", type=Path)
    parser.add_argument("--package")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--run-name")
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES, required=True)
    parser.add_argument("--pass-bar", type=float, default=0.5)
    parser.add_argument("--calibrate-brier", action="store_true")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-eval-stage")
    stage.mkdir(parents=True, exist_ok=True)
    try:
        if args.eval_toml:
            body = _strip_output_dir(args.eval_toml.read_text())
        elif args.package:
            run_name = args.run_name or f"{args.package}-eval"
            body = build_eval_toml(
                package=args.package,
                model=args.model,
                repeats=args.repeats,
                run_name=run_name,
                calibrate_brier=args.calibrate_brier,
            )
        else:
            raise ColabError("Provide either --eval-toml or --package")
        toml_text = 'output_dir = "/content/uf_eval/outputs"\n' + body
        (stage / "eval.toml").write_text(toml_text)
        meta = {
            "model": args.model,
            "wheel": args.wheel.name,
            "prime_rl_release": PRIME_RL_RELEASE,
            "prime_rl_commit": PRIME_RL_COMMIT,
        }
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        (stage / "run.py").write_text(REMOTE_EVAL_DRIVER)

        bundle = Path("eval_out.tar.gz")
        with ColabSession(args.gpu, prefix="uf-eval") as sess:
            sess.exec_python('from pathlib import Path; Path("/content/uf_eval").mkdir(parents=True, exist_ok=True)')
            sess.upload(stage / "meta.json", "/content/uf_eval/meta.json")
            sess.upload(stage / "eval.toml", "/content/uf_eval/eval.toml")
            sess.upload(args.wheel, f"/content/uf_eval/{args.wheel.name}")
            sess.run_driver(stage / "run.py", "/content/uf_eval")
            sess.download("/content/uf_eval/eval_out.tar.gz", bundle)
        colab_stats = sess.telemetry()

        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ColabError(f"Refused unsafe archive path: {member.name}")
            tar.extractall(path=".", filter="data")

        remote = json.loads(Path("remote_eval.json").read_text())
        if not remote.get("result_files"):
            raise ColabError("prime-rl eval returned zero result files")

        outputs_dir = Path("prime_rl_outputs")
        rollouts = parse_rollouts_from_outputs(
            outputs_dir,
            rollouts_summary_path=Path("rollouts_summary.json"),
        )
        summary = build_eval_summary(
            rollouts,
            pass_bar=args.pass_bar,
            calibrate_brier=args.calibrate_brier,
        )
        autofa = screen_rollouts_with_autofa(rollouts, outputs_dir=outputs_dir)
    except ColabError as error:
        print(error, file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    report = {
        "backend": "colab",
        "prime_rl": remote["prime_rl"],
        "model": args.model,
        "gpu": remote["gpu"],
        "colab": colab_stats,
        "seconds": {"eval": remote["eval_seconds"], "total": round(time.monotonic() - started, 1)},
        "outputs": "prime_rl_outputs",
        "result_files": remote.get("result_files", []),
        "summary": summary,
        "autofa": {
            "schema": autofa["schema"],
            "clean": autofa["clean"],
            "flagged_count": autofa["flagged_count"],
            "rollouts_checked": autofa["rollouts_checked"],
            "rules": autofa["rules"],
            "digest": autofa["digest"],
        },
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

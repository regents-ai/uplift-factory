"""Runs prime-rl v0.11.0 full evaluation on an ephemeral Google Colab NVIDIA GPU
against a co-located vLLM server serving the requested open-weight model.

    python run_prime_rl_eval.py (--eval-toml FILE | --package NAME) --wheel FILE
        --model HF_REPO --gpu L4|G4|A100|H100 --report FILE
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
import time
from pathlib import Path

from session import VALID_GPU_CHOICES, ColabError, ColabSession

PRIME_RL_RELEASE = "v0.11.0"
PRIME_RL_COMMIT = "4cec52773becb94f8717e34be5ad0d61de53b762"

REMOTE_EVAL_DRIVER = r'''
import json, os, shutil, subprocess, sys, tarfile, time, urllib.request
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

# Sync base prime-rl (frozen, no trainer CUDA compilation) for `uv run eval`,
# and install prebuilt vLLM in an isolated venv to serve the open-weight model quickly.
run(["uv", "sync", "--frozen", "--no-dev", "--package", "prime-rl"], cwd=repo_dir, env=env)
run(["uv", "pip", "install", "--python", str(repo_dir / ".venv" / "bin" / "python"), "--no-deps", str(WORK / meta["wheel"])], cwd=repo_dir, env=env)

vllm_venv = WORK / "vllm-venv"
if not vllm_venv.exists():
    run(["uv", "venv", str(vllm_venv), "--python", "3.12"], env=env)
    run(["uv", "pip", "install", "--python", str(vllm_venv / "bin" / "python"), "vllm"], env=env)

vllm_log = (WORK / "vllm.log").open("w")
vllm_proc = subprocess.Popen(
    [
        str(vllm_venv / "bin" / "vllm"), "serve", model,
        "--host", "127.0.0.1", "--port", "8000", "--api-key", "local-vllm",
        "--max-model-len", "8192",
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
        [str(repo_dir / ".venv" / "bin" / "eval"), "@", str(WORK / "eval.toml"), "--no-monitors.prime"],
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

summary_files = sorted(str(p.relative_to(OUT)) for p in OUT.rglob("*.json"))
if not summary_files:
    raise RuntimeError(f"prime-rl eval finished but wrote zero JSON result files under {OUT}")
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
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-eval-stage")
    stage.mkdir(parents=True, exist_ok=True)
    try:
        if args.eval_toml:
            body = args.eval_toml.read_text()
        elif args.package:
            run_name = args.run_name or f"{args.package}-eval"
            body = (
                f'model = "{args.model}"\n'
                f"group_size = {args.repeats}\n"
                f"dashboard = false\n"
                f'\n[client]\nbase_url = "http://127.0.0.1:8000/v1"\napi_key_var = "VLLM_API_KEY"\n'
                f"\n[sampling]\nmax_tokens = 4096\ntemperature = 1.0\ntop_p = 0.95\n"
                f'\n[[source]]\nname = "{args.package}"\n'
                f'\n[source.env.taskset]\nid = "{args.package}"\n'
                f"\n[source.env.agent]\nmax_turns = 1\nnetwork_notice = false\n"
                f'\n[source.env.agent.harness]\nid = "null"\n'
                f'\n[source.env.agent.runtime]\ntype = "subprocess"\n'
                f'\n[run]\nname = "{run_name}"\n'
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
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

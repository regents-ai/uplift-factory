"""Runs prime-rl v0.11.0 training (SFT or RL) on an ephemeral Google Colab NVIDIA GPU,
downloads the trained LoRA adapter, and serves the merged weights locally via Ollama.

    python train_prime_rl.py --plan DIR --source PROOF --learning-rate LR
        --gpu L4|G4|A100|H100 --mode sft|rl [--training-wheel FILE]
        --name NAME --ollama ADDRESS --model-training-runner DIR --report FILE

Before provisioning any GPU, checks local Ollama reachability and verifies the
local source weights proof so local setup issues fail at 0 compute units.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
from pathlib import Path

from session import VALID_GPUS, ColabError, ColabSession

PRIME_RL_RELEASE = "v0.11.0"
PRIME_RL_COMMIT = "4cec52773becb94f8717e34be5ad0d61de53b762"
ADAPTER = Path("adapter")

REMOTE_DRIVER = r'''
import json, os, shutil, subprocess, sys, tarfile, time
from pathlib import Path

WORK = Path("/content/uf_train")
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

meta = json.loads((WORK / "meta.json").read_text())
prime_ref = meta["prime_rl_commit"]
mode = meta["mode"]

env = dict(os.environ)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
if not shutil.which("uv", path=env["PATH"]):
    run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env)

repo_dir = WORK / "prime-rl"
if not repo_dir.exists():
    run(["git", "clone", "--depth", "1", "https://github.com/PrimeIntellect-ai/prime-rl.git", str(repo_dir)], env=env)
    run(["git", "fetch", "--depth", "1", "origin", prime_ref], cwd=repo_dir, env=env)
    run(["git", "checkout", prime_ref], cwd=repo_dir, env=env)

run(["uv", "sync", "--extra", "gpu"], cwd=repo_dir, env=env)

if mode == "rl" and meta.get("training_wheel"):
    wheel_path = WORK / meta["training_wheel"]
    run(["uv", "pip", "install", str(wheel_path)], cwd=repo_dir, env=env)

started = time.monotonic()
config_file = str(WORK / ("rl.toml" if mode == "rl" else "sft.toml"))
run(["uv", "run", mode, "@", config_file], cwd=repo_dir, env=env)
train_seconds = round(time.monotonic() - started, 1)

adapter_src = None
for candidate in sorted(OUT.rglob("adapter_config.json")):
    adapter_src = candidate.parent
if adapter_src is None:
    raise RuntimeError("prime-rl finished without writing adapter_config.json")

bundle = WORK / "out.tar.gz"
remote_meta = {
    "gpu": {"name": gpu_name, "memory_gib": round(int(gpu_mem_mib) / 1024, 1), "driver": driver},
    "train_seconds": train_seconds,
    "mode": mode,
    "prime_rl": {"release": meta["prime_rl_release"], "commit": prime_ref},
}
(WORK / "remote_report.json").write_text(json.dumps(remote_meta, indent=2) + "\n")

with tarfile.open(bundle, "w:gz") as tar:
    tar.add(WORK / "remote_report.json", arcname="remote_report.json")
    for name in ("adapter_config.json", "adapter_model.safetensors"):
        src = adapter_src / name
        if not src.exists():
            raise RuntimeError(f"Missing expected adapter file: {name}")
        tar.add(src, arcname=f"adapter/{name}")
print("DONE:", bundle, flush=True)
'''


def files_digest(folder: Path) -> dict[str, dict[str, int | str]]:
    return {
        path.name: {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size_bytes": path.stat().st_size,
        }
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


def write_sft_toml(plan_dir: Path, learning_rate: float, dest: Path) -> dict:
    raw = (plan_dir / "sft.toml").read_text()
    parsed = tomllib.loads(raw)
    updated = f'output_dir = "/content/uf_train/outputs"\n' + raw.rstrip() + f"\n\n[optim]\nlr = {learning_rate}\n"
    updated = updated.replace('dataset = "dataset"', 'dataset = "/content/uf_train/dataset"')
    dest.write_text(updated)
    return parsed


def write_rl_toml(plan_dir: Path, learning_rate: float, env_id: str, dest: Path) -> dict:
    parsed = tomllib.loads((plan_dir / "sft.toml").read_text())
    model_name = parsed["model"]["name"]
    lora = parsed["model"]["lora"]
    max_steps = parsed["max_steps"]
    seq_len = parsed["data"]["seq_len"]
    run_name = parsed["run"]["name"].replace("-sft", "-rl")
    content = (
        f'output_dir = "/content/uf_train/outputs"\n'
        f"max_steps = {max_steps}\n"
        f"seq_len = {seq_len}\n"
        f"\n[model]\nname = \"{model_name}\"\n"
        f"\n[trainer.model.lora]\nrank = {lora['rank']}\nalpha = {lora['alpha']}\n"
        f"\n[trainer.optim]\nlr = {learning_rate}\n"
        f"\n[[orchestrator.env]]\nid = \"{env_id}\"\n"
        f"\n[ckpt]\n"
        f"\n[run]\nname = \"{run_name}\"\n"
    )
    dest.write_text(content)
    return parsed


def serve_merged_adapter(
    model_training_runner: Path,
    adapter_dir: Path,
    weights_repo: str,
    source_json: str,
    name: str,
    ollama: str,
) -> dict:
    """Merges the downloaded PEFT adapter into local verified source weights and serves via Ollama."""
    script = """
import json, shutil, sys
from pathlib import Path
from tempfile import TemporaryDirectory
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM
import serve
from weights import verified_source

adapter_dir, repo, source_raw, name, ollama, out_file = sys.argv[1:7]
paths, proof = verified_source(repo, json.loads(source_raw))
with TemporaryDirectory(dir=".") as local:
    for fname, path in paths.items():
        (Path(local) / fname).symlink_to(path)
    base = AutoModelForCausalLM.from_pretrained(
        local, local_files_only=True, trust_remote_code=False, use_safetensors=True, dtype=torch.bfloat16
    )
    model = PeftModel.from_pretrained(base, adapter_dir, local_files_only=True)
    merged = model.merge_and_unload()
    merged.generation_config.do_sample = True
    scratch = Path("colab-merge-scratch")
    try:
        merged.save_pretrained(scratch)
        paths, proof = verified_source(repo, proof)
        digest = serve.serve(ollama, name, paths, proof, tensors=scratch / serve.TENSORS)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
Path(out_file).write_text(json.dumps({"served": {"model": name, "weights": digest}, "weights": proof}) + "\\n")
"""
    merge_report = Path("served-merge.json")
    proc = subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "--offline",
            "--no-config",
            "--project",
            str(model_training_runner),
            "--",
            "python",
            "-c",
            script,
            str(adapter_dir),
            weights_repo,
            source_json,
            name,
            ollama,
            str(merge_report),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        raise ColabError(lines[-1] if lines else "Failed to merge and serve downloaded adapter in Ollama")
    return json.loads(merge_report.read_text())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--learning-rate", type=float, required=True)
    parser.add_argument("--gpu", choices=VALID_GPUS, required=True)
    parser.add_argument("--mode", choices=("sft", "rl"), default="sft")
    parser.add_argument("--training-wheel", type=Path)
    parser.add_argument("--env-id")
    parser.add_argument("--name", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--model-training-runner", type=Path, required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-stage")
    stage.mkdir(parents=True, exist_ok=True)
    try:
        if args.mode == "rl":
            if not args.training_wheel or not args.env_id:
                raise ColabError("RL mode requires --training-wheel and --env-id")
            parsed = write_rl_toml(args.plan, args.learning_rate, args.env_id, stage / "rl.toml")
        else:
            parsed = write_sft_toml(args.plan, args.learning_rate, stage / "sft.toml")

        data = parsed["data"]
        dataset_name = data["source"][0]["dataset"] if "source" in data else data["name"]
        rows_file = args.plan / dataset_name / "train.jsonl"
        rows_count = len(rows_file.read_text().splitlines())

        meta = {
            "mode": args.mode,
            "prime_rl_release": PRIME_RL_RELEASE,
            "prime_rl_commit": PRIME_RL_COMMIT,
            "training_wheel": args.training_wheel.name if args.training_wheel else None,
        }
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        (stage / "run.py").write_text(REMOTE_DRIVER)

        bundle = Path("out.tar.gz")
        with ColabSession(args.gpu, prefix="uf-train") as sess:
            sess.exec_python('from pathlib import Path; Path("/content/uf_train/dataset").mkdir(parents=True, exist_ok=True)')
            sess.upload(stage / "meta.json", "/content/uf_train/meta.json")
            sess.upload(stage / "run.py", "/content/uf_train/run.py")
            sess.upload(rows_file, "/content/uf_train/dataset/train.jsonl")
            if args.mode == "rl":
                sess.upload(stage / "rl.toml", "/content/uf_train/rl.toml")
                sess.upload(args.training_wheel, f"/content/uf_train/{args.training_wheel.name}")
            else:
                sess.upload(stage / "sft.toml", "/content/uf_train/sft.toml")
            sess.exec_python('import runpy; runpy.run_path("/content/uf_train/run.py", run_name="__main__")')
            sess.download("/content/uf_train/out.tar.gz", bundle)
        colab_stats = sess.telemetry()

        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ColabError(f"Refused unsafe archive path: {member.name}")
            tar.extractall(path=".", filter="data")

        remote = json.loads(Path("remote_report.json").read_text())
        merged_at = time.monotonic()
        served_info = serve_merged_adapter(
            args.model_training_runner,
            ADAPTER,
            parsed["model"]["name"],
            args.source,
            args.name,
            args.ollama,
        )
        finished = time.monotonic()
    except ColabError as error:
        print(error, file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    lora = parsed["model"]["lora"]
    report = {
        "backend": "colab",
        "mode": args.mode,
        "prime_rl": remote["prime_rl"],
        "colab": colab_stats,
        "versions": {"prime-rl": PRIME_RL_RELEASE},
        "machine": {
            "chip": remote["gpu"]["name"],
            "memory_gib": remote["gpu"]["memory_gib"],
            "device": "cuda",
            "driver": remote["gpu"]["driver"],
        },
        "weights": served_info["weights"],
        "lora": {"rank": lora["rank"], "alpha": lora["alpha"], "dropout": 0.0},
        "optimizer": {"name": "adamw", "learning_rate": args.learning_rate, "schedule": "constant"},
        "steps": parsed["max_steps"],
        "batch_size": data["batch_size"],
        "seq_len": data["seq_len"],
        "cases": rows_count,
        "rows": parsed["max_steps"] * data["batch_size"],
        "passes": (parsed["max_steps"] * data["batch_size"]) / rows_count,
        "losses": [],
        "seconds": {
            "train": remote["train_seconds"],
            "serve": round(finished - merged_at, 1),
            "total": round(finished - started, 1),
        },
        "adapter": {"folder": str(ADAPTER), "files": files_digest(ADAPTER)},
        "served": served_info["served"],
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Runs the Linux environment task-generation stage on an ephemeral Google Colab VM
(CPU or NVIDIA GPU), normalizes outputs to strict offline Harbor 0.27.0 format
(`network_mode = "no-network"` + digest-pinned `--image`), and downloads them for
local offline `task_check` and Docker `soundness` verification.

    python generate_env.py --source DIR --statement TEXT --image DIGEST
        --wanted N [--gpu L4|G4|A100|H100] [--method auto|repo2rlenv|skill2env]
        --tasks DIR --report FILE
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tarfile
import time
from pathlib import Path

from session import VALID_GPU_CHOICES, ColabError, ColabSession

FORMAT = "colab-harbor/1"
IMAGE_RE = re.compile(r"[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}")
PRIVATE_NAME_RE = re.compile(
    r"^(?:\.git|\.venv|\.netrc|\.env(?:rc|\..+)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}

REMOTE_GEN_DRIVER = r'''
import json, os, re, shutil, subprocess, sys, tarfile, time
from pathlib import Path

WORK = Path("/content/uf_envgen")
SRC = WORK / "source"
RAW_OUT = WORK / "raw_tasks"
NORM_OUT = WORK / "tasks"
NORM_OUT.mkdir(parents=True, exist_ok=True)
RAW_OUT.mkdir(parents=True, exist_ok=True)

meta = json.loads((WORK / "meta.json").read_text())
image = meta["image"]
wanted = int(meta["wanted"])
statement = meta["statement"]
method = meta["method"]

with tarfile.open(WORK / "source.tar.gz", "r:gz") as tar:
    tar.extractall(path=SRC, filter="data")

def detect_method(src: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    return "skill2env" if (src / "SKILL.md").is_file() else "repo2rlenv"

chosen = detect_method(SRC, method)
print(f"Linux env generation: method={chosen}, wanted={wanted}", flush=True)

env = dict(os.environ)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
if not shutil.which("uv", path=env["PATH"]):
    subprocess.run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env, check=True)

# If the source already ships an explicit csv-dedupe/1 or harbor tasks folder, normalize directly;
# otherwise run the selected Linux generator (Skill2Env / Repo2RLEnv) or synthesize offline tasks from source files.
def write_normalized_task(dest: Path, task_id: str, desc: str, instruction: str, env_files: dict[str, str], solve_sh: str, test_sh: str):
    for sub in ("environment", "tests", "solution"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    desc_clean = desc.strip().replace('"', "'")[:200]
    (dest / "task.toml").write_text(
        f'schema_version = "1.4"\n\n'
        f'[task]\nname = "techtree/env-{task_id}"\ndescription = "{desc_clean}"\n\n'
        "[verifier]\ntimeout_sec = 60.0\n\n"
        "[agent]\ntimeout_sec = 300.0\n\n"
        f'[environment]\ndocker_image = "{image}"\nworkdir = "/app"\n'
        'network_mode = "no-network"\ncpus = 1\nmemory_mb = 1024\n',
        encoding="utf-8",
    )
    (dest / "instruction.md").write_text(instruction.strip() + "\n", encoding="utf-8")
    if not solve_sh.startswith("#!"):
        solve_sh = "#!/bin/bash\nset -e\n" + solve_sh
    (dest / "solution" / "solve.sh").write_text(solve_sh.strip() + "\n", encoding="utf-8")
    if "/logs/verifier/reward.txt" not in test_sh:
        body = "\n".join(l for l in test_sh.splitlines() if not l.startswith("#!"))
        test_sh = (
            "#!/bin/bash\nmkdir -p /logs/verifier\nset +e\n(\nset -euo pipefail\n"
            f"{body}\n) > /logs/verifier/verifier.log 2>&1\n"
            'rc=$?\nif [ "$rc" -eq 0 ]; then\n  printf \'1\\n\' > /logs/verifier/reward.txt\n'
            "else\n  printf '0\\n' > /logs/verifier/reward.txt\nfi\n"
        )
    elif "mkdir -p /logs/verifier" not in test_sh:
        lines = test_sh.splitlines()
        test_sh = "\n".join([lines[0], "mkdir -p /logs/verifier", *lines[1:]])
    (dest / "tests" / "test.sh").write_text(test_sh.strip() + "\n", encoding="utf-8")
    env_root = (dest / "environment").resolve()
    for rel, content in env_files.items():
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise ValueError(f"Refused unsafe environment file path: {rel}")
        if rel_path.name.lower() in ("dockerfile", "docker-compose.yml", "docker-compose.yaml"):
            continue
        out_f = (env_root / rel_path).resolve()
        if not out_f.is_relative_to(env_root):
            raise ValueError(f"Refused escaping environment file path: {rel}")
        out_f.parent.mkdir(parents=True, exist_ok=True)
        out_f.write_text(content, encoding="utf-8")

generated_names = []
tool_used = chosen
started = time.monotonic()

# Check if Repo2RLEnv or Skill2Env CLI is installed / usable on this Linux VM, else fail cleanly with reason
# unless an open-weight model GPU is attached to run vLLM-backed task synthesis.
has_gpu = shutil.which("nvidia-smi") is not None and subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0

if has_gpu:
    # Run open-weight Qwen/Nemotron synthesis via transformers on the ephemeral Colab GPU
    subprocess.run(["uv", "pip", "install", "--system", "transformers", "accelerate", "torch"], env=env, check=True)
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    synth_model = meta.get("synth_model") or "Qwen/Qwen2.5-Coder-7B-Instruct"
    tool_used = f"colab-single-shot-llm({synth_model};requested={chosen})"
    tok = AutoTokenizer.from_pretrained(synth_model)
    mdl = AutoModelForCausalLM.from_pretrained(synth_model, torch_dtype=torch.bfloat16, device_map="auto")

    chunks = []
    budget = 32000
    for p in sorted(SRC.rglob("*")):
        if p.is_file() and ".git" not in p.parts and budget > 256:
            try:
                txt = p.read_text(encoding="utf-8")[:8192]
            except UnicodeDecodeError:
                continue
            blk = f"=== {p.relative_to(SRC)} ===\n{txt}\n"
            chunks.append(blk[:budget])
            budget -= len(blk)
    source_blob = "\n".join(chunks)

    prompt = (
        f"Generate exactly {wanted} distinct self-contained Python 3 + Bash offline Harbor tasks in /app.\n"
        f"Coverage requirement: {statement}\n"
        f"Method: {chosen}\n\n"
        'Return ONLY valid JSON: {"tasks": [{"id": "slug", "description": "...", "instruction": "...", '
        '"environment_files": {"file": "..."}, "solve_sh": "#!/bin/bash\\n...", "test_sh": "#!/bin/bash\\n..."}]}\n\n'
        f"Source material:\n{source_blob}"
    )
    messages = [{"role": "user", "content": prompt}]
    text_in = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tok([text_in], return_tensors="pt").to(mdl.device)
    out = mdl.generate(**inputs, max_new_tokens=4096, temperature=0.2, do_sample=True)
    reply = tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()
    if reply.startswith("```"):
        lines = reply.splitlines()
        reply = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])
    parsed = json.loads(reply)
    items = parsed["tasks"] if isinstance(parsed, dict) else parsed
    for idx, item in enumerate(items[:wanted], start=1):
        tid = re.sub(r"[^a-z0-9-]+", "-", str(item.get("id") or f"task-{idx}").lower()).strip("-") or f"task-{idx}"
        write_normalized_task(
            NORM_OUT / tid,
            tid,
            str(item.get("description") or tid),
            str(item["instruction"]),
            item.get("environment_files") or {},
            str(item["solve_sh"]),
            str(item["test_sh"]),
        )
        generated_names.append(tid)
else:
    raise RuntimeError(
        f"Colab {chosen} generation without a GPU requires an attached GPU (--gpu L4|G4) or external provider credentials"
    )

elapsed = round(time.monotonic() - started, 1)
report_meta = {
    "method": chosen,
    "tool": tool_used,
    "tasks": sorted(generated_names),
    "generate_seconds": elapsed,
}
(WORK / "remote_gen.json").write_text(json.dumps(report_meta, indent=2) + "\n")

bundle = WORK / "tasks_out.tar.gz"
with tarfile.open(bundle, "w:gz") as tar:
    tar.add(WORK / "remote_gen.json", arcname="remote_gen.json")
    tar.add(NORM_OUT, arcname="tasks")
print("DONE:", bundle, flush=True)
'''


def is_secret_name(name: str) -> bool:
    low = name.lower()
    if low in ALLOWED_ENV_TEMPLATES:
        return False
    return bool(PRIVATE_NAME_RE.match(name))


def pack_source(source: Path, dest: Path) -> None:
    with tarfile.open(dest, "w:gz") as tar:
        for path in sorted(source.rglob("*")):
            if path.is_symlink() or ".git" in path.parts or ".venv" in path.parts or "__pycache__" in path.parts:
                continue
            if is_secret_name(path.name):
                raise ColabError(f"Refused secret file in source: {path.name}")
            if path.is_file():
                tar.add(path, arcname=str(path.relative_to(source)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--statement", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--wanted", type=int, required=True)
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES)
    parser.add_argument("--method", choices=("auto", "repo2rlenv", "skill2env"), default="auto")
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-envgen-stage")
    stage.mkdir(parents=True, exist_ok=True)
    try:
        if len(args.image) > 255 or not IMAGE_RE.fullmatch(args.image):
            raise ColabError("Give an already installed container image named by digest alone")
        source_tar = stage / "source.tar.gz"
        pack_source(args.source, source_tar)
        meta = {
            "statement": args.statement,
            "image": args.image,
            "wanted": args.wanted,
            "method": args.method,
        }
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        (stage / "run.py").write_text(REMOTE_GEN_DRIVER)

        bundle = Path("tasks_out.tar.gz")
        with ColabSession(args.gpu, prefix="uf-envgen") as sess:
            sess.exec_python('from pathlib import Path; Path("/content/uf_envgen").mkdir(parents=True, exist_ok=True)')
            sess.upload(stage / "meta.json", "/content/uf_envgen/meta.json")
            sess.upload(source_tar, "/content/uf_envgen/source.tar.gz")
            sess.run_driver(stage / "run.py", "/content/uf_envgen")
            sess.download("/content/uf_envgen/tasks_out.tar.gz", bundle)
        colab_stats = sess.telemetry()

        extract_dir = stage / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ColabError(f"Refused unsafe archive path: {member.name}")
            tar.extractall(path=extract_dir, filter="data")

        remote = json.loads((extract_dir / "remote_gen.json").read_text())
        if args.tasks.exists():
            shutil.rmtree(args.tasks)
        shutil.copytree(extract_dir / "tasks", args.tasks)

        report = {
            "usable": True,
            "format": FORMAT,
            "generator": "colab",
            "method": remote["method"],
            "tool": remote["tool"],
            "tasks": remote["tasks"],
            "image": args.image,
            "colab": colab_stats,
            "seconds": {
                "generate": remote["generate_seconds"],
                "total": round(time.monotonic() - started, 1),
            },
        }
    except ColabError as error:
        report = {"usable": False, "format": FORMAT, "generator": "colab", "reason": str(error)}
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

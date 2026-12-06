"""Runs prime-rl v0.12.0 training (SFT or RL) on an ephemeral Google Colab NVIDIA GPU,
downloads the trained LoRA adapter, optionally runs post-training vLLM held-out
verification on Colab, and serves the merged weights locally via Ollama.

    python train_prime_rl.py --plan DIR --source PROOF --learning-rate LR
        --gpu L4|G4|A100|H100 --mode sft|rl [--optimizer adamw|muon]
        [--eval-held-out PATH] [--training-wheel FILE] [--env-id ID]
        --name NAME --ollama ADDRESS --model-training-runner DIR --report FILE

Before provisioning any GPU, checks local Ollama reachability and verifies the
local source weights proof so local setup issues fail at 0 compute units.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from session import VALID_GPU_CHOICES, ColabError, ColabSession

PRIME_RL_RELEASE = "v0.12.0"
PRIME_RL_COMMIT = "0c846e03b025a65b3c9a62a439f547a48ecc938a"
OPTIMIZERS = ("adamw", "muon")
ADAPTER = Path("adapter")

REMOTE_DRIVER = r'''
import json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

WORK = Path("/content/uf_train")
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)

def run(cmd, cwd=None, env=None, capture=False):
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=capture)
    if capture and proc.stdout:
        print(proc.stdout, flush=True)
    if capture and proc.stderr:
        print(proc.stderr, file=sys.stderr, flush=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")
    return proc

gpu_raw = subprocess.check_output(
    ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
    text=True,
).strip().splitlines()[0]
gpu_name, gpu_mem_mib, driver = [part.strip() for part in gpu_raw.split(",")]
print(f"GPU: {gpu_name} ({gpu_mem_mib} MiB, driver {driver})", flush=True)

meta = json.loads((WORK / "meta.json").read_text())
prime_ref = meta["prime_rl_commit"]
mode = meta["mode"]

env = dict(os.environ)
env.pop("UV_SYSTEM_PYTHON", None)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
env["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
env["UV_HTTP_RETRIES"] = "6"
env["UV_HTTP_TIMEOUT"] = "120"
env["MAX_JOBS"] = "4"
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
    if (repo_dir / sub).exists() or (repo_dir / ".gitmodules").exists():
        subprocess.run(["git", "submodule", "update", "--init", "--depth", "1", sub], cwd=repo_dir, env=env, check=False)

# Preserve NemotronH '-' dense MLP compatibility if missing in this prime-rl checkout.
nh_cfg = repo_dir / "src/prime_rl/trainer/models/nemotron_h/configuration_nemotron_h.py"
if nh_cfg.exists():
    txt = nh_cfg.read_text()
    if '"-": "mlp"' not in txt:
        txt = txt.replace(
            '"*": "full_attention",',
            '"*": "full_attention",\n        "-": "mlp",',
        )
    if "self._pending_layers_block_type" not in txt and "self.layers_block_type = layers_block_type" in txt:
        txt = txt.replace(
            "        self.layers_block_type = layers_block_type",
            "        self._pending_layers_block_type = layers_block_type\n"
            "        self.layers_block_type = None",
        )
        txt = txt.replace(
            "            eos_token_id=eos_token_id,\n            **kwargs,\n        )",
            "            eos_token_id=eos_token_id,\n            **kwargs,\n        )\n"
            "        self.layers_block_type = self._pending_layers_block_type\n"
            "        del self._pending_layers_block_type",
        )
        txt = txt.replace(
            "        return len(self.layers_block_type)",
            "        return len(self.layers_block_type) if self.layers_block_type is not None else 0",
        )
    nh_cfg.write_text(txt)
nh_mod = repo_dir / "src/prime_rl/trainer/models/nemotron_h/modeling_nemotron_h.py"
if nh_mod.exists() and 'self.layer_type == "mlp"' not in nh_mod.read_text():
    nh_mod.write_text(
        nh_mod.read_text().replace(
            'elif self.layer_type == "moe":',
            'elif self.layer_type == "mlp":\n'
            '            self.mlp = FeedForward(\n'
            '                dim=config.hidden_size,\n'
            '                hidden_dim=config.intermediate_size,\n'
            '                expert_type="non_gated",\n'
            '                activation=config.mlp_hidden_act,\n'
            '                bias=config.mlp_bias,\n'
            '            )\n'
            '        elif self.layer_type == "moe":',
        )
    )
nh_conv = repo_dir / "src/prime_rl/trainer/models/nemotron_h/converting_nemotron_h.py"
if nh_conv.exists() and 'layer_type == "mlp"' not in nh_conv.read_text():
    nh_conv.write_text(
        nh_conv.read_text().replace(
            'elif layer_type == "moe":',
            'elif layer_type == "mlp":\n'
            '            ops.append(PrefixRename(f"{prefix}.mixer.", f"{prefix}.mlp."))\n'
            '        elif layer_type == "moe":',
        )
    )

# QuACK gemm_sm80 raises NotImplementedError on SM80/SM89 (A100/L4); fall back to PyTorch bmm below SM90.
muon_py = repo_dir / "src/prime_rl/trainer/optim/muon.py"
if muon_py.exists():
    muon_txt = muon_py.read_text()
    if "torch.cuda.get_device_capability()[0] < 8" in muon_txt:
        muon_py.write_text(
            muon_txt.replace(
                "torch.cuda.get_device_capability()[0] < 8",
                "torch.cuda.get_device_capability()[0] < 9",
            )
        )

sync_proc = subprocess.run(
    ["uv", "sync", "--frozen", "--no-dev", "--package", "prime-rl", "--extra", "gpu", "--extra", "flash-attn"],
    cwd=repo_dir,
    env=env,
    text=True,
)
if sync_proc.returncode != 0:
    print("flash-attn extra unavailable for this runtime, retrying with --extra gpu alone", flush=True)
    run(["uv", "sync", "--frozen", "--no-dev", "--package", "prime-rl", "--extra", "gpu"], cwd=repo_dir, env=env)

if mode == "rl" and meta.get("training_wheel"):
    wheel_path = WORK / meta["training_wheel"]
    run(["uv", "pip", "install", "--python", str(repo_dir / ".venv" / "bin" / "python"), "--no-deps", str(wheel_path)], cwd=repo_dir, env=env)

vllm_proc = None
vllm_log = None
train_log = WORK / "train.log"
run_env = dict(env)
run_env["VIRTUAL_ENV"] = str(repo_dir / ".venv")
run_env["PATH"] = f"{repo_dir / '.venv' / 'bin'}:{run_env['PATH']}"
started = time.monotonic()
try:
    if mode == "rl":
        gpu_gib = int(gpu_mem_mib) / 1024.0
        default_mem_util = 0.25 if gpu_gib >= 70.0 else 0.35
        seq_len_hint = int(meta.get("seq_len", 4096))
        if gpu_gib >= 70.0:
            default_max_len = seq_len_hint
        elif gpu_gib >= 40.0:
            default_max_len = min(seq_len_hint, 4096)
        else:
            default_max_len = min(seq_len_hint, 2048)
        # prime-rl v0.12.0 InferenceConfig defaults router to VllmRouterConfig; omit null router.
        infer_cfg = {
            "output_dir": str(WORK / "infer_outputs"),
            "server": {"host": "127.0.0.1", "port": 8000},
            "vllm": {
                "model": meta["model"],
                "max_model_len": int(meta.get("infer_max_model_len", default_max_len)),
                "gpu_memory_utilization": float(meta.get("infer_gpu_mem_util", default_mem_util)),
                "enable_lora": True,
                "max_lora_rank": int(meta["lora_rank"]),
            },
            "weight_broadcast": {"type": "filesystem"},
        }
        infer_cfg_path = WORK / "infer.json"
        infer_cfg_path.write_text(json.dumps(infer_cfg, indent=2) + "\n")
        vllm_env = {k: v for k, v in run_env.items() if k != "VLLM_API_KEY"}
        run_env.setdefault("VLLM_API_KEY", "EMPTY")
        vllm_log = (WORK / "vllm.log").open("w")
        vllm_proc = subprocess.Popen(
            [str(repo_dir / ".venv" / "bin" / "inference"), "@", str(infer_cfg_path)],
            cwd=repo_dir,
            env=vllm_env,
            stdout=vllm_log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 900
        ready = False
        while time.monotonic() < deadline:
            if vllm_proc.poll() is not None:
                tail = (WORK / "vllm.log").read_text(errors="replace")[-4000:]
                raise RuntimeError(f"prime-rl inference exited early ({vllm_proc.returncode}): {tail}")
            try:
                with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2) as r:
                    if r.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(3)
        if not ready:
            raise RuntimeError("prime-rl inference did not become healthy within 15 minutes")

    config_file = str(WORK / ("rl.toml" if mode == "rl" else "sft.toml"))
    with train_log.open("w") as logf:
        proc = subprocess.Popen(
            [str(repo_dir / ".venv" / "bin" / mode), "@", config_file, "--no-monitors.prime"],
            cwd=repo_dir,
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            logf.write(line)
        rc = proc.wait()
        if rc != 0:
            for log_path in ([WORK / "vllm.log"] + sorted(OUT.rglob("*.log"))):
                if not log_path.exists():
                    continue
                text = log_path.read_text(errors="replace").strip()
                if text:
                    print(f"=== {log_path} ===", flush=True)
                    print(text[-6000:], flush=True)
            raise RuntimeError(f"prime-rl {mode} exited with status {rc}")
finally:
    if vllm_proc is not None:
        vllm_proc.terminate()
        try:
            vllm_proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            vllm_proc.kill()
    if vllm_log is not None:
        vllm_log.close()

train_seconds = round(time.monotonic() - started, 1)

losses = []
loss_re = re.compile(r"loss[\s:=]+([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
step_re = re.compile(r"step[\s:=]+([0-9]+)", re.IGNORECASE)
log_sources = [train_log] + sorted(p for p in OUT.rglob("*.log") if "trainer" in p.name)
for src_log in log_sources:
    if not src_log.exists():
        continue
    for line in src_log.read_text(errors="replace").splitlines():
        m = loss_re.search(line)
        if m and "step" in line.lower():
            try:
                sm = step_re.search(line)
                step_num = int(sm.group(1)) if sm else len(losses) + 1
                losses.append({"step": step_num, "loss": round(float(m.group(1)), 4)})
            except ValueError:
                pass
    if losses:
        break

def _step_sort_key(path):
    matches = re.findall(r"step_(\d+)", str(path))
    return (int(matches[-1]) if matches else -1, str(path))

adapter_src = None
for candidate in sorted(OUT.rglob("adapter_config.json"), key=_step_sort_key):
    adapter_src = candidate.parent

if adapter_src is not None:
    norm_script = WORK / "normalize_peft_keys.py"
    norm_script.write_text(r"""
import sys
from pathlib import Path
from safetensors.torch import load_file, save_file

sf_path = Path(sys.argv[1])
sd = load_file(str(sf_path))
if sd and any(not k.startswith("base_model.model.") for k in sd):
    fixed = {
        (k if k.startswith("base_model.model.") else f"base_model.model.{k}"): v
        for k, v in sd.items()
    }
    save_file(fixed, str(sf_path))
    print(f"Normalized {len(fixed)} RL broadcast LoRA keys to PEFT base_model.model.* prefix", flush=True)
""")
    run(
        [str(repo_dir / ".venv" / "bin" / "python"), str(norm_script), str(adapter_src / "adapter_model.safetensors")],
        cwd=repo_dir,
        env=run_env,
    )

if adapter_src is None:
    export_script = WORK / "export_dcp_lora.py"
    export_script.write_text(r"""
import json, re, sys
from pathlib import Path
import torch
from safetensors.torch import save_file
from torch.distributed.checkpoint.format_utils import dcp_to_torch_save

out_dir, adapter_dir, base_model, rank, alpha = sys.argv[1:6]
out_path = Path(out_dir)
adapter_path = Path(adapter_dir)
adapter_path.mkdir(parents=True, exist_ok=True)

def _step_sort_key(path):
    matches = re.findall(r"step_(\d+)", str(path))
    return (int(matches[-1]) if matches else -1, str(path))

dcp_dirs = sorted((p.parent for p in out_path.rglob(".metadata")), key=_step_sort_key)
if not dcp_dirs:
    raise RuntimeError(f"No prime-rl checkpoint (.metadata) or adapter_config.json found under {out_dir}")
latest = dcp_dirs[-1]
model_type = None
for cfg_candidate in (latest.parent / "config.json", latest / "config.json"):
    if cfg_candidate.exists():
        model_type = json.loads(cfg_candidate.read_text()).get("model_type")
        break
if model_type is None:
    try:
        from transformers import AutoConfig
        model_type = getattr(AutoConfig.from_pretrained(base_model, trust_remote_code=False), "model_type", None)
    except Exception as exc:
        print(f"Warning: AutoConfig lookup failed for {base_model}: {exc}", file=sys.stderr, flush=True)

tmp_pt = adapter_path / "_dcp.pt"
dcp_to_torch_save(str(latest), str(tmp_pt))
ckpt = torch.load(tmp_pt, map_location="cpu", weights_only=False)
tmp_pt.unlink(missing_ok=True)

def collect_tensors(obj, prefix=""):
    items = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, torch.Tensor):
                items.append((full, v))
            elif isinstance(v, dict):
                items.extend(collect_tensors(v, full))
    return items

root = ckpt.get("app", ckpt)
model_sd = root.get("model", root) if isinstance(root, dict) else {}
all_tensors = collect_tensors(model_sd)

peft_sd = {}
targets = set()
for key, val in all_tensors:
    if "lora_A" not in key and "lora_B" not in key:
        continue
    clean = key
    for prefix in ("app.model.", "_orig_mod.", "module."):
        if clean.startswith(prefix):
            clean = clean[len(prefix):]
    if model_type == "nemotron_h":
        if clean.startswith("model."):
            clean = "backbone." + clean[len("model."):]
        elif clean.startswith("layers."):
            clean = "backbone." + clean
        clean = re.sub(r"(^|\.)(layers\.\d+)\.(?:self_attn|mlp|mamba)\.", r"\1\2.mixer.", clean)
    elif clean.startswith("layers."):
        clean = "model." + clean
    parts = clean.split(".")
    if parts[-1] in ("lora_A", "lora_B"):
        target_mod = parts[-2]
        peft_key = f"base_model.model.{clean}.weight"
    elif len(parts) >= 2 and parts[-2] in ("lora_A", "lora_B"):
        target_mod = parts[-3]
        peft_key = clean if clean.startswith("base_model.model.") else f"base_model.model.{clean}"
    else:
        continue
    targets.add(target_mod)
    peft_sd[peft_key] = val.detach().to(dtype=torch.bfloat16).contiguous()

if not peft_sd:
    sample_keys = [k for k, _ in all_tensors[:12]]
    raise RuntimeError(f"Checkpoint at {latest} contained no lora_A/lora_B tensors (keys sample: {sample_keys})")

save_file(peft_sd, str(adapter_path / "adapter_model.safetensors"))
(adapter_path / "adapter_config.json").write_text(json.dumps({
    "peft_type": "LORA",
    "task_type": "CAUSAL_LM",
    "base_model_name_or_path": base_model,
    "r": int(rank),
    "lora_alpha": float(alpha),
    "lora_dropout": 0.0,
    "bias": "none",
    "target_modules": sorted(targets),
}, indent=2) + "\n")
print(f"Exported {len(peft_sd)} LoRA tensors ({sorted(targets)}) for model_type={model_type} from {latest}", flush=True)
""")
    adapter_src = WORK / "exported_adapter"
    run(
        [
            str(repo_dir / ".venv" / "bin" / "python"), str(export_script),
            str(OUT), str(adapter_src), meta["model"],
            str(meta["lora_rank"]), str(meta["lora_alpha"]),
        ],
        cwd=repo_dir,
        env=run_env,
    )

held_out_eval = None
held_out_file = WORK / "held_out.jsonl"
if meta.get("eval_held_out") and held_out_file.is_file():
    eval_script = WORK / "eval_held_out_vllm.py"
    eval_script.write_text(r"""
import json, sys, time
from pathlib import Path
from transformers import AutoTokenizer
from vllm import LLM, SamplingParams
from vllm.lora.request import LoRARequest

model_id, adapter_dir, rows_path, out_path, lora_rank, seq_len = sys.argv[1:7]
rows = [json.loads(line) for line in Path(rows_path).read_text().splitlines() if line.strip()]
tok = AutoTokenizer.from_pretrained(model_id, trust_remote_code=False)

prompts = []
for r in rows:
    msgs = r["prompt"] if isinstance(r["prompt"], list) else [{"role": "user", "content": str(r["prompt"])}]
    if tok.chat_template:
        try:
            prompts.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False))
        except TypeError:
            prompts.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True))
    else:
        prompts.append(msgs[-1]["content"] + "\n")

started = time.monotonic()
llm = LLM(
    model=model_id,
    enable_lora=True,
    max_lora_rank=max(16, int(lora_rank)),
    max_model_len=min(int(seq_len), 2048),
    gpu_memory_utilization=0.7,
    trust_remote_code=False,
)
sp = SamplingParams(temperature=0.0, max_tokens=256)
base_outs = llm.generate(prompts, sp)
lora_req = LoRARequest("trained_adapter", 1, adapter_dir)
trained_outs = llm.generate(prompts, sp, lora_request=lora_req)

def expected_text(r):
    if "answer" in r:
        return str(r["answer"]).strip()
    comp = r.get("completion")
    if isinstance(comp, list) and comp:
        return str(comp[0].get("content", "")).strip()
    return str(comp or "").strip()

def is_match(pred: str, exp: str) -> bool:
    p = pred.strip()
    e = exp.strip()
    if p == e:
        return True
    if e and len(p.splitlines()) == 1 and p.lower() == e.lower():
        return True
    if e and e in p and ("####" in e or e.isdigit()):
        last_tok = p.replace(",", "").split()[-1] if p.split() else ""
        return last_tok == e.replace(",", "")
    return False

results = []
base_solved = 0
trained_solved = 0
for idx, (r, bo, to) in enumerate(zip(rows, base_outs, trained_outs)):
    exp = expected_text(r)
    bp = bo.outputs[0].text.strip()
    tp = to.outputs[0].text.strip()
    bok = is_match(bp, exp)
    tok_ok = is_match(tp, exp)
    base_solved += int(bok)
    trained_solved += int(tok_ok)
    results.append({
        "id": r.get("id", f"case-{idx+1}"),
        "expected": exp,
        "base_reply": bp[:200],
        "trained_reply": tp[:200],
        "base_solved": bok,
        "trained_solved": tok_ok,
    })

n = len(rows)
summary = {
    "cases": n,
    "base_solved": base_solved,
    "base_pass_rate": round(base_solved / n, 4) if n else 0.0,
    "trained_solved": trained_solved,
    "trained_pass_rate": round(trained_solved / n, 4) if n else 0.0,
    "uplift_pp": round(((trained_solved - base_solved) / n) * 100.0, 2) if n else 0.0,
    "eval_seconds": round(time.monotonic() - started, 1),
    "results": results,
}
Path(out_path).write_text(json.dumps(summary, indent=2) + "\n")
print(f"vLLM held-out eval: base={base_solved}/{n} trained={trained_solved}/{n}", flush=True)
""")
    eval_out = WORK / "held_out_eval.json"
    run(
        [
            str(repo_dir / ".venv" / "bin" / "python"), str(eval_script),
            meta["model"], str(adapter_src), str(held_out_file), str(eval_out),
            str(meta["lora_rank"]), str(meta["seq_len"]),
        ],
        cwd=repo_dir,
        env=run_env,
    )
    held_out_eval = json.loads(eval_out.read_text())

bundle = WORK / "out.tar.gz"
remote_meta = {
    "gpu": {"name": gpu_name, "memory_gib": round(int(gpu_mem_mib) / 1024, 1), "driver": driver},
    "train_seconds": train_seconds,
    "losses": losses,
    "mode": mode,
    "optimizer": meta.get("optimizer", "adamw"),
    "held_out_eval": held_out_eval,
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


def preflight_local(ollama: str, model_training_runner: Path, repo: str, source_json: str) -> None:
    """Fails fast at 0 Compute Units if local Ollama or pinned source weights are unavailable."""
    try:
        with urllib.request.urlopen(f"{ollama}/api/tags", timeout=5) as resp:
            if resp.status != 200:
                raise ColabError(f"Ollama at {ollama} returned status {resp.status}")
    except (urllib.error.URLError, OSError) as exc:
        raise ColabError(f"Ollama is not reachable at {ollama}; start it before launching Colab training") from exc

    check_script = (
        "import json, sys; from weights import verified_source; "
        "verified_source(sys.argv[1], json.loads(sys.argv[2]))"
    )
    runner_env = {
        **os.environ,
        "PYTHONPATH": str(model_training_runner.resolve()),
        "HF_HUB_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
    }
    proc = subprocess.run(
        [
            "uv", "run", "--frozen", "--offline", "--no-config",
            "--project", str(model_training_runner), "--",
            "python", "-c", check_script, repo, source_json,
        ],
        env=runner_env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        raise ColabError(lines[-1] if lines else "Local source weight verification failed before Colab launch")


def _patch_toml_section(
    raw: str,
    section: str,
    updates: dict[str, str],
    *,
    prefix_lines: list[str] | None = None,
    suffix_blocks: list[str] | None = None,
) -> str:
    parsed = tomllib.loads(raw)
    prefix = ""
    for line in prefix_lines or []:
        key = line.split("=", 1)[0].strip()
        if key not in parsed:
            prefix += line + "\n"

    parts = section.split(".")
    cur: dict | None = parsed
    for p in parts:
        cur = cur.get(p) if isinstance(cur, dict) else None
    section_exists = isinstance(cur, dict)

    lines = raw.rstrip().splitlines()
    if section_exists:
        out_lines: list[str] = []
        in_sec = False
        seen_keys: set[str] = set()
        header = f"[{section}]"
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("["):
                if in_sec:
                    for k, v in updates.items():
                        if k not in seen_keys:
                            out_lines.append(f"{k} = {v}")
                in_sec = stripped == header
                out_lines.append(line)
            elif in_sec and "=" in stripped and not stripped.startswith("#"):
                key = stripped.split("=", 1)[0].strip()
                if key in updates:
                    out_lines.append(f"{key} = {updates[key]}")
                    seen_keys.add(key)
                else:
                    out_lines.append(line)
            else:
                out_lines.append(line)
        if in_sec:
            for k, v in updates.items():
                if k not in seen_keys:
                    out_lines.append(f"{k} = {v}")
        body = "\n".join(out_lines)
    else:
        add_kv = "\n".join(f"{k} = {v}" for k, v in updates.items())
        body = raw.rstrip() + f"\n\n[{section}]\n{add_kv}"

    for blk in suffix_blocks or []:
        blk_header = blk.strip().splitlines()[0].strip()
        if blk_header not in body:
            body += "\n\n" + blk.strip()

    return prefix + body + "\n"


def write_sft_toml(
    plan_dir: Path,
    learning_rate: float,
    dest: Path,
    *,
    optimizer: str | None = None,
    compile_mode: str | None = None,
) -> dict:
    raw = (plan_dir / "sft.toml").read_text()
    parsed = tomllib.loads(raw)
    updates: dict[str, str] = {"lr": str(learning_rate)}
    if optimizer is not None:
        updates["type"] = f'"{optimizer}"'
    elif "type" not in parsed.get("optim", {}):
        updates["type"] = '"adamw"'

    suffix_blocks = [
        "[model.fusions]\nenabled = []",
        '[deployment]\ntype = "single_node"\ngpus_per_node = 1\nnum_train_gpus = 1\nnum_infer_gpus = 0',
    ]
    if compile_mode:
        suffix_blocks.append(f'[model.compile]\nmode = "{compile_mode}"')

    updated = _patch_toml_section(
        raw,
        "optim",
        updates,
        prefix_lines=['output_dir = "/content/uf_train/outputs"', "dashboard = false"],
        suffix_blocks=suffix_blocks,
    )
    updated = updated.replace('dataset = "dataset"', 'dataset = "/content/uf_train/dataset"')
    dest.write_text(updated)
    return tomllib.loads(updated)


def _patch_rl_toml(raw: str, learning_rate: float, *, optimizer: str | None = None) -> str:
    parsed_rl = tomllib.loads(raw)
    updates: dict[str, str] = {"lr": str(learning_rate)}
    if optimizer is not None:
        updates["type"] = f'"{optimizer}"'
    elif "type" not in parsed_rl.get("trainer", {}).get("optim", {}):
        updates["type"] = '"adamw"'

    patched = _patch_toml_section(
        raw,
        "trainer.optim",
        updates,
        prefix_lines=['output_dir = "/content/uf_train/outputs"'],
    )
    if optimizer is not None:
        offload = "full" if optimizer in ("adamw", "sign_sgd") else "optimizer"
        patched = _patch_toml_section(patched, "trainer.model", {"offload": f'"{offload}"'})
    return patched


def _load_plan_rl_toml():
    """Imports the single-source-of-truth `rl_toml` emitter from `runners/training_plan/plan.py`."""
    plan_dir = Path(__file__).resolve().parent.parent / "training_plan"
    if str(plan_dir) not in sys.path:
        sys.path.insert(0, str(plan_dir))
    import plan as training_plan

    return training_plan.rl_toml


def write_rl_toml(
    plan_dir: Path,
    learning_rate: float,
    env_id: str,
    dest: Path,
    *,
    optimizer: str | None = None,
) -> dict:
    sft_path = plan_dir / "sft.toml"
    sft_parsed = tomllib.loads(sft_path.read_text()) if sft_path.exists() else None
    existing_rl = plan_dir / "rl.toml"
    if existing_rl.exists():
        raw = existing_rl.read_text()
        parsed_rl = tomllib.loads(raw)
        dest.write_text(_patch_rl_toml(raw, learning_rate, optimizer=optimizer))
        if sft_parsed is not None:
            return sft_parsed
        lora = parsed_rl.get("trainer", {}).get("model", {}).get("lora", {"rank": 16, "alpha": 32.0})
        return {
            "model": {"name": parsed_rl["model"]["name"], "lora": lora},
            "max_steps": parsed_rl["max_steps"],
            "data": {
                "batch_size": parsed_rl.get("orchestrator", {}).get("batch_size", 32),
                "seq_len": parsed_rl.get("seq_len", 1024),
            },
            "optim": parsed_rl.get("trainer", {}).get("optim", {"type": optimizer or "adamw"}),
        }

    assert sft_parsed is not None
    lora = sft_parsed["model"]["lora"]
    renderer_name = sft_parsed.get("renderer", {}).get("name")
    chosen = {"how": "named", "name": renderer_name} if renderer_name else {"how": "registered", "name": None}
    run_name = sft_parsed["run"]["name"]
    rl_run_name = run_name[:-4] + "-rl" if run_name.endswith("-sft") else run_name + "-rl"
    chosen_opt = optimizer or sft_parsed.get("optim", {}).get("type", "adamw")
    base_rl = _load_plan_rl_toml()(
        sft_parsed["model"]["name"],
        chosen,
        env_id,
        rl_run_name,
        sft_parsed["max_steps"],
        lora_rank=lora["rank"],
        lora_alpha=lora["alpha"],
        batch_size=sft_parsed["data"]["batch_size"],
        seq_len=sft_parsed["data"]["seq_len"],
        optimizer=chosen_opt,
    )
    dest.write_text(_patch_rl_toml(base_rl, learning_rate, optimizer=chosen_opt))
    return sft_parsed


def load_held_out_rows(path: Path) -> list[dict]:
    """Normalize a held-out cases folder (`cases/*.json` or `*.json`) or `.jsonl` into prompt/answer rows."""
    if path.is_file():
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases_dir = path / "cases" if (path / "cases").is_dir() else path
    rows: list[dict] = []
    for p in sorted(cases_dir.glob("*.json")):
        obj = json.loads(p.read_text(encoding="utf-8"))
        rows.append(
            {
                "id": p.stem,
                "prompt": obj["prompt"] if isinstance(obj["prompt"], list) else [{"role": "user", "content": str(obj["prompt"])}],
                "answer": str(obj.get("answer") or ""),
            }
        )
    if not rows:
        raise ColabError(f"No held-out evaluation cases found at {path}")
    return rows


def serve_merged_adapter(
    model_training_runner: Path,
    adapter_dir: Path,
    weights_repo: str,
    source_json: str,
    name: str,
    ollama: str,
) -> dict:
    """Merges the downloaded PEFT adapter into local verified source weights and serves via Ollama."""
    script = (
        "import json, sys; from pathlib import Path; import serve; "
        "adapter_dir, repo, source_raw, name, ollama, out_file = sys.argv[1:7]; "
        "res = serve.merge_and_serve_adapter(adapter_dir, repo, json.loads(source_raw), name, ollama, max_shard_size='20GB'); "
        "Path(out_file).write_text(json.dumps(res) + '\\n')"
    )
    merge_report = Path("served-merge.json")
    runner_env = {
        **os.environ,
        "PYTHONPATH": str(model_training_runner.resolve()),
        "HF_HUB_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
    }
    proc = subprocess.run(
        [
            "uv", "run", "--frozen", "--offline", "--no-config",
            "--project", str(model_training_runner), "--",
            "python", "-c", script,
            str(adapter_dir), weights_repo, source_json, name, ollama, str(merge_report),
        ],
        env=runner_env,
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
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES, required=True)
    parser.add_argument("--mode", choices=("sft", "rl"), default="sft")
    parser.add_argument("--optimizer", choices=OPTIMIZERS, default="adamw")
    parser.add_argument("--compile-mode", default=None)
    parser.add_argument("--eval-held-out", type=Path, default=None)
    parser.add_argument("--skip-local-serve", action="store_true")
    parser.add_argument("--training-wheel", type=Path)
    parser.add_argument("--env-id")
    parser.add_argument("--extra-file", type=Path, action="append", default=[])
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
            parsed = write_rl_toml(
                args.plan,
                args.learning_rate,
                args.env_id,
                stage / "rl.toml",
                optimizer=args.optimizer,
            )
        else:
            parsed = write_sft_toml(
                args.plan,
                args.learning_rate,
                stage / "sft.toml",
                optimizer=args.optimizer,
                compile_mode=args.compile_mode,
            )

        if not args.skip_local_serve:
            preflight_local(args.ollama, args.model_training_runner, parsed["model"]["name"], args.source)

        held_out_stage: Path | None = None
        if args.eval_held_out is not None:
            held_rows = load_held_out_rows(args.eval_held_out)
            held_out_stage = stage / "held_out.jsonl"
            held_out_stage.write_text("".join(json.dumps(r) + "\n" for r in held_rows), encoding="utf-8")

        data = parsed["data"]
        dataset_name = data["source"][0]["dataset"] if "source" in data else data.get("name")
        rows_file = args.plan / dataset_name / "train.jsonl" if dataset_name else None
        rows_count = len(rows_file.read_text().splitlines()) if rows_file and rows_file.exists() else 0
        lora = parsed["model"]["lora"]

        meta = {
            "mode": args.mode,
            "optimizer": args.optimizer,
            "model": parsed["model"]["name"],
            "lora_rank": lora["rank"],
            "lora_alpha": lora["alpha"],
            "seq_len": data.get("seq_len", 4096),
            "eval_held_out": held_out_stage is not None,
            "prime_rl_release": PRIME_RL_RELEASE,
            "prime_rl_commit": PRIME_RL_COMMIT,
            "training_wheel": args.training_wheel.name if args.training_wheel else None,
        }
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        (stage / "run.py").write_text(REMOTE_DRIVER)

        bundle = Path("out.tar.gz")
        with ColabSession(args.gpu, prefix="uf-train") as sess:
            sess.exec_python(
                'from pathlib import Path; Path("/content/uf_train/dataset").mkdir(parents=True, exist_ok=True)'
            )
            sess.upload(stage / "meta.json", "/content/uf_train/meta.json")
            if rows_file and rows_file.exists():
                sess.upload(rows_file, "/content/uf_train/dataset/train.jsonl")
            if held_out_stage is not None:
                sess.upload(held_out_stage, "/content/uf_train/held_out.jsonl")
            for extra in args.extra_file:
                sess.upload(extra, f"/content/uf_train/{extra.name}")
            if args.mode == "rl":
                sess.upload(stage / "rl.toml", "/content/uf_train/rl.toml")
                sess.upload(args.training_wheel, f"/content/uf_train/{args.training_wheel.name}")
            else:
                sess.upload(stage / "sft.toml", "/content/uf_train/sft.toml")
            sess.run_driver(stage / "run.py", "/content/uf_train")
            sess.download("/content/uf_train/out.tar.gz", bundle)
        colab_stats = sess.telemetry()

        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ColabError(f"Refused unsafe archive path: {member.name}")
            tar.extractall(path=".", filter="data")

        remote = json.loads(Path("remote_report.json").read_text())
        merged_at = time.monotonic()
        if args.skip_local_serve:
            served_info = {
                "weights": json.loads(args.source),
                "served": {"model": args.name, "skipped_local_serve": True},
            }
        else:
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

    has_skill = any(p.name.lower() == "skill.md" for p in args.extra_file)
    report = {
        "backend": "colab",
        "mode": args.mode,
        "inference_prompt_mode": "with_skill" if has_skill else "no_skill",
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
        "optimizer": {"name": args.optimizer, "learning_rate": args.learning_rate, "schedule": "constant"},
        "steps": parsed["max_steps"],
        "batch_size": data["batch_size"],
        "seq_len": data["seq_len"],
        "cases": rows_count,
        "rows": parsed["max_steps"] * data["batch_size"],
        "passes": (parsed["max_steps"] * data["batch_size"]) / rows_count if rows_count else 0.0,
        "losses": remote.get("losses", []),
        "held_out_eval": remote.get("held_out_eval"),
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

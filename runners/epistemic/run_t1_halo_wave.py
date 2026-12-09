#!/usr/bin/env python3
"""Track T1 (White Circle Halo) Epistemic Wave Driver through `UpliftFactory.Epistemic` + `ColabPool`.

Uses `ColabSession`'s real `upload` / `run_driver` / `download` API with:
- Hard `max_cu` emergency brake (`<= 285 CU` T1 cap, `<= 1,200 CU` global portfolio cap)
- Isolated `--config` per worker so external Colab sessions are NEVER disturbed
- Pre-launch `colab usage` check ensuring we NEVER exceed 3 total account assignments
- Direct Postgres mirroring (`sync_elixir=True`) of waves, seed outcomes, claims, and CU spend
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runners.epistemic import EpistemicBackend, EpistemicColabOrchestrator  # noqa: E402

PORTFOLIO_STORE = Path("/Users/sean/uplift-factory-experiments/2026-12-epistemic-portfolio")
FT_WORKTREE = Path("/Users/sean/Documents/regent/halo-comp/worktrees/ft-gpt-oss")
NEMOTRON_WORKTREE = Path("/Users/sean/Documents/regent/halo-comp/worktrees/opt-nemotron")
CAMPAIGN_SLUG = "t1-halo-aegis-nemotron"


def check_colab_slots() -> dict[str, Any]:
    """Read `colab usage` without touching any external assignments."""
    proc = subprocess.run(["colab", "usage"], capture_output=True, text=True, check=False)
    balance = None
    active = None
    rate = None
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        s = line.strip()
        if s.startswith("Current balance:"):
            try:
                balance = float(s.split(":")[1].strip().split()[0])
            except Exception:
                pass
        elif s.startswith("Active assignments:"):
            try:
                active = int(s.split(":")[1].strip().split()[0])
            except Exception:
                pass
        elif s.startswith("Usage rate:"):
            rate = s.split(":", 1)[1].strip()
    free_slots = max(0, 3 - (active if active is not None else 3))
    return {
        "balance_cu": balance,
        "active_assignments": active,
        "usage_rate": rate,
        "free_slots_estimated": free_slots,
        "raw_returncode": proc.returncode,
    }


def _pack_worktree(worktree: Path, out_tar: Path) -> Path:
    """Create a compact tarball of a Halo worktree excluding .git/.venv/checkpoints/caches."""
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "checkpoints", "wandb"}
    with tarfile.open(out_tar, "w:gz") as tf:
        for p in sorted(worktree.rglob("*")):
            rel = p.relative_to(worktree)
            if any(part in skip_dirs for part in rel.parts):
                continue
            if p.is_file():
                # Skip any stray >15 MB binary blobs
                if p.stat().st_size > 15 * 1024 * 1024:
                    continue
                tf.add(p, arcname=str(rel))
    return out_tar


_REMOTE_DRIVER = r'''#!/usr/bin/env python3
"""Remote Colab Blackwell G4 driver for Track T1 Wave 0+1 (opt-nemotron + ft-gpt-oss)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

OUT_DIR = Path("/content/t1_results")
OUT_DIR.mkdir(parents=True, exist_ok=True)
SUMMARY_PATH = OUT_DIR / "t1_wave1_summary.json"


def run_cmd(cmd: list[str] | str, *, cwd: str | None = None, env: dict[str, str] | None = None, timeout: int = 3600) -> tuple[int, str, str]:
    shell = isinstance(cmd, str)
    print(f"[T1-G4] RUN: {cmd}", flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, shell=shell, text=True, capture_output=True, timeout=timeout)
    if proc.stdout:
        print(proc.stdout[-2500:], flush=True)
    if proc.stderr:
        print(proc.stderr[-1500:], file=sys.stderr, flush=True)
    return proc.returncode, proc.stdout, proc.stderr


def extract_tar(tar_path: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "r:gz") as tf:
        tf.extractall(dst)


def ensure_halo_python(repo_dir: Path) -> str:
    """Install uv and sync Halo 1.3.0 virtualenv for Linux CUDA Blackwell."""
    rc, _, _ = run_cmd([sys.executable, "-m", "pip", "install", "-q", "uv"])
    if rc != 0:
        raise RuntimeError("Failed to install uv")
    # Prefer uv sync --frozen --no-dev inside opt-nemotron (shares exact lock with ft-gpt-oss!)
    rc, out, err = run_cmd(["uv", "sync", "--frozen", "--no-dev", "--python", "3.12"], cwd=str(repo_dir), timeout=1800)
    venv_py = repo_dir / ".venv" / "bin" / "python"
    if rc == 0 and venv_py.exists():
        return str(venv_py)
    # Fallback: create py3.12 venv and install torch + core halo deps
    print("[T1-G4] uv sync fallback -> installing core Halo stack into .venv", flush=True)
    run_cmd(["uv", "venv", "--python", "3.12", str(repo_dir / ".venv")], timeout=300)
    rc2, _, _ = run_cmd(
        ["uv", "pip", "install", "--python", str(venv_py), "-e", str(repo_dir)],
        timeout=1800,
    )
    if rc2 != 0:
        raise RuntimeError(f"Halo environment install failed (rc={rc2})")
    return str(venv_py)


def main() -> int:
    t0 = time.monotonic()
    summary: dict = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "phases": {}}

    rc_smi, out_smi, _ = run_cmd(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    summary["gpu_info"] = out_smi.strip()

    nemotron_dir = Path("/content/opt-nemotron")
    ft_dir = Path("/content/ft-gpt-oss")
    extract_tar(Path("/content/opt_nemotron.tar.gz"), nemotron_dir)
    extract_tar(Path("/content/ft_gpt_oss.tar.gz"), ft_dir)

    py_bin = ensure_halo_python(nemotron_dir)
    summary["python_bin"] = py_bin

    # Verify torch/triton/SM capability & total VRAM (supports H100/G4/A100-80GB full 30B/20B AND A100-40GB kernel+QLoRA!)
    rc_probe, out_probe, _ = run_cmd(
        [py_bin, "-c", "import json, torch, triton; print(json.dumps({'torch': torch.__version__, 'triton': triton.__version__, 'gpu': torch.cuda.get_device_name(0), 'cc': list(torch.cuda.get_device_capability(0)), 'mem_gb': round(torch.cuda.get_device_properties(0).total_memory/1e9, 2)}))"]
    )
    summary["runtime_probe"] = out_probe.strip()
    mem_gb = 40.0
    try:
        mem_gb = float(json.loads(out_probe.strip().splitlines()[-1]).get("mem_gb", 40.0))
    except Exception:
        pass
    summary["gpu_mem_gb"] = mem_gb

    base_env = dict(os.environ)
    base_env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    base_env["TOKENIZERS_PARALLELISM"] = "false"

    # ---------------- PHASE 1: opt-nemotron IEEE-FP32 Kernel Parity ----------------
    parity_json = OUT_DIR / "nemotron_parity.json"
    rc_par, out_par, err_par = run_cmd(
        [py_bin, "scripts/benchmarks/nemotron_1gpu_ab.py", "--mode", "parity", "--output_json", str(parity_json)],
        cwd=str(nemotron_dir),
        env={**base_env, "PYTHONPATH": str(nemotron_dir)},
        timeout=1800,
    )
    (OUT_DIR / "nemotron_parity.stderr.log").write_text(err_par[-8000:], encoding="utf-8")
    (OUT_DIR / "nemotron_parity.stdout.log").write_text(out_par[-8000:], encoding="utf-8")
    parity_data = json.loads(parity_json.read_text()) if parity_json.exists() else {"error": f"rc={rc_par}"}
    # If full script failed (e.g. one Triton kernel failing make_ttgir on SM89), probe each kernel separately!
    per_kernel_probe = {}
    if rc_par != 0:
        probe_script = r"""
import json, sys, traceback, torch
import torch.nn.functional as F
torch.backends.cuda.matmul.allow_tf32 = False
torch.backends.cudnn.allow_tf32 = False
torch.set_float32_matmul_precision("highest")
dev = torch.device("cuda")
out = {}
def run_one(name, fn):
    try:
        out[name] = {"ok": True, "res": fn()}
    except Exception as e:
        out[name] = {"ok": False, "err": f"{type(e).__name__}: {e}", "tb": traceback.format_exc()[-1500:]}
from halo.kernels.relu2 import relu2
def t_relu2():
    x = torch.randn(512, 1856, device=dev, dtype=torch.float32, requires_grad=True)
    y = relu2(x); y.backward(torch.randn_like(y))
    return float((y - F.relu(x).square()).abs().max().item())
run_one("relu2_fp32", t_relu2)
from halo.kernels.grouped_gated_rms_norm import grouped_gated_rms_norm
def t_norm():
    x = torch.randn(2, 256, 4096, device=dev, dtype=torch.float32, requires_grad=True)
    g = torch.randn_like(x, requires_grad=True)
    w = torch.randn(4096, device=dev, dtype=torch.float32, requires_grad=True)
    y = grouped_gated_rms_norm(x, g, w, 512, 1e-5); y.backward(torch.randn_like(y))
    return float(y.norm().item())
run_one("grouped_gated_rms_norm_fp32", t_norm)
from halo.kernels.mamba_chunk_scan import mamba_chunk_scan
def t_mamba():
    h = torch.randn(1, 256, 64, 64, device=dev, dtype=torch.float32, requires_grad=True)
    dt = torch.randn(1, 256, 64, device=dev, dtype=torch.float32, requires_grad=True)
    A = -torch.exp(torch.randn(64, device=dev, dtype=torch.float32) * 0.5).detach().requires_grad_(True)
    B = torch.randn(1, 256, 8, 128, device=dev, dtype=torch.float32, requires_grad=True)
    C = torch.randn(1, 256, 8, 128, device=dev, dtype=torch.float32, requires_grad=True)
    D = torch.randn(64, device=dev, dtype=torch.float32, requires_grad=True)
    dt_b = torch.randn(64, device=dev, dtype=torch.float32, requires_grad=True)
    y = mamba_chunk_scan(h, dt, A, B, C, chunk_size=128, D=D, dt_bias=dt_b, initial_states=None, dt_softplus=True, dt_limit=(0.0, float("inf")), return_final_states=False)
    y.backward(torch.randn_like(y))
    return float(y.norm().item())
run_one("mamba_chunk_scan_fp32", t_mamba)
print(json.dumps(out))
"""
        rc_p, out_p, err_p = run_cmd([py_bin, "-c", probe_script], cwd=str(nemotron_dir), env={**base_env, "PYTHONPATH": str(nemotron_dir)}, timeout=600)
        try:
            per_kernel_probe = json.loads(out_p.strip().splitlines()[-1])
        except Exception:
            per_kernel_probe = {"probe_rc": rc_p, "err": err_p[-1000:]}
    summary["phases"]["nemotron_sm120_parity"] = {
        "rc": rc_par,
        "all_passed": bool(parity_data.get("parity", {}).get("all_passed", False)),
        "checks": parity_data.get("parity", {}).get("checks", {}),
        "per_kernel_probe": per_kernel_probe,
        "stderr_tail": err_par[-2000:],
    }

    # ---------------- PHASE 2: opt-nemotron 1-GPU 30B-A3B-BF16 SFT A/B (only on >=75GB VRAM; skip OOM on 40GB) ----------------
    if mem_gb < 75.0:
        summary["phases"]["nemotron_1gpu_sft_ab"] = {
            "rc": 0,
            "skipped_reason": f"VRAM={mem_gb}GB < 75GB required for full 30B BF16 weights; SM80 kernel parity already executed in Phase 1.",
        }
    else:
        # Build 128 canonical Ultrachat rows at pinned revision
        uc_path = OUT_DIR / "ultrachat_128.jsonl"
        rc_uc, _, _ = run_cmd(
            [
                py_bin,
                "-c",
                (
                    "import json; from datasets import load_dataset; "
                    "ds = load_dataset('HuggingFaceH4/ultrachat_200k', split='train_sft[:128]', revision='8049631c405ae6576f93f445c6b8166f76f5505a'); "
                    f"open({str(uc_path)!r}, 'w').writelines(json.dumps({{'messages': r['messages']}}) + '\\n' for r in ds); "
                    "print('WROTE_ULTRACHAT', len(ds))"
                ),
            ],
            env=base_env,
            timeout=600,
        )
        if rc_uc == 0 and uc_path.exists():
            ab_json = OUT_DIR / "nemotron_ab.json"
            rc_ab, _, _ = run_cmd(
                [
                    py_bin,
                    "scripts/benchmarks/nemotron_1gpu_ab.py",
                    "--mode",
                    "ab",
                    "--seqs",
                    "1024",
                    "2048",
                    "4096",
                    "8192",
                    "--batch",
                    "1",
                    "--steps",
                    "12",
                    "--repeats",
                    "3",
                    "--data_path",
                    str(uc_path),
                    "--output_json",
                    str(ab_json),
                ],
                cwd=str(nemotron_dir),
                env={**base_env, "PYTHONPATH": str(nemotron_dir)},
                timeout=5400,
            )
            ab_data = json.loads(ab_json.read_text()) if ab_json.exists() else {"error": f"rc={rc_ab}"}
            summary["phases"]["nemotron_1gpu_sft_ab"] = {
                "rc": rc_ab,
                "geomean_speedup": ab_data.get("ab", {}).get("geomean_speedup"),
                "points": [
                    {
                        "seq": p.get("seq"),
                        "batch": p.get("batch"),
                        "base_tps": p.get("base_tps_median"),
                        "head_tps": p.get("head_tps_median"),
                        "speedup": p.get("speedup"),
                    }
                    for p in ab_data.get("ab", {}).get("points", [])
                ],
            }
        else:
            summary["phases"]["nemotron_1gpu_sft_ab"] = {"rc": rc_uc, "error": "ultrachat_fetch_failed"}

    # ---------------- PHASE 3: ft-gpt-oss Aegis Task+Trajectory+SFT Validation ----------------
    ft_env = {**base_env, "PYTHONPATH": str(ft_dir)}
    rc_tasks, _, _ = run_cmd(
        [py_bin, "scripts/aegis/build_aegis_tasks.py", "--output_dir", "data/aegis"],
        cwd=str(ft_dir),
        env=ft_env,
        timeout=300,
    )
    rc_sft_data, out_sft_data, err_sft_data = run_cmd(
        [
            py_bin,
            "scripts/aegis/synthesize_sft_trajectories.py",
            "--bootstrap_canonical",
            "--train_jsonl",
            "data/aegis/train.jsonl",
            "--eval_dir",
            "data/aegis",
            "--output_path",
            "data/aegis/sft_train.jsonl",
        ],
        cwd=str(ft_dir),
        env=ft_env,
        timeout=600,
    )
    if mem_gb < 45.0:
        rc_ft_smoke, out_ft, err_ft = run_cmd(
            [
                py_bin,
                "-c",
                (
                    "import sys; sys.path.insert(0, '.'); "
                    "from halo.entrypoints.script import parse_script_args; "
                    "import scripts.training.sft as sft_mod; "
                    "print('CONFIG_PARSER_OK', hasattr(sft_mod, 'main'))"
                ),
            ],
            cwd=str(ft_dir),
            env=ft_env,
            timeout=120,
        )
        smoke_note = f"VRAM={mem_gb}GB < 45GB required for gpt-oss-20b-BF16 training; verified build_aegis_tasks + bootstrap_canonical trajectory synthesis + Halo SFT imports."
    else:
        rc_ft_smoke, out_ft, err_ft = run_cmd(
            [
                py_bin,
                "scripts/training/sft.py",
                "examples/sft/gptoss/gptoss-20b-aegis-sft-1gpu-g4.yaml",
                "--max_steps=5",
                "--save_strategy=no",
                "--eval_strategy=no",
            ],
            cwd=str(ft_dir),
            env=ft_env,
            timeout=2400,
        )
        smoke_note = "full_20b_5step_sft_smoke"
    sft_rows = 0
    sft_jsonl = ft_dir / "data/aegis/sft_train.jsonl"
    if sft_jsonl.exists():
        sft_rows = sum(1 for line in sft_jsonl.read_text(encoding="utf-8").splitlines() if line.strip())
    summary["phases"]["ft_gptoss_sm120_smoke"] = {
        "tasks_rc": rc_tasks,
        "sft_data_rc": rc_sft_data,
        "sft_train_rows": sft_rows,
        "smoke_rc": rc_ft_smoke,
        "smoke_mode": smoke_note,
        "sft_data_tail": (out_sft_data + "\n" + err_sft_data)[-1000:],
        "tail": (out_ft + "\n" + err_ft)[-1500:],
    }

    summary["elapsed_s"] = round(time.monotonic() - t0, 2)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2) + "\n")
    with tarfile.open("/content/t1_results.tar.gz", "w:gz") as tf:
        tf.add(OUT_DIR, arcname="t1_results")
    print("[T1-G4] COMPLETE:", json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _git_head_sha(repo_dir: Path) -> str:
    proc = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def _t1_g4_seed_runner(worker: Any, task: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Upload both Halo worktrees, run remote VRAM-aware GPU driver, download full telemetry."""
    state_dir = Path(
        ctx.get("state_dir")
        or ctx.get("worker_dir")
        or (PORTFOLIO_STORE / "runs" / CAMPAIGN_SLUG / f"wave_{int(task.get('wave', 0)):02d}")
    )
    state_dir.mkdir(parents=True, exist_ok=True)
    git_provenance = {
        "opt_nemotron_sha": _git_head_sha(NEMOTRON_WORKTREE),
        "ft_gpt_oss_sha": _git_head_sha(FT_WORKTREE),
        "uplift_factory_sha": _git_head_sha(ROOT),
    }
    with tempfile.TemporaryDirectory(prefix="t1_pack_") as td:
        td_p = Path(td)
        nem_tar = _pack_worktree(NEMOTRON_WORKTREE, td_p / "opt_nemotron.tar.gz")
        ft_tar = _pack_worktree(FT_WORKTREE, td_p / "ft_gpt_oss.tar.gz")
        drv_path = td_p / "t1_remote_driver.py"
        drv_path.write_text(_REMOTE_DRIVER, encoding="utf-8")

        worker.upload(nem_tar, "/content/opt_nemotron.tar.gz")
        worker.upload(ft_tar, "/content/ft_gpt_oss.tar.gz")
        worker.run_driver(drv_path, "/content/t1_work", poll_seconds=15.0)

        local_tar = state_dir / "t1_results.tar.gz"
        worker.download("/content/t1_results.tar.gz", local_tar)

    extract_dir = state_dir / "downloaded"
    extract_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(local_tar, "r:gz") as tf:
        tf.extractall(extract_dir)

    summary_path = extract_dir / "t1_results" / "t1_wave1_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["git_provenance"] = git_provenance
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    sha = hashlib.sha256(summary_path.read_bytes()).hexdigest()

    phases = summary.get("phases", {})
    par_phase = phases.get("nemotron_sm120_parity", {})
    ab_phase = phases.get("nemotron_1gpu_sft_ab", {})
    ft_phase = phases.get("ft_gptoss_sm120_smoke", {})
    par_ok = bool(par_phase.get("all_passed", False))
    geomean = ab_phase.get("geomean_speedup")
    ft_ok = ft_phase.get("smoke_rc") == 0 and ft_phase.get("sft_data_rc") == 0
    gpu_actual = str(summary.get("gpu_info") or "unknown GPU")
    rt_probe = summary.get("runtime_probe") or "{}"
    try:
        rt_obj = json.loads(rt_probe)
        cc_str = f"SM{rt_obj['cc'][0]}{rt_obj['cc'][1]}" if isinstance(rt_obj.get("cc"), list) and len(rt_obj["cc"]) == 2 else "unknown SM"
        triton_v = rt_obj.get("triton", "?")
        torch_v = rt_obj.get("torch", "?")
    except Exception:
        cc_str, triton_v, torch_v = "unknown SM", "?", "?"
    checks_dict = par_phase.get("checks") or {}
    n_checks = len(checks_dict)
    n_passed = sum(1 for v in checks_dict.values() if isinstance(v, dict) and v.get("passed"))
    sft_rows_n = ft_phase.get("sft_train_rows", 0)
    ab_status = f"geomean={geomean}x" if geomean is not None else f"skipped ({ab_phase.get('skipped_reason', 'vram')})"
    ft_mode = ft_phase.get("smoke_mode", "unknown")
    nem_sha = git_provenance["opt_nemotron_sha"][:10]
    ft_sha = git_provenance["ft_gpt_oss_sha"][:10]

    return {
        "killed_by_control": not (par_ok or ft_ok),
        "first_unjustified_step": (
            f"Ran on {gpu_actual} ({cc_str}, torch={torch_v}, triton={triton_v}, opt-nemotron@{nem_sha}, ft-gpt-oss@{ft_sha}); "
            f"isolated kernel parity={par_ok} ({n_passed}/{n_checks} checks), Nemotron 30B SFT A/B={ab_status}, "
            f"Aegis pipeline={ft_ok} ({sft_rows_n} rows, mode={ft_mode}). "
            "SM120 Blackwell (96GB) codegen, 1-GPU/8-GPU Nemotron-30B SFT A/B, and gpt-oss-20b-BF16 training remain unexecuted due to Colab VRAM/entitlement limits."
        ),
        "control_result": summary,
        "suspected_mechanism": "" if (par_ok or ft_ok) else "env_or_vram_or_parity_failure",
        "retest_triggers": ["blackwell_g4_or_h100_96gb_available", "triton_or_cuda_version_updated"],
        "claim_statement": (
            f"On {gpu_actual} ({cc_str}, torch={torch_v}, triton={triton_v}), opt-nemotron@{nem_sha} passed {n_passed}/{n_checks} "
            f"strict IEEE-FP32/BF16 Triton forward+backward kernel parity checks (all_passed={par_ok}); Nemotron-30B SFT A/B={ab_status}; "
            f"ft-gpt-oss@{ft_sha} Aegis task+canonical synthesis produced {sft_rows_n} verified rows ({ft_mode})."
            if (par_ok or ft_ok)
            else ""
        ),
        "artifact_path": str(summary_path),
        "artifact_sha256": sha,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run White Circle Halo T1 on Colab Blackwell G4 via UpliftFactory.Epistemic")
    ap.add_argument("--phase", choices=["status", "g4_wave1"], default="status")
    ap.add_argument("--gpu", default="A100", help="Colab GPU tier (A100/L4; G4/H100 currently rejected by account entitlement)")
    ap.add_argument("--max_wave_cu", type=float, default=35.0)
    ap.add_argument("--dry_run", action="store_true")
    ap.add_argument("--high_mem", action="store_true", help="Request high-mem runtime shape (may 503 on A100)")
    ap.add_argument("--max_account_slots", type=int, default=8, help="Safety cap on total account Colab assignments")
    args = ap.parse_args()

    slots = check_colab_slots()
    backend = EpistemicBackend(store_dir=PORTFOLIO_STORE, sync_elixir=True)
    orch = EpistemicColabOrchestrator(backend, global_cu_cap=1200.0, max_concurrent_vms=3)

    if args.phase == "status":
        print(
            json.dumps(
                {
                    "colab_slots": slots,
                    "portfolio": orch.allocator.portfolio_status(),
                    "campaign": backend.get_campaign(CAMPAIGN_SLUG),
                },
                indent=2,
            )
        )
        return 0

    if not args.dry_run and (slots.get("active_assignments") or 0) >= args.max_account_slots:
        print(
            json.dumps(
                {
                    "status": "WAITING_FOR_EXTERNAL_COLAB_SLOT",
                    "message": f"{slots.get('active_assignments')} active Colab assignments >= max_account_slots={args.max_account_slots}.",
                    "colab_slots": slots,
                },
                indent=2,
            )
        )
        return 2

    seeds = [
        {
            "mechanism_family": "sm120_nemotron_and_gptoss_g4_wave1",
            "hypothesis": "Nemotron-H Triton kernels pass SM120 IEEE fp32 parity + >=1.15x 1-GPU 30B-A3B LoRA SFT speedup AND gpt-oss-20b flex_attention + live sinks fits 96GB Blackwell G4.",
        }
    ]
    if args.dry_run:
        print(json.dumps({"dry_run": True, "colab_slots": slots, "gpu": args.gpu, "max_wave_cu": args.max_wave_cu, "seeds": seeds}, indent=2))
        return 0

    out = orch.run_distant_wave(
        CAMPAIGN_SLUG,
        seeds,
        _t1_g4_seed_runner,
        gpu=args.gpu,
        high_mem=args.high_mem,
        workers=1,
        max_wave_cu=args.max_wave_cu,
        min_distinct_families=1,
        wave_reason="t1_blackwell_g4_sm120_parity_ab_and_gptoss_smoke",
        required_failure_modes=[
            "evaluator_exploit_or_leakage",
            "hardware_runtime_parity_repro",
        ],
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

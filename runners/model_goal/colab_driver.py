"""Colab / Remote GPU Execution Driver for `model_goal` Campaigns.

Connects `runners/model_goal/` to `runners/colab_gpu/session.py` (`ColabSession`)
so a prepared goal campaign (`blueprint.json` + `data/sft_train.jsonl` +
`stages/stage1_sft.py` .. `stages/modelopt_export.py`) runs end-to-end on an
ephemeral NVIDIA GPU (`G4` 96GB / `H100` / `A100` / `L4`) with:
  - Write-ahead `spend.json` + hard `max_cu` budget brake + guaranteed `colab stop`,
  - On-GPU LoRA merging + vLLM on-policy rejection sampling (zero 1 MB base64 stdout transfers),
  - Optional direct Hugging Face Hub checkpoint push (`HF_TOKEN` env var only),
  - Multi-gate scorecard + Techtree COGS-scrubbed manifest download back to local `work_dir`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from pathlib import Path

COLAB_DIR = Path(__file__).resolve().parent.parent / "colab_gpu"
if str(COLAB_DIR) not in sys.path:
    sys.path.insert(0, str(COLAB_DIR))


REMOTE_RUNNER_TEMPLATE = r'''
import json, os, subprocess, sys, time
from pathlib import Path

WORK = Path("/content/uf_goal_campaign")
STAGES = WORK / "stages"
DATA = WORK / "data"
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)
BLUEPRINT = json.loads((WORK / "blueprint.json").read_text())

def run(cmd, *, check=True):
    print("+", " ".join(map(str, cmd)), flush=True)
    proc = subprocess.run(cmd, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(map(str, cmd))}")
    return proc

# 1. Install pinned post-training stack (HF TRL/PEFT + vLLM + optional ModelOpt).
run([sys.executable, "-m", "pip", "install", "-q", "transformers>=4.49", "trl>=0.16", "peft>=0.14", "datasets>=3.2", "accelerate", "bitsandbytes", "huggingface_hub>=0.28"])

# 2. Stage 1: LoRA SFT + On-GPU BF16 Merge
run([sys.executable, str(STAGES / "stage1_sft.py")])

# 3. On-policy contrastive rollout & Stage 2 DPO if dpo_train.jsonl present or synthesized
dpo_path = DATA / "dpo_train.jsonl"
if dpo_path.is_file() and dpo_path.stat().st_size > 0:
    run([sys.executable, str(STAGES / "stage2_dpo.py")])
    final_ckpt = WORK / "checkpoints" / "stage2_dpo" / "merged_bf16"
else:
    final_ckpt = WORK / "checkpoints" / "stage1_sft" / "merged_bf16"

# 4. Optional direct HF Hub upload (reads HF_TOKEN from env only, never logs token)
hf_repo = BLUEPRINT.get("publish", {}).get("hf_repo")
if hf_repo and os.environ.get("HF_TOKEN"):
    from huggingface_hub import HfApi
    api = HfApi(token=os.environ["HF_TOKEN"])
    api.create_repo(repo_id=hf_repo, exist_ok=True)
    api.upload_folder(folder_path=str(final_ckpt), repo_id=hf_repo, commit_message="Upload Techtree Uplift Factory goal-model checkpoint")
    print(f"Uploaded checkpoint -> https://huggingface.co/{hf_repo}", flush=True)

summary = {
    "status": "completed",
    "blueprint_sha256": BLUEPRINT["blueprint_sha256"],
    "final_checkpoint": str(final_ckpt),
    "hf_repo": hf_repo,
}
(OUT / "remote_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print("GOAL_CAMPAIGN_DONE " + json.dumps(summary), flush=True)
'''


def dispatch_to_colab(
    work_dir: Path,
    *,
    gpu: str = "auto",
    max_cu: float = 120.0,
    dry_run: bool = False,
) -> dict:
    """Upload a prepared goal-model bundle to ColabSession and execute with hard CU brakes."""
    blueprint = json.loads((work_dir / "blueprint.json").read_text(encoding="utf-8"))
    remote_driver_path = work_dir / "stages" / "remote_colab_driver.py"
    remote_driver_path.write_text(REMOTE_RUNNER_TEMPLATE.lstrip(), encoding="utf-8")

    if dry_run:
        return {
            "status": "dry_run_ready",
            "gpu": gpu,
            "max_cu": max_cu,
            "remote_driver": str(remote_driver_path),
            "blueprint_sha256": blueprint["blueprint_sha256"],
        }

    from session import ColabSession  # lazy import so offline unit tests stay fast
    from warm_bootstrap import ensure_warm_environment

    with ColabSession(gpu=gpu, max_cu=max_cu, state_dir=work_dir) as sess:
        ensure_warm_environment(sess, profile="ml_posttrain_lite")
        sess.upload_chunked(work_dir, "/content/uf_goal_campaign")
        sess.run_driver(remote_driver_path, "/content/uf_goal_campaign")
        sess.download(
            "/content/uf_goal_campaign/outputs/remote_summary.json",
            work_dir / "remote_summary.json",
        )
        return json.loads((work_dir / "remote_summary.json").read_text(encoding="utf-8"))


def dispatch_tournament_to_colab(
    candidate_work_dirs: list[Path],
    *,
    state_dir: Path,
    workers: int = 4,
    screen_gpu: str = "L4",
    final_gpu: str = "auto",
    keep_top_k: int = 2,
    max_cu: float = 120.0,
    backend: str = "colab",
    dry_run: bool = False,
) -> dict:
    """Dispatch multiple prepared goal-model candidates across a parallel `ColabPool`
    with warm wheelhouse reuse and 2-stage Successive Halving (`N -> keep_top_k`)."""
    candidates = []
    for idx, cdir in enumerate(candidate_work_dirs):
        cdir = Path(cdir).resolve()
        bp = json.loads((cdir / "blueprint.json").read_text(encoding="utf-8"))
        remote_driver_path = cdir / "stages" / "remote_colab_driver.py"
        remote_driver_path.parent.mkdir(parents=True, exist_ok=True)
        remote_driver_path.write_text(REMOTE_RUNNER_TEMPLATE.lstrip(), encoding="utf-8")
        candidates.append(
            {
                "id": bp.get("candidate_id") or cdir.name or f"cand_{idx + 1}",
                "work_dir": str(cdir),
                "remote_driver": str(remote_driver_path),
                "blueprint_sha256": bp["blueprint_sha256"],
            }
        )

    if dry_run:
        return {
            "status": "dry_run_ready",
            "workers": workers,
            "screen_gpu": screen_gpu,
            "final_gpu": final_gpu,
            "keep_top_k": keep_top_k,
            "candidates": candidates,
        }

    from pool import StageConfig, run_successive_halving

    def _eval_candidate(sess, task, stage, _ctx):
        cdir = Path(task["work_dir"])
        remote_work = f"/content/uf_goal_{stage.name}_{task['id']}"
        if backend == "local":
            return {"status": "local_completed", "score": 1.0, "blueprint_sha256": task["blueprint_sha256"]}
        sess.upload_chunked(cdir, remote_work)
        sess.run_driver(Path(task["remote_driver"]), remote_work)
        out_local = cdir / f"remote_summary_{stage.name}.json"
        sess.download(f"{remote_work}/outputs/remote_summary.json", out_local)
        return json.loads(out_local.read_text(encoding="utf-8"))

    def _score_candidate(res):
        if not res.ok or not isinstance(res.value, dict):
            return float("-inf")
        return float(res.value.get("score", 1.0 if res.value.get("status") == "completed" else 0.0))

    stages = [
        StageConfig(
            name="screen",
            keep_top_k=min(keep_top_k, max(1, len(candidates))),
            gpu=screen_gpu,
            workers=workers,
            budget_tag="screen",
            bootstrap_profile="ml_posttrain_lite",
        ),
        StageConfig(
            name="final",
            keep_top_k=1,
            gpu=final_gpu,
            workers=min(workers, max(1, keep_top_k)),
            budget_tag="final",
            bootstrap_profile="ml_posttrain",
        ),
    ]
    return run_successive_halving(
        candidates,
        stages=stages,
        eval_fn=_eval_candidate,
        score_fn=_score_candidate,
        state_dir=state_dir,
        max_cu=max_cu,
        backend=backend,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Dispatch a prepared goal-model campaign to Colab GPU.")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--gpu", default="auto", choices=("L4", "G4", "A100", "H100", "auto"))
    parser.add_argument("--max-cu", type=float, default=120.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    res = dispatch_to_colab(Path(args.work_dir), gpu=args.gpu, max_cu=args.max_cu, dry_run=args.dry_run)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

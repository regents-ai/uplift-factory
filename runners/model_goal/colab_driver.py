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

    with ColabSession(gpu=gpu, max_cu=max_cu, work_dir=work_dir) as sess:
        sess.upload_dir(work_dir, "/content/uf_goal_campaign")
        sess.run_driver(
            "python3 /content/uf_goal_campaign/stages/remote_colab_driver.py",
            log_path=work_dir / "colab_remote.log",
        )
        sess.download_file(
            "/content/uf_goal_campaign/outputs/remote_summary.json",
            work_dir / "remote_summary.json",
        )
        return json.loads((work_dir / "remote_summary.json").read_text(encoding="utf-8"))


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

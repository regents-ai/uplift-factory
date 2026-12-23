#!/usr/bin/env python3
"""Colab GPU wrapper for Techtree + Uplift Factory Lossless Drafter Synthesis.

Manages isolated Colab GPU lifecycle (`session.py` write-ahead `SpendJournal`,
CU ceiling, remote safety watchdog, and guaranteed `colab stop`), uploads
`runners/drafter_synth/`, executes `train_and_bench.py`, downloads the trained
adapters + `benchmark_report.json` (`techtree.drafter-benchmark.v1`), and
verifies zero internal cost keys appear in customer-facing outputs.
"""

from __future__ import annotations

import argparse
import json
import sys
import tarfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
RUNNERS_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(RUNNERS_DIR))

from drafter_synth.paired_bench import assert_no_cost_keys
from drafter_synth.router import route_drafter_synthesis
from session import ColabSession


def _pack_drafter_synth(tar_path: Path) -> Path:
    src = RUNNERS_DIR / "drafter_synth"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(src, arcname="drafter_synth")
    return tar_path


def run_drafter_synthesis_on_colab(
    *,
    model_id: str,
    assistant_id: str | None,
    out_dir: Path,
    gpu: str = "L4",
    max_cu: float = 25.0,
    train_prompts: int = 64,
    eval_prompts: int = 24,
    ee_steps: int = 450,
    blk_steps: int = 600,
    quant4: bool = True,
    dry_run: bool = False,
    config_json: Path | None = None,
) -> dict[str, Any]:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    plan: dict[str, Any] | None = None
    if config_json and config_json.is_file():
        raw_cfg = json.loads(config_json.read_text(encoding="utf-8"))
        plan = route_drafter_synthesis(
            raw_cfg, model_id=model_id, external_assistant_id=assistant_id
        )
        (out_dir / "drafter_plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    if dry_run:
        return {
            "dry_run": True,
            "model_id": model_id,
            "assistant_id": assistant_id,
            "gpu": gpu,
            "max_cu": max_cu,
            "plan": plan,
        }

    bundle_tar = out_dir / ".drafter_synth.tar.gz"
    _pack_drafter_synth(bundle_tar)

    with ColabSession(
        base_dir=out_dir,
        gpu=gpu,
        max_cu=max_cu,
    ) as sess:
        sess.run_shell("mkdir -p /content/work && pip install -q bitsandbytes hf_transfer && pip install -q --no-deps dflash")
        sess.upload(bundle_tar, "/content/work/drafter_synth.tar.gz")
        sess.run_shell("tar -xzf /content/work/drafter_synth.tar.gz -C /content/work")

        qflag = "--quant4" if quant4 else "--no-quant4"
        ast_arg = f"--assistant-id {assistant_id!r}" if assistant_id else "--assistant-id ''"
        cmd = (
            f"HF_HOME=/content/hf_cache python3 /content/work/drafter_synth/train_and_bench.py "
            f"--model-id {model_id!r} {ast_arg} --out-dir /content/work/drafter_run {qflag} "
            f"--train-prompts {int(train_prompts)} --eval-prompts {int(eval_prompts)} "
            f"--ee-steps {int(ee_steps)} --blk-steps {int(blk_steps)}"
        )
        sess.run_background_shell(cmd, log_path="/content/work/drafter_run.log", poll_seconds=30.0)
        sess.download_dir_chunked("/content/work/drafter_run", out_dir / "artifacts")

    report_path = out_dir / "artifacts" / "benchmark_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert_no_cost_keys(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Uplift Factory Drafter Synthesis on Colab GPU.")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--assistant-id", default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--gpu", default="L4")
    parser.add_argument("--max-cu", type=float, default=25.0)
    parser.add_argument("--train-prompts", type=int, default=64)
    parser.add_argument("--eval-prompts", type=int, default=24)
    parser.add_argument("--ee-steps", type=int, default=450)
    parser.add_argument("--blk-steps", type=int, default=600)
    parser.add_argument("--no-quant4", action="store_false", dest="quant4", default=True)
    parser.add_argument("--config-json", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    result = run_drafter_synthesis_on_colab(
        model_id=args.model_id,
        assistant_id=args.assistant_id,
        out_dir=args.out_dir,
        gpu=args.gpu,
        max_cu=args.max_cu,
        train_prompts=args.train_prompts,
        eval_prompts=args.eval_prompts,
        ee_steps=args.ee_steps,
        blk_steps=args.blk_steps,
        quant4=args.quant4,
        dry_run=args.dry_run,
        config_json=args.config_json,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

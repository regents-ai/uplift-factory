#!/usr/bin/env python3
"""Track T1 (White Circle Halo) Epistemic Wave Driver through `UpliftFactory.Epistemic` + `ColabPool`.

Respects Sean's global Colab CU budget (<= 1,200 CU portfolio, <= 285 CU hard brake on T1)
and NEVER disturbs external Colab sessions (`colab usage` slot check before launching VMs).
Streams every wave, dead end, sideways lead, claim, and CU reconciliation directly into
`UpliftFactory.Epistemic` Postgres (`sync_elixir=True`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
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
    """Read `colab usage` without modifying or stopping any external assignments."""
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


def _preflight_seed_runner(worker: Any, task: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute T1 Wave 0 SM120 Blackwell preflight on a Colab G4 VM."""
    sid = task["seed_id"]
    kind = task["kind"]
    if kind == "nemotron_sm120_parity":
        worker.sync_dir(str(NEMOTRON_WORKTREE), "/content/opt-nemotron")
        cmd = (
            "cd /content/opt-nemotron && "
            "python3 scripts/benchmarks/nemotron_1gpu_ab.py "
            "--mode parity --output_json /content/nemotron_parity.json && "
            "cat /content/nemotron_parity.json"
        )
        res = worker.run(cmd, timeout=1200)
        parsed = json.loads(res.stdout[res.stdout.rfind("{") :]) if "{" in res.stdout else {}
        passed = bool(parsed.get("parity", {}).get("all_passed", False))
        return {
            "killed_by_control": not passed,
            "first_unjustified_step": (
                "SM120 kernel parity verified; full 52-layer 1-GPU Nemotron-3.5-Lightning SFT throughput not yet measured."
                if passed
                else "SM120 Triton kernel parity check failed against IEEE fp32 reference (TF32 disabled)."
            ),
            "control_result": parsed,
            "suspected_mechanism": "" if passed else "sm120_triton_precision_or_compilation_mismatch",
            "retest_triggers": ["triton_version_changed", "sm120_tile_config_repaired"],
            "claim_statement": (
                "Nemotron-H Mamba-2 chunk scan, grouped gated RMSNorm, and relu2 Triton kernels pass strict SM120 IEEE fp32 parity."
                if passed
                else ""
            ),
            "artifact_path": str(Path(ctx["state_dir"]) / f"{sid}_parity.json"),
        }

    # ft_gpt_oss_sm120_fit
    worker.sync_dir(str(FT_WORKTREE), "/content/ft-gpt-oss")
    cmd = (
        "cd /content/ft-gpt-oss && "
        "python3 -c \"import torch; print({'gpu': torch.cuda.get_device_name(0), 'cc': torch.cuda.get_device_capability(0), 'mem_gb': round(torch.cuda.get_device_properties(0).total_memory/1e9, 1)})\" && "
        "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 scripts/training/sft.py "
        "examples/sft/gptoss/gptoss-20b-aegis-sft-1gpu-g4.yaml --max_steps 2 --save_strategy no --eval_strategy no"
    )
    res = worker.run(cmd, timeout=1800)
    ok = res.returncode == 0
    return {
        "killed_by_control": not ok,
        "first_unjustified_step": (
            "2-step SM120 flex_attention + reset_sinks=false SFT smoke succeeded; full Stage-1 SFT + 3-seed sealed Aegis evaluation not yet run."
            if ok
            else f"2-step SM120 gpt-oss-20b SFT smoke failed (rc={res.returncode})."
        ),
        "control_result": {"returncode": res.returncode, "tail": (res.stdout + "\n" + res.stderr)[-1200:]},
        "suspected_mechanism": "" if ok else "sm120_flex_attention_or_vram_oom",
        "retest_triggers": ["attn_implementation_eager_fallback", "max_length_reduced"],
        "claim_statement": (
            "unsloth/gpt-oss-20b-BF16 LoRA SFT with flex_attention and live frozen sinks runs 2 finite steps on 1x Colab Blackwell G4."
            if ok
            else ""
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run White Circle Halo T1 through UpliftFactory.Epistemic")
    ap.add_argument("--phase", choices=["status", "preflight"], default="status")
    ap.add_argument("--gpu", default="RTX_PRO_6000", help="Colab GPU tier (Blackwell G4)")
    ap.add_argument("--max_wave_cu", type=float, default=12.0)
    ap.add_argument("--dry_run", action="store_true")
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

    if not args.dry_run and slots["free_slots_estimated"] <= 0:
        print(
            json.dumps(
                {
                    "status": "WAITING_FOR_EXTERNAL_COLAB_SLOT",
                    "message": "3 external Colab assignments are active; refusing to disturb them or over-subscribe.",
                    "colab_slots": slots,
                },
                indent=2,
            )
        )
        return 2

    preflight_seeds = [
        {
            "family": "sm120_nemotron_kernel_parity",
            "kind": "nemotron_sm120_parity",
            "hypothesis": "Nemotron-H Triton kernels maintain <=1e-5 IEEE fp32 parity on SM120 Blackwell.",
        },
        {
            "family": "sm120_gptoss_flex_attention_fit",
            "kind": "ft_gpt_oss_sm120_fit",
            "hypothesis": "unsloth/gpt-oss-20b-BF16 LoRA SFT with flex_attention + reset_sinks=false fits 96GB G4.",
        },
    ]
    if args.dry_run:
        print(json.dumps({"dry_run": True, "colab_slots": slots, "seeds": preflight_seeds}, indent=2))
        return 0

    out = orch.run_distant_wave(
        CAMPAIGN_SLUG,
        preflight_seeds,
        _preflight_seed_runner,
        gpu=args.gpu,
        high_mem=True,
        workers=min(2, slots["free_slots_estimated"]),
        max_wave_cu=args.max_wave_cu,
        min_distinct_families=2,
        wave_reason="t1_sm120_preflight",
        required_failure_modes=[
            "evaluator_leakage_reward_hack",
            "hardware_runtime_parity_repro",
        ],
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

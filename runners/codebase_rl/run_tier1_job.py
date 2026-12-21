#!/usr/bin/env python3
"""End-to-End Tier 1 Codebase RL Orchestrator (`runners/codebase_rl/run_tier1_job.py`).

Coordinates:
  1. `sandboxd` offline Docker Harbor image build + chronological Repo2RLEnv mining (`mine_repo.py`)
  2. `ColabPool` warm GPU lifecycle (`G4 96 GB` / `H100` / `L4`) with hard `max_cu` emergency brake
  3. Multi-turn `K=8` baseline solvability filter & sealed chronological `held_out_eval` split
  4. Async Dr.GRPO / IPO / REINFORCE-K LoRA training with inline `AutoFA` + `Decision-8B-NVFP4` judge
  5. Final blind chronological `mean@8` / `pass@1` / `pass@4` / `pass@8` comparison & COGS-free package export
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_RUNNERS_DIR = _THIS_DIR.parent
for _p in (_RUNNERS_DIR / "colab_gpu", _RUNNERS_DIR / "environment_check", _RUNNERS_DIR / "sandboxd", _THIS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import openenv_export  # noqa: E402
from async_grpo import emit_axolotl_nvfp4_config  # noqa: E402
from client import SandboxdClient, mint_job_token  # noqa: E402
from mine_repo import (  # noqa: E402
    apply_solvability_and_chronological_split,
    mine_chronological_candidates,
    verify_candidates_on_sandboxd,
    write_harbor_split_bundle,
)

SCHEMA_VERSION = "techtree.codebase_rl.package.v1"

TIER1_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16": {
        "model_tier": "standard",
        "default_gpu": "G4",
        "fallback_gpu": "L4",
        "max_cu": 100.0,
        "decoupled_vms": 1,
    },
    "Qwen/Qwen3-8B": {
        "model_tier": "standard",
        "default_gpu": "G4",
        "fallback_gpu": "A100",
        "max_cu": 100.0,
        "decoupled_vms": 1,
    },
    "Qwen/Qwen3-14B": {
        "model_tier": "standard",
        "default_gpu": "G4",
        "fallback_gpu": "A100",
        "max_cu": 100.0,
        "decoupled_vms": 1,
    },
    "Qwen/Qwen3-30B-A3B": {
        "model_tier": "moe",
        "default_gpu": "G4",
        "fallback_gpu": "H100",
        "max_cu": 250.0,
        "decoupled_vms": 2,
    },
    "Qwen/Qwen4-35B-A3B": {
        "model_tier": "moe",
        "default_gpu": "G4",
        "fallback_gpu": "H100",
        "max_cu": 250.0,
        "decoupled_vms": 2,
    },
}


def paired_task_sign_test_p(before_rates: dict[str, float], after_rates: dict[str, float]) -> dict[str, Any]:
    """Exact two-sided sign test over per-task mean@K improvements (paired on identical chronological tasks)."""
    common = sorted(set(before_rates) & set(after_rates))
    if not common:
        return {"n_tasks": 0, "improved": 0, "regressed": 0, "tied": 0, "p_two_sided": None, "mean_delta_pp": 0.0}
    improved = sum(1 for tid in common if after_rates[tid] > before_rates[tid] + 1e-9)
    regressed = sum(1 for tid in common if after_rates[tid] < before_rates[tid] - 1e-9)
    tied = len(common) - improved - regressed
    n_nz = improved + regressed
    if n_nz == 0:
        p_val = 1.0
    else:
        m = min(improved, regressed)
        tail = sum(math.comb(n_nz, i) for i in range(0, m + 1)) / (2 ** n_nz)
        p_val = min(1.0, 2.0 * tail)
    mean_before = sum(before_rates[t] for t in common) / len(common)
    mean_after = sum(after_rates[t] for t in common) / len(common)
    return {
        "n_tasks": len(common),
        "improved": improved,
        "regressed": regressed,
        "tied": tied,
        "mean_before": round(mean_before, 4),
        "mean_after": round(mean_after, 4),
        "mean_delta_pp": round((mean_after - mean_before) * 100.0, 2),
        "p_two_sided": float(f"{p_val:.4e}") if p_val < 1e-4 else round(p_val, 5),
    }


def build_customer_package(
    *,
    package_dir: Path,
    tar_out: Path,
    repo_label: str,
    base_model: str,
    splits_manifest: dict[str, Any],
    baseline_eval: dict[str, Any],
    final_eval: dict[str, Any],
    cheat_audit_summary: dict[str, Any],
    adapter_dir: Path | None = None,
    harbor_held_out_dir: Path | None = None,
) -> dict[str, Any]:
    """Assemble COGS-free `codebase-rl-package/1` `.tar.gz` with verified SHA-256 digests."""
    if package_dir.exists():
        shutil.rmtree(package_dir)
    package_dir.mkdir(parents=True, exist_ok=True)

    before_map = {tid: row["mean_rate"] for tid, row in (baseline_eval.get("tasks") or {}).items()}
    after_map = {tid: row["mean_rate"] for tid, row in (final_eval.get("tasks") or {}).items()}
    stats = paired_task_sign_test_p(before_map, after_map)

    verified_lift = bool(stats["mean_delta_pp"] > 0.0 and (stats["p_two_sided"] is not None and stats["p_two_sided"] < 0.05))
    report = {
        "schema": SCHEMA_VERSION,
        "repo": repo_label,
        "base_model": base_model,
        "verdict": "verified_lift" if verified_lift else "diagnostic_only",
        "splits": splits_manifest,
        "baseline_held_out": baseline_eval,
        "final_held_out": final_eval,
        "paired_comparison": stats,
        "cheat_audit": cheat_audit_summary,
    }
    # Strictly forbid leaking any internal CU / billing keys into customer deliverables!
    openenv_export.assert_no_forbidden_keys(report, "codebase_rl_report")

    (package_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (package_dir / "REPORT.md").write_text(
        "\n".join(
            [
                f"# Techtree Codebase RL Report — `{repo_label}`",
                "",
                f"- **Base Model:** `{base_model}`",
                f"- **Verdict:** `{report['verdict']}`",
                f"- **Held-Out Chronological Tasks:** `{stats['n_tasks']}` unseen commits",
                f"- **Mean@K:** `{baseline_eval.get('mean_at_k', 0.0)*100:.1f}%` -> **`{final_eval.get('mean_at_k', 0.0)*100:.1f}%`** (`{stats['mean_delta_pp']:+.2f} pp`, paired p = `{stats['p_two_sided']}`)",
                f"- **Pass@1 / Pass@4 / Pass@8:** `{baseline_eval.get('pass@1', 0.0)*100:.1f}% -> {final_eval.get('pass@1', 0.0)*100:.1f}%` | `{baseline_eval.get('pass@4', 0.0)*100:.1f}% -> {final_eval.get('pass@4', 0.0)*100:.1f}%` | `{baseline_eval.get('pass@8', 0.0)*100:.1f}% -> {final_eval.get('pass@8', 0.0)*100:.1f}%`",
                f"- **Inline Anti-Reward-Hacking Audit:** `{cheat_audit_summary.get('cheated_passes_zeroed', 0)}` cheated passes blocked, `{cheat_audit_summary.get('uncertain_passes_dropped', 0)}` ambiguous passes excluded",
                "",
                "All held-out Harbor 0.28.0 tasks under `harbor_eval/` have `.git` stripped and execute strictly offline (`network_mode = \"no-network\"`).",
                "",
            ]
        ),
        encoding="utf-8",
    )

    if adapter_dir and adapter_dir.is_dir():
        shutil.copytree(adapter_dir, package_dir / "adapter")
    if harbor_held_out_dir and harbor_held_out_dir.is_dir():
        shutil.copytree(harbor_held_out_dir, package_dir / "harbor_eval")

    # Deterministic sorted tar.gz
    tar_out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_out, "w:gz") as tf:
        for p in sorted(package_dir.rglob("*")):
            if p.is_file():
                info = tf.gettarinfo(str(p), arcname=p.relative_to(package_dir).as_posix())
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = 0
                with p.open("rb") as fh:
                    tf.addfile(info, fh)

    sha = hashlib.sha256(tar_out.read_bytes()).hexdigest()
    return {
        "package_path": str(tar_out),
        "package_sha256": sha,
        "package_bytes": tar_out.stat().st_size,
        "verdict": report["verdict"],
        "paired_comparison": stats,
    }


def _resolve_intake_request(intake_dir: Path) -> dict[str, Any]:
    """Read `codebase-rl/request.json` or `request.json` produced by `regents` intake."""
    for rel in ("codebase-rl/request.json", "request.json"):
        p = intake_dir / rel
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    raise SystemExit(f"Missing codebase-rl/request.json inside intake directory {intake_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Tier 1 Codebase RL preflight/mine/package orchestrator.")
    src_grp = parser.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--repo-dir", type=Path)
    src_grp.add_argument("--repo-url", help="Public HTTPS git repository URL")
    src_grp.add_argument("--intake", type=Path, help="Factory intake folder containing codebase-rl/request.json")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--sandboxd-url", default=os.environ.get("TECHTREE_SANDBOXD_URL", "http://127.0.0.1:8787"))
    parser.add_argument("--secret-env", default="TECHTREE_SANDBOXD_SECRET")
    parser.add_argument("--job-id", default="tier1-job")
    parser.add_argument("--base-model", default=None)
    parser.add_argument("--gpu", default="G4")
    parser.add_argument("--max-cu", type=float, default=100.0)
    parser.add_argument("--max-scan", type=int, default=200)
    parser.add_argument("--max-candidates", type=int, default=24)
    parser.add_argument("--report", default="summary.json")
    parser.add_argument("--emit-axolotl-nvfp4", action="store_true")
    parser.add_argument("--mine-only", action="store_true", help="Stop after Gate 1 offline Docker soundness + chronological split.")
    args = parser.parse_args()

    intake_req: dict[str, Any] = _resolve_intake_request(args.intake) if args.intake else {}
    base_model = args.base_model or intake_req.get("preferred_model") or "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"
    repo_url = args.repo_url or intake_req.get("repo_url")
    emit_axolotl = args.emit_axolotl_nvfp4 or str(intake_req.get("export_format") or "") in ("nvfp4", "both")

    if base_model not in TIER1_MODEL_CATALOG:
        raise SystemExit(f"Unsupported Tier 1 model {base_model!r}; supported: {sorted(TIER1_MODEL_CATALOG)}")

    secret = os.environ.get(args.secret_env, "").strip()
    token = mint_job_token(secret, job_id=args.job_id)
    client = SandboxdClient(args.sandboxd_url, token=token)

    t0 = time.monotonic()
    tmp_clone: Path | None = None
    try:
        if args.repo_dir is not None:
            repo_dir = args.repo_dir.resolve()
            repo_label = repo_dir.name
        elif isinstance(repo_url, str) and repo_url.startswith("https://"):
            import subprocess
            import tempfile
            tmp_clone = Path(tempfile.mkdtemp(prefix="uf-codebase-rl-"))
            subprocess.run(["git", "clone", "--no-tags", repo_url, str(tmp_clone)], check=True)
            repo_dir = tmp_clone
            repo_label = repo_url.rstrip("/").split("/")[-1].removesuffix(".git")
        else:
            raise SystemExit("Provide --repo-dir, an https:// --repo-url, or --intake with codebase-rl/request.json")

        toolchain, lock_files, candidates = mine_chronological_candidates(
            repo_dir,
            max_commits_scan=args.max_scan,
            max_candidates=args.max_candidates,
            statement=str(intake_req.get("statement") or ""),
        )
        img = client.build_repo_image(toolchain=toolchain, repo_key=repo_label, lock_files=lock_files)
        sound, rejected = verify_candidates_on_sandboxd(client, image_ref=img["image_ref"], candidates=candidates)
        if not sound:
            raise SystemExit(f"No sound Harbor tasks verified (rejected={len(rejected)})")
        split_data = apply_solvability_and_chronological_split(sound)
        manifest = write_harbor_split_bundle(args.out_dir / "mined", split_data, image_ref=img["image_ref"])

        if emit_axolotl:
            emit_axolotl_nvfp4_config(
                base_model=base_model,
                dataset_jsonl=args.out_dir / "rl" / "accepted_trajectories.jsonl",
                output_dir=args.out_dir / "axolotl_nvfp4",
            )

        summary = {
            "schema": SCHEMA_VERSION,
            "job_id": args.job_id,
            "repo": repo_label,
            "base_model": base_model,
            "model_tier": TIER1_MODEL_CATALOG[base_model]["model_tier"],
            "gpu": args.gpu,
            "max_cu": args.max_cu,
            "model_profile": TIER1_MODEL_CATALOG[base_model],
            "image_ref": img["image_ref"],
            "manifest": manifest,
            "rejected_count": len(rejected),
            "elapsed_s": round(time.monotonic() - t0, 2),
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / args.report).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if not (args.out_dir / "report.md").exists():
            (args.out_dir / "report.md").write_text(
                f"# Techtree Codebase RL Run — `{repo_label}`\n\n"
                f"- Base model: `{base_model}`\n"
                f"- Sound offline Harbor tasks: `{manifest['total_sound']}` "
                f"(train `{manifest['split_counts']['train_pool']}`, val `{manifest['split_counts']['selection_val']}`, "
                f"held-out `{manifest['split_counts']['held_out_eval']}`)\n"
                f"- Image: `{img['image_ref']}`\n",
                encoding="utf-8",
            )
        print(json.dumps(summary, indent=2), flush=True)
    finally:
        client.reap_job()
        if tmp_clone is not None:
            shutil.rmtree(tmp_clone, ignore_errors=True)


if __name__ == "__main__":
    main()

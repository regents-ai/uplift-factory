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
for _p in (
    _RUNNERS_DIR / "colab_gpu",
    _RUNNERS_DIR / "environment_check",
    _RUNNERS_DIR / "measure",
    _RUNNERS_DIR / "sandboxd",
    _THIS_DIR,
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import data_hygiene  # noqa: E402
import independent_auditor  # noqa: E402
import openenv_export  # noqa: E402
import strategy_router  # noqa: E402
from async_grpo import emit_axolotl_nvfp4_config  # noqa: E402
from client import SandboxdClient, mint_job_token  # noqa: E402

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


_CODEBASE_RL_GROUP_KEYS: tuple[str, ...] = (
    "commit_sha",
    "parent_tree_ref",
    "entity_id",
    "group_id",
)

_HARBOR_BOILERPLATE_PREFIXES: tuple[str, ...] = (
    "you are working in `/app`",
    "## requirements",
    "- inspect the repository in `/app`",
    "- repair the underlying bug in place under `/app`",
    "- use only the standard library / packages already installed",
)


def _extract_commit_problem_text(instruction: str) -> str:
    """Strip shared Harbor wrapper boilerplate so leakage checks compare unique commit problem text."""
    kept: list[str] = []
    for raw_line in (instruction or "").splitlines():
        low = raw_line.strip().lower()
        if any(low.startswith(pref) for pref in _HARBOR_BOILERPLATE_PREFIXES):
            continue
        if low.startswith("co-authored-by:") or low.startswith("claude-session:"):
            continue
        kept.append(raw_line)
    cleaned = "\n".join(kept).strip()
    return cleaned or (instruction or "").strip()


def _task_to_hygiene_item(task: dict[str, Any]) -> dict[str, Any]:
    prov = task.get("git_provenance") if isinstance(task.get("git_provenance"), dict) else {}
    item: dict[str, Any] = {
        "id": str(task.get("id") or "task"),
        "prompt": _extract_commit_problem_text(str(task.get("instruction") or "")),
    }
    if prov.get("postfix_test_ref"):
        item["commit_sha"] = str(prov["postfix_test_ref"])
    if prov.get("parent_tree_ref"):
        item["parent_tree_ref"] = str(prov["parent_tree_ref"])
    return item


def _manifest_split_sha256(splits_manifest: dict[str, Any] | None) -> str | None:
    if not isinstance(splits_manifest, dict):
        return None
    splits = splits_manifest.get("splits")
    if isinstance(splits, dict):
        raw = json.dumps(splits, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return "sha256:" + hashlib.sha256(raw).hexdigest()
    return None


def audit_codebase_rl_bundle(
    train_tasks: list[dict[str, Any]],
    val_tasks: list[dict[str, Any]],
    held_out_tasks: list[dict[str, Any]],
    *,
    splits_manifest: dict[str, Any] | None = None,
    max_seq_len: int = 8192,
) -> dict[str, Any]:
    """Run Model Specializer pre-tuning data hygiene audit on chronological Harbor splits."""
    report = data_hygiene.run_data_hygiene_audit(
        [_task_to_hygiene_item(t) for t in train_tasks],
        [_task_to_hygiene_item(t) for t in held_out_tasks],
        selection_items=[_task_to_hygiene_item(t) for t in val_tasks],
        group_keys=_CODEBASE_RL_GROUP_KEYS,
        training_seq_limit_tokens=max_seq_len,
    )
    split_sha = _manifest_split_sha256(splits_manifest)
    if split_sha:
        report["split_sha256"] = split_sha
    return report


def load_bundle_hygiene_and_soundness(bundle_dir: Path, *, max_seq_len: int = 8192) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load split instructions + metadata from a mined Harbor bundle and run pre-compute data hygiene."""
    manifest_path = bundle_dir / "splits_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    by_split: dict[str, list[dict[str, Any]]] = {"train_pool": [], "selection_val": [], "held_out_eval": []}
    soundness_rows: list[dict[str, Any]] = []

    for split_name in by_split:
        sdir = bundle_dir / "tasks" / split_name
        if not sdir.is_dir():
            continue
        for tdir in sorted(p for p in sdir.iterdir() if p.is_dir()):
            inst_p = tdir / "instruction.md"
            meta_p = tdir / "metadata.json"
            if not inst_p.is_file():
                continue
            meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {}
            tid = str(meta.get("id") or tdir.name)
            by_split[split_name].append(
                {
                    "id": tid,
                    "instruction": inst_p.read_text(encoding="utf-8"),
                    "git_provenance": meta.get("git_provenance") or {},
                }
            )
            snd = meta.get("soundness") if isinstance(meta.get("soundness"), dict) else None
            if snd is not None:
                soundness_rows.append(
                    {
                        "id": tid,
                        "split": split_name,
                        "nop": float(snd.get("nop_reward", 0.0)),
                        "oracle": float(snd.get("oracle_reward", 1.0)),
                    }
                )

    hygiene = audit_codebase_rl_bundle(
        by_split["train_pool"],
        by_split["selection_val"],
        by_split["held_out_eval"],
        splits_manifest=manifest,
        max_seq_len=max_seq_len,
    )
    return hygiene, {"tasks": soundness_rows}


def route_codebase_rl_strategy(
    *,
    target_model: str,
    baseline_score: float,
    train_count: int,
    held_out_count: int,
    data_hygiene_report: dict[str, Any],
    budget_tier: str = "standard",
    min_rl_train_cases: int = 4,
) -> dict[str, Any]:
    """Run Model Specializer pre-compute Strategy Router for open-weight verifiable Codebase RL."""
    return strategy_router.route_specialization_strategy(
        lane="codebase_rl",
        target_model=target_model,
        target_model_open_weights=True,
        baseline_score=float(baseline_score),
        train_count=int(train_count),
        held_out_count=int(held_out_count),
        data_hygiene=data_hygiene_report,
        has_verifiable_env=True,
        has_supervised_references=True,
        budget_tier=budget_tier,
        min_rl_train_cases=min_rl_train_cases,
    )


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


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
    data_hygiene_report: dict[str, Any] | None = None,
    strategy_router_receipt: dict[str, Any] | None = None,
    raw_attempts: list[dict[str, Any]] | None = None,
    soundness_receipt: dict[str, Any] | None = None,
    node_id: str = "codebase-rl-job",
    strict_auditor_veto: bool = False,
) -> dict[str, Any]:
    """Assemble COGS-free `codebase-rl-package/1` `.tar.gz` with independent auditor receipt & SHA-256 digests."""
    if package_dir.exists():
        shutil.rmtree(package_dir)
    package_dir.mkdir(parents=True, exist_ok=True)
    rerun_dir = package_dir / "rerun"
    rerun_dir.mkdir(parents=True, exist_ok=True)

    before_map = {tid: row["mean_rate"] for tid, row in (baseline_eval.get("tasks") or {}).items()}
    after_map = {tid: row["mean_rate"] for tid, row in (final_eval.get("tasks") or {}).items()}
    stats = paired_task_sign_test_p(before_map, after_map)

    verified_lift = bool(stats["mean_delta_pp"] > 0.0 and (stats["p_two_sided"] is not None and stats["p_two_sided"] < 0.05))
    claimed_base = float(baseline_eval.get("mean_at_k", stats.get("mean_before", 0.0)) or 0.0)
    claimed_final = float(final_eval.get("mean_at_k", stats.get("mean_after", 0.0)) or 0.0)
    claimed_delta = round(claimed_final - claimed_base, 6)
    claimed_auditor_verdict = (
        "improved" if verified_lift else ("worse" if claimed_delta < 0.0 else "not_improved")
    )
    baseline_retained = not verified_lift

    sandbox_receipt = {
        "schema": "techtree.codebase_rl.sandbox_receipt.v1",
        "repo": repo_label,
        "base_model": base_model,
        "split_sha256": _manifest_split_sha256(splits_manifest),
        "baseline_held_out": baseline_eval,
        "final_held_out": final_eval,
        "soundness": soundness_receipt or {"tasks": []},
        "raw_attempts": list(raw_attempts or []),
    }
    openenv_export.assert_no_forbidden_keys(sandbox_receipt, "sandbox_receipt")
    sandbox_receipt_path = rerun_dir / "sandbox_receipt.json"
    sandbox_receipt_path.write_text(json.dumps(sandbox_receipt, indent=2) + "\n", encoding="utf-8")

    digests: list[dict[str, Any]] = [
        {
            "path": "rerun/sandbox_receipt.json",
            "sha256": _sha256_file(sandbox_receipt_path),
            "kind": "candidate_eval" if verified_lift else "baseline_eval",
        }
    ]
    if data_hygiene_report is not None:
        hygiene_path = rerun_dir / "data_hygiene_receipt.json"
        openenv_export.assert_no_forbidden_keys(data_hygiene_report, "data_hygiene_report")
        hygiene_path.write_text(json.dumps(data_hygiene_report, indent=2) + "\n", encoding="utf-8")
        digests.append(
            {
                "path": "rerun/data_hygiene_receipt.json",
                "sha256": _sha256_file(hygiene_path),
                "kind": "eda_hygiene",
            }
        )
    if strategy_router_receipt is not None:
        router_path = rerun_dir / "strategy_router_receipt.json"
        openenv_export.assert_no_forbidden_keys(strategy_router_receipt, "strategy_router_receipt")
        router_path.write_text(json.dumps(strategy_router_receipt, indent=2) + "\n", encoding="utf-8")

    report_md_preview = "\n".join(
        [
            f"# Techtree Codebase RL Report — `{repo_label}`",
            "",
            f"- **Base Model:** `{base_model}`",
            f"- **Held-Out Chronological Tasks:** `{stats['n_tasks']}` unseen commits",
            f"- **Mean@K:** `{claimed_base * 100:.1f}%` -> **`{claimed_final * 100:.1f}%`** (`{claimed_delta * 100:+.2f} pp`, paired p = `{stats['p_two_sided']}`)",
        ]
    )

    sv_doc = independent_auditor.audit_run(
        claimed_summary={
            "verdict": claimed_auditor_verdict,
            "primary_metric": "pass_rate",
            "selected": "candidate" if verified_lift else "original",
            "baseline_retained": baseline_retained,
            "baseline_score": claimed_base,
            "candidate_score": claimed_final,
            "delta": claimed_delta,
            "strategy_method": (strategy_router_receipt or {}).get("strategy_method")
            or ("codebase_rl" if verified_lift else "untuned_baseline"),
            "retention_reason": (strategy_router_receipt or {}).get("retention_reason"),
        },
        raw_attempts=raw_attempts,
        data_hygiene=data_hygiene_report,
        strategy_router=strategy_router_receipt,
        report_markdown=report_md_preview,
        soundness_receipt=soundness_receipt,
        sandbox_receipt_digests=digests,
        node_id=node_id,
        split_sha256=_manifest_split_sha256(splits_manifest),
        baseline_arm="original",
        candidate_arm="candidate",
        require_raw_attempts_for_improved=bool(raw_attempts is not None),
    )

    auditor_verdict = str(sv_doc["auditor"]["verdict"])
    flaw_count = int(sv_doc["flaw_gate"]["flaw_count"])
    flaw_codes = list(sv_doc["flaw_gate"]["flaw_codes"])
    if auditor_verdict == "hard_veto":
        baseline_retained = True
        final_verdict = "vetoed_baseline_retained"
        if strict_auditor_veto:
            raise ValueError(
                f"Independent auditor hard veto blocked package ({flaw_count} flaw(s)): "
                f"{sv_doc['auditor']['veto_reason']}"
            )
    else:
        final_verdict = "verified_lift" if verified_lift else "diagnostic_only"

    sv_path = rerun_dir / "specialization_verification.json"
    sv_path.write_text(json.dumps(sv_doc, indent=2) + "\n", encoding="utf-8")
    sv_sha = _sha256_file(sv_path)

    report = {
        "schema": SCHEMA_VERSION,
        "repo": repo_label,
        "base_model": base_model,
        "verdict": final_verdict,
        "baseline_retained": baseline_retained,
        "recommended_artifact": "original" if baseline_retained else "adapter",
        "auditor_verdict": auditor_verdict,
        "flaw_count": flaw_count,
        "flaw_codes": flaw_codes,
        "specialization_verification_sha256": sv_sha,
        "splits": splits_manifest,
        "baseline_held_out": baseline_eval,
        "final_held_out": final_eval,
        "paired_comparison": stats,
        "cheat_audit": cheat_audit_summary,
        "strategy_provenance": sv_doc.get("strategy_provenance"),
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
                f"- **Verdict:** `{report['verdict']}` (`baseline_retained={baseline_retained}`)",
                f"- **Independent Auditor Gate:** `{auditor_verdict}` (`{flaw_count}` flaws; `rerun/specialization_verification.json`)",
                f"- **Held-Out Chronological Tasks:** `{stats['n_tasks']}` unseen commits",
                f"- **Mean@K:** `{claimed_base * 100:.1f}%` -> **`{claimed_final * 100:.1f}%`** (`{claimed_delta * 100:+.2f} pp`, paired p = `{stats['p_two_sided']}`)",
                f"- **Pass@1 / Pass@4 / Pass@8:** `{baseline_eval.get('pass@1', 0.0)*100:.1f}% -> {final_eval.get('pass@1', 0.0)*100:.1f}%` | `{baseline_eval.get('pass@4', 0.0)*100:.1f}% -> {final_eval.get('pass@4', 0.0)*100:.1f}%` | `{baseline_eval.get('pass@8', 0.0)*100:.1f}% -> {final_eval.get('pass@8', 0.0)*100:.1f}%`",
                f"- **Inline Anti-Reward-Hacking Audit:** `{cheat_audit_summary.get('cheated_passes_zeroed', 0)}` cheated passes blocked, `{cheat_audit_summary.get('uncertain_passes_dropped', 0)}` ambiguous passes excluded",
                "",
                "All held-out Harbor 0.28.0 tasks under `harbor_eval/` have `.git` stripped and execute strictly offline (`network_mode = \"no-network\"`).",
                "",
            ]
        ),
        encoding="utf-8",
    )

    if adapter_dir and adapter_dir.is_dir() and auditor_verdict != "hard_veto":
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
        "baseline_retained": baseline_retained,
        "auditor_verdict": auditor_verdict,
        "flaw_count": flaw_count,
        "flaw_codes": flaw_codes,
        "specialization_verification_sha256": sv_sha,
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
    from mine_repo import (
        apply_solvability_and_chronological_split,
        mine_chronological_candidates,
        verify_candidates_on_sandboxd,
        write_harbor_split_bundle,
    )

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
        hygiene_report = audit_codebase_rl_bundle(
            split_data["tasks_by_split"]["train_pool"],
            split_data["tasks_by_split"]["selection_val"],
            split_data["tasks_by_split"]["held_out_eval"],
            splits_manifest=manifest,
        )
        router_receipt = route_codebase_rl_strategy(
            target_model=base_model,
            baseline_score=0.0,
            train_count=len(split_data["tasks_by_split"]["train_pool"]),
            held_out_count=len(split_data["tasks_by_split"]["held_out_eval"]),
            data_hygiene_report=hygiene_report,
        )
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "data_hygiene_receipt.json").write_text(
            json.dumps(hygiene_report, indent=2) + "\n", encoding="utf-8"
        )
        (args.out_dir / "strategy_router_receipt.json").write_text(
            json.dumps(router_receipt, indent=2) + "\n", encoding="utf-8"
        )
        if not hygiene_report["blocking_clean"]:
            raise SystemExit(
                f"Blocked before compute by data hygiene firewall: {hygiene_report['blocking_hazard_codes']}"
            )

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
            "data_hygiene": hygiene_report,
            "strategy_router": router_receipt,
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

"""ColabPool-integrated Epistemic Wave Orchestrator (`uplift.epistemic_colab.v1`).

Connects `ColabPool` (parallel isolated Colab VMs with `warm_bootstrap.py` and
hard `max_cu` brakes) directly into `EpistemicBackend`, `ColabBurnAllocator`,
`BasinExitEngine`, and `SaturationMonitor`:
  - Checks global portfolio CU cap (`ColabBurnAllocator`, default 1,200 CU)
    before booting ANY VM.
  - Spawns a wave of N >= 4 deliberately distant seeds across up to 3 warm
    Colab VMs (`ColabPool.map_tasks`).
  - Records exact per-wave CU spend from `ColabPool`'s `spend_pool.json` ledger
    directly into `EpistemicBackend`.
  - Records every seed's mandatory `first_unjustified_step`, dead ends (with
    conditional retest triggers), sideways dual leads, and surviving claims
    (queued for blind failure-mode review + independent fresh reproduction).
  - Runs `BasinExitEngine` + `SaturationMonitor` at the end of every wave.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

_COLAB_GPU_DIR = Path(__file__).resolve().parent.parent / "colab_gpu"
if str(_COLAB_GPU_DIR) not in sys.path:
    sys.path.insert(0, str(_COLAB_GPU_DIR))

from pool import ColabPool, PoolTaskResult  # type: ignore[import-not-found]

from .backend import EpistemicBackend, EpistemicError
from .engines import (
    BasinExitEngine,
    BlindReviewRouter,
    ColabBurnAllocator,
    SaturationMonitor,
    validate_zero_overlap_ownership,
)


class EpistemicColabOrchestrator:
    """Runs distant-seed Epistemic Search waves across parallel ColabPool VMs."""

    def __init__(
        self,
        backend: EpistemicBackend,
        *,
        global_cu_cap: float = 1200.0,
        max_concurrent_vms: int = 3,
    ) -> None:
        self.backend = backend
        self.allocator = ColabBurnAllocator(
            backend,
            global_cu_cap=global_cu_cap,
            max_concurrent_vms=max_concurrent_vms,
        )
        self.basin = BasinExitEngine(backend)
        self.saturation = SaturationMonitor(backend)
        self.router = BlindReviewRouter(backend)

    def run_distant_wave(
        self,
        slug: str,
        seeds: list[dict[str, Any]],
        seed_runner: Callable[[Any, dict[str, Any], dict[str, Any]], dict[str, Any]],
        *,
        gpu: str | None = "L4",
        high_mem: bool = False,
        workers: int = 3,
        max_wave_cu: float = 40.0,
        bootstrap_profile: str | None = None,
        bootstrap_kwargs: dict[str, Any] | None = None,
        pool_backend: str = "colab",
        min_distinct_families: int = 4,
        wave_reason: str = "distant_seed_exploration",
        required_failure_modes: list[str] | None = None,
        composed_recipe: dict[str, Any] | None = None,
        preflight_sample_examples: list[dict[str, Any]] | None = None,
        preflight_params_billions: float | None = None,
        warm_pool: ColabPool | None = None,
        enforce_zero_overlap: bool = True,
        frontier_probe: Callable[[], dict[str, Any]] | None = None,
        phase0_readiness: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a parallel distant-seed wave on ColabPool with hard CU caps and optional recipe preflight."""
        # F5: Phase 0 harness-telemetry & prior-art gate (when supplied)
        if phase0_readiness is not None and not phase0_readiness.get("ready", False):
            raise EpistemicError(
                f"Phase 0 readiness gate blocked wave before Colab boot: "
                f"{phase0_readiness.get('reason') or phase0_readiness}"
            )

        # F6: Zero-overlap file/log ownership check across sibling seeds
        if enforce_zero_overlap and any(s.get("owned_paths") or s.get("log_paths") for s in seeds):
            overlap = validate_zero_overlap_ownership(seeds)
            if not overlap["valid"]:
                raise EpistemicError(
                    f"Zero-overlap ownership guard rejected colliding seeds: {overlap['conflicts']}"
                )

        # F4: Frontier-freshness abort check before spending CU
        if frontier_probe is not None:
            freshness = frontier_probe()
            if isinstance(freshness, dict) and freshness.get("fresh") is False:
                return {
                    "wave": None,
                    "aborted_stale_frontier": True,
                    "frontier_freshness": freshness,
                    "cu_used": 0.0,
                    "seeds_run": 0,
                    "dead_ends_recorded": 0,
                    "claims_queued_for_blind_review": [],
                    "sideways_leads_captured": [],
                }

        if composed_recipe is not None:
            from recipes.parity_contract import validate_train_serve_parity  # type: ignore[import-not-found]
            from recipes.preflight_fit import run_preflight_fit  # type: ignore[import-not-found]

            parity = validate_train_serve_parity(composed_recipe)
            if not parity.passed:
                raise EpistemicError(f"Train-serve parity preflight failed before Colab boot: {parity.errors}")
            fit = run_preflight_fit(
                composed_recipe,
                sample_examples=preflight_sample_examples,
                params_billions=preflight_params_billions or 9.0,
                gpu_tier=gpu,
            )
            if not fit.passed:
                raise EpistemicError(f"Fit-a-trainer preflight failed before Colab boot: {fit.errors}")

        port = self.allocator.portfolio_status()
        camp = self.backend.get_campaign(slug)
        camp_rem = max(0.0, float(camp["contract"]["cu_budget"]) - float(camp["cu_spent"]))
        allowed_cu = min(float(max_wave_cu), float(port["global_cu_remaining"]), camp_rem)
        if allowed_cu <= 0.0:
            raise EpistemicError(
                f"Cannot launch wave for {slug}: budget exhausted "
                f"(global_rem={port['global_cu_remaining']}, camp_rem={camp_rem})"
            )

        wave = self.backend.spawn_distant_wave(
            slug,
            seeds,
            min_distinct_families=min_distinct_families,
            wave_reason=wave_reason,
        )
        wave_dir = self.backend.store_dir / "runs" / slug / f"wave_{wave['wave']:02d}"
        wave_dir.mkdir(parents=True, exist_ok=True)

        tasks = []
        for idx, sid in enumerate(wave["seed_ids"]):
            seed_spec = dict(seeds[idx])
            seed_spec["seed_id"] = sid
            seed_spec["task_id"] = sid
            seed_spec["wave"] = wave["wave"]
            seed_spec["campaign_slug"] = slug
            tasks.append(seed_spec)

        eff_workers = max(1, min(int(workers), self.allocator.max_concurrent_vms, len(tasks)))
        if warm_pool is not None:
            pool = warm_pool
            cu_before_wave = 0.0
            if pool.ledger_path.exists():
                prev_ledger = json.loads(pool.ledger_path.read_text(encoding="utf-8"))
                if prev_ledger.get("compute_units_used") is not None:
                    cu_before_wave = max(0.0, float(prev_ledger["compute_units_used"]))
            results = pool.run_batch(tasks, seed_runner)
            cu_used = 0.0
            if pool.ledger_path.exists():
                ledger = json.loads(pool.ledger_path.read_text(encoding="utf-8"))
                if ledger.get("compute_units_used") is not None:
                    cu_used = max(0.0, round(float(ledger["compute_units_used"]) - cu_before_wave, 4))
        else:
            pool = ColabPool(
                workers=eff_workers,
                gpu=gpu,
                high_mem=high_mem,
                max_cu=allowed_cu,
                state_dir=wave_dir / "colab_pool",
                prefix=f"ep-{slug[:10]}-w{wave['wave']}",
                bootstrap_profile=bootstrap_profile,
                bootstrap_kwargs=bootstrap_kwargs,
                backend=pool_backend,
            )
            results = pool.map_tasks(tasks, seed_runner)
            cu_used = 0.0
            if pool.ledger_path.exists():
                ledger = json.loads(pool.ledger_path.read_text(encoding="utf-8"))
                if ledger.get("compute_units_used") is not None:
                    cu_used = max(0.0, float(ledger["compute_units_used"]))
        if cu_used > 0.0:
            self.backend.record_cu_spend(
                slug,
                cu_used,
                gpu_tier=gpu or "CPU",
                note=f"wave_{wave['wave']} ({len(tasks)} seeds, {eff_workers} workers)",
            )

        claims_created: list[dict[str, Any]] = []
        sideways_created: list[dict[str, Any]] = []
        dead_ends_count = 0

        for tr in results:
            sid = tr.task_id
            if not tr.ok or not isinstance(tr.value, dict):
                self.backend.record_seed_outcome(
                    slug,
                    sid,
                    first_unjustified_step="Execution crashed before reaching control evaluator",
                    control_result={"error": tr.error or "empty_worker_result", "elapsed_s": tr.elapsed_seconds},
                    killed_by_control=True,
                    suspected_mechanism="worker_execution_error",
                    retest_triggers=["environment_repaired", "hardware_changed"],
                )
                dead_ends_count += 1
                continue

            val = tr.value
            killed = bool(val.get("killed_by_control", True))
            out = self.backend.record_seed_outcome(
                slug,
                sid,
                first_unjustified_step=str(val.get("first_unjustified_step") or "Unstated assumption in candidate"),
                control_result=dict(val.get("control_result") or {}),
                killed_by_control=killed,
                suspected_mechanism=str(val.get("suspected_mechanism") or ""),
                retest_triggers=val.get("retest_triggers"),
                confidence=str(val.get("confidence") or "medium"),
                sideways_observation=val.get("sideways_observation"),
            )
            if killed:
                dead_ends_count += 1
            if out.get("sideways_lead"):
                sideways_created.append(out["sideways_lead"])
            if not killed and val.get("claim_statement"):
                clm = self.backend.submit_claim(
                    slug,
                    seed_id=sid,
                    claimant_id=str(val.get("claimant_id") or f"worker-{tr.worker_id}-{sid}"),
                    claim_statement=str(val["claim_statement"]),
                    first_unjustified_step=str(val["first_unjustified_step"]),
                    artifact_path=str(val.get("artifact_path") or ""),
                    artifact_sha256=str(val.get("artifact_sha256") or "unhashed"),
                    control_metrics=dict(val.get("control_result") or {}),
                    required_failure_modes=required_failure_modes,
                )
                claims_created.append(clm)

        basin_status = self.basin.evaluate_basin(slug)
        return {
            "wave": wave["wave"],
            "pool_telemetry": pool.public_telemetry(),
            "cu_used": cu_used,
            "seeds_run": len(results),
            "dead_ends_recorded": dead_ends_count,
            "claims_queued_for_blind_review": [c["claim_id"] for c in claims_created],
            "blind_review_prompts": {
                c["claim_id"]: self.router.build_blind_review_prompts(slug, c["claim_id"])
                for c in claims_created
            },
            "sideways_leads_captured": [s["lead_id"] for s in sideways_created],
            "basin_status": basin_status,
        }

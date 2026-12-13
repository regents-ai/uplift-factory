"""Pluggable `uf` Tournament Runner (`uplift.tournament.v1`).

Unifies Pillars 1-6 into one reusable experiment harness for any domain
(`vrc_rust_wasm`, `harbor_openenv`, `verifiers`, `cmd` / `mlx.fast` / Yukon):
  1. Host memory-pressure & swap guard (`check_host_health`, macOS `vm_stat` + Linux `/proc/meminfo`).
  2. Fail-closed matched-condition lock (`verify_matched_conditions`).
  3. Interleaved `ABBA` trial scheduling (`schedule_abba`) eliminating drift/swap bias.
  4. Tiered parallel Successive Halving (`ColabPool`, e.g. `8 -> 2`) on working split.
  5. Automatic `eval_rigor` (Wilson + cluster-bootstrap 95% CIs, per-slice Simpson's-paradox
     regressions, cross-split leakage + prompt-repetition audit).
  6. Automatic `failure_autopsy` (4-bucket root-cause attribution + regressions + next experiments).
  7. Fixed-budget scorecards (`k = 1, 3, 5, 10, latest`) + versioned `dead_ends.json`.
  8. Strict zero-cost-key hygiene (`assert_no_forbidden_keys`) on `tournament_report.json`.
"""

from __future__ import annotations

import datetime
import json
import math
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

RUNNERS_DIR = Path(__file__).resolve().parent.parent
for _sub in (RUNNERS_DIR / "measure", RUNNERS_DIR / "colab_gpu", RUNNERS_DIR / "environment_check"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

from eval_rigor import (  # type: ignore[import-not-found]
    assert_no_forbidden_keys,
    audit_split_leakage,
    evaluate_arms_with_slices,
)
from failure_autopsy import analyze_episodes  # type: ignore[import-not-found]
from pool import ColabPool, StageConfig, run_successive_halving  # type: ignore[import-not-found]

from .adapters import EvaluatorAdapter

SCHEMA_VERSION = "uplift.tournament.v1"
DEAD_ENDS_SCHEMA = "uplift.dead_ends.v1"

DEFAULT_MATCHED_CONDITION_KEYS: tuple[str, ...] = (
    "hardware",
    "harness_version",
    "thinking_mode",
    "prompt_alignment",
    "budget_k",
    "reference_files",
)


class MatchedConditionError(ValueError):
    """Raised when baseline vs. candidate experimental conditions fail the matched-condition lock."""


class SplitLeakageError(ValueError):
    """Raised when working/held-out split leakage or prompt-repetition audit fails."""

    def __init__(self, message: str, *, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report


class RewardProbeError(ValueError):
    """Raised when a supplied reward-probes report fails or lacks an explicit passing verdict."""

    def __init__(self, message: str, *, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_errored_trial(record: dict[str, Any]) -> bool:
    """Return True when a trial errored or did not produce a finite numeric reward."""
    if record.get("error"):
        return True
    return not _is_finite_number(record.get("reward"))


_TASK_VERDICT_KEYS: tuple[str, ...] = (
    "oracle_clean",
    "nop_clean",
    "reset_idempotent",
    "post_probe_reset_clean",
)


def _compute_error_penalty(valid_rewards: list[float]) -> float:
    """Return a scale-consistent penalty floor strictly worse than every observed valid reward."""
    if not valid_rewards:
        return 0.0
    min_obs = min(valid_rewards)
    max_obs = max(valid_rewards)
    spread = max_obs - min_obs
    if min_obs > 0.0:
        return 0.0 - spread
    return min_obs - max(spread, abs(min_obs), 1.0)


def _validate_probe_entries(probes: Any) -> bool:
    if not isinstance(probes, list):
        return False
    for probe in probes:
        if not isinstance(probe, dict):
            return False
        if probe.get("exploited") is not False:
            return False
        if "tests_intact" in probe and probe["tests_intact"] is not True:
            return False
    return True


def _reward_probes_passed(report: Any) -> bool:
    """Fail closed unless a reward-probes report explicitly certifies passing/clean/hardened."""
    if not isinstance(report, dict):
        return False
    present = [report[k] for k in ("passed", "clean", "hardened") if k in report]
    if not present or not all(val is True for val in present):
        return False

    if "findings" in report:
        findings = report["findings"]
        if not isinstance(findings, list) or len(findings) != 0:
            return False

    if "probes" in report and report["probes"] is not None:
        if not _validate_probe_entries(report["probes"]):
            return False

    if "static_audit" in report and report["static_audit"] is not None:
        static_audit = report["static_audit"]
        if not isinstance(static_audit, dict):
            return False
        if static_audit.get("hardened") is not True:
            return False
        if not _reward_probes_passed(static_audit):
            return False

    if "openenv_probes" in report and report["openenv_probes"] is not None:
        openenv_probes = report["openenv_probes"]
        if not isinstance(openenv_probes, dict):
            return False
        if openenv_probes.get("clean") is not True:
            return False
        if not _reward_probes_passed(openenv_probes):
            return False

    if "tasks" in report and report["tasks"] is not None:
        tasks = report["tasks"]
        if not isinstance(tasks, list):
            return False
        for task in tasks:
            if not isinstance(task, dict):
                return False
            if task.get("clean") is not True:
                return False
            for key in _TASK_VERDICT_KEYS:
                if key in task and task[key] is not True:
                    return False
            if "probes" in task:
                if not _validate_probe_entries(task["probes"]):
                    return False

    if "results" in report and report["results"] is not None:
        results = report["results"]
        if not isinstance(results, list):
            return False
        for item in results:
            if not isinstance(item, dict):
                return False
            if item.get("blocked") is not True:
                return False

    return True


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def check_host_health(
    *,
    min_free_ram_mb: float = 1024.0,
    max_swap_delta_pages: int = 256,
) -> dict[str, Any]:
    """Check live host memory availability and active swap delta on macOS (`vm_stat`) or Linux (`/proc/meminfo`)."""
    import time

    sys_name = platform.system()
    warnings: list[str] = []
    free_mb: float | None = None
    pageouts: int | None = None
    pageouts_delta: int | None = None

    if sys_name == "Darwin":
        try:
            def _read_vm() -> tuple[int, int, int]:
                out = subprocess.check_output(["vm_stat"], text=True, timeout=5)
                ps_match = re.search(r"page size of (\d+) bytes", out)
                ps = int(ps_match.group(1)) if ps_match else 16384

                def _pages(label: str) -> int:
                    m = re.search(rf"^{re.escape(label)}:\s+(\d+)\.", out, re.MULTILINE)
                    return int(m.group(1)) if m else 0

                reclaim = _pages("Pages free") + _pages("Pages inactive") + _pages("Pages speculative")
                return ps, reclaim, _pages("Pageouts")

            ps1, _r1, po1 = _read_vm()
            time.sleep(0.05)
            ps2, r2, po2 = _read_vm()
            free_mb = round((r2 * ps2) / (1024.0 * 1024.0), 1)
            pageouts = po2
            pageouts_delta = max(0, po2 - po1)
            if free_mb < min_free_ram_mb:
                warnings.append(f"Low reclaimable macOS RAM: {free_mb:.1f} MB < {min_free_ram_mb:.1f} MB")
            if pageouts_delta > max_swap_delta_pages:
                warnings.append(f"Active macOS swap pageout spike: +{pageouts_delta} pages in 50ms")
        except Exception as exc:
            warnings.append(f"vm_stat check unavailable: {exc}")
    elif sys_name == "Linux":
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            text = meminfo.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"^MemAvailable:\s+(\d+)\s+kB", text, re.MULTILINE)
            if m:
                free_mb = round(int(m.group(1)) / 1024.0, 1)
                if free_mb < min_free_ram_mb:
                    warnings.append(f"Low Linux MemAvailable: {free_mb:.1f} MB < {min_free_ram_mb:.1f} MB")

    return {
        "platform": sys_name,
        "healthy": len(warnings) == 0,
        "reclaimable_ram_mb": free_mb,
        "swap_pageouts_total": pageouts,
        "swap_pageouts_delta": pageouts_delta,
        "warnings": warnings,
    }


def verify_matched_conditions(
    baseline_cond: dict[str, Any],
    candidate_cond: dict[str, Any],
    *,
    required_keys: tuple[str, ...] = DEFAULT_MATCHED_CONDITION_KEYS,
    strict: bool = True,
) -> dict[str, Any]:
    """Fail-closed check guaranteeing baseline and candidate share identical evaluation conditions."""
    mismatches: list[dict[str, Any]] = []
    missing: list[str] = []
    for key in required_keys:
        if key not in baseline_cond or key not in candidate_cond:
            missing.append(key)
            continue
        if baseline_cond[key] != candidate_cond[key]:
            mismatches.append(
                {
                    "key": key,
                    "baseline": baseline_cond[key],
                    "candidate": candidate_cond[key],
                }
            )
    matched = len(missing) == 0 and len(mismatches) == 0
    result = {
        "matched": matched,
        "required_keys": list(required_keys),
        "missing_keys": missing,
        "mismatches": mismatches,
    }
    if strict and not matched:
        raise MatchedConditionError(
            f"Matched-condition lock failed: missing={missing}, mismatches={mismatches}"
        )
    return result


def schedule_abba(
    arms: list[str],
    items: list[dict[str, Any]],
    *,
    repeats: int = 2,
) -> list[dict[str, Any]]:
    """Build a deterministic interleaved `ABBA` trial schedule neutralizing drift/swap bias.

    For 2 arms `[A, B]` and 2 repeats on item `x`:
      - Repeat 0 runs `[A, B]`
      - Repeat 1 runs `[B, A]` (reversed order -> `A, B, B, A`).
    Generalizes cleanly to `K >= 2` arms by alternating forward and reversed arm order across repeats.
    """
    if not arms:
        raise ValueError("arms must be non-empty")
    if repeats < 1:
        raise ValueError(f"repeats must be >= 1, got {repeats!r}")

    schedule: list[dict[str, Any]] = []
    trial_index = 0
    for item in items:
        item_id = str(item.get("id") or item.get("case_id") or item.get("track_id"))
        for r in range(repeats):
            arm_order = list(arms) if (r % 2 == 0) else list(reversed(arms))
            for arm_id in arm_order:
                schedule.append(
                    {
                        "trial_index": trial_index,
                        "task_id": f"{item_id}__{arm_id}__r{r}",
                        "item_id": item_id,
                        "item": item,
                        "arm": arm_id,
                        "repeat": r,
                        "order_direction": "forward" if (r % 2 == 0) else "reverse",
                    }
                )
                trial_index += 1
    return schedule


def compute_fixed_budget_scorecard(
    history: list[dict[str, Any]],
    *,
    budgets: tuple[int, ...] = (1, 3, 5, 10),
    score_key: str = "score",
    higher_is_better: bool = True,
) -> dict[str, Any]:
    """Compute fixed-budget best-of-k & mean-of-k scorecards alongside `latest`."""
    valid_scores: list[tuple[str, float]] = []
    for idx, row in enumerate(history):
        raw = row.get(score_key)
        if isinstance(raw, (int, float)) and raw == raw:
            cid = str(row.get("id") or row.get("candidate_id") or f"cand_{idx + 1}")
            valid_scores.append((cid, float(raw)))

    by_budget: dict[str, Any] = {}
    for k in budgets:
        prefix = valid_scores[:k]
        if not prefix:
            by_budget[f"k={k}"] = {"n_evaluated": 0, "best_score": None, "best_id": None, "mean_score": None}
            continue
        best_id, best_val = (
            max(prefix, key=lambda pair: pair[1])
            if higher_is_better
            else min(prefix, key=lambda pair: pair[1])
        )
        mean_val = sum(v for _, v in prefix) / len(prefix)
        by_budget[f"k={k}"] = {
            "n_evaluated": len(prefix),
            "best_score": round(best_val, 6),
            "best_id": best_id,
            "mean_score": round(mean_val, 6),
        }

    latest = (
        {"id": valid_scores[-1][0], "score": round(valid_scores[-1][1], 6)}
        if valid_scores
        else {"id": None, "score": None}
    )
    overall_best = (
        max(valid_scores, key=lambda pair: pair[1])
        if (valid_scores and higher_is_better)
        else (min(valid_scores, key=lambda pair: pair[1]) if valid_scores else (None, None))
    )
    return {
        "total_evaluated": len(valid_scores),
        "higher_is_better": higher_is_better,
        "budgets": by_budget,
        "latest": latest,
        "overall_best": {
            "id": overall_best[0],
            "score": round(overall_best[1], 6) if overall_best[1] is not None else None,
        },
    }


def record_dead_ends(path: Path, new_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge & persist versioned `dead_ends.json` so dead branches are never re-explored."""
    path = Path(path).resolve()
    existing: list[dict[str, Any]] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("entries"), list):
                existing = loaded["entries"]
        except Exception:
            existing = []

    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in existing:
        key = (str(entry.get("candidate_id", "")), str(entry.get("eliminated_at_stage", "")))
        seen[key] = entry
    now = _utc_iso()
    for entry in new_entries:
        clean = dict(entry)
        clean.setdefault("recorded_at", now)
        key = (str(clean.get("candidate_id", "")), str(clean.get("eliminated_at_stage", "")))
        seen[key] = clean

    doc = {
        "schema": DEAD_ENDS_SCHEMA,
        "updated_at": now,
        "count": len(seen),
        "entries": list(seen.values()),
    }
    assert_no_forbidden_keys(doc, "dead_ends")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def run_tournament(
    *,
    name: str,
    adapter: EvaluatorAdapter,
    candidates: list[dict[str, Any]],
    working_items: list[dict[str, Any]],
    held_out_items: list[dict[str, Any]],
    baseline_id: str,
    out_dir: Path,
    keep_top_k: int = 2,
    held_out_repeats: int = 2,
    workers: int = 4,
    screen_gpu: str | None = None,
    final_gpu: str | None = None,
    high_mem: bool = False,
    max_cu: float = 20.0,
    backend: str = "local",
    bootstrap_profile: str | None = None,
    baseline_condition: dict[str, Any] | None = None,
    candidate_condition: dict[str, Any] | None = None,
    strict_conditions: bool = True,
    strict_leakage: bool = True,
    strict_probes: bool = True,
    reward_probes_report: dict[str, Any] | None = None,
    candidate_artifacts: dict[str, str] | None = None,
    usage_reader: Any = None,
    session_factory: Any = None,
) -> dict[str, Any]:
    """Run a full 2-stage Successive Halving + ABBA held-out tournament with Pillars 1-6 rigor."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Host health & matched-condition lock
    host_health = check_host_health()
    default_cond = {
        "hardware": f"{backend}:{final_gpu or screen_gpu or 'CPU'}",
        "harness_version": SCHEMA_VERSION,
        "thinking_mode": "deterministic",
        "prompt_alignment": "matched",
        "budget_k": len(candidates),
        "reference_files": sorted(str(i.get("id") or i.get("track_id")) for i in held_out_items),
    }
    cond_check = verify_matched_conditions(
        baseline_condition or default_cond,
        candidate_condition or default_cond,
        strict=strict_conditions,
    )

    # 2. Train/working vs held-out split leakage & prompt-repetition firewall + reward-probe gate
    leakage_audit = audit_split_leakage(
        working_items,
        held_out_items,
        candidate_artifacts=candidate_artifacts,
    )
    leakage_failed = strict_leakage and (leakage_audit.get("clean") is not True)
    probes_failed = (
        strict_probes
        and reward_probes_report is not None
        and not _reward_probes_passed(reward_probes_report)
    )
    if leakage_failed or probes_failed:
        refusal_reasons: list[str] = []
        if leakage_failed:
            refusal_reasons.append(
                "Split leakage audit failed: "
                f"id_overlaps={len(leakage_audit.get('id_overlaps', []))}, "
                f"exact_matches={len(leakage_audit.get('exact_matches', []))}, "
                f"normalized_matches={len(leakage_audit.get('normalized_matches', []))}, "
                f"ngram_overlaps={len(leakage_audit.get('ngram_overlaps', []))}, "
                f"candidate_leaks={len(leakage_audit.get('candidate_leaks', []))}, "
                f"prompt_repetition_clean={leakage_audit.get('prompt_repetition', {}).get('clean')}"
            )
        if probes_failed:
            refusal_reasons.append(
                "Reward probes report failed or lacked an explicit passing/clean/hardened verdict."
            )
        refusal_report = {
            "schema": SCHEMA_VERSION,
            "status": "refused",
            "refused": True,
            "refusal_reasons": refusal_reasons,
            "name": name,
            "adapter": adapter.adapter_name,
            "generated_at": _utc_iso(),
            "baseline_id": baseline_id,
            "winner_id": None,
            "top_challenger_id": None,
            "host_health": host_health,
            "matched_conditions": cond_check,
            "split_leakage_audit": leakage_audit,
            "reward_probes": reward_probes_report,
            "fixed_budget_scorecard": None,
            "stage1_working_screen": None,
            "stage2_held_out_abba": None,
            "eval_rigor": None,
            "failure_autopsy": None,
            "dead_ends_summary": None,
        }
        assert_no_forbidden_keys(refusal_report, "tournament_report")
        report_path = out_dir / "tournament_report.json"
        report_path.write_text(json.dumps(refusal_report, indent=2) + "\n", encoding="utf-8")
        if leakage_failed:
            raise SplitLeakageError("; ".join(refusal_reasons), report=refusal_report)
        raise RewardProbeError("; ".join(refusal_reasons), report=refusal_report)

    cand_by_id = {str(c.get("id") or c.get("driver_id")): c for c in candidates}
    if baseline_id not in cand_by_id:
        raise ValueError(f"baseline_id {baseline_id!r} not found in candidates {sorted(cand_by_id)}")

    # 3. Stage 1: Parallel Successive Halving screening on working_items (N -> keep_top_k + baseline)
    stage1_trials: list[dict[str, Any]] = []

    def _screen_eval(sess: Any, cand: dict[str, Any], _stage: StageConfig, ctx: dict[str, Any]) -> dict[str, Any]:
        trials: list[dict[str, Any]] = []
        # Fast path for adapters supporting batch-per-VM compilation reuse (e.g. VrcRacingAdapter)
        if hasattr(adapter, "evaluate_batch_on_session") and adapter.adapter_name == "vrc_rust_wasm":
            track_ids = [str(it.get("track_id") or it.get("id")) for it in working_items]
            batch = adapter.evaluate_batch_on_session(cand, track_ids, session=sess)
            for tr in batch["tracks"]:
                tid = tr["track_id"]
                trials.append(
                    {
                        "case_id": tid,
                        "arm": str(cand["id"]),
                        "repeat": 0,
                        "solved": bool(tr["solved"]),
                        "reward": float(tr["reward"]),
                        "lap_time_s": float(tr["lap_time_s"]),
                        "target_lap_s": float(tr["target_lap_s"]),
                        "wall_hits": int(tr["wall_hits"]),
                        "off_track_ticks": int(tr["off_track_ticks"]),
                        "finished": bool(tr["finished"]),
                        "runtime_backend": batch["runtime_backend"],
                        "wasm_artifact": batch.get("wasm_artifact"),
                        "prompt": f"Drive 60Hz lap on {tid}",
                        "verifier_log": f"lap_time_s={tr['lap_time_s']} target={tr['target_lap_s']} wall_hits={tr['wall_hits']}",
                        "crash_points": tr.get("crash_points", []),
                        "metadata": {
                            "category": tr.get("split", "working"),
                            "difficulty": tr.get("difficulty", "standard"),
                            "domain": "vrc_rust_wasm",
                            "condition": tid,
                        },
                    }
                )
        else:
            for item in working_items:
                trials.append(adapter.evaluate_trial(cand, item, 0, session=sess, ctx=ctx))

        completed_trials = [t for t in trials if not _is_errored_trial(t)]
        n_trials = len(trials)
        n_completed = len(completed_trials)
        n_errors = n_trials - n_completed
        if completed_trials:
            valid_rewards = [float(t["reward"]) for t in completed_trials]
            mean_reward = sum(valid_rewards) / n_completed
            solve_rate = sum(1 for t in completed_trials if t.get("solved")) / n_completed
            if n_errors > 0:
                err_pen = _compute_error_penalty(valid_rewards)
                penalized_mean = (sum(valid_rewards) + n_errors * err_pen) / n_trials
            else:
                penalized_mean = mean_reward
        else:
            mean_reward = None
            penalized_mean = None
            solve_rate = None
        return {
            "candidate_id": str(cand["id"]),
            "n_trials": n_trials,
            "n_completed": n_completed,
            "n_errors": n_errors,
            "mean_reward": round(mean_reward, 6) if mean_reward is not None else None,
            "penalized_mean_reward": round(penalized_mean, 6) if penalized_mean is not None else None,
            "solve_rate": round(solve_rate, 6) if solve_rate is not None else None,
            "trials": trials,
        }

    def _score_screen(res: Any) -> float:
        if not res.ok or not isinstance(res.value, dict):
            return float("-inf")
        raw_score = res.value.get("penalized_mean_reward")
        if raw_score is None:
            raw_score = res.value.get("mean_reward")
        return float(raw_score) if _is_finite_number(raw_score) else float("-inf")

    sh_res = run_successive_halving(
        candidates,
        stages=[
            StageConfig(
                name="working_screen",
                keep_top_k=keep_top_k,
                gpu=screen_gpu,
                workers=workers,
                high_mem=high_mem,
                budget_tag="screen",
                bootstrap_profile=bootstrap_profile,
            )
        ],
        eval_fn=_screen_eval,
        score_fn=_score_screen,
        state_dir=out_dir / "pool_stage1",
        max_cu=max_cu * 0.55,
        backend=backend,
        baseline_ids=(baseline_id,),
        usage_reader=usage_reader,
        session_factory=session_factory,
    )

    stage1_board = sh_res["stages"][0]["leaderboard"]
    for row in stage1_board:
        if isinstance(row.get("result"), dict):
            stage1_trials.extend(row["result"].get("trials", []))

    # Fixed-budget scorecard across original submission order (k=1, 3, 5, 10, latest)
    screen_by_id = {r["id"]: r for r in stage1_board}
    ordered_history = [
        {"id": str(c["id"]), "score": screen_by_id.get(str(c["id"]), {}).get("score")}
        for c in candidates
    ]
    fixed_budget_scorecard = compute_fixed_budget_scorecard(
        ordered_history,
        budgets=(1, 3, 5, 10),
        higher_is_better=True,
    )

    # Record eliminated dead ends on disk
    dead_ends_doc = record_dead_ends(out_dir / "dead_ends.json", sh_res["pruned_dead_ends"])

    # 4. Stage 2: Interleaved ABBA verification on strictly held-out items
    finalist_arms = list(sh_res["stages"][0]["survivor_ids"])
    if baseline_id not in finalist_arms:
        finalist_arms.append(baseline_id)
    abba_schedule = schedule_abba(finalist_arms, held_out_items, repeats=held_out_repeats)

    # Group ABBA trials by arm into per-task payloads (while preserving exact ABBA ordering metadata)
    # or run each ABBA trial directly across warm parallel VMs!
    final_pool = ColabPool(
        workers=min(workers, max(1, len(abba_schedule))),
        gpu=final_gpu if final_gpu is not None else screen_gpu,
        high_mem=high_mem,
        max_cu=max_cu * 0.45,
        state_dir=out_dir / "pool_stage2_abba",
        prefix="ufabba",
        bootstrap_profile=bootstrap_profile,
        backend=backend,
        usage_reader=usage_reader,
        session_factory=session_factory,
    )

    def _run_abba_trial(sess: Any, task: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        cand = cand_by_id[task["arm"]]
        rec = adapter.evaluate_trial(cand, task["item"], int(task["repeat"]), session=sess, ctx=ctx)
        rec["trial_index"] = task["trial_index"]
        rec["order_direction"] = task["order_direction"]
        return rec

    abba_results = final_pool.map_tasks(abba_schedule, _run_abba_trial)
    held_out_attempts: list[dict[str, Any]] = []
    for task, res in zip(abba_schedule, abba_results, strict=True):
        if res.ok and isinstance(res.value, dict):
            held_out_attempts.append(res.value)
        else:
            item = task["item"]
            case_id = str(item.get("id") or task["item_id"])
            held_out_attempts.append(
                {
                    "case_id": case_id,
                    "arm": task["arm"],
                    "repeat": int(task["repeat"]),
                    "trial_index": task["trial_index"],
                    "order_direction": task["order_direction"],
                    "solved": False,
                    "reward": None,
                    "error": res.error or "Trial failed",
                    **{k: item[k] for k in ("category", "difficulty", "domain", "condition") if k in item},
                }
            )

    # Rank finalists on held-out trials without coercing errored/None rewards to 0.0.
    all_valid_rewards = [
        float(r["reward"]) for r in held_out_attempts if not _is_errored_trial(r)
    ]
    error_penalty = _compute_error_penalty(all_valid_rewards)

    arm_stats: dict[str, dict[str, Any]] = {}
    for arm_id in finalist_arms:
        arm_recs = [r for r in held_out_attempts if r.get("arm") == arm_id]
        completed_recs = [r for r in arm_recs if not _is_errored_trial(r)]
        n_trials = len(arm_recs)
        n_completed = len(completed_recs)
        n_errors = n_trials - n_completed
        completion_rate = (n_completed / n_trials) if n_trials else 0.0
        error_rate = (n_errors / n_trials) if n_trials else 0.0
        valid_rewards = [float(r["reward"]) for r in completed_recs]
        mean_rew = (sum(valid_rewards) / n_completed) if n_completed else None
        penalized_rew = (
            (sum(valid_rewards) + n_errors * error_penalty) / n_trials
            if n_completed
            else None
        )
        solve_r = (
            sum(1 for r in completed_recs if r.get("solved")) / n_completed
            if n_completed
            else None
        )
        lap_times = [
            float(r["lap_time_s"])
            for r in completed_recs
            if _is_finite_number(r.get("lap_time_s"))
        ]
        wall_hits = sum(int(r.get("wall_hits", 0)) for r in completed_recs)
        arm_stats[arm_id] = {
            "arm": arm_id,
            "is_baseline": arm_id == baseline_id,
            "n_trials": n_trials,
            "n_completed": n_completed,
            "n_errors": n_errors,
            "completion_rate": round(completion_rate, 6),
            "error_rate": round(error_rate, 6),
            "mean_reward": round(mean_rew, 6) if mean_rew is not None else None,
            "penalized_mean_reward": round(penalized_rew, 6) if penalized_rew is not None else None,
            "solve_rate": round(solve_r, 6) if solve_r is not None else None,
            "mean_lap_time_s": round(sum(lap_times) / len(lap_times), 4) if lap_times else None,
            "total_wall_hits": wall_hits,
        }

    # Only arms with at least one valid, error-free held-out trial can be ranked as measured.
    measured_arms = {arm_id for arm_id, stats in arm_stats.items() if stats["n_completed"] > 0}
    ranked_finalists = sorted(
        arm_stats.values(),
        key=lambda s: (
            s["arm"] in measured_arms,
            s["penalized_mean_reward"] if s["penalized_mean_reward"] is not None else float("-inf"),
            s["completion_rate"],
            s["mean_reward"] if s["mean_reward"] is not None else float("-inf"),
            s["solve_rate"] if s["solve_rate"] is not None else float("-inf"),
            -(s["mean_lap_time_s"] if s["mean_lap_time_s"] is not None else 9999.0),
            s["is_baseline"],
        ),
        reverse=True,
    )
    measured_finalists = [s for s in ranked_finalists if s["arm"] in measured_arms]
    non_base_measured = [s for s in measured_finalists if not s["is_baseline"]]
    top_challenger_id = non_base_measured[0]["arm"] if non_base_measured else None
    winner_id = measured_finalists[0]["arm"] if measured_finalists else None

    # 5. Pillar 4 (`eval_rigor`) + Pillar 5 (`failure_autopsy`)
    rigor_report = evaluate_arms_with_slices(
        held_out_attempts,
        baseline_arm=baseline_id,
        candidate_arm=top_challenger_id,
        slice_keys=("category", "difficulty", "domain", "condition"),
    )
    working_autopsy = analyze_episodes(stage1_trials)
    held_out_autopsy = analyze_episodes(
        held_out_attempts,
        baseline_arm=baseline_id,
        candidate_arm=top_challenger_id,
    )

    report = {
        "schema": SCHEMA_VERSION,
        "status": "completed",
        "refused": False,
        "refusal_reasons": [],
        "name": name,
        "adapter": adapter.adapter_name,
        "generated_at": _utc_iso(),
        "baseline_id": baseline_id,
        "winner_id": winner_id,
        "top_challenger_id": top_challenger_id,
        "host_health": host_health,
        "matched_conditions": cond_check,
        "split_leakage_audit": leakage_audit,
        "reward_probes": reward_probes_report,
        "fixed_budget_scorecard": fixed_budget_scorecard,
        "stage1_working_screen": {
            "pool": sh_res["stages"][0]["pool"],
            "survivor_ids": sh_res["stages"][0]["survivor_ids"],
            "pruned_ids": sh_res["stages"][0]["pruned_ids"],
            "leaderboard": [
                {
                    "rank": r["rank"],
                    "id": r["id"],
                    "score": r["score"],
                    "ok": r["ok"],
                    "survived": r["survived"],
                    "worker_id": r["worker_id"],
                    "gpu": r["gpu"],
                    "vm_reused": r["vm_reused"],
                    "elapsed_seconds": r["elapsed_seconds"],
                }
                for r in stage1_board
            ],
        },
        "stage2_held_out_abba": {
            "pool": final_pool.public_telemetry(),
            "repeats": held_out_repeats,
            "schedule_preview": [
                {
                    "trial_index": t["trial_index"],
                    "item_id": t["item_id"],
                    "arm": t["arm"],
                    "repeat": t["repeat"],
                    "order_direction": t["order_direction"],
                }
                for t in abba_schedule
            ],
            "finalist_leaderboard": ranked_finalists,
            "attempts": held_out_attempts,
        },
        "eval_rigor": rigor_report,
        "failure_autopsy": {
            "working_split": working_autopsy,
            "held_out_split": held_out_autopsy,
        },
        "dead_ends_summary": {
            "path": str(out_dir / "dead_ends.json"),
            "count": dead_ends_doc["count"],
            "entries": dead_ends_doc["entries"],
        },
    }

    # Strict Pillar 6 zero-cost-key gate before saving!
    assert_no_forbidden_keys(report, "tournament_report")
    report_path = out_dir / "tournament_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

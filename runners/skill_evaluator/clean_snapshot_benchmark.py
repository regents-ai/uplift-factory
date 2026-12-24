"""Clean-Snapshot Holdout Benchmarks ("Does Experience Compound?").

Evaluates consecutive Skill releases (e.g. `v1 -> v2 -> v3`) on fresh tasks
added strictly AFTER every evaluated snapshot's freeze timestamp, under:
  - Identical `(target_model, target_harness, tools, environment, evaluator, budget)`
  - Persistent learning explicitly OFF (`persistent_learning=False`)
  - Final holdout tasks strictly excluded from the update loop (`in_update_loop=False`)
  - Blank silent terminal initial observation for recovery benchmarks so the agent
    must actively discover whether checkpoints, worker history, or archives on disk
    are missing, stale, or intact (no pre-parsed fields handed to the agent).

Outputs a regression-honest `clean_snapshot_benchmark_v1` report listing exact
tasks where an OLDER Skill version beat a NEWER version alongside discovery,
verification, and maintenance USD costs.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = "clean_snapshot_benchmark_v1"

_FORBIDDEN_PRE_PARSED_KEYS = frozenset(
    {
        "checkpoint_status",
        "checkpoints_advancing",
        "worker_history",
        "active_workers",
        "latest_poll_at",
        "archive_exists",
        "archive_intact",
        "archive_sha256",
        "pre_parsed_state",
    }
)
_BANNED_PHRASE_RE = re.compile(r"\bfail[\s\-]?closed\b|\bfailing[\s\-]?closed\b", re.IGNORECASE)
_INTERNAL_KEY_RE = re.compile(
    r"(?:^|_)(?:cu|compute_units|cogs|margin|colab)(?:$|_)|_cents$|_cost$|^cost_(?!per_1k_usd)",
    re.IGNORECASE,
)


class SnapshotBenchmarkError(ValueError):
    """Raised when a clean-snapshot holdout or blank-terminal invariant is violated."""


def _parse_iso(ts: str) -> datetime.datetime:
    if not isinstance(ts, str) or not ts.strip():
        raise SnapshotBenchmarkError(f"Expected non-empty ISO-8601 timestamp, got {ts!r}")
    return datetime.datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))


def build_blank_terminal_observation(task: dict[str, Any]) -> dict[str, Any]:
    """Build a strictly blank silent terminal observation for recovery benchmarks.

    Agents must actively invoke shell/filesystem discovery commands to check
    checkpoints, worker history, and disk archives instead of receiving
    pre-parsed diagnostic fields.
    """
    task_id = str(task.get("task_id") or "").strip()
    if not task_id:
        raise SnapshotBenchmarkError("Recovery task must include non-empty task_id")
    raw_obs = task.get("initial_observation") or {}
    if isinstance(raw_obs, dict):
        leaked = sorted(k for k in raw_obs if k in _FORBIDDEN_PRE_PARSED_KEYS)
        if leaked:
            raise SnapshotBenchmarkError(
                f"Recovery task {task_id!r} leaks pre-parsed fields into initial_observation: {leaked}"
            )
    return {
        "task_id": task_id,
        "kind": "recovery",
        "terminal_mode": "blank_silent_terminal",
        "terminal_output": "",
        "prompt": str(
            task.get("prompt")
            or "Session went silent. Determine current run state from the workspace and decide whether to recover, wait, or restart."
        ),
        "workspace_dir": str(task.get("workspace_dir") or "."),
        "pre_parsed_fields_provided": False,
        "pre_parsed_fields": {},
    }


def validate_recovery_observation(obs: dict[str, Any], *, task_id: str) -> None:
    """Reject recovery observations that hand pre-parsed status fields or non-empty banners."""
    if not isinstance(obs, dict):
        raise SnapshotBenchmarkError(f"Recovery task {task_id!r} requires a dict initial_observation")
    if obs.get("pre_parsed_fields_provided") is True or obs.get("pre_parsed_fields"):
        raise SnapshotBenchmarkError(
            f"Recovery task {task_id!r} must start from a blank silent terminal with zero pre-parsed fields"
        )
    if str(obs.get("terminal_output", "")) != "":
        raise SnapshotBenchmarkError(
            f"Recovery task {task_id!r} initial terminal_output must be blank (''), got non-empty output"
        )
    leaked = sorted(k for k in obs if k in _FORBIDDEN_PRE_PARSED_KEYS)
    if leaked:
        raise SnapshotBenchmarkError(
            f"Recovery task {task_id!r} includes forbidden pre-parsed keys: {leaked}"
        )


def _validate_frozen_environment(
    env_spec: dict[str, Any],
    run_env: dict[str, Any] | None,
    *,
    version: str,
    task_id: str,
) -> None:
    required_keys = (
        "target_model",
        "target_harness",
        "tools",
        "environment_id",
        "evaluator_version",
        "budget_usd",
    )
    for k in required_keys:
        if k not in env_spec or env_spec[k] in (None, ""):
            raise SnapshotBenchmarkError(f"Locked benchmark environment missing required key {k!r}")
    if env_spec.get("persistent_learning", False) is not False:
        raise SnapshotBenchmarkError("Clean-snapshot benchmark requires persistent_learning=False")

    if run_env is not None:
        if run_env.get("persistent_learning", False) is not False:
            raise SnapshotBenchmarkError(
                f"Run ({version}, {task_id}) violated persistent_learning=False"
            )
        for k in required_keys:
            if k in run_env and run_env[k] != env_spec[k]:
                raise SnapshotBenchmarkError(
                    f"Run ({version}, {task_id}) drifted on locked parameter {k!r}: "
                    f"expected {env_spec[k]!r}, got {run_env[k]!r}"
                )


def _validate_customer_safe(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if _INTERNAL_KEY_RE.search(ks):
                raise SnapshotBenchmarkError(f"Forbidden internal key {ks!r} at {path}.{ks}")
            _validate_customer_safe(v, f"{path}.{ks}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _validate_customer_safe(item, f"{path}[{i}]")
    elif isinstance(obj, str):
        if _BANNED_PHRASE_RE.search(obj):
            raise SnapshotBenchmarkError(f"Forbidden internal security phrasing at {path}")


def _unattended_clean(row: dict[str, Any]) -> bool:
    return bool(row.get("output_verified") is True and row.get("all_workers_terminated_cleanly") is True)


def evaluate_clean_snapshot_releases(
    *,
    releases: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    locked_environment: dict[str, Any],
    results_by_version: dict[str, list[dict[str, Any]]] | None = None,
    runner_fn: Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare consecutive frozen Skill releases (`v1 -> v2 -> v3`) on post-freeze holdout tasks.

    Either supply `results_by_version[version]` (pre-collected run outputs) or a
    `runner_fn(release, task, observation)` callback that executes each snapshot
    fresh under `locked_environment`.
    """
    if len(releases) < 2:
        raise SnapshotBenchmarkError("Clean-snapshot comparison requires at least 2 consecutive Skill releases")
    if not tasks:
        raise SnapshotBenchmarkError("Holdout task list must be non-empty")

    _validate_frozen_environment(locked_environment, None, version="contract", task_id="contract")

    # Verify release ordering and strict post-freeze timestamps for every holdout task.
    freeze_times: list[tuple[str, datetime.datetime]] = []
    seen_versions: set[str] = set()
    for rel in releases:
        ver = str(rel.get("version") or "").strip()
        if not ver or ver in seen_versions:
            raise SnapshotBenchmarkError(f"Release version must be unique and non-empty; got {ver!r}")
        seen_versions.add(ver)
        ft = _parse_iso(str(rel.get("freeze_at") or ""))
        if freeze_times and ft < freeze_times[-1][1]:
            raise SnapshotBenchmarkError(
                f"Releases must be ordered chronologically: {ver} freeze_at precedes {freeze_times[-1][0]}"
            )
        freeze_times.append((ver, ft))

    latest_freeze_at = freeze_times[-1][1]
    latest_freeze_ver = freeze_times[-1][0]

    normalized_tasks: list[dict[str, Any]] = []
    task_observations: dict[str, dict[str, Any]] = {}
    seen_task_ids: set[str] = set()
    for t in tasks:
        tid = str(t.get("task_id") or "").strip()
        if not tid or tid in seen_task_ids:
            raise SnapshotBenchmarkError(f"Holdout task_id must be unique and non-empty; got {tid!r}")
        seen_task_ids.add(tid)
        if t.get("in_update_loop") is True:
            raise SnapshotBenchmarkError(
                f"Holdout leakage rejected: task {tid!r} was marked in_update_loop=True"
            )
        added_at = _parse_iso(str(t.get("added_at") or ""))
        if added_at <= latest_freeze_at:
            raise SnapshotBenchmarkError(
                f"Post-freeze violation: task {tid!r} added_at ({t.get('added_at')}) is not strictly after "
                f"latest snapshot {latest_freeze_ver!r} freeze_at ({latest_freeze_at.isoformat()})"
            )
        kind = str(t.get("kind") or "standard").strip()
        if kind == "recovery":
            obs = (
                dict(t["initial_observation"])
                if isinstance(t.get("initial_observation"), dict) and "terminal_output" in t["initial_observation"]
                else build_blank_terminal_observation(t)
            )
            validate_recovery_observation(obs, task_id=tid)
            task_observations[tid] = obs
        else:
            task_observations[tid] = {
                "task_id": tid,
                "kind": kind,
                "prompt": str(t.get("prompt") or ""),
                "pre_parsed_fields_provided": False,
            }
        normalized_tasks.append(
            {
                "task_id": tid,
                "kind": kind,
                "added_at": str(t["added_at"]),
            }
        )

    # Collect or execute per-version evaluations under locked environment.
    version_runs: dict[str, dict[str, dict[str, Any]]] = {}
    for rel in releases:
        ver = str(rel["version"])
        if runner_fn is not None:
            rows = [runner_fn(rel, t, task_observations[str(t["task_id"])]) for t in tasks]
        elif results_by_version is not None and ver in results_by_version:
            rows = list(results_by_version[ver])
        else:
            raise SnapshotBenchmarkError(f"Missing evaluation results or runner_fn for release {ver!r}")

        by_tid: dict[str, dict[str, Any]] = {}
        for row in rows:
            tid = str(row.get("task_id") or "").strip()
            if tid not in seen_task_ids:
                raise SnapshotBenchmarkError(f"Unknown task_id {tid!r} in results for {ver!r}")
            _validate_frozen_environment(
                locked_environment,
                row.get("environment") if isinstance(row.get("environment"), dict) else None,
                version=ver,
                task_id=tid,
            )
            # For recovery tasks, verify active discovery occurred when observation started blank.
            if task_observations[tid]["kind"] == "recovery":
                if isinstance(row.get("initial_observation"), dict):
                    validate_recovery_observation(row["initial_observation"], task_id=tid)
                cmds = row.get("discovery_commands_executed")
                if cmds is not None and not isinstance(cmds, list):
                    raise SnapshotBenchmarkError(
                        f"Run ({ver}, {tid}) discovery_commands_executed must be a list of commands"
                    )
            by_tid[tid] = {
                "task_id": tid,
                "kind": task_observations[tid]["kind"],
                "score": float(row.get("score", 1.0 if _unattended_clean(row) else 0.0)),
                "output_verified": bool(row.get("output_verified", False)),
                "all_workers_terminated_cleanly": bool(row.get("all_workers_terminated_cleanly", False)),
                "human_rescue_minutes": float(row.get("human_rescue_minutes", 0.0)),
                "discovery_commands_executed": list(row.get("discovery_commands_executed") or []),
            }
        missing = sorted(seen_task_ids - set(by_tid.keys()))
        if missing:
            raise SnapshotBenchmarkError(f"Release {ver!r} missing holdout task results: {missing}")
        version_runs[ver] = by_tid

    # Summarize each release including discovery, verification, and maintenance USD costs.
    version_summaries: list[dict[str, Any]] = []
    total_discovery_usd = 0.0
    total_verification_usd = 0.0
    total_maintenance_usd = 0.0

    for rel in releases:
        ver = str(rel["version"])
        rows = list(version_runs[ver].values())
        unattended = sum(1 for r in rows if _unattended_clean(r))
        mean_score = round(sum(r["score"] for r in rows) / len(rows), 4)
        rescue_mins = round(sum(r["human_rescue_minutes"] for r in rows), 2)
        disc_usd = round(float(rel.get("discovery_cost_usd", 0.0)), 4)
        verif_usd = round(float(rel.get("verification_cost_usd", 0.0)), 4)
        maint_usd = round(float(rel.get("maintenance_cost_usd", 0.0)), 4)
        total_discovery_usd += disc_usd
        total_verification_usd += verif_usd
        total_maintenance_usd += maint_usd

        skill_sha = str(rel.get("skill_sha256") or "")
        if not skill_sha and isinstance(rel.get("skill_md"), str):
            skill_sha = hashlib.sha256(rel["skill_md"].encode("utf-8")).hexdigest()

        recovery_rows = [r for r in rows if r["kind"] == "recovery"]
        active_discovery_rate = (
            round(
                sum(1 for r in recovery_rows if len(r["discovery_commands_executed"]) > 0) / len(recovery_rows),
                4,
            )
            if recovery_rows
            else None
        )

        version_summaries.append(
            {
                "version": ver,
                "freeze_at": str(rel["freeze_at"]),
                "skill_sha256": skill_sha,
                "tasks_evaluated": len(rows),
                "unattended_verified_jobs_completed": unattended,
                "unattended_pass_rate": round(unattended / len(rows), 4),
                "mean_score": mean_score,
                "human_rescue_minutes": rescue_mins,
                "recovery_active_discovery_rate": active_discovery_rate,
                "discovery_cost_usd": disc_usd,
                "verification_cost_usd": verif_usd,
                "maintenance_cost_usd": maint_usd,
                "release_lifecycle_usd": round(disc_usd + verif_usd + maint_usd, 4),
            }
        )

    # Compute consecutive transitions (v1->v2, v2->v3, ...) and exact older-beat-newer regressions.
    transitions: list[dict[str, Any]] = []
    older_beat_newer_tasks: list[dict[str, Any]] = []
    ver_order = [str(r["version"]) for r in releases]

    for idx in range(len(ver_order) - 1):
        older_v = ver_order[idx]
        newer_v = ver_order[idx + 1]
        deltas: list[float] = []
        step_regressions: list[dict[str, Any]] = []
        for tid in sorted(seen_task_ids):
            old_r = version_runs[older_v][tid]
            new_r = version_runs[newer_v][tid]
            delta = round(new_r["score"] - old_r["score"], 4)
            deltas.append(delta)
            if delta < 0.0:
                reg = {
                    "task_id": tid,
                    "kind": old_r["kind"],
                    "older_version": older_v,
                    "newer_version": newer_v,
                    "older_score": old_r["score"],
                    "newer_score": new_r["score"],
                    "delta": delta,
                    "older_unattended_clean": _unattended_clean(old_r),
                    "newer_unattended_clean": _unattended_clean(new_r),
                }
                step_regressions.append(reg)
        mean_gain = round(sum(deltas) / len(deltas), 4)
        worst_reg = round(min(min(deltas), 0.0), 4)
        transitions.append(
            {
                "from_version": older_v,
                "to_version": newer_v,
                "mean_gain": mean_gain,
                "worst_case_regression": worst_reg,
                "unattended_delta": (
                    version_summaries[idx + 1]["unattended_verified_jobs_completed"]
                    - version_summaries[idx]["unattended_verified_jobs_completed"]
                ),
                "older_beat_newer_count": len(step_regressions),
                "compounded_cleanly": mean_gain > 0.0 and len(step_regressions) == 0,
            }
        )

    # Also check ALL (older < newer) pairs so non-adjacent regressions (e.g. v1 beating v3) are never hidden.
    for i in range(len(ver_order)):
        for j in range(i + 1, len(ver_order)):
            older_v = ver_order[i]
            newer_v = ver_order[j]
            for tid in sorted(seen_task_ids):
                old_r = version_runs[older_v][tid]
                new_r = version_runs[newer_v][tid]
                delta = round(new_r["score"] - old_r["score"], 4)
                if delta < 0.0:
                    older_beat_newer_tasks.append(
                        {
                            "task_id": tid,
                            "kind": old_r["kind"],
                            "older_version": older_v,
                            "newer_version": newer_v,
                            "older_score": old_r["score"],
                            "newer_score": new_r["score"],
                            "delta": delta,
                            "older_unattended_clean": _unattended_clean(old_r),
                            "newer_unattended_clean": _unattended_clean(new_r),
                        }
                    )

    first_summary = version_summaries[0]
    last_summary = version_summaries[-1]
    cumulative_mean_gain = round(last_summary["mean_score"] - first_summary["mean_score"], 4)
    cumulative_deltas = [
        round(version_runs[ver_order[-1]][tid]["score"] - version_runs[ver_order[0]][tid]["score"], 4)
        for tid in sorted(seen_task_ids)
    ]
    cumulative_worst_regression = round(min(min(cumulative_deltas), 0.0), 4)

    experience_compounded = (
        cumulative_mean_gain > 0.0
        and cumulative_worst_regression >= 0.0
        and all(t["mean_gain"] >= 0.0 for t in transitions)
    )

    report = {
        "schema": SCHEMA_VERSION,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "release_sequence": ver_order,
        "locked_environment": {
            "target_model": str(locked_environment["target_model"]),
            "target_harness": str(locked_environment["target_harness"]),
            "tools": list(locked_environment["tools"]),
            "environment_id": str(locked_environment["environment_id"]),
            "evaluator_version": str(locked_environment["evaluator_version"]),
            "budget_usd": float(locked_environment["budget_usd"]),
            "persistent_learning": False,
            "holdout_excluded_from_update_loop": True,
        },
        "holdout_integrity": {
            "latest_snapshot_freeze_at": latest_freeze_at.isoformat().replace("+00:00", "Z"),
            "all_tasks_added_strictly_after_freeze": True,
            "tasks_total": len(normalized_tasks),
            "recovery_tasks_total": sum(1 for t in normalized_tasks if t["kind"] == "recovery"),
            "recovery_blank_silent_terminal_enforced": True,
        },
        "versions": version_summaries,
        "transitions": transitions,
        "compounding_summary": {
            "from_version": ver_order[0],
            "to_version": ver_order[-1],
            "cumulative_mean_gain": cumulative_mean_gain,
            "cumulative_worst_case_regression": cumulative_worst_regression,
            "older_beat_newer_total": len(older_beat_newer_tasks),
            "experience_compounded_without_regression": experience_compounded,
        },
        "older_beat_newer_tasks": older_beat_newer_tasks,
        "lifecycle_spend_usd": {
            "discovery_cost_usd": round(total_discovery_usd, 4),
            "verification_cost_usd": round(total_verification_usd, 4),
            "maintenance_cost_usd": round(total_maintenance_usd, 4),
            "total_lifecycle_usd": round(
                total_discovery_usd + total_verification_usd + total_maintenance_usd, 4
            ),
        },
    }
    _validate_customer_safe(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean-snapshot Skill release comparator (v1 -> v2 -> v3)")
    parser.add_argument("--input", required=True, help="JSON manifest with releases, tasks, locked_environment, results_by_version")
    parser.add_argument("--output", help="Optional output JSON path")
    args = parser.parse_args(argv)

    spec = json.loads(Path(args.input).read_text(encoding="utf-8"))
    report = evaluate_clean_snapshot_releases(
        releases=spec["releases"],
        tasks=spec["tasks"],
        locked_environment=spec["locked_environment"],
        results_by_version=spec["results_by_version"],
    )
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

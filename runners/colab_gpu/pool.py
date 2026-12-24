"""Multi-VM Parallel Colab Pool, Warm Reuse & Successive Halving (`uplift.colab_pool.v1`).

Unlocks 10x throughput on Google Colab Pro+ Compute Unit balances by running
1..8 isolated `ColabSession` VMs concurrently (each with its own `--config`
JSON and per-worker journal), coordinated by:
  - A thread-safe shared write-ahead `spend_pool.json` ledger with a hard
    pool-wide `max_cu` emergency brake that stops ALL active VMs immediately
    on breach or SIGINT/SIGTERM.
  - Warm VM reuse across multi-task queues (`warm_bootstrap.py` runs ONCE per
    VM, then that warm VM drains multiple tasks with zero cold boot penalty).
  - Tiered compute routing + Successive Halving (`8 -> 2` screening -> finalist
    escalation) so cheap CPU/T4/L4 workers screen many hypotheses in parallel
    and only top survivors consume heavier compute.
  - Deterministic `backend="local"` mode sharing the exact same orchestration,
    Successive Halving, and ledger code paths for offline tests & local runs.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import math
import os
import queue
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

try:
    from .fenced_recovery import FencedRecoveryController
    from .session import (
        AUTO_GPU_ORDER,
        SCREENING_GPU_ORDER,
        VALID_GPU_CHOICES,
        ColabBudgetExceeded,
        ColabError,
        ColabSession,
        _atomic_write_json,
        inspect_dropped_session_recovery,
        read_usage,
        reported_session_gpu,
    )
    from .warm_bootstrap import ensure_warm_environment
except ImportError:
    from fenced_recovery import FencedRecoveryController  # type: ignore[no-redef]
    from session import (  # type: ignore[no-redef]
        AUTO_GPU_ORDER,
        SCREENING_GPU_ORDER,
        VALID_GPU_CHOICES,
        ColabBudgetExceeded,
        ColabError,
        ColabSession,
        _atomic_write_json,
        inspect_dropped_session_recovery,
        read_usage,
        reported_session_gpu,
    )
    from warm_bootstrap import ensure_warm_environment  # type: ignore[no-redef]

SCHEMA_VERSION = "uplift.colab_pool.v1"
POOL_LEDGER_FILENAME = "spend_pool.json"
MAX_POOL_WORKERS = 8


class PoolBudgetExceeded(ColabBudgetExceeded):
    """Raised when combined Compute Unit spend across the pool hits `max_cu`."""


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _normalize_ts(ts: float | int | str | datetime.datetime | None) -> float | None:
    if ts is None or isinstance(ts, bool):
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, datetime.datetime):
        return ts.timestamp()
    if isinstance(ts, str):
        raw = ts.strip()
        if not raw:
            return None
        try:
            return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def check_poll_freshness(
    worker_launched_at: float | int | str | datetime.datetime,
    latest_poll_at: float | int | str | datetime.datetime | None,
    reported_active_workers: int = 0,
) -> dict[str, Any]:
    """Graduated Environment Guard 1 (Poll-Freshness Guard — strictly read-only).

    Refuses replacement worker launch when `latest_poll_at` is missing or older
    than `worker_launched_at` — forces a fresh poll first.
    """
    launched = _normalize_ts(worker_launched_at)
    polled = _normalize_ts(latest_poll_at)

    if launched is None or polled is None or polled < launched:
        return {
            "status": "stale_poll",
            "allow_replacement": False,
            "action": "force_fresh_poll_first",
            "stale_poll": True,
            "worker_launched_at": worker_launched_at,
            "latest_poll_at": latest_poll_at,
            "reported_active_workers": int(reported_active_workers),
            "reason": (
                "Latest health/session poll is older than worker launch timestamp; "
                "refuse replacement launch and force a fresh poll first."
            ),
        }

    if int(reported_active_workers) > 0:
        return {
            "status": "worker_active",
            "allow_replacement": False,
            "action": "keep_running",
            "stale_poll": False,
            "worker_launched_at": worker_launched_at,
            "latest_poll_at": latest_poll_at,
            "reported_active_workers": int(reported_active_workers),
            "reason": "Fresh post-launch poll confirms active workers; do not launch a replacement.",
        }

    return {
        "status": "fresh_zero",
        "allow_replacement": True,
        "action": "allow_replacement",
        "stale_poll": False,
        "worker_launched_at": worker_launched_at,
        "latest_poll_at": latest_poll_at,
        "reported_active_workers": 0,
        "reason": "Fresh post-launch poll confirms zero active workers; replacement permitted.",
    }


@dataclass(frozen=True)
class StageConfig:
    """One round in a Successive Halving multi-stage tournament."""

    name: str
    keep_top_k: int
    gpu: str | None = None
    workers: int = 4
    high_mem: bool = False
    budget_tag: str = "screen"
    bootstrap_profile: str | None = None


@dataclass
class PoolTaskResult:
    task_id: str
    worker_id: str
    session_name: str
    gpu: str
    ok: bool
    elapsed_seconds: float
    value: Any = None
    error: str | None = None
    bootstrap_cache_hit: bool = False
    vm_reused: bool = False


class _LocalWorkerSession:
    """Offline drop-in session stand-in for `backend='local'` tests & dry runs."""

    def __init__(self, worker_id: str, state_dir: Path, gpu: str | None = None) -> None:
        self.name = f"local-{worker_id}-{uuid.uuid4().hex[:6]}"
        self.provider = "local"
        self.gpu = "LOCAL_CPU"
        self.requested_gpu = gpu or "LOCAL_CPU"
        self.base_dir = state_dir
        self.config_path = state_dir / f"{self.name}.json"
        self.started = False
        self.stopped = False
        self.started_at = time.monotonic()
        self.stopped_at: float | None = None

    def __enter__(self) -> _LocalWorkerSession:
        self.started = True
        self.started_at = time.monotonic()
        return self

    def stop(self, *, status_override: str | None = None) -> None:
        self.stopped = True
        self.stopped_at = time.monotonic()

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.stop()

    def telemetry(self) -> dict[str, Any]:
        end_t = self.stopped_at if self.stopped_at is not None else time.monotonic()
        return {
            "session": self.name,
            "requested_gpu": self.requested_gpu,
            "gpu": reported_session_gpu(self),
            "elapsed_seconds": round(end_t - self.started_at, 3),
        }


def _resolve_gpu_choice(gpu: str | None) -> str | None:
    if gpu is None or gpu == "CPU":
        return None
    if gpu == "screening":
        return SCREENING_GPU_ORDER[0]
    if gpu not in VALID_GPU_CHOICES:
        raise ColabError(f"Unsupported pool GPU {gpu!r}; choose None, 'CPU', 'screening', or {VALID_GPU_CHOICES}")
    return gpu


class ColabPool:
    """Orchestrates 1..8 parallel isolated Colab VMs with warm reuse and hard `max_cu` safety."""

    def __init__(
        self,
        *,
        workers: int = 4,
        gpu: str | None = None,
        high_mem: bool = False,
        max_cu: float = 20.0,
        state_dir: Path | str | None = None,
        prefix: str = "ufpool",
        bootstrap_profile: str | None = None,
        bootstrap_kwargs: dict[str, Any] | None = None,
        backend: str = "colab",
        budget_poll_seconds: float = 45.0,
        assign_wait_seconds: float = 600.0,
        usage_reader: Callable[[], dict[str, float | int | None]] | None = None,
        session_factory: Callable[..., Any] | None = None,
        fenced_recovery_mode: str | None = None,
    ) -> None:
        if workers < 1 or workers > MAX_POOL_WORKERS:
            raise ValueError(f"workers must be between 1 and {MAX_POOL_WORKERS}, got {workers!r}")
        if max_cu <= 0:
            raise ValueError(f"max_cu must be positive, got {max_cu!r}")
        if backend not in ("colab", "local"):
            raise ValueError(f"backend must be 'colab' or 'local', got {backend!r}")

        self.pool_id = f"{prefix}-{uuid.uuid4().hex[:8]}"
        self.workers = int(workers)
        self.requested_gpu = gpu
        self.resolved_gpu = _resolve_gpu_choice(gpu) if backend == "colab" else (gpu or "LOCAL_CPU")
        self.high_mem = bool(high_mem)
        self.max_cu = float(max_cu)
        self.state_dir = Path(state_dir or Path.cwd()).resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.state_dir / POOL_LEDGER_FILENAME
        self.prefix = prefix
        self.bootstrap_profile = bootstrap_profile
        self.bootstrap_kwargs = dict(bootstrap_kwargs or {})
        self.backend = backend
        self.budget_poll_seconds = max(5.0, float(budget_poll_seconds))
        self.assign_wait_seconds = max(0.0, float(assign_wait_seconds))
        self._usage_reader = usage_reader or read_usage
        self._session_factory = session_factory

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._stop_requested = False
        self._signal_received: int | None = None
        self._active_sessions: dict[str, Any] = {}
        self._worker_meta: dict[str, dict[str, Any]] = {}
        self._peak_concurrent = 0
        self._last_budget_check = 0.0
        self.balance_before_cu: float | None = None
        self.balance_after_cu: float | None = None
        self.active_assignments_after: int | None = None
        self.budget_tripped = False
        self.started_at_iso = _utc_iso()
        self._tasks_total = 0
        self._tasks_completed = 0
        self._tasks_failed = 0
        self._warm_open = False
        self._warm_workers: dict[str, dict[str, Any]] = {}
        self._warm_wave_count = 0
        raw_mode = (
            fenced_recovery_mode
            if fenced_recovery_mode is not None
            else os.environ.get("UPLIFT_FENCED_RECOVERY_MODE", "shadow")
        )
        normalized_mode = str(raw_mode or "shadow").strip().lower()
        self._fenced_recovery_mode = normalized_mode if normalized_mode in {"shadow", "canary"} else "shadow"
        self.fenced_recovery = FencedRecoveryController(
            self.state_dir / "fenced_recovery.json",
            mode=self._fenced_recovery_mode,
        )

    def open(self) -> ColabPool:
        """Boot and warm-bootstrap up to `self.workers` persistent VMs for multi-wave reuse.

        Use as a context manager (`with ColabPool(...) as pool: pool.run_batch(...)`) so every
        VM is guaranteed to stop on exit, exception, or `PoolBudgetExceeded`.
        """
        if self._warm_open:
            return self
        self._stop_requested = False
        self._signal_received = None
        self._stop_event.clear()
        if self.backend == "colab" or self._usage_reader is not read_usage:
            before = self._usage_reader()
            if self.balance_before_cu is None and before.get("balance_cu") is not None:
                self.balance_before_cu = float(before["balance_cu"])  # type: ignore[arg-type]
        self._write_ledger("warming")

        def _boot_worker(worker_idx: int) -> None:
            worker_id = f"w{worker_idx + 1}"
            worker_dir = self.state_dir / "workers" / worker_id
            if self.backend == "colab" and self._session_factory is None and worker_idx > 0:
                time.sleep(0.5 * worker_idx)
            if self._should_stop():
                return
            sess = self._create_session(worker_id, worker_dir)
            if self.backend == "colab" and worker_idx > 0 and hasattr(sess, "assign_wait_seconds"):
                sess.assign_wait_seconds = min(float(sess.assign_wait_seconds), 20.0)
            with self._lock:
                self._worker_meta[worker_id] = {
                    "session": sess.name,
                    "config_path": str(getattr(sess, "config_path", "")),
                    "gpu": "unassigned",
                    "status": "starting",
                    "launched_at": time.time(),
                    "launched_at_iso": _utc_iso(),
                    "tasks_handled": 0,
                    "bootstrap_cache_hit": False,
                    "bootstrap_seconds": 0.0,
                }
            try:
                sess.__enter__()
                with self._lock:
                    self._active_sessions[worker_id] = sess
                    if len(self._active_sessions) > self._peak_concurrent:
                        self._peak_concurrent = len(self._active_sessions)
                    self._worker_meta[worker_id]["gpu"] = reported_session_gpu(sess)
                    self._worker_meta[worker_id]["status"] = "warming"
                self.check_pool_budget(force=True)
                bootstrap_info: dict[str, Any] = {}
                if self.bootstrap_profile and self.backend == "colab":
                    bootstrap_info = ensure_warm_environment(
                        sess,
                        profile=self.bootstrap_profile,
                        **self.bootstrap_kwargs,
                    )
                elif self.bootstrap_profile and self.backend == "local":
                    bootstrap_info = {
                        "profile": self.bootstrap_profile,
                        "cache_hit": False,
                        "elapsed_seconds": 0.0,
                        "versions": {"python": sys.version.split()[0]},
                    }
                with self._lock:
                    self._worker_meta[worker_id]["status"] = "active"
                    self._worker_meta[worker_id]["bootstrap_cache_hit"] = bool(
                        bootstrap_info.get("cache_hit", False)
                    )
                    self._worker_meta[worker_id]["bootstrap_seconds"] = float(
                        bootstrap_info.get("elapsed_seconds", 0.0)
                    )
                    self._warm_workers[worker_id] = {
                        "session": sess,
                        "worker_dir": worker_dir,
                        "bootstrap": bootstrap_info,
                        "tasks_handled": 0,
                    }
            except PoolBudgetExceeded:
                self._stop_requested = True
                self._stop_event.set()
                try:
                    sess.stop(status_override="budget_stopped")
                finally:
                    with self._lock:
                        self._active_sessions.pop(worker_id, None)
                raise
            except Exception as exc:
                try:
                    sess.stop()
                finally:
                    with self._lock:
                        self._active_sessions.pop(worker_id, None)
                        self._worker_meta[worker_id]["status"] = "boot_failed"
                        self._worker_meta[worker_id]["error"] = str(exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.workers) as ex:
            futs = [ex.submit(_boot_worker, i) for i in range(self.workers)]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()

        if not self._warm_workers:
            self.close()
            raise ColabError(f"ColabPool {self.pool_id} failed to boot any warm workers.")
        self._warm_open = True
        self._write_ledger("warm_idle")
        return self

    def run_batch(
        self,
        tasks: list[dict[str, Any]],
        worker_fn: Callable[[Any, dict[str, Any], dict[str, Any]], Any],
        *,
        on_task_done: Callable[[PoolTaskResult], None] | None = None,
    ) -> list[PoolTaskResult]:
        """Run a task wave on already-booted warm workers without cold VM restarts."""
        if not self._warm_open:
            return self.map_tasks(tasks, worker_fn, on_task_done=on_task_done)
        if not tasks:
            return []
        self.check_pool_budget(force=True)
        self._warm_wave_count += 1
        with self._lock:
            self._tasks_total += len(tasks)
        self._write_ledger("running")

        work_q: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
        for idx, task in enumerate(tasks):
            work_q.put((idx, task))
        ordered_results: list[PoolTaskResult | None] = [None] * len(tasks)
        fatal_budget_exc: list[BaseException] = []
        worker_ids = sorted(self._warm_workers.keys())

        def _drain_worker(worker_id: str) -> None:
            wrec = self._warm_workers[worker_id]
            sess = wrec["session"]
            worker_dir = wrec["worker_dir"]
            bootstrap_info = wrec["bootstrap"]
            while not self._should_stop():
                try:
                    idx, task = work_q.get_nowait()
                except queue.Empty:
                    break
                task_id = str(task.get("task_id") or task.get("id") or f"task_{idx}")
                vm_reused = wrec["tasks_handled"] > 0
                t0 = time.monotonic()
                try:
                    self.check_pool_budget(force=False)
                    ctx = {
                        "worker_id": worker_id,
                        "worker_dir": worker_dir,
                        "vm_reused": vm_reused,
                        "warm_wave": self._warm_wave_count,
                        "bootstrap": bootstrap_info,
                    }
                    val = worker_fn(sess, task, ctx)
                    elapsed = round(time.monotonic() - t0, 3)
                    res = PoolTaskResult(
                        task_id=task_id,
                        worker_id=worker_id,
                        session_name=sess.name,
                        gpu=reported_session_gpu(sess),
                        ok=True,
                        elapsed_seconds=elapsed,
                        value=val,
                        bootstrap_cache_hit=bool(bootstrap_info.get("cache_hit", False) or vm_reused),
                        vm_reused=vm_reused,
                    )
                    wrec["tasks_handled"] += 1
                    with self._lock:
                        self._tasks_completed += 1
                        self._worker_meta[worker_id]["tasks_handled"] = wrec["tasks_handled"]
                except PoolBudgetExceeded as exc:
                    fatal_budget_exc.append(exc)
                    self._stop_requested = True
                    self._stop_event.set()
                    elapsed = round(time.monotonic() - t0, 3)
                    res = PoolTaskResult(
                        task_id=task_id,
                        worker_id=worker_id,
                        session_name=sess.name,
                        gpu=reported_session_gpu(sess),
                        ok=False,
                        elapsed_seconds=elapsed,
                        error=str(exc),
                        bootstrap_cache_hit=True,
                        vm_reused=vm_reused,
                    )
                    with self._lock:
                        self._tasks_failed += 1
                    ordered_results[idx] = res
                    work_q.task_done()
                    break
                except Exception as exc:
                    elapsed = round(time.monotonic() - t0, 3)
                    res = PoolTaskResult(
                        task_id=task_id,
                        worker_id=worker_id,
                        session_name=sess.name,
                        gpu=reported_session_gpu(sess),
                        ok=False,
                        elapsed_seconds=elapsed,
                        error=str(exc),
                        bootstrap_cache_hit=bool(bootstrap_info.get("cache_hit", False) or vm_reused),
                        vm_reused=vm_reused,
                    )
                    wrec["tasks_handled"] += 1
                    with self._lock:
                        self._tasks_failed += 1
                        self._worker_meta[worker_id]["tasks_handled"] = wrec["tasks_handled"]
                ordered_results[idx] = res
                if on_task_done is not None:
                    on_task_done(res)
                work_q.task_done()
                if not self._should_stop():
                    self._write_ledger("running")

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(worker_ids)) as ex:
            futs = [ex.submit(_drain_worker, wid) for wid in worker_ids]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()

        if self.backend == "colab" or self._usage_reader is not read_usage:
            try:
                live = self._usage_reader()
                with self._lock:
                    if live.get("balance_cu") is not None:
                        self.balance_after_cu = float(live["balance_cu"])  # type: ignore[arg-type]
                    if live.get("active_assignments") is not None:
                        self.active_assignments_after = int(live["active_assignments"])  # type: ignore[arg-type]
            except Exception:
                pass

        if fatal_budget_exc:
            self.close()
            raise fatal_budget_exc[0]

        self._write_ledger("warm_idle")
        return [
            r
            if r is not None
            else PoolTaskResult(
                task_id=str(tasks[i].get("task_id") or f"task_{i}"),
                worker_id="none",
                session_name="none",
                gpu="unassigned",
                ok=False,
                elapsed_seconds=0.0,
                error="No warm pool worker was available to execute task.",
            )
            for i, r in enumerate(ordered_results)
        ]

    def close(self) -> None:
        """Stop all persistent warm workers and finalize the pool CU ledger."""
        try:
            self.stop_all_workers()
            if self.backend == "colab" or self._usage_reader is not read_usage:
                try:
                    after = self._usage_reader()
                    with self._lock:
                        if after.get("balance_cu") is not None:
                            self.balance_after_cu = float(after["balance_cu"])  # type: ignore[arg-type]
                        if after.get("active_assignments") is not None:
                            self.active_assignments_after = int(after["active_assignments"])  # type: ignore[arg-type]
                except Exception:
                    pass
        finally:
            self._warm_open = False
            self._warm_workers.clear()
            status = "budget_stopped" if self.budget_tripped else ("completed_with_errors" if self._tasks_failed else "completed")
            self._write_ledger(status)

    def __enter__(self) -> ColabPool:
        return self.open()

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def _compute_used_cu(self, current_balance: float | None = None) -> float | None:
        bal = self.balance_after_cu if current_balance is None else current_balance
        if self.balance_before_cu is not None and bal is not None:
            return round(max(0.0, self.balance_before_cu - bal), 4)
        return None

    def _assigned_gpu(self) -> str:
        devices = {worker["gpu"] for worker in self._worker_meta.values()} - {"unassigned"}
        return "mixed" if len(devices) > 1 else next(iter(devices), "unassigned")

    def _write_ledger(self, status: str) -> None:
        with self._lock:
            payload = {
                "schema": SCHEMA_VERSION,
                "pool_id": self.pool_id,
                "provider": self.backend,
                "status": status,
                "pid": os.getpid(),
                "requested_workers": self.workers,
                "peak_concurrent_workers": self._peak_concurrent,
                "requested_gpu": self.requested_gpu or "CPU",
                "resolved_gpu": self._assigned_gpu(),
                "high_mem": self.high_mem,
                "started_at": self.started_at_iso,
                "updated_at": _utc_iso(),
                "tasks_total": self._tasks_total,
                "tasks_completed": self._tasks_completed,
                "tasks_failed": self._tasks_failed,
                "balance_before_cu": self.balance_before_cu,
                "balance_after_cu": self.balance_after_cu,
                "compute_units_used": self._compute_used_cu(),
                "active_assignments_after": self.active_assignments_after,
                "max_cu": self.max_cu,
                "budget_tripped": self.budget_tripped,
                "workers": dict(self._worker_meta),
            }
            _atomic_write_json(self.ledger_path, payload)

    def _should_stop(self) -> bool:
        return self._stop_requested or self._stop_event.is_set()

    def stop_all_workers(self, *, status_override: str | None = None) -> None:
        """Emergency-stop every active session currently tracked by this pool."""
        self._stop_requested = True
        self._stop_event.set()
        with self._lock:
            sessions = list(self._active_sessions.items())
        for wid, sess in sessions:
            stopped = False
            try:
                sess.stop(status_override=status_override)
                stopped = getattr(sess, "stopped", True)
            except Exception as exc:  # pragma: no cover - defensive cleanup
                sys.stderr.write(f"Warning: failed stopping pool worker {wid}: {exc}\n")
                sys.stderr.flush()
            with self._lock:
                if wid in self._worker_meta:
                    self._worker_meta[wid]["status"] = (status_override or "stopped") if stopped else "stop_failed"
                self._active_sessions.pop(wid, None)

    def check_pool_budget(self, *, force: bool = False) -> float | None:
        """Check pool-wide Colab CU burn against `max_cu`. Stops ALL workers on breach."""
        if self.backend != "colab" and self._usage_reader is read_usage:
            return None
        now = time.monotonic()
        with self._lock:
            if self.budget_tripped:
                raise PoolBudgetExceeded(
                    f"ColabPool {self.pool_id} already tripped max_cu={self.max_cu:.2f} CU brake."
                )
            if not force and (now - self._last_budget_check) < self.budget_poll_seconds:
                return None
            self._last_budget_check = now
            before = self.balance_before_cu

        if before is None:
            return None
        live = self._usage_reader()
        bal = live.get("balance_cu")
        if bal is None:
            return None
        used = round(max(0.0, before - float(bal)), 4)
        if used >= self.max_cu:
            with self._lock:
                self.budget_tripped = True
                self.balance_after_cu = float(bal)
            self.stop_all_workers(status_override="budget_stopped")
            self._write_ledger("budget_stopped")
            raise PoolBudgetExceeded(
                f"ColabPool {self.pool_id} hit pool-wide max_cu hard brake ({used:.2f} >= {self.max_cu:.2f} CU); stop requested for all active VMs."
            )
        return used

    def _create_session(self, worker_id: str, worker_dir: Path) -> Any:
        worker_dir.mkdir(parents=True, exist_ok=True)
        if self._session_factory is not None:
            return self._session_factory(
                worker_id=worker_id,
                gpu=self.resolved_gpu,
                high_mem=self.high_mem,
                state_dir=worker_dir,
                config_path=worker_dir / f"{worker_id}-colab.json",
                journal_path=worker_dir / "spend.json",
                max_cu=self.max_cu,
            )
        if self.backend == "local":
            return _LocalWorkerSession(worker_id=worker_id, state_dir=worker_dir, gpu=self.resolved_gpu)
        return ColabSession(
            gpu=self.resolved_gpu,
            prefix=f"{self.prefix}-{worker_id}",
            state_dir=worker_dir,
            config_path=worker_dir / f"{worker_id}-colab.json",
            journal_path=worker_dir / "spend.json",
            high_mem=self.high_mem,
            max_cu=self.max_cu,
            assign_wait_seconds=self.assign_wait_seconds,
            install_signal_handlers=False,
        )

    def rollback_fenced_recovery_to_shadow(self) -> dict[str, Any]:
        """Instant rollback switch reverting live ColabPool recovery fencing back to shadow mode."""
        self._fenced_recovery_mode = "shadow"
        return self.fenced_recovery.rollback_to_shadow()

    def record_ambiguous_launch(
        self, job_id: str, *, dispatch_key: str, error: str = "ack_timeout"
    ) -> dict[str, Any]:
        """Mark an ambiguous provider launch ACK so blind retries stay blocked until reconciled (R27)."""
        return self.fenced_recovery.record_launch_ambiguous(job_id, dispatch_key=dispatch_key, error=error)

    def reconcile_ambiguous_launch(
        self,
        job_id: str,
        *,
        dispatch_key: str,
        provider_status: str,
        remote_handle: str | None = None,
    ) -> dict[str, Any]:
        """Reconcile an ambiguous launch against authoritative provider state (R27)."""
        return self.fenced_recovery.reconcile_dispatch(
            job_id,
            dispatch_key=dispatch_key,
            provider_status=provider_status,
            remote_handle=remote_handle,
        )

    def record_delivery_failure(self, job_id: str, *, error: str) -> dict[str, Any]:
        """Isolate a failed delivery to delivery-only retry without triggering compute rebuild (R30)."""
        return self.fenced_recovery.record_delivery_failure(job_id, error=error)

    def attempt_job_close(
        self,
        job_id: str,
        *,
        active_workers: int,
        pending_launches: int = 0,
        pending_descendants: int = 0,
    ) -> dict[str, Any]:
        """Confirm full quiescence before closing a completed job (R29)."""
        return self.fenced_recovery.attempt_close(
            job_id,
            active_workers=active_workers,
            pending_launches=pending_launches,
            pending_descendants=pending_descendants,
        )

    def evaluate_replacement_guard(
        self,
        worker_id: str,
        *,
        latest_poll_at: float | int | str | datetime.datetime | None,
        reported_active_workers: int = 0,
        worker_launched_at: float | int | str | datetime.datetime | None = None,
        fresh_poll_fn: Callable[[], tuple[float | int | str | datetime.datetime, int]] | None = None,
        job_id: str | None = None,
        dispatch_key: str | None = None,
        expected_generation: int | None = None,
        reserve_cents: int = 0,
        spend_cap_cents: int = 20_000,
        covers_tree: bool = True,
        pending_launches: int = 0,
        pending_descendants: int = 0,
        checkpoint_advancing: bool = False,
        reusable_archive_intact: bool = False,
    ) -> dict[str, Any]:
        """Enforce Poll-Freshness Guard + FencedRecovery (shadow by default, opt-in canary)."""
        with self._lock:
            recorded_launch = (self._worker_meta.get(worker_id) or {}).get("launched_at")
        launch_ts = worker_launched_at if worker_launched_at is not None else recorded_launch
        effective_launch = launch_ts if launch_ts is not None else time.time()
        effective_poll = latest_poll_at
        effective_active = reported_active_workers
        decision = check_poll_freshness(
            effective_launch,
            effective_poll,
            reported_active_workers=effective_active,
        )
        decision["worker_id"] = worker_id
        decision["forced_fresh_poll"] = False

        if decision["status"] == "stale_poll" and fresh_poll_fn is not None:
            fresh_ts, fresh_active = fresh_poll_fn()
            effective_poll = fresh_ts
            effective_active = fresh_active
            decision = check_poll_freshness(
                effective_launch,
                fresh_ts,
                reported_active_workers=fresh_active,
            )
            decision["worker_id"] = worker_id
            decision["forced_fresh_poll"] = True

        # Wire FencedRecovery (shadow mode observes & audits without breaking existing callers;
        # canary mode enforces generation CAS, spend cap, ambiguous-ACK freeze & archive guards).
        fenced_job_id = job_id or f"{self.pool_id}:{worker_id}"
        job_rec = self.fenced_recovery.register_job(fenced_job_id, spend_cap_cents=spend_cap_cents)
        eff_gen = expected_generation if expected_generation is not None else int(job_rec["generation"])
        eff_key = dispatch_key or f"{fenced_job_id}:gen-{eff_gen}:replace"
        fenced_res = self.fenced_recovery.request_replacement(
            fenced_job_id,
            expected_generation=eff_gen,
            dispatch_key=eff_key,
            reserve_cents=reserve_cents,
            worker_launched_at=effective_launch,
            latest_poll_at=effective_poll,
            covers_tree=covers_tree,
            active_workers=effective_active,
            pending_launches=pending_launches,
            pending_descendants=pending_descendants,
            checkpoint_advancing=checkpoint_advancing,
            reusable_archive_intact=reusable_archive_intact,
        )
        decision["fenced_recovery"] = fenced_res
        if self.fenced_recovery.mode == "canary" and not fenced_res.get("authorized", False):
            decision["allow_replacement"] = False
            decision["status"] = "fenced_recovery_blocked"
            decision["action"] = "hold_replacement"
            decision["reason"] = f"FencedRecovery canary blocked replacement ({fenced_res.get('reason')})."
        return decision

    @staticmethod
    def inspect_dropped_session_recovery(
        archive_path: str | Path | None,
        *,
        expected_sha256: str | None = None,
        checkpoint_history: list[Any] | None = None,
    ) -> dict[str, Any]:
        """Graduated Intact-Archive Recovery Guard exposed directly on ColabPool."""
        return inspect_dropped_session_recovery(
            archive_path,
            expected_sha256=expected_sha256,
            checkpoint_history=checkpoint_history,
        )

    def public_telemetry(self) -> dict[str, Any]:
        """Return strictly cost-scrubbed pool telemetry safe for external/customer reports."""
        with self._lock:
            workers_pub = [
                {
                    "worker_id": wid,
                    "gpu": meta.get("gpu", "unassigned"),
                    "status": meta.get("status"),
                    "tasks_handled": meta.get("tasks_handled", 0),
                    "bootstrap_cache_hit": bool(meta.get("bootstrap_cache_hit", False)),
                    "bootstrap_seconds": meta.get("bootstrap_seconds", 0.0),
                }
                for wid, meta in sorted(self._worker_meta.items())
            ]
            return {
                "schema": SCHEMA_VERSION,
                "pool_id": self.pool_id,
                "backend": self.backend,
                "requested_workers": self.workers,
                "peak_concurrent_workers": self._peak_concurrent,
                "gpu": self._assigned_gpu(),
                "tasks_total": self._tasks_total,
                "tasks_completed": self._tasks_completed,
                "tasks_failed": self._tasks_failed,
                "fenced_recovery_mode": self.fenced_recovery.mode,
                "workers": workers_pub,
            }

    def map_tasks(
        self,
        tasks: list[dict[str, Any]],
        worker_fn: Callable[[Any, dict[str, Any], dict[str, Any]], Any],
        *,
        on_task_done: Callable[[PoolTaskResult], None] | None = None,
    ) -> list[PoolTaskResult]:
        """Run a fresh batch. Worker details describe this batch, task counts span the pool."""
        if not tasks:
            return []

        self._stop_requested = False
        self._signal_received = None
        self._stop_event.clear()
        with self._lock:
            self._worker_meta.clear()
            self._tasks_total += len(tasks)

        if self.backend == "colab" or self._usage_reader is not read_usage:
            before = self._usage_reader()
            if self.balance_before_cu is None and before.get("balance_cu") is not None:
                self.balance_before_cu = float(before["balance_cu"])  # type: ignore[arg-type]

        self._write_ledger("running")

        prev_sigterm = None
        prev_sigint = None
        in_main = threading.current_thread() is threading.main_thread()
        status = "failed"
        teardown_started = False
        signal_exit_raised = False

        def _on_signal(signum: int, _frame: Any) -> None:
            nonlocal status
            # Signal-safe: never acquire self._lock or threading primitives here (deadlock risk).
            self._signal_received = signum
            self._stop_requested = True
            status = "signal_stopped"
            if not teardown_started:
                raise SystemExit(128 + signum)

        work_q: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
        for idx, task in enumerate(tasks):
            work_q.put((idx, task))

        ordered_results: list[PoolTaskResult | None] = [None] * len(tasks)
        fatal_budget_exc: list[BaseException] = []
        n_workers = min(self.workers, len(tasks))

        def _worker_loop(worker_idx: int) -> None:
            worker_id = f"w{worker_idx + 1}"
            worker_dir = self.state_dir / "workers" / worker_id
            # Slight boot stagger avoids simultaneous Colab assignment burst races (skipped for injected test factories).
            if self.backend == "colab" and self._session_factory is None and worker_idx > 0:
                time.sleep(0.5 * worker_idx)
            # If queue is already drained before this worker even allocates a VM, exit cleanly.
            if self._should_stop() or work_q.empty():
                return
            sess = self._create_session(worker_id, worker_dir)
            # If other pool workers are already active, cap slot wait so excess workers above
            # Colab's concurrent-assignment ceiling bow out cleanly instead of stalling.
            if self.backend == "colab" and worker_idx > 0 and hasattr(sess, "assign_wait_seconds"):
                sess.assign_wait_seconds = min(float(sess.assign_wait_seconds), 20.0)
            bootstrap_info: dict[str, Any] = {}
            tasks_handled = 0

            with self._lock:
                self._worker_meta[worker_id] = {
                    "session": sess.name,
                    "config_path": str(getattr(sess, "config_path", "")),
                    "gpu": "unassigned",
                    "status": "starting",
                    "launched_at": time.time(),
                    "launched_at_iso": _utc_iso(),
                    "tasks_handled": 0,
                    "bootstrap_cache_hit": False,
                    "bootstrap_seconds": 0.0,
                }
            if not self._should_stop():
                self._write_ledger("running")

            try:
                sess.__enter__()
                with self._lock:
                    self._active_sessions[worker_id] = sess
                    if len(self._active_sessions) > self._peak_concurrent:
                        self._peak_concurrent = len(self._active_sessions)
                    self._worker_meta[worker_id]["gpu"] = reported_session_gpu(sess)
                    self._worker_meta[worker_id]["status"] = "warming"
                if not self._should_stop():
                    self._write_ledger("running")

                self.check_pool_budget(force=True)

                # Skip expensive warm bootstrap if faster workers already drained the entire queue.
                if self._should_stop() or work_q.empty():
                    return

                if self.bootstrap_profile and self.backend == "colab":
                    bootstrap_info = ensure_warm_environment(
                        sess,
                        profile=self.bootstrap_profile,
                        **self.bootstrap_kwargs,
                    )
                elif self.bootstrap_profile and self.backend == "local":
                    bootstrap_info = {
                        "profile": self.bootstrap_profile,
                        "cache_hit": False,
                        "elapsed_seconds": 0.0,
                        "versions": {"python": sys.version.split()[0]},
                    }

                with self._lock:
                    self._worker_meta[worker_id]["status"] = "active"
                    self._worker_meta[worker_id]["bootstrap_cache_hit"] = bool(
                        bootstrap_info.get("cache_hit", False)
                    )
                    self._worker_meta[worker_id]["bootstrap_seconds"] = float(
                        bootstrap_info.get("elapsed_seconds", 0.0)
                    )
                if not self._should_stop():
                    self._write_ledger("running")

                while not self._should_stop():
                    try:
                        idx, task = work_q.get_nowait()
                    except queue.Empty:
                        break

                    task_id = str(task.get("task_id") or task.get("id") or f"task_{idx}")
                    vm_reused = tasks_handled > 0
                    t0 = time.monotonic()
                    try:
                        self.check_pool_budget(force=False)
                        ctx = {
                            "worker_id": worker_id,
                            "worker_dir": worker_dir,
                            "vm_reused": vm_reused,
                            "bootstrap": bootstrap_info,
                        }
                        val = worker_fn(sess, task, ctx)
                        elapsed = round(time.monotonic() - t0, 3)
                        res = PoolTaskResult(
                            task_id=task_id,
                            worker_id=worker_id,
                            session_name=sess.name,
                            gpu=reported_session_gpu(sess),
                            ok=True,
                            elapsed_seconds=elapsed,
                            value=val,
                            bootstrap_cache_hit=bool(bootstrap_info.get("cache_hit", False) or vm_reused),
                            vm_reused=vm_reused,
                        )
                        tasks_handled += 1
                        with self._lock:
                            self._tasks_completed += 1
                            self._worker_meta[worker_id]["tasks_handled"] = tasks_handled
                    except PoolBudgetExceeded as exc:
                        fatal_budget_exc.append(exc)
                        self._stop_requested = True
                        self._stop_event.set()
                        elapsed = round(time.monotonic() - t0, 3)
                        res = PoolTaskResult(
                            task_id=task_id,
                            worker_id=worker_id,
                            session_name=sess.name,
                            gpu=reported_session_gpu(sess),
                            ok=False,
                            elapsed_seconds=elapsed,
                            error=str(exc),
                            bootstrap_cache_hit=bool(bootstrap_info.get("cache_hit", False) or vm_reused),
                            vm_reused=vm_reused,
                        )
                        with self._lock:
                            self._tasks_failed += 1
                        ordered_results[idx] = res
                        work_q.task_done()
                        break
                    except Exception as exc:
                        elapsed = round(time.monotonic() - t0, 3)
                        res = PoolTaskResult(
                            task_id=task_id,
                            worker_id=worker_id,
                            session_name=sess.name,
                            gpu=reported_session_gpu(sess),
                            ok=False,
                            elapsed_seconds=elapsed,
                            error=str(exc),
                            bootstrap_cache_hit=bool(bootstrap_info.get("cache_hit", False) or vm_reused),
                            vm_reused=vm_reused,
                        )
                        tasks_handled += 1
                        with self._lock:
                            self._tasks_failed += 1
                            self._worker_meta[worker_id]["tasks_handled"] = tasks_handled

                    ordered_results[idx] = res
                    if on_task_done is not None:
                        on_task_done(res)
                    work_q.task_done()
                    if not self._should_stop():
                        self._write_ledger("running")
            except PoolBudgetExceeded as exc:
                fatal_budget_exc.append(exc)
                self._stop_requested = True
                self._stop_event.set()
            except Exception as exc:
                # Worker failed to boot or bootstrap; mark status and let remaining workers drain queue.
                with self._lock:
                    self._worker_meta[worker_id]["status"] = "boot_failed"
                    self._worker_meta[worker_id]["error"] = str(exc)
                if not self._should_stop():
                    self._write_ledger("running")
            finally:
                stopped = False
                stop_override = "signal_stopped" if self._signal_received is not None else None
                try:
                    sess.stop(status_override=stop_override)
                    stopped = getattr(sess, "stopped", True)
                finally:
                    with self._lock:
                        self._active_sessions.pop(worker_id, None)
                        worker = self._worker_meta[worker_id]
                        if worker["gpu"] != "unassigned" and not stopped:
                            worker["status"] = "stop_failed"
                        elif worker["status"] in ("active", "warming"):
                            worker["status"] = stop_override or "stopped"
                    if not self._should_stop():
                        self._write_ledger("running")

        batch_finished = False
        ex: concurrent.futures.ThreadPoolExecutor | None = None
        try:
            if in_main:
                prev_sigterm = signal.signal(signal.SIGTERM, _on_signal)
                prev_sigint = signal.signal(signal.SIGINT, _on_signal)
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=n_workers)
            futures = [ex.submit(_worker_loop, i) for i in range(n_workers)]
            for fut in concurrent.futures.as_completed(futures):
                fut.result()
            batch_finished = True
            if not fatal_budget_exc and not self._should_stop():
                # All workers have joined. Missing rows become failed results below.
                with self._lock:
                    self._tasks_failed += ordered_results.count(None)
        except KeyboardInterrupt:
            status = "signal_stopped"
            self._stop_requested = True
            signal_exit_raised = True
            raise
        except SystemExit:
            if self._signal_received is not None:
                status = "signal_stopped"
                self._stop_requested = True
                signal_exit_raised = True
            raise
        finally:
            teardown_started = True
            try:
                stop_override = (
                    "signal_stopped"
                    if (status == "signal_stopped" or self._signal_received is not None)
                    else None
                )
                self.stop_all_workers(status_override=stop_override)
                if ex is not None:
                    ex.shutdown(wait=True, cancel_futures=True)
                # Catch any worker that entered _active_sessions just before ex.shutdown drained.
                self.stop_all_workers(status_override=stop_override)
                if self.backend == "colab" or self._usage_reader is not read_usage:
                    try:
                        after = self._usage_reader()
                        with self._lock:
                            if after.get("balance_cu") is not None:
                                self.balance_after_cu = float(after["balance_cu"])  # type: ignore[arg-type]
                            if after.get("active_assignments") is not None:
                                self.active_assignments_after = int(after["active_assignments"])  # type: ignore[arg-type]
                    except Exception as exc:  # pragma: no cover - defensive teardown
                        sys.stderr.write(f"Warning: failed reading pool usage during teardown: {exc}\n")
                        sys.stderr.flush()
                if (
                    batch_finished
                    and not fatal_budget_exc
                    and status != "signal_stopped"
                    and self._signal_received is None
                ):
                    if all(r is not None and r.ok for r in ordered_results):
                        status = "completed"
                    elif any(r is not None for r in ordered_results):
                        status = "completed_with_errors"
                    else:
                        status = "failed"
            finally:
                if in_main:
                    if prev_sigterm is not None:
                        signal.signal(signal.SIGTERM, prev_sigterm)
                    if prev_sigint is not None:
                        signal.signal(signal.SIGINT, prev_sigint)
                with self._lock:
                    has_stop_failed = any(
                        w.get("status") == "stop_failed" for w in self._worker_meta.values()
                    )
                if self.budget_tripped:
                    status = "budget_stopped"
                elif has_stop_failed:
                    status = "stop_failed"
                elif self._signal_received is not None:
                    status = "signal_stopped"
                self._write_ledger(status)

        if self._signal_received is not None and not signal_exit_raised:
            raise SystemExit(128 + self._signal_received)

        if fatal_budget_exc:
            raise fatal_budget_exc[0]

        # Fill any tasks orphaned by all-worker boot failures so callers always see 1:1 results.
        final_results: list[PoolTaskResult] = []
        for idx, res in enumerate(ordered_results):
            if res is None:
                task_id = str(tasks[idx].get("task_id") or tasks[idx].get("id") or f"task_{idx}")
                final_results.append(
                    PoolTaskResult(
                        task_id=task_id,
                        worker_id="none",
                        session_name="none",
                        gpu="unassigned",
                        ok=False,
                        elapsed_seconds=0.0,
                        error="No pool worker was available to execute task.",
                    )
                )
            else:
                final_results.append(res)
        return final_results


def run_successive_halving(
    candidates: list[dict[str, Any]],
    *,
    stages: list[StageConfig],
    eval_fn: Callable[[Any, dict[str, Any], StageConfig, dict[str, Any]], Any],
    score_fn: Callable[[PoolTaskResult], float],
    state_dir: Path,
    max_cu: float = 20.0,
    backend: str = "colab",
    baseline_ids: tuple[str, ...] = (),
    higher_is_better: bool = True,
    usage_reader: Callable[[], dict[str, float | int | None]] | None = None,
    session_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Execute multi-stage Successive Halving (e.g. `8 -> 2`) across parallel `ColabPool` stages."""
    if not stages:
        raise ValueError("stages must contain at least one StageConfig")
    state_dir = Path(state_dir).resolve()
    state_dir.mkdir(parents=True, exist_ok=True)

    active = list(candidates)
    baseline_set = set(baseline_ids)
    stage_summaries: list[dict[str, Any]] = []
    pruned: list[dict[str, Any]] = []
    remaining_cu = float(max_cu)
    pool_ledgers: list[str] = []

    for stage_idx, stage in enumerate(stages, 1):
        stage_dir = state_dir / f"stage_{stage_idx}_{stage.name}"
        pool = ColabPool(
            workers=min(stage.workers, max(1, len(active))),
            gpu=stage.gpu,
            high_mem=stage.high_mem,
            max_cu=max(0.1, remaining_cu),
            state_dir=stage_dir,
            prefix=f"ufsh{stage_idx}",
            bootstrap_profile=stage.bootstrap_profile,
            backend=backend,
            usage_reader=usage_reader,
            session_factory=session_factory,
        )
        pool_ledgers.append(str(pool.ledger_path))

        def _worker(sess: Any, task: dict[str, Any], ctx: dict[str, Any]) -> Any:
            return eval_fn(sess, task, stage, ctx)

        results = pool.map_tasks(active, _worker)

        used_cu = pool._compute_used_cu()
        if used_cu is not None:
            remaining_cu = max(0.0, remaining_cu - used_cu)

        scored_rows: list[dict[str, Any]] = []
        by_id = {str(c.get("task_id") or c.get("id")): c for c in active}
        for res in results:
            raw_sc = float(score_fn(res)) if res.ok else (float("-inf") if higher_is_better else float("inf"))
            valid_score = res.ok and math.isfinite(raw_sc)
            sort_sc = raw_sc if valid_score else (float("-inf") if higher_is_better else float("inf"))
            scored_rows.append(
                {
                    "id": res.task_id,
                    "ok": res.ok,
                    "score": raw_sc if valid_score else None,
                    "_valid": valid_score,
                    "_sort_score": sort_sc,
                    "worker_id": res.worker_id,
                    "elapsed_seconds": res.elapsed_seconds,
                    "vm_reused": res.vm_reused,
                    "error": res.error,
                    "result": res.value,
                }
            )

        scored_rows.sort(
            key=lambda r: (
                r["_valid"],
                r["_sort_score"] if higher_is_better else -r["_sort_score"],
                r["id"] in baseline_set,
            ),
            reverse=True,
        )

        keep_k = max(1, min(stage.keep_top_k, len(scored_rows)))
        survivor_ids: list[str] = [row["id"] for row in scored_rows[:keep_k]]
        for bid in baseline_ids:
            if bid in by_id and bid not in survivor_ids:
                survivor_ids.append(bid)
        survivor_set = set(survivor_ids)

        pool_report = pool.public_telemetry()
        worker_gpus = {w["worker_id"]: w["gpu"] for w in pool_report["workers"]}
        stage_pruned: list[dict[str, Any]] = []
        for rank, row in enumerate(scored_rows, 1):
            row["gpu"] = worker_gpus.get(row["worker_id"], "unassigned")
            row["rank"] = rank
            row["survived"] = row["id"] in survivor_set
            del row["_valid"]
            del row["_sort_score"]
            if not row["survived"]:
                dead_entry = {
                    "candidate_id": row["id"],
                    "eliminated_at_stage": stage.name,
                    "rank": rank,
                    "score": row["score"],
                    "ok": row["ok"],
                    "error": row["error"],
                    "reason": (
                        f"Execution error: {row['error']}"
                        if not row["ok"]
                        else f"Ranked #{rank}/{len(scored_rows)} below top-{keep_k} Successive Halving cutoff."
                    ),
                }
                stage_pruned.append(dead_entry)
                pruned.append(dead_entry)

        stage_summaries.append(
            {
                "stage_index": stage_idx,
                "stage_name": stage.name,
                "budget_tag": stage.budget_tag,
                "candidates_in": len(active),
                "keep_top_k": keep_k,
                "survivor_ids": survivor_ids,
                "pruned_ids": [p["candidate_id"] for p in stage_pruned],
                "pool": pool_report,
                "leaderboard": scored_rows,
            }
        )

        active = [by_id[cid] for cid in survivor_ids if cid in by_id]
        if len(active) <= 1 and stage_idx < len(stages) and not baseline_set:
            # Continue if more stages are explicitly requested (e.g. held-out verification),
            # since final stage often evaluates survivor(s) on unseen held-out splits.
            pass

    final_leaderboard = stage_summaries[-1]["leaderboard"]
    valid_rows = [r for r in final_leaderboard if r["ok"] and r["score"] is not None]
    non_baseline = [r for r in valid_rows if r["id"] not in baseline_set]
    top_challenger_row = non_baseline[0] if non_baseline else None
    winner_row = valid_rows[0] if valid_rows else None

    return {
        "schema": SCHEMA_VERSION,
        "stages": stage_summaries,
        "survivors": [r["id"] for r in final_leaderboard],
        "winner": winner_row,
        "top_challenger": top_challenger_row,
        "pruned_dead_ends": pruned,
        "internal_pool_ledgers": pool_ledgers,
    }

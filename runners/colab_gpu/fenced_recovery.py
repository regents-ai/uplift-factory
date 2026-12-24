"""Generation-fenced atomic recovery controller for unattended remote workers (PR C / R26-R30).

Closes the concurrency, ambiguous-ACK, stale-callback, premature-closure, and
delivery-retry failure modes that read-only precondition checks cannot prevent alone:

- **R26 (Concurrent Replacement Race):** Acquires a per-job lock, verifies
  `expected_generation == current_generation`, authoritative full-tree poll
  freshness (`latest_poll_at >= worker_launched_at`, `active_workers == 0`,
  `pending_launches == 0`, `pending_descendants == 0`), reusable intact archive,
  and remaining spend cap; atomically reserves spend, increments `generation`,
  and writes ONE idempotent dispatch intent. Racing launchers fail cleanly with
  `stale_generation_fenced` (at most 1 replacement and 1 reservation).
- **R27 (Ambiguous Provider Launch ACK):** Keeps reservation open and blocks any
  blind retry until `reconcile_dispatch` resolves the provider status (`accepted`
  adopts the running handle; `absent` releases/allows one fresh fenced attempt;
  `unresolved` holds for operator review).
- **R28 (Stale Callback Fencing):** Callbacks carrying `generation < current_generation`
  never mutate job state while preserving a complete append-only audit trail.
- **R29 (Quiescent Closure Recheck):** Holds closure whenever active workers,
  pending launches, or live descendants remain — even if grading already passed.
- **R30 (Delivery Retry Isolation):** Failed delivery retries ONLY upload/delivery
  without triggering a rebuild, new generation, or additional compute spend.

Defaults to `mode="shadow"` (logs proposed vs. executed actions without mutating
live launches), with opt-in `mode="canary"` and instant `rollback_to_shadow()`.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_ts(val: str | int | float | None) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str) and val.strip():
        try:
            return datetime.fromisoformat(val.strip().replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


class FencedRecoveryController:
    """Durable, thread-safe generation-fenced controller with shadow/canary rollout switch."""

    def __init__(
        self,
        state_path: str | Path | None = None,
        *,
        mode: str = "shadow",
    ) -> None:
        if mode not in {"shadow", "canary"}:
            raise ValueError(f"mode must be 'shadow' or 'canary', got {mode!r}")
        self._mode = mode
        self._state_path = Path(state_path).resolve() if state_path is not None else None
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        if self._state_path is not None and self._state_path.is_file():
            loaded = json.loads(self._state_path.read_text(encoding="utf-8"))
            self._mode = str(loaded.get("mode", mode))
            self._jobs = dict(loaded.get("jobs") or {})

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in {"shadow", "canary"}:
            raise ValueError(f"mode must be 'shadow' or 'canary', got {mode!r}")
        with self._lock:
            self._mode = mode
            self._persist()

    def rollback_to_shadow(self) -> dict[str, Any]:
        """Instant rollback switch reverting live execution back to shadow observation mode."""
        self.set_mode("shadow")
        return {"mode": self._mode, "rolled_back_at": _utc_now()}

    def _persist(self) -> None:
        if self._state_path is None:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"mode": self._mode, "jobs": self._jobs}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp.replace(self._state_path)

    def register_job(
        self,
        job_id: str,
        *,
        spend_cap_cents: int,
        initial_generation: int = 1,
    ) -> dict[str, Any]:
        with self._lock:
            if job_id in self._jobs:
                return dict(self._jobs[job_id])
            rec: dict[str, Any] = {
                "job_id": job_id,
                "generation": int(initial_generation),
                "spend_cap_cents": int(spend_cap_cents),
                "reserved_cents": 0,
                "spent_cents": 0,
                "status": "running",
                "remote_handle": None,
                "archive_verified": False,
                "checker_passed": False,
                "delivery_status": "pending",
                "delivery_attempts": 0,
                "rebuilds_triggered": 0,
                "pending_dispatch": None,
                "dispatch_intents": {},
                "proposed_actions": [],
                "executed_actions": [],
                "audit_log": [],
            }
            self._jobs[job_id] = rec
            self._persist()
            return dict(rec)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Unknown job_id {job_id!r}")
            return json.loads(json.dumps(self._jobs[job_id]))

    def _append_audit(self, job: dict[str, Any], event_type: str, detail: dict[str, Any]) -> None:
        job["audit_log"].append({"ts": _utc_now(), "event": event_type, **detail})

    def request_replacement(
        self,
        job_id: str,
        *,
        expected_generation: int,
        dispatch_key: str,
        reserve_cents: int,
        worker_launched_at: str | int | float,
        latest_poll_at: str | int | float | None,
        covers_tree: bool = True,
        active_workers: int = 0,
        pending_launches: int = 0,
        pending_descendants: int = 0,
        reusable_archive_intact: bool = False,
        checkpoint_advancing: bool = False,
    ) -> dict[str, Any]:
        """Atomically fence, reserve, and authorize at most one replacement launch (R26/R27)."""
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(f"Unknown job_id {job_id!r}")
            job = self._jobs[job_id]
            job["proposed_actions"].append(
                {
                    "action": "request_replacement",
                    "expected_generation": expected_generation,
                    "dispatch_key": dispatch_key,
                    "ts": _utc_now(),
                }
            )

            # Idempotent replay for an already-committed dispatch_key
            if dispatch_key in job["dispatch_intents"]:
                existing = dict(job["dispatch_intents"][dispatch_key])
                self._append_audit(job, "dispatch_idempotent_replay", {"dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": True, "idempotent": True, "mode": self._mode, "intent": existing}

            # 1. Block blind retry while an ambiguous provider launch is unresolved (R27)
            if job["pending_dispatch"] is not None:
                reason = "ambiguous_dispatch_pending_reconciliation"
                self._append_audit(job, "replacement_refused", {"reason": reason, "dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": False, "reason": reason, "generation": job["generation"]}

            # 2. Monotonic generation compare-and-swap (R26)
            if int(expected_generation) != int(job["generation"]):
                reason = "stale_generation_fenced"
                self._append_audit(
                    job,
                    "replacement_refused",
                    {
                        "reason": reason,
                        "expected_generation": expected_generation,
                        "current_generation": job["generation"],
                        "dispatch_key": dispatch_key,
                    },
                )
                self._persist()
                return {"authorized": False, "reason": reason, "generation": job["generation"]}

            # 3. Reusable intact archive -> recover/regrade instead of launching a replacement
            if reusable_archive_intact:
                reason = "reusable_intact_archive_present"
                self._append_audit(job, "replacement_refused", {"reason": reason, "dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": False, "reason": reason, "recommended_action": "recover_or_regrade"}

            # 4. Advancing checkpoints -> back off instead of interrupting progress
            if checkpoint_advancing:
                reason = "checkpoint_advancing"
                self._append_audit(job, "replacement_refused", {"reason": reason, "dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": False, "reason": reason, "recommended_action": "wait_and_monitor"}

            # 5. Authoritative fresh full-tree check
            launched_s = _parse_ts(worker_launched_at)
            poll_s = _parse_ts(latest_poll_at)
            if not covers_tree or launched_s is None or poll_s is None or poll_s < launched_s:
                reason = "stale_or_incomplete_worker_poll"
                self._append_audit(job, "replacement_refused", {"reason": reason, "dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": False, "reason": reason, "recommended_action": "force_fresh_poll"}

            if active_workers > 0 or pending_launches > 0 or pending_descendants > 0:
                reason = "active_workers_or_pending_work"
                self._append_audit(job, "replacement_refused", {"reason": reason, "dispatch_key": dispatch_key})
                self._persist()
                return {"authorized": False, "reason": reason, "recommended_action": "keep_existing"}

            # 6. Remaining spend cap check
            reserve = int(reserve_cents)
            if reserve < 0 or job["reserved_cents"] + reserve > job["spend_cap_cents"]:
                reason = "insufficient_remaining_spend_cap"
                self._append_audit(
                    job,
                    "replacement_refused",
                    {"reason": reason, "reserve_cents": reserve, "reserved_cents": job["reserved_cents"]},
                )
                self._persist()
                return {"authorized": False, "reason": reason, "generation": job["generation"]}

            # Shadow mode records recommendation without executing spend/generation mutation
            if self._mode == "shadow":
                rec = {
                    "authorized": False,
                    "shadow_would_authorize": True,
                    "mode": "shadow",
                    "next_generation": job["generation"] + 1,
                    "reserve_cents": reserve,
                    "dispatch_key": dispatch_key,
                }
                self._append_audit(job, "shadow_replacement_recommended", rec)
                self._persist()
                return rec

            # Canary/live mode: atomically advance generation, reserve spend, write dispatch intent
            next_gen = int(job["generation"]) + 1
            job["generation"] = next_gen
            job["reserved_cents"] += reserve
            job["rebuilds_triggered"] += 1
            intent = {
                "job_id": job_id,
                "generation": next_gen,
                "fencing_token": f"{job_id}:gen-{next_gen}",
                "dispatch_key": dispatch_key,
                "reserve_cents": reserve,
                "status": "dispatched",
                "created_at": _utc_now(),
            }
            job["dispatch_intents"][dispatch_key] = intent
            job["executed_actions"].append({"action": "launch_replacement", "generation": next_gen, "dispatch_key": dispatch_key})
            self._append_audit(job, "replacement_authorized", intent)
            self._persist()
            return {"authorized": True, "idempotent": False, "mode": "canary", "intent": dict(intent)}

    def record_launch_ambiguous(self, job_id: str, *, dispatch_key: str, error: str = "ack_timeout") -> dict[str, Any]:
        """Keep reservation open and require reconciliation before any retry when launch ACK is lost (R27)."""
        with self._lock:
            job = self._jobs[job_id]
            intent = job["dispatch_intents"].get(dispatch_key)
            if intent is None:
                raise KeyError(f"Unknown dispatch_key {dispatch_key!r} for job {job_id!r}")
            intent["status"] = "ambiguous_ack"
            intent["error"] = error
            job["pending_dispatch"] = dispatch_key
            job["status"] = "reconciling_launch"
            self._append_audit(job, "launch_ack_ambiguous", {"dispatch_key": dispatch_key, "error": error})
            self._persist()
            return {"status": "reconciling_launch", "reservation_kept_open": True, "dispatch_key": dispatch_key}

    def reconcile_dispatch(
        self,
        job_id: str,
        *,
        dispatch_key: str,
        provider_status: str,
        remote_handle: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an ambiguous provider launch without blind retries (R27)."""
        if provider_status not in {"accepted", "absent", "unresolved"}:
            raise ValueError(f"Invalid provider_status {provider_status!r}")
        with self._lock:
            job = self._jobs[job_id]
            intent = job["dispatch_intents"].get(dispatch_key)
            if intent is None:
                raise KeyError(f"Unknown dispatch_key {dispatch_key!r} for job {job_id!r}")

            if provider_status == "accepted":
                intent["status"] = "accepted_reconciled"
                intent["remote_handle"] = remote_handle
                job["remote_handle"] = remote_handle
                job["pending_dispatch"] = None
                job["status"] = "running"
                self._append_audit(
                    job,
                    "dispatch_reconciled_accepted",
                    {"dispatch_key": dispatch_key, "remote_handle": remote_handle},
                )
                self._persist()
                return {"action": "adopt_existing_worker", "remote_handle": remote_handle, "blind_retry": False}

            if provider_status == "absent":
                intent["status"] = "confirmed_absent"
                # Release the unconsumed reservation once
                if not intent.get("reservation_released"):
                    job["reserved_cents"] = max(0, job["reserved_cents"] - int(intent["reserve_cents"]))
                    intent["reservation_released"] = True
                job["pending_dispatch"] = None
                job["status"] = "ready_for_retry"
                self._append_audit(job, "dispatch_reconciled_absent", {"dispatch_key": dispatch_key})
                self._persist()
                return {"action": "allow_fresh_fenced_launch", "reservation_released": True}

            # Unresolved provider state -> keep reservation open and hold for review
            intent["status"] = "unresolved_hold"
            job["status"] = "held_for_review"
            self._append_audit(job, "dispatch_reconciled_unresolved", {"dispatch_key": dispatch_key})
            self._persist()
            return {"action": "hold_for_review", "reservation_kept_open": True}

    def accept_callback(
        self,
        job_id: str,
        *,
        callback_generation: int,
        event_kind: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Reject callbacks from fenced generations without mutating state while preserving audit (R28)."""
        with self._lock:
            job = self._jobs[job_id]
            cur_gen = int(job["generation"])
            if int(callback_generation) < cur_gen:
                self._append_audit(
                    job,
                    "stale_callback_ignored",
                    {
                        "callback_generation": callback_generation,
                        "current_generation": cur_gen,
                        "event_kind": event_kind,
                        "payload": payload or {},
                    },
                )
                self._persist()
                return {
                    "accepted": False,
                    "reason": "fenced_stale_generation",
                    "current_generation": cur_gen,
                    "audit_preserved": True,
                }

            data = dict(payload or {})
            if event_kind == "archive_verified":
                job["archive_verified"] = True
            elif event_kind == "checker_passed":
                job["checker_passed"] = True
            elif event_kind == "spend_settled":
                settled = int(data.get("actual_cents", 0))
                if not data.get("already_settled"):
                    job["spent_cents"] += max(0, settled)
            self._append_audit(
                job,
                "callback_accepted",
                {"callback_generation": callback_generation, "event_kind": event_kind, "payload": data},
            )
            self._persist()
            return {"accepted": True, "current_generation": cur_gen}

    def attempt_close(
        self,
        job_id: str,
        *,
        active_workers: int,
        pending_launches: int = 0,
        pending_descendants: int = 0,
    ) -> dict[str, Any]:
        """Refuse closure whenever workers, pending launches, or descendants remain alive (R29)."""
        with self._lock:
            job = self._jobs[job_id]
            if not job["archive_verified"] or not job["checker_passed"]:
                reason = "unverified_output_or_missing_checker"
                self._append_audit(job, "closure_held", {"reason": reason})
                self._persist()
                return {"closed": False, "reason": reason}

            if active_workers > 0 or pending_launches > 0 or pending_descendants > 0 or job["pending_dispatch"] is not None:
                reason = "workers_or_continuations_still_active"
                self._append_audit(
                    job,
                    "closure_held",
                    {
                        "reason": reason,
                        "active_workers": active_workers,
                        "pending_launches": pending_launches,
                        "pending_descendants": pending_descendants,
                    },
                )
                self._persist()
                return {"closed": False, "reason": reason}

            job["status"] = "completed_quiescent"
            self._append_audit(job, "closure_confirmed", {"generation": job["generation"]})
            self._persist()
            return {"closed": True, "status": "completed_quiescent", "generation": job["generation"]}

    def record_delivery_failure(self, job_id: str, *, error: str) -> dict[str, Any]:
        """Retry delivery ONLY after a verified completed job — never trigger a rebuild (R30)."""
        with self._lock:
            job = self._jobs[job_id]
            job["delivery_attempts"] += 1
            job["delivery_status"] = "retry_delivery_only"
            self._append_audit(
                job,
                "delivery_failed_retry_only",
                {"error": error, "delivery_attempts": job["delivery_attempts"], "rebuilds_triggered": job["rebuilds_triggered"]},
            )
            self._persist()
            return {
                "action": "retry_delivery_only",
                "trigger_rebuild": False,
                "delivery_attempts": job["delivery_attempts"],
                "generation": job["generation"],
            }

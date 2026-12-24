"""Acceptance tests for PR C: Generation-Fenced Unattended Recovery Controller (R26-R30)."""

from __future__ import annotations

import concurrent.futures
import sys
import tempfile
import unittest
from pathlib import Path

RUNNERS_DIR = Path(__file__).resolve().parent
COLAB_DIR = RUNNERS_DIR / "colab_gpu"
if str(COLAB_DIR) not in sys.path:
    sys.path.insert(0, str(COLAB_DIR))

from fenced_recovery import FencedRecoveryController  # noqa: E402


class TestFencedRecoveryController(unittest.TestCase):
    def test_r26_concurrent_replacement_race_allows_only_one_generation_and_reservation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl = FencedRecoveryController(Path(td) / "fenced.json", mode="canary")
            ctrl.register_job("job-race", spend_cap_cents=1000, initial_generation=1)

            def _try_launch(idx: int) -> dict:
                return ctrl.request_replacement(
                    "job-race",
                    expected_generation=1,
                    dispatch_key=f"disp-{idx}",
                    reserve_cents=300,
                    worker_launched_at="2026-12-24T10:00:00Z",
                    latest_poll_at="2026-12-24T10:02:00Z",
                    covers_tree=True,
                    active_workers=0,
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                results = list(ex.map(_try_launch, range(4)))

            authorized = [r for r in results if r.get("authorized")]
            refused = [r for r in results if not r.get("authorized")]
            self.assertEqual(len(authorized), 1)
            self.assertEqual(len(refused), 3)
            self.assertTrue(all(r["reason"] == "stale_generation_fenced" for r in refused))

            job = ctrl.get_job("job-race")
            self.assertEqual(job["generation"], 2)
            self.assertEqual(job["reserved_cents"], 300)
            self.assertEqual(job["rebuilds_triggered"], 1)

            # Replaying the winning dispatch_key is idempotent (zero duplicate spend!)
            win_key = authorized[0]["intent"]["dispatch_key"]
            replay = ctrl.request_replacement(
                "job-race",
                expected_generation=1,
                dispatch_key=win_key,
                reserve_cents=300,
                worker_launched_at="2026-12-24T10:00:00Z",
                latest_poll_at="2026-12-24T10:02:00Z",
            )
            self.assertTrue(replay["authorized"])
            self.assertTrue(replay["idempotent"])
            self.assertEqual(ctrl.get_job("job-race")["reserved_cents"], 300)

    def test_r27_ambiguous_provider_ack_blocks_blind_retry_and_reconciles(self) -> None:
        ctrl = FencedRecoveryController(mode="canary")
        ctrl.register_job("job-ack", spend_cap_cents=1000)

        res = ctrl.request_replacement(
            "job-ack",
            expected_generation=1,
            dispatch_key="disp-1",
            reserve_cents=250,
            worker_launched_at="2026-12-24T10:00:00Z",
            latest_poll_at="2026-12-24T10:01:00Z",
        )
        self.assertTrue(res["authorized"])
        amb = ctrl.record_launch_ambiguous("job-ack", dispatch_key="disp-1", error="http_timeout")
        self.assertTrue(amb["reservation_kept_open"])

        # Blind retry is refused while reconciliation is pending
        blocked = ctrl.request_replacement(
            "job-ack",
            expected_generation=2,
            dispatch_key="disp-2",
            reserve_cents=250,
            worker_launched_at="2026-12-24T10:00:00Z",
            latest_poll_at="2026-12-24T10:02:00Z",
        )
        self.assertFalse(blocked["authorized"])
        self.assertEqual(blocked["reason"], "ambiguous_dispatch_pending_reconciliation")

        # Provider confirms launch was accepted -> adopt existing handle with zero blind retry
        rec = ctrl.reconcile_dispatch("job-ack", dispatch_key="disp-1", provider_status="accepted", remote_handle="colab-vm-99")
        self.assertEqual(rec["action"], "adopt_existing_worker")
        self.assertEqual(ctrl.get_job("job-ack")["remote_handle"], "colab-vm-99")
        self.assertEqual(ctrl.get_job("job-ack")["reserved_cents"], 250)

        # Absent branch releases reservation cleanly once
        ctrl.register_job("job-abs", spend_cap_cents=1000)
        ctrl.request_replacement(
            "job-abs",
            expected_generation=1,
            dispatch_key="d-abs",
            reserve_cents=200,
            worker_launched_at="2026-12-24T10:00:00Z",
            latest_poll_at="2026-12-24T10:01:00Z",
        )
        ctrl.record_launch_ambiguous("job-abs", dispatch_key="d-abs")
        rec_abs = ctrl.reconcile_dispatch("job-abs", dispatch_key="d-abs", provider_status="absent")
        self.assertEqual(rec_abs["action"], "allow_fresh_fenced_launch")
        self.assertEqual(ctrl.get_job("job-abs")["reserved_cents"], 0)

    def test_r28_r29_r30_stale_callback_closure_hold_and_delivery_only_retry(self) -> None:
        ctrl = FencedRecoveryController(mode="canary")
        ctrl.register_job("job-life", spend_cap_cents=1000, initial_generation=1)
        ctrl.request_replacement(
            "job-life",
            expected_generation=1,
            dispatch_key="d1",
            reserve_cents=100,
            worker_launched_at="2026-12-24T10:00:00Z",
            latest_poll_at="2026-12-24T10:01:00Z",
        )

        # R28: Stale generation 1 callback is ignored without mutating state, audit preserved
        stale_cb = ctrl.accept_callback("job-life", callback_generation=1, event_kind="checker_passed")
        self.assertFalse(stale_cb["accepted"])
        self.assertEqual(stale_cb["reason"], "fenced_stale_generation")
        self.assertFalse(ctrl.get_job("job-life")["checker_passed"])
        self.assertTrue(any(e["event"] == "stale_callback_ignored" for e in ctrl.get_job("job-life")["audit_log"]))

        # Current generation 2 marks archive + checker verified
        self.assertTrue(ctrl.accept_callback("job-life", callback_generation=2, event_kind="archive_verified")["accepted"])
        self.assertTrue(ctrl.accept_callback("job-life", callback_generation=2, event_kind="checker_passed")["accepted"])

        # R29: Checker passed while a descendant is still active -> hold closure!
        held = ctrl.attempt_close("job-life", active_workers=0, pending_descendants=1)
        self.assertFalse(held["closed"])
        self.assertEqual(held["reason"], "workers_or_continuations_still_active")

        # Once quiescent -> closes cleanly
        closed = ctrl.attempt_close("job-life", active_workers=0, pending_descendants=0)
        self.assertTrue(closed["closed"])

        # R30: Failed delivery retries delivery ONLY without rebuilding or incrementing generation
        deliv = ctrl.record_delivery_failure("job-life", error="HTTP 502")
        self.assertEqual(deliv["action"], "retry_delivery_only")
        self.assertFalse(deliv["trigger_rebuild"])
        self.assertEqual(deliv["generation"], 2)
        self.assertEqual(ctrl.get_job("job-life")["rebuilds_triggered"], 1)

    def test_shadow_mode_default_and_instant_rollback(self) -> None:
        ctrl = FencedRecoveryController()  # Default is shadow mode
        self.assertEqual(ctrl.mode, "shadow")
        ctrl.register_job("job-shadow", spend_cap_cents=500)
        res = ctrl.request_replacement(
            "job-shadow",
            expected_generation=1,
            dispatch_key="d-sh",
            reserve_cents=100,
            worker_launched_at="2026-12-24T10:00:00Z",
            latest_poll_at="2026-12-24T10:01:00Z",
        )
        self.assertFalse(res["authorized"])
        self.assertTrue(res["shadow_would_authorize"])
        # Zero reservation or generation change in shadow mode
        self.assertEqual(ctrl.get_job("job-shadow")["generation"], 1)
        self.assertEqual(ctrl.get_job("job-shadow")["reserved_cents"], 0)

        ctrl.set_mode("canary")
        self.assertEqual(ctrl.mode, "canary")
        ctrl.rollback_to_shadow()
        self.assertEqual(ctrl.mode, "shadow")

    def test_colab_pool_wired_fenced_recovery_shadow_default_canary_and_rollback(self) -> None:
        from pool import ColabPool

        with tempfile.TemporaryDirectory() as td:
            # Default ColabPool mode is strictly shadow: audits without mutating generation or blocking
            pool_shadow = ColabPool(workers=1, backend="local", state_dir=Path(td) / "shadow")
            self.assertEqual(pool_shadow.fenced_recovery.mode, "shadow")
            self.assertEqual(pool_shadow.public_telemetry()["fenced_recovery_mode"], "shadow")

            dec_shadow = pool_shadow.evaluate_replacement_guard(
                "w1",
                worker_launched_at=1000.0,
                latest_poll_at=1010.0,
                reported_active_workers=0,
                job_id="job-pool-1",
                dispatch_key="d-shadow-1",
                reserve_cents=200,
                spend_cap_cents=500,
            )
            self.assertTrue(dec_shadow["allow_replacement"])
            self.assertEqual(dec_shadow["fenced_recovery"]["mode"], "shadow")
            self.assertTrue(dec_shadow["fenced_recovery"]["shadow_would_authorize"])
            self.assertEqual(pool_shadow.fenced_recovery.get_job("job-pool-1")["generation"], 1)
            self.assertTrue((Path(td) / "shadow" / "fenced_recovery.json").is_file())

            # Opt-in canary enforces generation CAS, ambiguous ACK freeze, and instant rollback
            pool_canary = ColabPool(
                workers=1,
                backend="local",
                state_dir=Path(td) / "canary",
                fenced_recovery_mode="canary",
            )
            dec_ok = pool_canary.evaluate_replacement_guard(
                "w1",
                worker_launched_at=1000.0,
                latest_poll_at=1010.0,
                reported_active_workers=0,
                job_id="job-pool-c",
                dispatch_key="d-c1",
                expected_generation=1,
                reserve_cents=250,
                spend_cap_cents=500,
            )
            self.assertTrue(dec_ok["allow_replacement"])
            self.assertEqual(pool_canary.fenced_recovery.get_job("job-pool-c")["generation"], 2)

            # Stale generation 1 racing launcher is blocked in canary mode
            dec_stale = pool_canary.evaluate_replacement_guard(
                "w1",
                worker_launched_at=1000.0,
                latest_poll_at=1020.0,
                reported_active_workers=0,
                job_id="job-pool-c",
                dispatch_key="d-c2",
                expected_generation=1,
                reserve_cents=250,
                spend_cap_cents=500,
            )
            self.assertFalse(dec_stale["allow_replacement"])
            self.assertEqual(dec_stale["status"], "fenced_recovery_blocked")
            self.assertEqual(dec_stale["fenced_recovery"]["reason"], "stale_generation_fenced")

            # R27 ambiguous launch + R30 delivery-only retry + instant rollback via ColabPool
            pool_canary.record_ambiguous_launch("job-pool-c", dispatch_key="d-c1", error="timeout")
            rec_abs = pool_canary.reconcile_ambiguous_launch(
                "job-pool-c", dispatch_key="d-c1", provider_status="absent"
            )
            self.assertEqual(rec_abs["action"], "allow_fresh_fenced_launch")
            deliv = pool_canary.record_delivery_failure("job-pool-c", error="HTTP 503")
            self.assertEqual(deliv["action"], "retry_delivery_only")
            self.assertFalse(deliv["trigger_rebuild"])

            rb = pool_canary.rollback_fenced_recovery_to_shadow()
            self.assertEqual(rb["mode"], "shadow")
            self.assertEqual(pool_canary.public_telemetry()["fenced_recovery_mode"], "shadow")


if __name__ == "__main__":
    unittest.main()

"""Run Uplift Factory SpendJournal + OrderBridge TLA+ checks via Everystate."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
CONFORMANCE = HERE / "conformance"
sys.path.insert(0, str(HERE.parent / "runners" / "measure"))

import everystate_conform  # noqa: E402

MODEL_CHECKS = [
    ("FactorySpendLease", "FactorySpendLease", 0, "ok", None),
    ("FactorySpendLease", "FactorySpendLeaseUnsafeSpend", 12, "invariant", "NoOverBudget"),
    ("FactorySpendLease", "FactorySpendLeaseUnsafeReap", 12, "invariant", "NoOrphanLiveVmAfterTerminal"),
    ("FactorySpendLease", "FactorySpendLeaseUnsafeDeliver", 12, "invariant", "NoDoubleDelivery"),
]


def main() -> int:
    failures: list[str] = []
    print("Uplift Factory SpendJournal + OrderBridge — Everystate model checking")
    for spec, cfg, wanted_exit, wanted_status, wanted_prop in MODEL_CHECKS:
        res = everystate_conform.check_spec(
            spec=MODELS / f"{spec}.tla",
            config=MODELS / f"{cfg}.cfg",
        )
        broken = res.get("name", "-") if res.get("status") != "ok" else "-"
        print(
            f"  {cfg:<34} exit={res['exit_code']:<2} status={res.get('status'):<10} "
            f"broken={broken:<28} distinct={res.get('distinct', '-')}"
        )
        if res["exit_code"] != wanted_exit or res.get("status") != wanted_status:
            failures.append(f"{cfg}: expected {wanted_status} ({wanted_exit}), got {res}")
        if wanted_prop and res.get("name") != wanted_prop:
            failures.append(f"{cfg}: expected broken {wanted_prop}, got {res.get('name')}")

    print("\nUplift Factory — Everystate trace conformance verifier")
    ok_res = everystate_conform.verify_trace(
        CONFORMANCE / "spend-valid.jsonl",
        spec=MODELS / "FactorySpendLease.tla",
        config=MODELS / "FactorySpendLease.cfg",
    )
    print(f"  spend-valid.jsonl (safe cfg)       conforms={ok_res['conforms']} reward={ok_res['reward']} exit={ok_res['exit_code']}")
    if not ok_res["conforms"] or ok_res["reward"] != 1.0:
        failures.append(f"spend-valid.jsonl should conform: {ok_res}")

    bad_safe = everystate_conform.verify_trace(
        CONFORMANCE / "spend-overbudget.jsonl",
        spec=MODELS / "FactorySpendLease.tla",
        config=MODELS / "FactorySpendLease.cfg",
    )
    print(f"  spend-overbudget.jsonl (safe cfg)  conforms={bad_safe['conforms']} reward={bad_safe['reward']} exit={bad_safe['exit_code']} line={bad_safe['failing_line']}")
    if bad_safe["conforms"] or bad_safe["reward"] != 0.0 or bad_safe["exit_code"] != 20:
        failures.append(f"spend-overbudget.jsonl must fail conformance against safe cfg: {bad_safe}")

    bad_unsafe = everystate_conform.verify_trace(
        CONFORMANCE / "spend-overbudget.jsonl",
        spec=MODELS / "FactorySpendLease.tla",
        config=MODELS / "FactorySpendLeaseUnsafeSpend.cfg",
    )
    print(
        f"  spend-overbudget.jsonl (unsafe)    conforms={bad_unsafe['conforms']} reward={bad_unsafe['reward']} "
        f"exit={bad_unsafe['exit_code']} violated={bad_unsafe['violated_invariant']} line={bad_unsafe['failing_line']}"
    )
    if bad_unsafe["conforms"] or bad_unsafe["violated_invariant"] != "NoOverBudget":
        failures.append(f"spend-overbudget.jsonl must flag NoOverBudget: {bad_unsafe}")

    if failures:
        for item in failures:
            print(f"FAILED: {item}", file=sys.stderr)
        return 1
    print("\nEVERYSTATE_UPLIFT_FACTORY_FORMAL_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

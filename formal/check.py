"""Run Uplift Factory SpendJournal + OrderBridge TLA+ checks via Everystate."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runners" / "measure"))

import everystate_conform  # noqa: E402

VERSION = "0.4.14"
MODULE = "FactorySpendLease"
PLANTED_BUGS = [
    ("FactorySpendLeaseUnsafeSpend", "NoOverBudget"),
    ("FactorySpendLeaseUnsafeReap", "NoOrphanLiveVmAfterTerminal"),
    ("FactorySpendLeaseUnsafeDeliver", "NoDoubleDelivery"),
]
CFG_KEYWORDS = frozenset(
    {
        "ACTION_CONSTRAINT",
        "ALIAS",
        "CHECK_DEADLOCK",
        "CONSTANT",
        "CONSTANTS",
        "CONSTRAINT",
        "CONSTRAINTS",
        "INIT",
        "INVARIANT",
        "INVARIANTS",
        "NEXT",
        "PROPERTIES",
        "PROPERTY",
        "SPECIFICATION",
        "SYMMETRY",
        "VIEW",
    }
)


def _atomic_write_text(path: Path, text: str) -> None:
    parent = path.parent
    fd, tmp_name = tempfile.mkstemp(dir=parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def check(folder: Path, emit_report: Path | None) -> int:
    binary = everystate_conform.find_everystate().resolve()
    version = subprocess.check_output([binary, "--version"], text=True, timeout=30).strip()
    if version != f"everystate {VERSION}":
        raise ValueError(f"Expected everystate {VERSION}, got {version}")

    models = folder / "models"
    spec = models / f"{MODULE}.tla"
    config = models / f"{MODULE}.cfg"
    lockfile = folder / "package-lock.json"
    if (
        json.loads(lockfile.read_bytes())["packages"]["node_modules/everystate"]["version"]
        != VERSION
    ):
        raise ValueError(f"The formal lockfile must pin Everystate {VERSION}")

    def model(cfg):
        result = everystate_conform.check_spec(spec=spec, config=cfg, everystate_bin=binary)
        print(
            f"  {cfg.stem:<34} exit={result['exit_code']} status={result.get('status')} "
            f"broken={result.get('name', '-')} distinct={result.get('distinct', '-')}"
        )
        return result

    print("Uplift Factory SpendJournal + OrderBridge — Everystate model checking")
    safe = model(config)
    bugs = []
    for name, invariant in PLANTED_BUGS:
        path = models / f"{name}.cfg"
        bugs.append((path, invariant, model(path)))

    def trace(name, cfg):
        result = everystate_conform.verify_trace(
            folder / "conformance" / name, spec=spec, config=cfg, everystate_bin=binary
        )
        print(
            f"  {name} ({cfg.stem}) conforms={result['conforms']} reward={result['reward']} "
            f"exit={result['exit_code']} line={result['failing_line']}"
        )
        return result

    print("\nUplift Factory — Everystate trace conformance verifier")
    valid_path = folder / "conformance/spend-valid.jsonl"
    valid = trace(valid_path.name, config)
    mismatch = trace("spend-overbudget.jsonl", config)
    violation = trace("spend-overbudget.jsonl", models / "FactorySpendLeaseUnsafeSpend.cfg")
    if not (
        mismatch["exit_code"] == 20
        and mismatch["status"] == "mismatch"
        and not mismatch["conforms"]
        and mismatch["reward"] == 0.0
        and violation["exit_code"] == 12
        and violation["status"] == "invariant"
        and violation["violated_invariant"] == "NoOverBudget"
        and not violation["conforms"]
        and violation["reward"] == 0.0
    ):
        raise ValueError("The over-budget trace did not fail both negative controls as expected")

    # The safe config ends with its INVARIANTS section. Refuse to attest a
    # weakened config or guess the meaning of a new TLA+ config directive.
    _, marker, declarations = config.read_text(encoding="utf-8").partition("\nINVARIANTS\n")
    lines = [line for line in declarations.splitlines() if line.strip()]
    invariants = [line.strip() for line in lines]
    required = {"TypeOK", *(invariant for _, invariant in PLANTED_BUGS)}
    if (
        not marker
        or not required.issubset(invariants)
        or len(invariants) != len(set(invariants))
        or any(name in CFG_KEYWORDS for name in invariants)
        or not all(re.fullmatch(r"[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]*", line) for line in lines)
    ):
        raise ValueError("Unexpected FactorySpendLease invariant declarations")
    report = everystate_conform.build_state_machine_report(
        spec=spec,
        config=config,
        lockfile=lockfile,
        model_result=safe,
        invariants_checked=invariants,
        planted_bugs=bugs,
        traces=[(valid_path, valid)],
    )
    if report["spec"]["verdict"] != "pass" or valid["reward"] != 1.0:
        raise ValueError("The safe model, a planted bug, or the positive trace failed verification")
    if emit_report:
        report["operational"]["note"] = (
            "Unsigned uplift-factory draft. Sign with regents techtree formal sign "
            "and submit to /techtree/formal."
        )
        _atomic_write_text(
            emit_report, json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        )
    print("\nEVERYSTATE_UPLIFT_FACTORY_FORMAL_PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--emit-report", type=Path, metavar="PATH", help="write an unsigned Techtree proof draft"
    )
    args = parser.parse_args()
    try:
        if not args.emit_report:
            return check(HERE, None)
        target = args.emit_report.expanduser().resolve()
        if target.exists() and target.is_dir():
            raise ValueError("Select a file path rather than a directory for --emit-report")
        if target.is_relative_to(HERE):
            raise ValueError("Select a report path outside the formal/ verification directory")
        # Check and hash the same private copies even if the checkout changes mid-run.
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            inputs = [
                f"models/{MODULE}.tla", f"models/{MODULE}.cfg", "package-lock.json",
                "conformance/spend-valid.jsonl", "conformance/spend-overbudget.jsonl",
                *(f"models/{name}.cfg" for name, _ in PLANTED_BUGS),
            ]
            for path in inputs:
                source = HERE / path
                if target.exists() and target.samefile(source):
                    raise ValueError("Select a report path separate from the verification inputs")
                (folder / path).parent.mkdir(exist_ok=True)
                shutil.copyfile(source, folder / path)
            return check(folder, target)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

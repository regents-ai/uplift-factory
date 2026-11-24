"""Ephemeral Google Colab NVIDIA GPU session lifecycle via the local `colab` CLI.

Guarantees `colab stop` in both normal teardown and SIGTERM/SIGINT cancellation
so an interrupted factory job never leaves a paid GPU runtime idling, and
measures actual Compute Unit usage from `colab usage` before and after the run.
"""

from __future__ import annotations

import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

VALID_GPUS = ("L4", "G4", "A100", "H100")

_BALANCE_RE = re.compile(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", re.IGNORECASE)
_RATE_RE = re.compile(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)/hr", re.IGNORECASE)


class ColabError(RuntimeError):
    """A Colab CLI command failed or returned unusable output."""


def run_colab(args: list[str], *, check: bool = True, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["colab", *args],
        input=input_text,
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        last = detail[-1] if detail else f"colab {' '.join(args)} exited {proc.returncode}"
        raise ColabError(last)
    return proc


def read_usage() -> dict[str, float | None]:
    """Reads current Compute Unit balance and active burn rate via `colab usage`."""
    proc = run_colab(["usage"], check=False)
    text = f"{proc.stdout}\n{proc.stderr}"
    balance_match = _BALANCE_RE.search(text)
    rate_match = _RATE_RE.search(text)
    return {
        "balance_cu": float(balance_match.group(1)) if balance_match else None,
        "usage_rate_per_hr": float(rate_match.group(1)) if rate_match else None,
    }


class ColabSession:
    """Context manager for one ephemeral Colab GPU runtime."""

    def __init__(self, gpu: str, prefix: str = "uf") -> None:
        if gpu not in VALID_GPUS:
            raise ColabError(f"Unsupported Colab GPU {gpu!r}; choose one of {', '.join(VALID_GPUS)}")
        self.gpu = gpu
        self.name = f"{prefix}-{uuid.uuid4().hex[:8]}"
        self.started = False
        self.stopped = False
        self.started_at: float | None = None
        self.balance_before: float | None = None
        self.balance_after: float | None = None
        self.usage_rate_per_hr: float | None = None
        self._prev_sigterm: Any = None
        self._prev_sigint: Any = None

    def _on_signal(self, signum: int, _frame: Any) -> None:
        self.stop()
        raise SystemExit(128 + signum)

    def __enter__(self) -> ColabSession:
        before = read_usage()
        self.balance_before = before["balance_cu"]
        self._prev_sigterm = signal.signal(signal.SIGTERM, self._on_signal)
        self._prev_sigint = signal.signal(signal.SIGINT, self._on_signal)

        self.started_at = time.monotonic()
        run_colab(["new", "--gpu", self.gpu, "-s", self.name])
        self.started = True

        live = read_usage()
        self.usage_rate_per_hr = live["usage_rate_per_hr"]
        return self

    def upload(self, local: Path, remote: str) -> None:
        run_colab(["upload", "-s", self.name, str(local), remote])

    def download(self, remote: str, local: Path) -> None:
        local.parent.mkdir(parents=True, exist_ok=True)
        run_colab(["download", "-s", self.name, remote, str(local)])

    def exec_python(self, code: str) -> str:
        proc = run_colab(["exec", "-s", self.name], input_text=code)
        if proc.stdout:
            sys.stdout.write(proc.stdout)
            sys.stdout.flush()
        return proc.stdout

    def stop(self) -> None:
        if self.started and not self.stopped:
            self.stopped = True
            run_colab(["stop", "-s", self.name], check=False)
            after = read_usage()
            self.balance_after = after["balance_cu"]

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        try:
            self.stop()
        finally:
            if self._prev_sigterm is not None:
                signal.signal(signal.SIGTERM, self._prev_sigterm)
            if self._prev_sigint is not None:
                signal.signal(signal.SIGINT, self._prev_sigint)

    def telemetry(self) -> dict[str, Any]:
        used = None
        if self.balance_before is not None and self.balance_after is not None:
            used = round(max(0.0, self.balance_before - self.balance_after), 4)
        elapsed = round(time.monotonic() - self.started_at, 1) if self.started_at else 0.0
        return {
            "session": self.name,
            "gpu": self.gpu,
            "elapsed_seconds": elapsed,
            "balance_before_cu": self.balance_before,
            "balance_after_cu": self.balance_after,
            "compute_units_used": used,
            "usage_rate_per_hr": self.usage_rate_per_hr,
        }

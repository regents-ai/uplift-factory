"""Ephemeral Google Colab VM session lifecycle via the local `colab` CLI.

Guarantees `colab stop` in both normal teardown and SIGTERM/SIGINT cancellation
so an interrupted factory job never leaves a paid runtime idling, isolates each
step's session state via `--config`, supports `:auto` GPU failover
(`G4 -> H100 -> A100 -> L4`) with fast 503 failover (`COLAB_CLI_ASSIGN_RETRIES=0`),
writes an atomic write-ahead `spend.json` journal before allocating a VM so an
orphan reconciler can always stop a crashed session and charge real Compute Units,
and runs long GPU drivers detached with resilient log streaming (`run_driver`).
"""

from __future__ import annotations

import datetime
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

VALID_GPUS = ("L4", "G4", "A100", "H100")
AUTO_GPU_ORDER = ("G4", "H100", "A100", "L4")
VALID_GPU_CHOICES = (*VALID_GPUS, "auto")
SPEND_JOURNAL = "spend.json"

_DNS_SHIM = Path(__file__).resolve().parent / "_dns_shim"
_BALANCE_RE = re.compile(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", re.IGNORECASE)
_RATE_RE = re.compile(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)/hr", re.IGNORECASE)
_UNAVAILABLE_MARKERS = ("Service Unavailable", "503", "quota", "No backend")
_TRANSIENT_MARKERS = (
    "WebSocketConnectionClosedException",
    "Connection is already closed",
    "Connection was lost",
    "Connection reset by peer",
    "RemoteDisconnected",
    "BrokenPipeError",
    "Kernel startup timeout",
    "ReadTimeout",
    "timed out",
    "Bad Gateway",
    "Gateway Timeout",
    "Service Unavailable",
)


class ColabError(RuntimeError):
    """A Colab CLI command failed or returned unusable output."""


def _is_transient(text: str) -> bool:
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def _is_unavailable(text: str) -> bool:
    return any(marker in text for marker in _UNAVAILABLE_MARKERS)


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def run_colab(
    args: list[str],
    *,
    config_path: Path | None = None,
    check: bool = True,
    input_text: str | None = None,
    retries: int = 0,
    timeout: float | None = 240.0,
) -> subprocess.CompletedProcess[str]:
    cmd = ["colab"]
    if config_path is not None:
        cmd.extend(["--config", str(config_path)])
    cmd.extend(args)

    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{_DNS_SHIM}:{existing_pp}" if existing_pp else str(_DNS_SHIM)
    # Fail fast on 503 capacity misses so GPU tier cascade takes seconds, not 15 minutes.
    env.setdefault("COLAB_CLI_ASSIGN_RETRIES", "0")
    env.setdefault("COLAB_CLI_RETRY_BACKOFF", "1")

    delay = 3.0
    for attempt in range(retries + 1):
        try:
            proc = subprocess.run(
                cmd,
                input=input_text,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            if attempt < retries:
                time.sleep(delay)
                delay = min(delay * 1.6, 20.0)
                continue
            raise ColabError(f"colab {' '.join(args)} timed out after {timeout}s")
        if proc.returncode == 0 or not check:
            return proc
        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        if attempt < retries and _is_transient(combined):
            time.sleep(delay)
            delay = min(delay * 1.6, 20.0)
            continue
        lines = [line for line in combined.splitlines() if line.strip()]
        if lines:
            sys.stderr.write("\n".join(lines[-40:]) + "\n")
            sys.stderr.flush()
            last = lines[-1]
        else:
            last = f"colab {' '.join(args)} exited {proc.returncode}"
        raise ColabError(last)
    raise ColabError(f"colab {' '.join(args)} failed")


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


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)


class ColabSession:
    """Context manager for one ephemeral Colab VM (GPU, `:auto` cascade, or CPU)."""

    def __init__(
        self,
        gpu: str | None = None,
        prefix: str = "uf",
        state_dir: Path | None = None,
        journal_path: Path | None = None,
    ) -> None:
        if gpu is not None and gpu not in VALID_GPU_CHOICES:
            raise ColabError(
                f"Unsupported Colab GPU {gpu!r}; choose one of {', '.join(VALID_GPU_CHOICES)}"
            )
        self.requested_gpu = gpu
        self.gpu: str | None = None if gpu == "auto" else gpu
        self.name = f"{prefix}-{uuid.uuid4().hex[:8]}"
        self.base_dir = (state_dir or Path.cwd()).resolve()
        self.config_path = (self.base_dir / f"{self.name}-colab.json").resolve()
        self.journal_path = (journal_path or (self.base_dir / SPEND_JOURNAL)).resolve()
        self.started = False
        self.stopped = False
        self.started_at: float | None = None
        self.started_at_iso: str | None = None
        self.balance_before: float | None = None
        self.balance_after: float | None = None
        self.usage_rate_per_hr: float | None = None
        self._prev_sigterm: Any = None
        self._prev_sigint: Any = None

    def _compute_used(self) -> float | None:
        if self.balance_before is not None and self.balance_after is not None:
            return round(max(0.0, self.balance_before - self.balance_after), 4)
        return None

    def _write_journal(self, status: str) -> None:
        payload = {
            "provider": "colab",
            "session": self.name,
            "config_path": str(self.config_path),
            "requested_gpu": self.requested_gpu or "CPU",
            "gpu": self.gpu or "CPU",
            "status": status,
            "pid": os.getpid(),
            "started_at": self.started_at_iso,
            "updated_at": _utc_iso(),
            "balance_before_cu": self.balance_before,
            "balance_after_cu": self.balance_after,
            "usage_rate_per_hr": self.usage_rate_per_hr,
            "compute_units_used": self._compute_used(),
        }
        _atomic_write_json(self.journal_path, payload)

    def _on_signal(self, signum: int, _frame: Any) -> None:
        self.stop()
        raise SystemExit(128 + signum)

    def __enter__(self) -> ColabSession:
        before = read_usage()
        self.balance_before = before["balance_cu"]
        self._prev_sigterm = signal.signal(signal.SIGTERM, self._on_signal)
        self._prev_sigint = signal.signal(signal.SIGINT, self._on_signal)

        self.started_at = time.monotonic()
        self.started_at_iso = _utc_iso()

        gpu_candidates: tuple[str | None, ...] = (
            AUTO_GPU_ORDER if self.requested_gpu == "auto" else (self.requested_gpu,)
        )
        cascading = len(gpu_candidates) > 1
        last_error: ColabError | None = None

        for gpu_try in gpu_candidates:
            self.gpu = gpu_try
            self._write_journal("starting")
            new_args = ["new", "-s", self.name]
            if gpu_try is not None:
                new_args.extend(["--gpu", gpu_try])
            try:
                run_colab(
                    new_args,
                    config_path=self.config_path,
                    retries=0 if cascading else 2,
                )
                self.started = True
                break
            except ColabError as error:
                last_error = error
                if self.config_path.exists():
                    try:
                        self.config_path.unlink()
                    except OSError:
                        pass
                if cascading and _is_unavailable(str(error)):
                    sys.stderr.write(f"Colab GPU {gpu_try} unavailable, trying next tier...\n")
                    sys.stderr.flush()
                    continue
                self.balance_after = read_usage()["balance_cu"]
                self._write_journal("failed_assign")
                raise

        if not self.started:
            self.balance_after = read_usage()["balance_cu"]
            self._write_journal("failed_assign")
            raise ColabError(f"All Colab GPU tiers unavailable ({', '.join(AUTO_GPU_ORDER)}): {last_error}")

        live = read_usage()
        self.usage_rate_per_hr = live["usage_rate_per_hr"]
        self._write_journal("active")
        # Give a fresh GPU runtime a brief moment to settle before opening the first kernel websocket.
        time.sleep(3.0)
        return self

    def upload(self, local: Path, remote: str) -> None:
        run_colab(["upload", "-s", self.name, str(local), remote], config_path=self.config_path, retries=4)

    def download(self, remote: str, local: Path) -> None:
        local.parent.mkdir(parents=True, exist_ok=True)
        run_colab(["download", "-s", self.name, remote, str(local)], config_path=self.config_path, retries=4)

    def exec_python(
        self,
        code: str,
        *,
        echo: bool = True,
        retries: int = 5,
        exec_timeout: int = 120,
        subprocess_timeout: float = 240.0,
    ) -> str:
        proc = run_colab(
            ["exec", "-s", self.name, "--timeout", str(exec_timeout)],
            config_path=self.config_path,
            input_text=code,
            retries=retries,
            timeout=subprocess_timeout,
        )
        if echo and proc.stdout:
            sys.stdout.write(proc.stdout)
            sys.stdout.flush()
        return proc.stdout

    def run_driver(self, script_path: Path, work_dir: str, *, poll_seconds: float = 10.0) -> None:
        """Uploads `script_path` into `work_dir/driver.py`, runs it detached on the VM,
        and polls its log/status over resilient short `colab exec` calls so transient
        WebSocket drops never interrupt long GPU jobs."""
        remote_script = f"{work_dir}/driver.py"
        remote_log = f"{work_dir}/driver.log"
        remote_rc = f"{work_dir}/driver.rc"
        remote_pid = f"{work_dir}/driver.pid"

        self.upload(script_path, remote_script)
        launch_code = f"""
import os, subprocess, sys
from pathlib import Path
work = Path({work_dir!r})
work.mkdir(parents=True, exist_ok=True)
for f in (Path({remote_log!r}), Path({remote_rc!r}), Path({remote_pid!r})):
    f.unlink(missing_ok=True)
wrapper = work / "_launch.py"
wrapper.write_text(
    "import subprocess, sys\\n"
    "from pathlib import Path\\n"
    "with open({remote_log!r}, 'w', buffering=1) as log:\\n"
    "    proc = subprocess.run([sys.executable, '-u', {remote_script!r}], stdout=log, stderr=subprocess.STDOUT)\\n"
    "Path({remote_rc!r}).write_text(str(proc.returncode))\\n"
)
p = subprocess.Popen(
    [sys.executable, str(wrapper)],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
Path({remote_pid!r}).write_text(str(p.pid))
print("LAUNCHED_PID", p.pid)
"""
        self.exec_python(launch_code)

        offset = 0
        tail_lines: list[str] = []
        poll_failures = 0
        while True:
            time.sleep(poll_seconds)
            poll_code = f"""
import json, os
from pathlib import Path
log_p = Path({remote_log!r})
rc_p = Path({remote_rc!r})
pid_p = Path({remote_pid!r})
chunk = ""
new_offset = {offset}
if log_p.exists():
    data = log_p.read_bytes()
    if len(data) > {offset}:
        chunk = data[{offset}:].decode("utf-8", errors="replace")
        new_offset = len(data)
rc = int(rc_p.read_text().strip()) if rc_p.exists() else None
alive = False
if rc is None and pid_p.exists():
    try:
        os.kill(int(pid_p.read_text().strip()), 0)
        alive = True
    except OSError:
        alive = False
print("UF_POLL:" + json.dumps({{"offset": new_offset, "chunk": chunk, "rc": rc, "alive": alive}}))
"""
            try:
                out = self.exec_python(
                    poll_code,
                    echo=False,
                    retries=6,
                    exec_timeout=25,
                    subprocess_timeout=40.0,
                )
                poll_failures = 0
            except ColabError:
                poll_failures += 1
                if poll_failures >= 5:
                    raise
                time.sleep(min(poll_seconds * poll_failures, 30.0))
                continue
            payload = None
            for line in out.splitlines():
                if line.startswith("UF_POLL:"):
                    payload = json.loads(line[len("UF_POLL:"):])
            if payload is None:
                continue
            offset = int(payload["offset"])
            chunk = str(payload["chunk"])
            if chunk:
                sys.stdout.write(chunk)
                sys.stdout.flush()
                tail_lines.extend(line for line in chunk.splitlines() if line.strip())
                tail_lines = tail_lines[-40:]
            rc = payload["rc"]
            if rc is not None:
                if rc != 0:
                    last = tail_lines[-1] if tail_lines else f"Remote driver exited with status {rc}"
                    raise ColabError(last)
                return
            if not payload["alive"]:
                last = tail_lines[-1] if tail_lines else "Remote driver stopped unexpectedly without writing an exit code"
                raise ColabError(last)

    def stop(self) -> None:
        stopped_ok = not self.started
        if self.started and not self.stopped:
            proc = run_colab(
                ["stop", "-s", self.name],
                config_path=self.config_path,
                check=False,
                retries=2,
            )
            after = read_usage()
            self.balance_after = after["balance_cu"]
            combined = f"{proc.stdout}\n{proc.stderr}".lower()
            already_gone = "not found" in combined or "no active" in combined or "no session" in combined
            if proc.returncode == 0 or already_gone:
                self.stopped = True
                stopped_ok = True
                self._write_journal("stopped")
            else:
                # Preserve config_path & journal status so Reconciler can retry reaping the VM.
                self._write_journal("stop_failed")
                sys.stderr.write(
                    f"Warning: colab stop failed for {self.name} (rc={proc.returncode}); left spend.json for reconciler\n"
                )
                sys.stderr.flush()
        if stopped_ok and self.config_path.exists():
            try:
                self.config_path.unlink()
            except OSError:
                pass

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        try:
            self.stop()
        finally:
            if self._prev_sigterm is not None:
                signal.signal(signal.SIGTERM, self._prev_sigterm)
            if self._prev_sigint is not None:
                signal.signal(signal.SIGINT, self._prev_sigint)

    def telemetry(self) -> dict[str, Any]:
        elapsed = round(time.monotonic() - self.started_at, 1) if self.started_at else 0.0
        return {
            "session": self.name,
            "requested_gpu": self.requested_gpu or "CPU",
            "gpu": self.gpu or "CPU",
            "elapsed_seconds": elapsed,
            "balance_before_cu": self.balance_before,
            "balance_after_cu": self.balance_after,
            "compute_units_used": self._compute_used(),
            "usage_rate_per_hr": self.usage_rate_per_hr,
        }

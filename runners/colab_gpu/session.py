"""Ephemeral Google Colab VM session lifecycle via the local `colab` CLI.

Requests `colab stop` on teardown and SIGTERM/SIGINT cancellation, isolates each
step's session state via `--config`, supports `auto` GPU failover in AUTO_GPU_ORDER
with fast 503 failover (`COLAB_CLI_ASSIGN_RETRIES=0`),
writes an atomic write-ahead `spend.json` journal before allocating a VM so an
orphan reconciler can always stop a crashed session and charge real Compute Units,
and runs long GPU drivers detached with resilient log streaming (`run_driver`).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

VALID_GPUS = ("T4", "L4", "G4", "A100", "H100")
AUTO_GPU_ORDER = ("G4", "H100", "L4", "A100", "T4")
SCREENING_GPU_ORDER = ("T4", "L4", "G4")
VALID_GPU_CHOICES = (*VALID_GPUS, "auto")
SPEND_JOURNAL = "spend.json"
DEFAULT_CHUNK_MB = 85

_DNS_SHIM = Path(__file__).resolve().parent / "_dns_shim"
_BALANCE_RE = re.compile(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", re.IGNORECASE)
_RATE_RE = re.compile(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)/hr", re.IGNORECASE)
_ACTIVE_RE = re.compile(r"Active assignments:\s*([0-9]+)", re.IGNORECASE)
_UNAVAILABLE_MARKERS = (
    "Service Unavailable",
    "503",
    "quota",
    "No backend",
    "Allocation refused",
    "precondition failed",
    "capacity limit",
    "too many active sessions",
)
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


class ColabBudgetExceeded(ColabError):
    """Raised when a session reaches or would exceed its configured `max_cu` hard brake."""


def _is_transient(text: str) -> bool:
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def _is_unavailable(text: str) -> bool:
    return any(marker in text for marker in _UNAVAILABLE_MARKERS)


def _utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _checkpoints_advancing(checkpoint_history: list[Any] | None) -> bool:
    if not checkpoint_history or len(checkpoint_history) < 2:
        return False
    steps: list[float] = []
    for item in checkpoint_history:
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            steps.append(float(item))
        elif isinstance(item, dict):
            for key in ("step", "progress", "completed"):
                val = item.get(key)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    steps.append(float(val))
                    break
    return len(steps) >= 2 and steps[-1] > steps[-2]


def _verify_archive_on_disk(archive_path: Path, expected_sha256: str | None = None) -> tuple[bool, dict[str, Any]]:
    """Read-only verification of whether a target output archive exists intact on disk."""
    if not archive_path.is_file():
        return False, {"archive_status": "missing_archive"}
    size = archive_path.stat().st_size
    if size <= 0:
        return False, {"archive_status": "empty_archive"}

    h = hashlib.sha256()
    with archive_path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    actual_sha = h.hexdigest()

    if expected_sha256:
        clean_expected = expected_sha256.strip().lower().removeprefix("sha256:")
        if actual_sha != clean_expected:
            return False, {"archive_status": "sha256_mismatch", "sha256": actual_sha, "size_bytes": size}

    name_low = archive_path.name.lower()
    if name_low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
        try:
            with tarfile.open(archive_path, "r:*") as tf:
                members = tf.getmembers()
                if not members:
                    return False, {"archive_status": "empty_tar_archive", "sha256": actual_sha, "size_bytes": size}
                for m in members:
                    rel = m.name.rstrip("/")
                    if rel.startswith("/") or ".." in Path(rel).parts or m.issym() or m.islnk():
                        return False, {"archive_status": "unsafe_tar_member", "sha256": actual_sha, "size_bytes": size}
        except (tarfile.TarError, EOFError, OSError):
            return False, {"archive_status": "corrupt_archive", "sha256": actual_sha, "size_bytes": size}

    return True, {"archive_status": "intact", "sha256": actual_sha, "size_bytes": size}


def inspect_dropped_session_recovery(
    archive_path: str | Path | None,
    *,
    expected_sha256: str | None = None,
    checkpoint_history: list[Any] | None = None,
) -> dict[str, Any]:
    """Graduated Environment Guard 2 (Intact-Archive Recovery Guard — strictly read-only).

    When a remote SSH/Colab session drops or goes silent, inspects checkpoint
    progression and verifies whether the target output archive already exists
    intact on disk before allowing a kill or restart from scratch.
    """
    advancing = _checkpoints_advancing(checkpoint_history)
    path_obj = Path(archive_path) if archive_path else None
    if path_obj is not None:
        ok, info = _verify_archive_on_disk(path_obj, expected_sha256=expected_sha256)
        if ok:
            return {
                "action": "recover_and_verify",
                "intact_archive": True,
                "checkpoints_advancing": advancing,
                "kill_or_restart": False,
                "archive_path": str(path_obj),
                **info,
                "reason": (
                    "Intact verified output archive already exists on disk; "
                    "recover and run remaining checks instead of killing or restarting from scratch."
                ),
            }
    else:
        info = {"archive_status": "no_archive_path"}

    if advancing:
        return {
            "action": "back_off_and_monitor",
            "intact_archive": False,
            "checkpoints_advancing": True,
            "kill_or_restart": False,
            "archive_path": str(path_obj) if path_obj else None,
            **info,
            "reason": "Checkpoints are actively advancing; back off and monitor instead of restarting.",
        }

    return {
        "action": "safe_to_restart",
        "intact_archive": False,
        "checkpoints_advancing": False,
        "kill_or_restart": True,
        "archive_path": str(path_obj) if path_obj else None,
        **info,
        "reason": (
            f"No intact archive on disk ({info.get('archive_status')}) and checkpoints are not advancing; "
            "clean restart permitted."
        ),
    }


def reported_session_gpu(sess: Any) -> str:
    """Return the actual device assigned to a session, or 'unassigned' before start."""
    if not getattr(sess, "started", True):
        return "unassigned"
    if getattr(sess, "provider", None) == "local":
        return "LOCAL_CPU"
    gpu = getattr(sess, "gpu", None)
    if gpu == "auto":
        return "unassigned"
    return str(gpu or "CPU")


def run_colab(
    args: list[str],
    *,
    config_path: Path | None = None,
    check: bool = True,
    input_text: str | None = None,
    retries: int = 0,
    timeout: float | None = 240.0,
    assign_retries: int | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = ["colab"]
    if config_path is not None:
        cmd.extend(["--config", str(config_path)])
    cmd.extend(args)

    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{_DNS_SHIM}:{existing_pp}" if existing_pp else str(_DNS_SHIM)
    if assign_retries is not None:
        env["COLAB_CLI_ASSIGN_RETRIES"] = str(assign_retries)
        env["COLAB_CLI_RETRY_BACKOFF"] = "3"
    else:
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


def read_usage() -> dict[str, float | int | None]:
    """Reads current Compute Unit balance, active burn rate, and active assignments via `colab usage`."""
    proc = run_colab(["usage"], check=False)
    text = f"{proc.stdout}\n{proc.stderr}"
    balance_match = _BALANCE_RE.search(text)
    rate_match = _RATE_RE.search(text)
    active_match = _ACTIVE_RE.search(text)
    return {
        "balance_cu": float(balance_match.group(1)) if balance_match else None,
        "usage_rate_per_hr": float(rate_match.group(1)) if rate_match else None,
        "active_assignments": int(active_match.group(1)) if active_match else None,
    }


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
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
        config_path: Path | None = None,
        high_mem: bool = False,
        max_cu: float | None = None,
        budget_poll_seconds: float = 120.0,
        assign_wait_seconds: float = 7200.0,
        assign_poll_seconds: float = 15.0,
        install_signal_handlers: bool | None = None,
    ) -> None:
        if gpu is not None and gpu not in VALID_GPU_CHOICES:
            raise ColabError(
                f"Unsupported Colab GPU {gpu!r}; choose one of {', '.join(VALID_GPU_CHOICES)}"
            )
        if max_cu is not None and max_cu <= 0:
            raise ColabError(f"max_cu must be positive, got {max_cu!r}")
        self.requested_gpu = gpu
        self.gpu: str | None = None if gpu == "auto" else gpu
        self.high_mem = bool(high_mem)
        self.name = f"{prefix}-{uuid.uuid4().hex[:8]}"
        self.base_dir = (state_dir or Path.cwd()).resolve()
        if config_path is not None:
            self._owns_config_path = True
            self.config_path = Path(config_path).expanduser().resolve()
        else:
            env_config_path = os.environ.get("COLAB_CONFIG_PATH", "").strip()
            self._owns_config_path = not bool(env_config_path)
            self.config_path = (
                Path(env_config_path).expanduser().resolve()
                if env_config_path
                else (self.base_dir / f"{self.name}-colab.json").resolve()
            )
        self.journal_path = (journal_path or (self.base_dir / SPEND_JOURNAL)).resolve()
        self.max_cu = float(max_cu) if max_cu is not None else None
        self.budget_poll_seconds = max(30.0, float(budget_poll_seconds))
        self.assign_wait_seconds = max(0.0, float(assign_wait_seconds))
        self.assign_poll_seconds = max(5.0, float(assign_poll_seconds))
        self._install_signal_handlers = (
            (threading.current_thread() is threading.main_thread())
            if install_signal_handlers is None
            else bool(install_signal_handlers)
        )
        self.budget_tripped = False
        self.started = False
        self.stopped = False
        self.started_at: float | None = None
        self.stopped_at: float | None = None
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
            "gpu": reported_session_gpu(self),
            "status": status,
            "pid": os.getpid(),
            "started_at": self.started_at_iso,
            "updated_at": _utc_iso(),
            "balance_before_cu": self.balance_before,
            "balance_after_cu": self.balance_after,
            "usage_rate_per_hr": self.usage_rate_per_hr,
            "compute_units_used": self._compute_used(),
            "max_cu": self.max_cu,
            "budget_tripped": self.budget_tripped,
        }
        _atomic_write_json(self.journal_path, payload)

    def check_budget(self) -> float | None:
        """Checks live Colab CU consumption against `max_cu`. Stops the VM immediately on breach."""
        if self.max_cu is None or self.balance_before is None:
            return None
        live = read_usage()
        bal = live["balance_cu"]
        if live["usage_rate_per_hr"] is not None:
            self.usage_rate_per_hr = live["usage_rate_per_hr"]
        if bal is None:
            return None
        used = round(max(0.0, self.balance_before - bal), 4)
        if used >= self.max_cu:
            self.budget_tripped = True
            self.balance_after = bal
            self.stop(status_override="budget_stopped")
            raise ColabBudgetExceeded(
                f"Colab session {self.name} hit max_cu hard brake ({used:.2f} >= {self.max_cu:.2f} CU); stop requested."
            )
        return used

    def _on_signal(self, signum: int, _frame: Any) -> None:
        self.stop()
        raise SystemExit(128 + signum)

    def __enter__(self) -> ColabSession:
        before = read_usage()
        self.balance_before = before["balance_cu"]
        if self._install_signal_handlers and threading.current_thread() is threading.main_thread():
            self._prev_sigterm = signal.signal(signal.SIGTERM, self._on_signal)
            self._prev_sigint = signal.signal(signal.SIGINT, self._on_signal)

        self.started_at = time.monotonic()
        self.started_at_iso = _utc_iso()

        gpu_candidates: tuple[str | None, ...] = (
            AUTO_GPU_ORDER if self.requested_gpu == "auto" else (self.requested_gpu,)
        )
        cascading = len(gpu_candidates) > 1
        last_error: ColabError | None = None
        assign_deadline = time.monotonic() + self.assign_wait_seconds

        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        while not self.started:
            for gpu_try in gpu_candidates:
                self.gpu = gpu_try
                self._write_journal("starting")
                new_args = ["new", "-s", self.name]
                if gpu_try is not None:
                    new_args.extend(["--gpu", gpu_try])
                if self.high_mem:
                    new_args.append("--high-mem")
                try:
                    before_try = read_usage()
                    run_colab(
                        new_args,
                        config_path=self.config_path,
                        retries=0 if cascading else 1,
                    )
                    self.started = True
                    self.started_at = time.monotonic()
                    self.started_at_iso = _utc_iso()
                    if before_try["balance_cu"] is not None:
                        self.balance_before = before_try["balance_cu"]
                    break
                except ColabError as error:
                    last_error = error
                    if self.requested_gpu == "auto":
                        self.gpu = None
                    if self._owns_config_path and self.config_path.exists():
                        try:
                            self.config_path.unlink()
                        except OSError:
                            pass
                    if _is_unavailable(str(error)):
                        if cascading:
                            sys.stderr.write(f"Colab GPU {gpu_try} unavailable.\n")
                            sys.stderr.flush()
                        continue
                    self.balance_after = read_usage()["balance_cu"]
                    self._write_journal("failed_assign")
                    raise

            if self.started:
                break
            remaining = assign_deadline - time.monotonic()
            if remaining <= 0:
                break
            wait_s = min(self.assign_poll_seconds, remaining)
            self._write_journal("waiting_slot")
            sys.stderr.write(
                f"All Colab GPU slots busy ({last_error}); waiting {wait_s:.0f}s for a free slot ({remaining:.0f}s left)...\n"
            )
            sys.stderr.flush()
            time.sleep(wait_s)

        if not self.started:
            self.balance_after = read_usage()["balance_cu"]
            self._write_journal("failed_assign")
            tiers = ", ".join(g or "CPU" for g in gpu_candidates)
            raise ColabError(f"All Colab GPU tiers unavailable ({tiers}): {last_error}")

        live = read_usage()
        self.usage_rate_per_hr = live["usage_rate_per_hr"]
        self._write_journal("active")
        # Give a fresh runtime a brief moment to settle, then confirm kernel readiness
        # with retries so transient cold websocket drops ("Connection was lost") never
        # abort the first real workload step.
        time.sleep(3.0)
        self._wait_for_kernel_ready()
        return self

    def _wait_for_kernel_ready(self, *, attempts: int = 4) -> None:
        last_err: Exception | None = None
        for idx in range(attempts):
            try:
                out = self.exec_python(
                    "print('UF_KERNEL_READY')",
                    echo=False,
                    retries=2,
                    exec_timeout=30,
                    subprocess_timeout=45.0,
                )
                if "UF_KERNEL_READY" in out:
                    return
            except ColabError as exc:
                last_err = exc
                if not _is_transient(str(exc)) or idx + 1 >= attempts:
                    raise
                time.sleep(2.5 * (idx + 1))
        if last_err is not None:
            raise last_err

    def run_detached_command(
        self,
        command: str,
        work_dir: str,
        *,
        job_name: str = "job",
        cwd: str = "/content",
        env_extra: dict[str, str] | None = None,
        pythonpath: list[str] | None = None,
        reap_previous_pid: bool = True,
        max_cpu_jobs: int | None = None,
    ) -> dict[str, Any]:
        """Launch a shell command detached (`start_new_session=True`, `<1s` kernel hold).

        Graduated F3 Detached Remote Runner Guard: avoids the 30s `colab exec`
        silence timeout, never double-wraps `setsid`, injects standard toolchain
        `PATH` (`~/.cargo/bin`, `~/.elan/bin`, `/usr/local/cuda/bin`) and
        `PYTHONPATH`, reaps any previous PID group for `job_name`, and optionally
        enforces shared-VM CPU headroom (`max_cpu_jobs`).
        """
        if max_cpu_jobs is not None:
            headroom = self.check_vm_cpu_headroom(max_cpu_jobs=max_cpu_jobs)
            if not headroom["allow_launch"]:
                raise ColabError(
                    f"Shared-VM CPU contention guard blocked {job_name!r}: "
                    f"{headroom['active_cpu_jobs']} >= {headroom['max_cpu_jobs']} active CPU jobs."
                )

        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(job_name or "job")).strip("_") or "job"
        remote_log = f"{work_dir.rstrip('/')}/{safe_name}.log"
        remote_rc = f"{work_dir.rstrip('/')}/{safe_name}.rc"
        remote_pid = f"{work_dir.rstrip('/')}/{safe_name}.pid"
        remote_script = f"{work_dir.rstrip('/')}/{safe_name}.sh"
        merged_pp = list(pythonpath or [])
        for dpp in (work_dir, "/tmp", "/content"):
            if dpp not in merged_pp:
                merged_pp.append(dpp)
        env_overrides = dict(env_extra or {})

        launch_code = f"""
import json, os, signal, subprocess, sys
from pathlib import Path
work = Path({work_dir!r})
work.mkdir(parents=True, exist_ok=True)
pid_file = Path({remote_pid!r})
if {bool(reap_previous_pid)!r} and pid_file.exists():
    try:
        old_pid = int(pid_file.read_text().strip())
        if old_pid > 1 and old_pid != os.getpid():
            os.killpg(old_pid, signal.SIGTERM)
    except (ValueError, ProcessLookupError, PermissionError, OSError):
        pass
for p in (Path({remote_log!r}), Path({remote_rc!r}), pid_file):
    p.unlink(missing_ok=True)
Path({remote_script!r}).write_text({command!r} + "\\n", encoding="utf-8")
env = dict(os.environ)
for extra_bin in (os.path.expanduser("~/.cargo/bin"), os.path.expanduser("~/.elan/bin"), "/usr/local/cuda/bin"):
    if extra_bin not in env.get("PATH", ""):
        env["PATH"] = extra_bin + ":" + env.get("PATH", "")
extra_pp = {merged_pp!r}
existing_pp = [p for p in env.get("PYTHONPATH", "").split(":") if p]
env["PYTHONPATH"] = ":".join(extra_pp + [p for p in existing_pp if p not in extra_pp])
env.update({env_overrides!r})
wrapper = work / f"_{safe_name}_launch.py"
wrapper.write_text(
    "import subprocess\\n"
    "from pathlib import Path\\n"
    "with open({remote_log!r}, 'wb') as log:\\n"
    "    proc = subprocess.run(['bash', {remote_script!r}], cwd={cwd!r}, stdout=log, stderr=subprocess.STDOUT)\\n"
    "Path({remote_rc!r}).write_text(str(proc.returncode))\\n",
    encoding="utf-8",
)
proc = subprocess.Popen(
    [sys.executable, str(wrapper)],
    env=env,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
pid_file.write_text(str(proc.pid))
print("UF_DETACHED:" + json.dumps({{"pid": proc.pid, "log": {remote_log!r}, "rc": {remote_rc!r}, "pid_file": {remote_pid!r}}}))
"""
        out = self.exec_python(launch_code, echo=False, retries=3, exec_timeout=30, subprocess_timeout=45.0)
        for line in reversed(out.splitlines()):
            if line.startswith("UF_DETACHED:"):
                return json.loads(line[len("UF_DETACHED:") :])
        raise ColabError(f"Detached launch for {job_name!r} did not emit UF_DETACHED; tail: {out[-300:]!r}")

    def run_shell(
        self,
        command: str,
        *,
        cwd: str = "/content",
        env_extra: dict[str, str] | None = None,
        timeout: int = 600,
        check: bool = True,
        echo: bool = False,
        detached: bool = False,
        work_dir: str = "/tmp/uf_detached",
        job_name: str = "shell_job",
        max_cpu_jobs: int | None = None,
    ) -> dict[str, Any]:
        """Run a shell command on the Colab VM via Python subprocess (safe against magic interpolation).

        When `detached=True`, delegates to `run_detached_command()` so long
        quiet builds never hit the 30s `colab exec` silence timeout.
        """
        if detached:
            return self.run_detached_command(
                command,
                work_dir,
                job_name=job_name,
                cwd=cwd,
                env_extra=env_extra,
                max_cpu_jobs=max_cpu_jobs,
            )
        payload_code = f"""
import json, os, subprocess, time
t0 = time.monotonic()
env = dict(os.environ)
for extra_bin in (os.path.expanduser("~/.cargo/bin"), os.path.expanduser("~/.elan/bin"), "/usr/local/cuda/bin"):
    if extra_bin not in env.get("PATH", ""):
        env["PATH"] = extra_bin + ":" + env.get("PATH", "")
env.update({dict(env_extra or {})!r})
proc = subprocess.run(
    ["bash", "-lc", {command!r}],
    cwd={cwd!r},
    env=env,
    text=True,
    capture_output=True,
    timeout={int(timeout)},
)
res = {{
    "returncode": proc.returncode,
    "stdout": proc.stdout[-65536:],
    "stderr": proc.stderr[-32768:],
    "elapsed_seconds": round(time.monotonic() - t0, 3),
}}
print("UF_SHELL_RESULT:" + json.dumps(res), flush=True)
"""
        out = self.exec_python(
            payload_code,
            echo=echo,
            retries=3,
            exec_timeout=max(60, int(timeout) + 30),
            subprocess_timeout=float(timeout) + 90.0,
        )
        parsed: dict[str, Any] | None = None
        for line in reversed(out.splitlines()):
            if line.startswith("UF_SHELL_RESULT:"):
                parsed = json.loads(line[len("UF_SHELL_RESULT:") :])
                break
        if parsed is None:
            raise ColabError(f"Remote shell command did not emit UF_SHELL_RESULT; tail: {out[-400:]!r}")
        if check and int(parsed["returncode"]) != 0:
            tail = (parsed["stderr"] or parsed["stdout"])[-1200:]
            raise ColabError(f"Remote shell failed (rc={parsed['returncode']}): {tail}")
        return parsed

    def upload(self, local: Path, remote: str) -> None:
        run_colab(["upload", "-s", self.name, str(local), remote], config_path=self.config_path, retries=4)

    def download(self, remote: str, local: Path) -> None:
        local.parent.mkdir(parents=True, exist_ok=True)
        run_colab(["download", "-s", self.name, remote, str(local)], config_path=self.config_path, retries=4)

    def download_chunked(
        self,
        remote_dir: str,
        local_dir: Path,
        *,
        chunk_mb: int = DEFAULT_CHUNK_MB,
        stage_remote: str | None = None,
        keep_chunks: bool = False,
    ) -> dict[str, Any]:
        """Tar-splits `remote_dir` into `chunk_mb` SHA-256-verified chunks on the Colab VM,
        downloads each chunk with resume & integrity verification, and extracts into `local_dir`.
        Avoids Jupyter Contents API failures on multi-hundred-MB and GB-scale weight bundles."""
        if chunk_mb < 1:
            raise ColabError(f"chunk_mb must be >= 1, got {chunk_mb!r}")
        local_dir = local_dir.resolve()
        remote_clean = remote_dir.rstrip("/")
        stage_dir = stage_remote or f"{remote_clean}._uf_chunks"
        stage_code = f"""
import hashlib, json, shutil, subprocess
from pathlib import Path
src = Path({remote_clean!r})
if not src.exists():
    raise FileNotFoundError(f"Remote artifact missing: {{src}}")
stage = Path({stage_dir!r})
if stage.exists():
    shutil.rmtree(stage)
stage.mkdir(parents=True, exist_ok=True)
tar_p = stage / "archive.tar"
subprocess.run(["tar", "-C", str(src.parent), "-cf", str(tar_p), src.name], check=True)
subprocess.run(["split", "-b", f"{int(chunk_mb)}m", "-d", "-a", "3", str(tar_p), str(stage / "chunk_")], check=True)
def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while buf := f.read(4 << 20):
            h.update(buf)
    return h.hexdigest()
chunks = sorted(p.name for p in stage.iterdir() if p.name.startswith("chunk_"))
meta = {{
    "entry_name": src.name,
    "tar_size": tar_p.stat().st_size,
    "tar_sha256": sha256_file(tar_p),
    "chunks": [
        {{"name": c, "size": (stage / c).stat().st_size, "sha256": sha256_file(stage / c)}}
        for c in chunks
    ],
}}
tar_p.unlink(missing_ok=True)
(stage / "chunks_manifest.json").write_text(json.dumps(meta, indent=2))
print("UF_CHUNKS_READY", len(chunks), meta["tar_size"])
"""
        self.exec_python(stage_code, exec_timeout=300, subprocess_timeout=360.0)

        stage_local = self.base_dir / f".{local_dir.name}._chunks"
        stage_local.mkdir(parents=True, exist_ok=True)
        manifest_local = stage_local / "chunks_manifest.json"
        self.download(f"{stage_dir}/chunks_manifest.json", manifest_local)
        meta = json.loads(manifest_local.read_text())

        def _sha256(path: Path) -> str:
            h = hashlib.sha256()
            with path.open("rb") as fh:
                while buf := fh.read(4 << 20):
                    h.update(buf)
            return h.hexdigest()

        tar_local = stage_local / "archive.tar"
        h_tar = hashlib.sha256()
        total_chunks = len(meta["chunks"])
        with tar_local.open("wb") as fout:
            for i, ch in enumerate(meta["chunks"], 1):
                cpath = stage_local / ch["name"]
                if not (
                    cpath.exists()
                    and cpath.stat().st_size == ch["size"]
                    and _sha256(cpath) == ch["sha256"]
                ):
                    print(f"Downloading {ch['name']} ({i}/{total_chunks}, {ch['size'] / 1e6:.1f} MB)...", flush=True)
                    self.download(f"{stage_dir}/{ch['name']}", cpath)
                got = _sha256(cpath)
                if got != ch["sha256"] or cpath.stat().st_size != ch["size"]:
                    raise ColabError(
                        f"Chunk integrity mismatch on {ch['name']}: expected {ch['sha256']}, got {got}"
                    )
                with cpath.open("rb") as fin:
                    while buf := fin.read(4 << 20):
                        fout.write(buf)
                        h_tar.update(buf)

        if h_tar.hexdigest() != meta["tar_sha256"]:
            raise ColabError(
                f"Reassembled archive SHA-256 mismatch: expected {meta['tar_sha256']}, got {h_tar.hexdigest()}"
            )

        extract_tmp = stage_local / "extracted"
        if extract_tmp.exists():
            shutil.rmtree(extract_tmp)
        extract_tmp.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tar_local, "r") as tf:
            tf.extractall(extract_tmp, filter="data")

        extracted_entry = extract_tmp / meta["entry_name"]
        if not extracted_entry.exists():
            raise ColabError(f"Expected extracted entry {meta['entry_name']!r} not found")
        if local_dir.exists():
            shutil.rmtree(local_dir)
        local_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(extracted_entry), str(local_dir))

        if not keep_chunks:
            shutil.rmtree(stage_local, ignore_errors=True)
        self.exec_python(
            f"import shutil; shutil.rmtree({stage_dir!r}, ignore_errors=True)",
            echo=False,
            exec_timeout=60,
            subprocess_timeout=90.0,
        )
        return meta

    def upload_chunked(
        self,
        local_path: Path,
        remote_dir: str,
        *,
        chunk_mb: int = DEFAULT_CHUNK_MB,
    ) -> dict[str, Any]:
        """Tar-splits `local_path` into `chunk_mb` SHA-256-verified chunks, uploads them to the
        Colab VM, verifies every chunk + reassembled tar SHA-256 remotely, and extracts into `remote_dir`."""
        if chunk_mb < 1:
            raise ColabError(f"chunk_mb must be >= 1, got {chunk_mb!r}")
        local_path = local_path.resolve()
        if not local_path.exists():
            raise ColabError(f"Local upload path does not exist: {local_path}")

        stage_local = self.base_dir / f".{local_path.name}._uf_upload_chunks"
        if stage_local.exists():
            shutil.rmtree(stage_local)
        stage_local.mkdir(parents=True, exist_ok=True)
        try:
            tar_local = stage_local / "archive.tar"
            with tarfile.open(tar_local, "w", dereference=True) as tf:
                tf.add(local_path, arcname=local_path.name)

            chunk_bytes = int(chunk_mb) * 1024 * 1024
            h_tar = hashlib.sha256()
            chunks_meta: list[dict[str, Any]] = []
            idx = 0
            with tar_local.open("rb") as fin:
                while True:
                    buf = fin.read(chunk_bytes)
                    if not buf:
                        break
                    cname = f"chunk_{idx:03d}"
                    (stage_local / cname).write_bytes(buf)
                    chunks_meta.append(
                        {
                            "name": cname,
                            "size": len(buf),
                            "sha256": hashlib.sha256(buf).hexdigest(),
                        }
                    )
                    h_tar.update(buf)
                    idx += 1

            meta = {
                "entry_name": local_path.name,
                "tar_size": tar_local.stat().st_size,
                "tar_sha256": h_tar.hexdigest(),
                "chunks": chunks_meta,
            }
            manifest_local = stage_local / "chunks_manifest.json"
            manifest_local.write_text(json.dumps(meta, indent=2) + "\n")

            remote_clean = remote_dir.rstrip("/")
            remote_stage = f"{remote_clean}._uf_upload_chunks"

            def _ensure_stage() -> set[str]:
                out = self.exec_python(
                    f"import json; from pathlib import Path; p = Path({remote_stage!r}); "
                    f"p.mkdir(parents=True, exist_ok=True); "
                    f"print('UF_PRESENT:' + json.dumps([x.name for x in p.iterdir()]))",
                    echo=False,
                )
                for line in out.splitlines():
                    if line.startswith("UF_PRESENT:"):
                        return set(json.loads(line[len("UF_PRESENT:"):]))
                return set()

            _ensure_stage()
            self.upload(manifest_local, f"{remote_stage}/chunks_manifest.json")
            total_chunks = len(chunks_meta)
            for i, ch in enumerate(chunks_meta, 1):
                print(f"Uploading {ch['name']} ({i}/{total_chunks}, {ch['size'] / 1e6:.1f} MB)...", flush=True)
                for attempt in range(4):
                    try:
                        self.upload(stage_local / ch["name"], f"{remote_stage}/{ch['name']}")
                        break
                    except ColabError:
                        if attempt == 3:
                            raise
                        time.sleep(4.0 * (attempt + 1))
                        present = _ensure_stage()
                        if "chunks_manifest.json" not in present:
                            self.upload(manifest_local, f"{remote_stage}/chunks_manifest.json")
                        for prev in chunks_meta[:i - 1]:
                            if prev["name"] not in present:
                                self.upload(stage_local / prev["name"], f"{remote_stage}/{prev['name']}")

            reassemble_code = f"""
import hashlib, json, shutil, tarfile
from pathlib import Path
stage = Path({remote_stage!r})
meta = json.loads((stage / "chunks_manifest.json").read_text())
tar_p = stage / "archive.tar"
h_tar = hashlib.sha256()
with tar_p.open("wb") as fout:
    for ch in meta["chunks"]:
        data = (stage / ch["name"]).read_bytes()
        if len(data) != ch["size"] or hashlib.sha256(data).hexdigest() != ch["sha256"]:
            raise RuntimeError(f"Uploaded chunk corrupted: {{ch['name']}}")
        fout.write(data)
        h_tar.update(data)
if h_tar.hexdigest() != meta["tar_sha256"]:
    raise RuntimeError("Uploaded archive SHA-256 mismatch")
dst = Path({remote_clean!r})
dst.mkdir(parents=True, exist_ok=True)
with tarfile.open(tar_p, "r") as tf:
    tf.extractall(dst, filter="data")
shutil.rmtree(stage, ignore_errors=True)
print("UF_UPLOAD_VERIFIED", meta["entry_name"], meta["tar_size"])
"""
            self.exec_python(reassemble_code, exec_timeout=300, subprocess_timeout=360.0)
            return meta
        finally:
            shutil.rmtree(stage_local, ignore_errors=True)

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

    def check_vm_cpu_headroom(
        self,
        *,
        max_cpu_jobs: int = 2,
        process_pattern: str = r"python3|cargo|rustc|lake|rocq|probe_|verify_",
    ) -> dict[str, Any]:
        """Read-only shared-VM CPU contention guard before launching another background probe."""
        probe_code = f"""
import json, re, subprocess
ps = subprocess.run(
    ["ps", "-eo", "pid,pcpu,etime,args"],
    text=True,
    capture_output=True,
    check=False,
)
pat = re.compile({process_pattern!r})
active = []
for line in ps.stdout.splitlines()[1:]:
    parts = line.strip().split(None, 3)
    if len(parts) < 4:
        continue
    pid_s, pcpu_s, etime, args = parts
    if "jupyter" in args or "colab" in args or "ps -eo" in args:
        continue
    try:
        pcpu = float(pcpu_s)
    except ValueError:
        pcpu = 0.0
    if pcpu >= 15.0 and pat.search(args):
        active.append({{"pid": int(pid_s), "pcpu": pcpu, "etime": etime, "cmd": args[:140]}})
print("UF_CPU_HEADROOM:" + json.dumps({{"active_cpu_jobs": len(active), "jobs": active}}))
"""
        out = self.exec_python(probe_code, echo=False, retries=2, exec_timeout=20, subprocess_timeout=30.0)
        parsed: dict[str, Any] = {"active_cpu_jobs": 0, "jobs": []}
        for line in reversed(out.splitlines()):
            if line.startswith("UF_CPU_HEADROOM:"):
                parsed = json.loads(line[len("UF_CPU_HEADROOM:") :])
                break
        count = int(parsed.get("active_cpu_jobs", 0))
        allow = count < int(max_cpu_jobs)
        return {
            "allow_launch": allow,
            "action": "launch_permitted" if allow else "defer_cpu_contention",
            "active_cpu_jobs": count,
            "max_cpu_jobs": int(max_cpu_jobs),
            "jobs": parsed.get("jobs", []),
        }

    def run_driver(
        self,
        script_path: Path,
        work_dir: str,
        *,
        poll_seconds: float = 10.0,
        target_archive_path: Path | None = None,
        expected_archive_sha256: str | None = None,
        checkpoint_probe: Any | None = None,
        extra_env: dict[str, str] | None = None,
        pythonpath: list[str] | None = None,
        reap_previous_pid: bool = True,
    ) -> dict[str, Any] | None:
        """Uploads `script_path` into `work_dir/driver.py`, runs it detached on the VM,
        and polls its log/status over resilient short `colab exec` calls so transient
        WebSocket drops never interrupt long GPU jobs.

        Automatically injects standard toolchain PATH entries (`~/.cargo/bin`,
        `~/.elan/bin`, `/usr/local/cuda/bin`) and `PYTHONPATH` (`work_dir`, `/tmp`,
        `/content`), and optionally reaps any previous `driver.pid` process group
        before truncating `driver.log` so stale processes cannot corrupt fresh logs.

        On repeated connection drops, runs the Intact-Archive Recovery Guard before
        failing or allowing a restart from scratch.
        """
        remote_script = f"{work_dir}/driver.py"
        remote_log = f"{work_dir}/driver.log"
        remote_rc = f"{work_dir}/driver.rc"
        remote_pid = f"{work_dir}/driver.pid"
        merged_pythonpath = list(pythonpath or [])
        for default_pp in (work_dir, "/tmp", "/content"):
            if default_pp not in merged_pythonpath:
                merged_pythonpath.append(default_pp)
        env_overrides = dict(extra_env or {})

        self.exec_python(
            f"from pathlib import Path; Path({work_dir!r}).mkdir(parents=True, exist_ok=True)",
            echo=False,
        )
        self.upload(script_path, remote_script)
        launch_code = f"""
import os, signal, subprocess, sys
from pathlib import Path
work = Path({work_dir!r})
work.mkdir(parents=True, exist_ok=True)
pid_file = Path({remote_pid!r})
if {bool(reap_previous_pid)!r} and pid_file.exists():
    try:
        old_pid = int(pid_file.read_text().strip())
        if old_pid > 1 and old_pid != os.getpid():
            os.killpg(old_pid, signal.SIGTERM)
    except (ValueError, ProcessLookupError, PermissionError, OSError):
        pass
for f in (Path({remote_log!r}), Path({remote_rc!r}), pid_file):
    f.unlink(missing_ok=True)
env = dict(os.environ)
for extra_bin in (os.path.expanduser("~/.cargo/bin"), os.path.expanduser("~/.elan/bin"), "/usr/local/cuda/bin"):
    if extra_bin not in env.get("PATH", ""):
        env["PATH"] = extra_bin + ":" + env.get("PATH", "")
extra_pp = {merged_pythonpath!r}
existing_pp = [p for p in env.get("PYTHONPATH", "").split(":") if p]
env["PYTHONPATH"] = ":".join(extra_pp + [p for p in existing_pp if p not in extra_pp])
env.update({env_overrides!r})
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
    env=env,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
pid_file.write_text(str(p.pid))
print("LAUNCHED_PID", p.pid)
"""
        self.exec_python(launch_code)

        offset = 0
        tail_lines: list[str] = []
        poll_failures = 0
        last_budget_check = time.monotonic()
        while True:
            time.sleep(poll_seconds)
            if self.max_cu is not None and (time.monotonic() - last_budget_check) >= self.budget_poll_seconds:
                self.check_budget()
                last_budget_check = time.monotonic()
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
                    checkpoints = checkpoint_probe() if callable(checkpoint_probe) else None
                    if target_archive_path is not None or checkpoints:
                        recovery = inspect_dropped_session_recovery(
                            target_archive_path,
                            expected_sha256=expected_archive_sha256,
                            checkpoint_history=checkpoints,
                        )
                        if recovery["action"] == "recover_and_verify":
                            sys.stderr.write(
                                f"Intact archive recovered on disk ({recovery['archive_path']}); skipping restart.\n"
                            )
                            sys.stderr.flush()
                            return recovery
                        if recovery["action"] == "back_off_and_monitor":
                            poll_failures = 3
                            time.sleep(min(poll_seconds * 2.0, 30.0))
                            continue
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

    def stop(self, *, status_override: str | None = None) -> None:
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
                self.stopped_at = time.monotonic()
                stopped_ok = True
                self._write_journal(status_override or "stopped")
            else:
                # Preserve config_path & journal status so Reconciler can retry reaping the VM.
                self._write_journal("stop_failed")
                sys.stderr.write(
                    f"Warning: colab stop failed for {self.name} (rc={proc.returncode}); left spend.json for reconciler\n"
                )
                sys.stderr.flush()
        if stopped_ok and self._owns_config_path and self.config_path.exists():
            try:
                self.config_path.unlink()
            except OSError:
                pass

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        try:
            self.stop()
        finally:
            if threading.current_thread() is threading.main_thread():
                if self._prev_sigterm is not None:
                    signal.signal(signal.SIGTERM, self._prev_sigterm)
                if self._prev_sigint is not None:
                    signal.signal(signal.SIGINT, self._prev_sigint)

    def telemetry(self) -> dict[str, Any]:
        end_t = self.stopped_at if self.stopped_at is not None else time.monotonic()
        elapsed = round(end_t - self.started_at, 1) if self.started_at else 0.0
        return {
            "session": self.name,
            "requested_gpu": self.requested_gpu or "CPU",
            "gpu": reported_session_gpu(self),
            "elapsed_seconds": elapsed,
            "balance_before_cu": self.balance_before,
            "balance_after_cu": self.balance_after,
            "compute_units_used": self._compute_used(),
            "usage_rate_per_hr": self.usage_rate_per_hr,
            "max_cu": self.max_cu,
            "budget_tripped": self.budget_tripped,
        }

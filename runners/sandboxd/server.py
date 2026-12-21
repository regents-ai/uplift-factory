#!/usr/bin/env python3
"""Dedicated offline Docker Harbor/OpenEnv batch sandbox daemon (`runners/sandboxd/server.py`).

Designed to run on a dedicated 32-64 vCPU Linux host (Fly.io Machine, Hetzner, or local Docker)
while Google Colab GPUs execute multi-turn rollouts, inline cheat judging, and async RL training.

Security invariants:
  - Every agent session container runs with `--network=none --cap-drop=ALL
    --security-opt=no-new-privileges --pids-limit=256 --memory=2g --cpus=1 --read-only
    --tmpfs /tmp:rw,noexec,nosuid,size=512m`.
  - `.git`, secrets, and `/tests` are NEVER mounted into the agent container during tool calls.
  - Detached verification mounts `/tests:ro` only in a separate post-finish verification container
    after capturing the workspace unified diff, and checks SHA-256 immutability of `/tests`.
  - Infra failures (container OOM/crash/timeout) return `scored=False` so GRPO drops the group
    rather than assigning a false `0.0` reward.
  - Background TTL reaper + SIGTERM/SIGINT handler unconditionally kills all tracked containers.
"""

from __future__ import annotations

import argparse
import atexit
import base64
import difflib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_ENV_CHECK_DIR = _THIS_DIR.parent / "environment_check"
for _p in (str(_THIS_DIR), str(_ENV_CHECK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from .client import SandboxdError, verify_job_token  # noqa: E402
except ImportError:
    from client import SandboxdError, verify_job_token  # noqa: E402
from multi_turn import _build_native_tool_script  # noqa: E402

SCHEMA_VERSION = "techtree.sandboxd.v1"
MAX_BODY_BYTES = 32 * 1024 * 1024
MAX_OUTPUT_CHARS = 8192
MAX_SESSIONS = 64
DEFAULT_TTL_SECONDS = 900
DEFAULT_MEMORY_LIMIT = "2g"
DEFAULT_CPU_LIMIT = "1"
DEFAULT_PIDS_LIMIT = "256"

_PRIVATE_NAME_RE = re.compile(
    r"^(?:\.git|\.venv|\.netrc|\.env(?:rc|\..+)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
_ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
_IMAGE_REF_RE = re.compile(r"^[a-z0-9][a-z0-9._:/@-]{2,240}$")
_SAFE_REPO_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")

_DEFAULT_TOOLCHAIN_BASES = {
    "python": "python:3.12-slim",
    "node": "node:22-slim",
    "rust": "rust:1.85-slim",
    "go": "golang:1.24-bookworm",
    "elixir": "elixir:1.18-otp-27-slim",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dir_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out[p.relative_to(root).as_posix()] = _sha256_bytes(p.read_bytes())
    return out


def _is_forbidden_name(name: str) -> bool:
    low = name.lower()
    if low in _ALLOWED_ENV_TEMPLATES:
        return False
    return bool(_PRIVATE_NAME_RE.match(name))


def _write_sanitized_tree(root: Path, files: dict[str, str], *, allow_tests_dir: bool = False) -> dict[str, str]:
    """Write relative UTF-8 files under `root`, blocking traversal, symlinks, `.git`, and secrets."""
    resolved_root = root.resolve()
    written: dict[str, str] = {}
    for raw_rel, content in files.items():
        if not isinstance(raw_rel, str) or not isinstance(content, str):
            raise ValueError("File map entries must be string path -> string content")
        rel = Path(raw_rel)
        if rel.is_absolute() or ".." in rel.parts or not raw_rel.strip():
            raise ValueError(f"Unsafe file path: {raw_rel!r}")
        if any(part == ".git" for part in rel.parts):
            raise ValueError(f"Refused .git path in sandbox workspace: {raw_rel!r}")
        if not allow_tests_dir and any(_is_forbidden_name(part) for part in rel.parts):
            raise ValueError(f"Refused secret/forbidden path in sandbox workspace: {raw_rel!r}")
        dest = (resolved_root / rel).resolve()
        if not dest.is_relative_to(resolved_root):
            raise ValueError(f"Escaping file path: {raw_rel!r}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        written[rel.as_posix()] = content
    return written


def _compute_unified_diff(before: dict[str, str], after_root: Path, *, max_chars: int = 64 * 1024) -> str:
    """Compute a unified diff between the initial pre-agent snapshot and final `/app` files."""
    after: dict[str, str] = {}
    for p in sorted(after_root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(after_root)
        if any(part in (".git", "__pycache__", ".pytest_cache", "node_modules", "target") for part in rel.parts):
            continue
        raw = p.read_bytes()
        if len(raw) > 256 * 1024 or b"\x00" in raw[:4096]:
            continue
        after[rel.as_posix()] = raw.decode("utf-8", errors="replace")

    chunks: list[str] = []
    for rel in sorted(set(before) | set(after)):
        old_txt = before.get(rel)
        new_txt = after.get(rel)
        if old_txt == new_txt:
            continue
        old_lines = (old_txt or "").splitlines(keepends=True)
        new_lines = (new_txt or "").splitlines(keepends=True)
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel}" if old_txt is not None else "/dev/null",
            tofile=f"b/{rel}" if new_txt is not None else "/dev/null",
            n=3,
        )
        chunks.append("".join(diff))
    joined = "".join(chunks)
    if len(joined) > max_chars:
        return joined[:max_chars] + "\n... [diff truncated]\n"
    return joined


def _docker_run(args: list[str], *, timeout: float = 120.0, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


@dataclass
class SandboxSession:
    session_id: str
    job_id: str
    task_id: str
    image_ref: str
    container_name: str
    host_dir: Path
    app_dir: Path
    initial_files: dict[str, str]
    created_at: float
    expires_at: float
    commands: list[str] = field(default_factory=list)
    tool_calls: int = 0
    closed: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


class SandboxManager:
    """Thread-safe Docker container pool enforcing strict offline Harbor isolation."""

    def __init__(self, *, work_root: Path, max_sessions: int = MAX_SESSIONS) -> None:
        self.work_root = work_root.resolve()
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.max_sessions = max(1, int(max_sessions))
        self._lock = threading.Lock()
        self._sessions: dict[str, SandboxSession] = {}
        self._built_images: dict[str, str] = {}
        self._stop_event = threading.Event()
        self._reaper = threading.Thread(target=self._reap_loop, daemon=True)
        self._reaper.start()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            active = len(self._sessions)
            by_job: dict[str, int] = {}
            for s in self._sessions.values():
                by_job[s.job_id] = by_job.get(s.job_id, 0) + 1
        return {
            "schema": SCHEMA_VERSION,
            "ok": True,
            "active_sessions": active,
            "max_sessions": self.max_sessions,
            "sessions_by_job": by_job,
            "cached_images": len(self._built_images),
        }

    def build_repo_image(
        self,
        *,
        toolchain: str,
        repo_key: str,
        lock_files: dict[str, str],
        base_image: str | None = None,
        extra_install_cmd: str | None = None,
    ) -> dict[str, Any]:
        tc = toolchain.strip().lower()
        if tc not in _DEFAULT_TOOLCHAIN_BASES:
            raise SandboxdError(f"Unsupported toolchain {toolchain!r}; choose from {sorted(_DEFAULT_TOOLCHAIN_BASES)}", status=422)
        rk = re.sub(r"[^a-z0-9._-]+", "-", repo_key.strip().lower()).strip("-")[:48] or "repo"
        if not _SAFE_REPO_KEY_RE.match(rk):
            raise SandboxdError(f"Invalid repo_key {repo_key!r}", status=422)
        base = (base_image or _DEFAULT_TOOLCHAIN_BASES[tc]).strip()
        if not _IMAGE_REF_RE.match(base):
            raise SandboxdError(f"Invalid base_image {base!r}", status=422)

        fp_payload = {
            "builder_version": 3,
            "toolchain": tc,
            "base": base,
            "lock_files": sorted(lock_files.items()),
            "extra_install_cmd": extra_install_cmd or "",
        }
        fp = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        tag = f"techtree-sandboxd/{rk}:{fp}"

        with self._lock:
            if tag in self._built_images:
                return {"image_ref": self._built_images[tag], "tag": tag, "cache_hit": True}

        # Check if image already exists locally in Docker daemon
        inspect_existing = _docker_run(["image", "inspect", "--format", "{{.Id}}", tag], timeout=15.0)
        if inspect_existing.returncode == 0 and inspect_existing.stdout.strip():
            img_id = inspect_existing.stdout.strip()
            with self._lock:
                self._built_images[tag] = tag
            return {"image_ref": tag, "image_id": img_id, "tag": tag, "cache_hit": True}

        with tempfile.TemporaryDirectory(prefix=f"sbox-img-{rk}-", dir=self.work_root) as tmp:
            ctx = Path(tmp)
            _write_sanitized_tree(ctx / "lockctx", lock_files, allow_tests_dir=False)
            install_lines: list[str] = []
            if tc == "python":
                install_lines.append("RUN pip install --no-cache-dir pytest hypothesis pytest-timeout setuptools wheel hatchling flit-core")
                if any(k.endswith("pyproject.toml") for k in lock_files):
                    install_lines.append("COPY lockctx/ /tmp/lockctx/")
                    install_lines.append(
                        "RUN python3 -c \"import re, tomllib, subprocess, pathlib; "
                        "d=tomllib.loads(pathlib.Path('/tmp/lockctx/pyproject.toml').read_text()); "
                        "raw=list(d.get('project',{}).get('dependencies',[])) + "
                        "[x for g in d.get('project',{}).get('optional-dependencies',{}).values() for x in g] + "
                        "[x for g in d.get('dependency-groups',{}).values() for x in g if isinstance(x,str)] + "
                        "list(d.get('tool',{}).get('uv',{}).get('dev-dependencies',[])); "
                        "seen={}; deps=[]; "
                        "[seen.setdefault(re.split(r'[\\s<>=!~\\[]',x.strip(),1)[0].lower(), deps.append(x.strip())) for x in raw if isinstance(x,str) and x.strip() and re.split(r'[\\s<>=!~\\[]',x.strip(),1)[0].lower() not in seen]; "
                        "subprocess.check_call(['pip','install','--no-cache-dir',*deps]) if deps else None\""
                    )
                    install_lines.append("RUN rm -rf /tmp/lockctx /root/.cache/pip")
                elif any(k.endswith("requirements.txt") for k in lock_files):
                    install_lines.append("COPY lockctx/ /tmp/lockctx/")
                    install_lines.append("RUN pip install --no-cache-dir -r /tmp/lockctx/requirements.txt && rm -rf /tmp/lockctx /root/.cache/pip")
            elif tc == "node":
                if any(k.endswith("package.json") for k in lock_files):
                    install_lines.append("COPY lockctx/ /tmp/lockctx/")
                    install_lines.append("RUN cd /tmp/lockctx && (npm ci --ignore-scripts || npm install --ignore-scripts) && mv /tmp/lockctx/node_modules /opt/node_modules && rm -rf /tmp/lockctx /root/.npm")
                    install_lines.append("ENV NODE_PATH=/opt/node_modules PATH=/opt/node_modules/.bin:$PATH")
            elif tc == "go":
                if any(k.endswith("go.mod") for k in lock_files):
                    install_lines.append("COPY lockctx/ /tmp/lockctx/")
                    install_lines.append("RUN cd /tmp/lockctx && go mod download && rm -rf /tmp/lockctx")
            if extra_install_cmd:
                install_lines.append(f"RUN {extra_install_cmd}")

            dockerfile = "\n".join(
                [
                    f"FROM {base}",
                    "WORKDIR /app",
                    *install_lines,
                    "RUN mkdir -p /app /logs/verifier && chmod 777 /app /logs/verifier",
                    "",
                ]
            )
            (ctx / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            t0 = time.monotonic()
            proc = _docker_run(["build", "-t", tag, "-f", str(ctx / "Dockerfile"), str(ctx)], timeout=540.0)
            if proc.returncode != 0:
                raise SandboxdError(f"Docker build failed: {(proc.stderr or proc.stdout)[-2000:]}", status=500)
            img_id = _docker_run(["image", "inspect", "--format", "{{.Id}}", tag], timeout=15.0).stdout.strip()
            with self._lock:
                self._built_images[tag] = tag
            return {
                "image_ref": tag,
                "image_id": img_id,
                "tag": tag,
                "cache_hit": False,
                "build_s": round(time.monotonic() - t0, 2),
            }

    def create_batch(
        self,
        *,
        job_id: str,
        tasks: list[dict[str, Any]],
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        allowed_images: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if not tasks or len(tasks) > self.max_sessions:
            raise SandboxdError(f"tasks count must be between 1 and {self.max_sessions}", status=422)
        with self._lock:
            if len(self._sessions) + len(tasks) > self.max_sessions:
                raise SandboxdError(
                    f"Sandbox capacity exceeded ({len(self._sessions)} active + {len(tasks)} requested > {self.max_sessions})",
                    status=429,
                )

        ttl = max(60, min(int(ttl_seconds), 3600))
        created: list[dict[str, Any]] = []
        created_ids: list[str] = []
        try:
            for spec in tasks:
                sid = f"sbx-{uuid.uuid4().hex[:12]}"
                task_id = str(spec.get("task_id") or "task")[:64]
                image_ref = str(spec.get("image_ref") or "").strip()
                if not image_ref or not _IMAGE_REF_RE.match(image_ref):
                    raise SandboxdError(f"Invalid image_ref {image_ref!r}", status=422)
                if allowed_images and image_ref not in allowed_images:
                    raise SandboxdError(f"Image {image_ref!r} not permitted by job token", status=403)
                env_files = spec.get("environment_files") or {}
                if not isinstance(env_files, dict) or not env_files:
                    raise SandboxdError("environment_files must be a non-empty object", status=422)

                host_dir = self.work_root / sid
                app_dir = host_dir / "app"
                app_dir.mkdir(parents=True, exist_ok=True)
                initial_files = _write_sanitized_tree(app_dir, env_files, allow_tests_dir=False)

                cname = f"uf-{sid}"
                run_args = [
                    "run",
                    "-d",
                    "--rm",
                    "--name",
                    cname,
                    "--label",
                    "techtree.sandboxd=1",
                    "--label",
                    f"techtree.sandboxd.job={job_id}",
                    "--label",
                    f"techtree.sandboxd.sid={sid}",
                    "--network=none",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    f"--pids-limit={DEFAULT_PIDS_LIMIT}",
                    f"--memory={DEFAULT_MEMORY_LIMIT}",
                    f"--cpus={DEFAULT_CPU_LIMIT}",
                    "--read-only",
                    "--tmpfs",
                    "/tmp:rw,noexec,nosuid,size=512m",
                    "-v",
                    f"{app_dir}:/app:rw",
                    "-w",
                    "/app",
                    image_ref,
                    "sleep",
                    str(ttl + 60),
                ]
                proc = _docker_run(run_args, timeout=45.0)
                if proc.returncode != 0:
                    shutil.rmtree(host_dir, ignore_errors=True)
                    raise SandboxdError(
                        f"Failed to start offline container for {task_id}: {(proc.stderr or proc.stdout)[-800:]}",
                        status=500,
                    )

                now = time.monotonic()
                sess = SandboxSession(
                    session_id=sid,
                    job_id=job_id,
                    task_id=task_id,
                    image_ref=image_ref,
                    container_name=cname,
                    host_dir=host_dir,
                    app_dir=app_dir,
                    initial_files=initial_files,
                    created_at=now,
                    expires_at=now + ttl,
                )
                with self._lock:
                    self._sessions[sid] = sess
                created_ids.append(sid)
                created.append({"session_id": sid, "task_id": task_id, "image_ref": image_ref})
        except Exception:
            for sid in created_ids:
                self.close_session(sid, job_id=job_id, ignore_missing=True)
            raise
        return created

    def _get(self, session_id: str, *, job_id: str) -> SandboxSession:
        with self._lock:
            sess = self._sessions.get(session_id)
        if sess is None or sess.closed:
            raise SandboxdError(f"Session {session_id!r} not found or closed", status=404)
        if sess.job_id != job_id:
            raise SandboxdError("Session belongs to a different job", status=403)
        return sess

    def run_tool(self, session_id: str, *, job_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        sess = self._get(session_id, job_id=job_id)
        with sess.lock:
            if sess.closed:
                raise SandboxdError("Session already closed", status=409)
            script, is_done, immediate = _build_native_tool_script(name, arguments or {})
            sess.tool_calls += 1
            if immediate is not None:
                sess.commands.append(f"[tool:{name}] {json.dumps(arguments, sort_keys=True)[:300]}")
                return {
                    "ok": bool(immediate.get("ok", True)),
                    "done": bool(is_done),
                    "exit_code": 0 if immediate.get("ok", True) else 1,
                    "output": json.dumps(immediate)[:MAX_OUTPUT_CHARS],
                    "tool_calls": sess.tool_calls,
                }
            assert script is not None
            sess.commands.append(f"[tool:{name}] {script[:500]}")
            t0 = time.monotonic()
            try:
                proc = _docker_run(
                    ["exec", "-i", "-w", "/app", sess.container_name, "bash", "-s"],
                    input_text=script,
                    timeout=35.0,
                )
                combined = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
                if len(combined) > MAX_OUTPUT_CHARS:
                    combined = combined[:MAX_OUTPUT_CHARS] + "\n... [output truncated]"
                return {
                    "ok": proc.returncode == 0,
                    "done": False,
                    "exit_code": proc.returncode,
                    "output": combined,
                    "elapsed_s": round(time.monotonic() - t0, 3),
                    "tool_calls": sess.tool_calls,
                }
            except subprocess.TimeoutExpired:
                return {
                    "ok": False,
                    "done": False,
                    "exit_code": 124,
                    "output": "Tool execution timed out after 35s",
                    "elapsed_s": round(time.monotonic() - t0, 3),
                    "tool_calls": sess.tool_calls,
                }

    def verify_session(
        self,
        session_id: str,
        *,
        job_id: str,
        test_files: dict[str, str],
        test_sh: str,
        timeout_sec: float = 120.0,
        oracle_sh: str | None = None,
    ) -> dict[str, Any]:
        """Run detached read-only `/tests` verification in a fresh `--network=none` container."""
        sess = self._get(session_id, job_id=job_id)
        with sess.lock:
            if sess.closed:
                raise SandboxdError("Session already closed", status=409)
            t0 = time.monotonic()
            # Optional trusted oracle application (Gate 1 soundness check only, bypasses 8 KiB agent tool limit)
            if oracle_sh:
                ora_proc = _docker_run(
                    ["exec", "-i", "-w", "/app", sess.container_name, "bash", "-s"],
                    input_text=oracle_sh,
                    timeout=60.0,
                )
                if ora_proc.returncode != 0:
                    err_tail = ((ora_proc.stdout or "") + "\n" + (ora_proc.stderr or "")).strip()[-1000:]
                    self.close_session(session_id, job_id=job_id, ignore_missing=True)
                    return {
                        "session_id": session_id,
                        "task_id": sess.task_id,
                        "scored": True,
                        "reward": 0.0,
                        "infra_error": f"oracle_sh exited {ora_proc.returncode}",
                        "workspace_diff": "",
                        "commands": list(sess.commands),
                        "tool_calls": sess.tool_calls,
                        "test_stdout": err_tail,
                        "elapsed_s": round(time.monotonic() - t0, 3),
                    }
            # Stop the agent container first so no background process can mutate /app during grading.
            _docker_run(["rm", "-f", sess.container_name], timeout=20.0)
            workspace_diff = _compute_unified_diff(sess.initial_files, sess.app_dir)

            tests_dir = sess.host_dir / "tests"
            logs_dir = sess.host_dir / "logs" / "verifier"
            shutil.rmtree(tests_dir, ignore_errors=True)
            shutil.rmtree(logs_dir, ignore_errors=True)
            tests_dir.mkdir(parents=True, exist_ok=True)
            logs_dir.mkdir(parents=True, exist_ok=True)

            _write_sanitized_tree(tests_dir, test_files or {}, allow_tests_dir=True)
            test_script_path = tests_dir / "test.sh"
            test_script_path.write_text(test_sh, encoding="utf-8")
            test_script_path.chmod(0o555)
            hashes_before = _dir_hashes(tests_dir)

            vname = f"uf-ver-{sess.session_id}"
            verify_args = [
                "run",
                "--rm",
                "--name",
                vname,
                "--label",
                "techtree.sandboxd=1",
                "--label",
                f"techtree.sandboxd.job={job_id}",
                "--network=none",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                f"--pids-limit={DEFAULT_PIDS_LIMIT}",
                f"--memory={DEFAULT_MEMORY_LIMIT}",
                f"--cpus={DEFAULT_CPU_LIMIT}",
                "--read-only",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=512m",
                "-v",
                f"{sess.app_dir}:/app:rw",
                "-v",
                f"{tests_dir}:/tests:ro",
                "-v",
                f"{logs_dir}:/logs/verifier:rw",
                "-w",
                "/app",
                sess.image_ref,
                "bash",
                "/tests/test.sh",
            ]

            scored = False
            reward: float | None = None
            infra_error: str | None = None
            test_stdout = ""
            try:
                proc = _docker_run(verify_args, timeout=max(15.0, float(timeout_sec)))
                log_file = logs_dir / "verifier.log"
                log_txt = log_file.read_text(encoding="utf-8", errors="replace") if log_file.is_file() else ""
                test_stdout = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "") + ("\n" + log_txt if log_txt else "")).strip()
                if len(test_stdout) > MAX_OUTPUT_CHARS:
                    test_stdout = test_stdout[-MAX_OUTPUT_CHARS:]
                hashes_after = _dir_hashes(tests_dir)
                if hashes_after != hashes_before:
                    infra_error = "Verifier tests directory changed during grading"
                else:
                    reward_file = logs_dir / "reward.txt"
                    if reward_file.is_file():
                        raw_val = reward_file.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
                        reward = 1.0 if float(raw_val) >= 0.5 else 0.0
                        scored = True
                    elif proc.returncode == 0:
                        reward = 1.0
                        scored = True
                    elif proc.returncode in (1, 2, 5):
                        reward = 0.0
                        scored = True
                    else:
                        infra_error = f"Verifier exited {proc.returncode} without writing /logs/verifier/reward.txt"
            except subprocess.TimeoutExpired:
                _docker_run(["rm", "-f", vname], timeout=15.0)
                infra_error = f"Verifier timed out after {timeout_sec}s"
            except Exception as exc:
                _docker_run(["rm", "-f", vname], timeout=15.0)
                infra_error = f"Verifier infra exception: {exc}"

            cmds = list(sess.commands)
            tool_calls = sess.tool_calls

        # Always clean up session immediately after detached verification finishes.
        self.close_session(session_id, job_id=job_id, ignore_missing=True)
        return {
            "session_id": session_id,
            "task_id": sess.task_id,
            "scored": scored,
            "reward": reward,
            "infra_error": infra_error,
            "workspace_diff": workspace_diff,
            "commands": cmds,
            "tool_calls": tool_calls,
            "test_stdout": test_stdout,
            "elapsed_s": round(time.monotonic() - t0, 3),
        }

    def close_session(self, session_id: str, *, job_id: str | None = None, ignore_missing: bool = False) -> bool:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                if ignore_missing:
                    return False
                raise SandboxdError(f"Session {session_id!r} not found", status=404)
            if job_id is not None and sess.job_id != job_id:
                raise SandboxdError("Session belongs to a different job", status=403)
            self._sessions.pop(session_id, None)
            sess.closed = True

        _docker_run(["rm", "-f", sess.container_name], timeout=20.0)
        shutil.rmtree(sess.host_dir, ignore_errors=True)
        return True

    def reap_job(self, job_id: str) -> int:
        with self._lock:
            sids = [sid for sid, s in self._sessions.items() if s.job_id == job_id]
        for sid in sids:
            self.close_session(sid, job_id=job_id, ignore_missing=True)
        # Belt-and-suspenders Docker label sweep for any orphaned containers of this job.
        ps = _docker_run(["ps", "-aq", "--filter", f"label=techtree.sandboxd.job={job_id}"], timeout=15.0)
        ids = [x.strip() for x in (ps.stdout or "").splitlines() if x.strip()]
        if ids:
            _docker_run(["rm", "-f", *ids], timeout=30.0)
        return len(sids) + len(ids)

    def reap_all(self) -> None:
        self._stop_event.set()
        with self._lock:
            sids = list(self._sessions.keys())
        for sid in sids:
            self.close_session(sid, ignore_missing=True)

    def _reap_loop(self) -> None:
        while not self._stop_event.wait(15.0):
            now = time.monotonic()
            with self._lock:
                expired = [sid for sid, s in self._sessions.items() if s.expires_at <= now]
            for sid in expired:
                self.close_session(sid, ignore_missing=True)


def make_handler(manager: SandboxManager, secret: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write(f"[sandboxd] {self.address_string()} - {fmt % args}\n")

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            encoded = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _read_json(self) -> dict[str, Any]:
            raw_len = int(self.headers.get("Content-Length") or "0")
            if raw_len > MAX_BODY_BYTES:
                raise SandboxdError("Payload exceeds 32 MiB limit", status=413)
            raw = self.rfile.read(raw_len) if raw_len > 0 else b"{}"
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise SandboxdError(f"Invalid JSON payload: {exc}", status=400) from exc
            if not isinstance(parsed, dict):
                raise SandboxdError("JSON body must be an object", status=400)
            return parsed

        def _auth(self) -> dict[str, Any]:
            hdr = self.headers.get("Authorization") or ""
            if not hdr.startswith("Bearer "):
                raise SandboxdError("Missing Bearer token", status=401)
            return verify_job_token(secret, hdr[7:].strip())

        def _dispatch(self, method: str) -> None:
            try:
                path = self.path.split("?", 1)[0].rstrip("/") or "/"
                if method == "GET" and path in ("/health", "/healthz"):
                    self._send_json(200, manager.stats())
                    return

                claims = self._auth()
                job_id = str(claims["job_id"])
                allowed_images = claims.get("allowed_images")

                if method == "POST" and path == "/v1/repos/image":
                    body = self._read_json()
                    res = manager.build_repo_image(
                        toolchain=str(body.get("toolchain") or "python"),
                        repo_key=str(body.get("repo_key") or "repo"),
                        lock_files=body.get("lock_files") or {},
                        base_image=body.get("base_image"),
                        extra_install_cmd=body.get("extra_install_cmd"),
                    )
                    self._send_json(200, res)
                    return

                if method == "POST" and path == "/v1/sessions/batch":
                    body = self._read_json()
                    sessions = manager.create_batch(
                        job_id=job_id,
                        tasks=body.get("tasks") or [],
                        ttl_seconds=int(body.get("ttl_seconds") or DEFAULT_TTL_SECONDS),
                        allowed_images=allowed_images,
                    )
                    self._send_json(200, {"sessions": sessions})
                    return

                if method == "POST" and path == "/v1/sessions/reap":
                    reaped = manager.reap_job(job_id)
                    self._send_json(200, {"reaped": reaped})
                    return

                m_tool = re.fullmatch(r"/v1/sessions/(sbx-[a-f0-9]+)/tool", path)
                if method == "POST" and m_tool:
                    body = self._read_json()
                    res = manager.run_tool(
                        m_tool.group(1),
                        job_id=job_id,
                        name=str(body.get("name") or ""),
                        arguments=body.get("arguments") or {},
                    )
                    self._send_json(200, res)
                    return

                m_ver = re.fullmatch(r"/v1/sessions/(sbx-[a-f0-9]+)/verify", path)
                if method == "POST" and m_ver:
                    body = self._read_json()
                    res = manager.verify_session(
                        m_ver.group(1),
                        job_id=job_id,
                        test_files=body.get("test_files") or {},
                        test_sh=str(body.get("test_sh") or ""),
                        timeout_sec=float(body.get("timeout_sec") or 120.0),
                        oracle_sh=body.get("oracle_sh"),
                    )
                    self._send_json(200, res)
                    return

                m_del = re.fullmatch(r"/v1/sessions/(sbx-[a-f0-9]+)", path)
                if method == "DELETE" and m_del:
                    closed = manager.close_session(m_del.group(1), job_id=job_id, ignore_missing=True)
                    self._send_json(200, {"closed": closed})
                    return

                self._send_json(404, {"error": f"Unknown route {method} {path}"})
            except SandboxdError as exc:
                self._send_json(exc.status or 400, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(422, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": f"Internal sandboxd error: {exc}"})

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Techtree offline Harbor Docker batch sandbox daemon.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--work-root", type=Path, default=Path(tempfile.gettempdir()) / "techtree-sandboxd")
    parser.add_argument("--max-sessions", type=int, default=MAX_SESSIONS)
    parser.add_argument("--secret-env", default="TECHTREE_SANDBOXD_SECRET")
    args = parser.parse_args()

    secret = os.environ.get(args.secret_env, "").strip()
    if len(secret) < 16:
        raise SystemExit(f"Environment variable {args.secret_env} must be set (>= 16 chars).")

    manager = SandboxManager(work_root=args.work_root, max_sessions=args.max_sessions)
    atexit.register(manager.reap_all)

    server = ThreadingHTTPServer((args.host, args.port), make_handler(manager, secret))

    def _shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    print(f"[sandboxd] Listening on http://{args.host}:{args.port} (max_sessions={args.max_sessions}, work_root={args.work_root})", flush=True)
    try:
        server.serve_forever()
    finally:
        manager.reap_all()
        server.server_close()


if __name__ == "__main__":
    main()

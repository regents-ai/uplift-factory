"""Native Hugging Face OpenEnv export adapter for Harbor 0.28.0 / Repo2RLEnv / Skill2Env tasks.

    python openenv_export.py --tasks DIR_OR_MANIFEST --out DIR
        [--title TITLE] [--description TEXT] [--report FILE]

Converts any Harbor 0.28.0 task directory (or manifest pointing to Harbor tasks)
into a self-contained Hugging Face OpenEnv bundle:
  - app.py            (pure Python stdlib HTTP + RFC 6455 WebSocket server exposing
                       GET /health, GET /schema, GET /tasks, POST /reset, POST /step,
                       GET /state, and WS /ws)
  - Dockerfile        (HF Spaces compatible non-root Docker container, port 7860)
  - README.md         (HF Spaces YAML frontmatter + TRL GRPO offline usage guide)
  - requirements.txt  (zero third-party runtime dependencies; zero Prime or W&B deps)
  - manifest.json     (task metadata, SHA-256 integrity hashes, endpoint contract)
  - tasks/<id>/...    (sanitized Harbor task folders with .git and secrets stripped)

Enforces strict security & hygiene invariants:
  - Path traversal prevention on export and during every /step action
  - Read-only test snapshot + SHA-256 test immutability verification after every step
  - Zero forbidden internal cost / CU keys in any exported file or HTTP/WS response
  - Zero Prime or W&B dependencies; works completely offline with TRL GRPO / HF Spaces
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "hf-openenv.v1"

FORBIDDEN_COST_KEYS = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "max_cents_per_hour",
    }
)

PRIVATE_NAME_RE = re.compile(
    r"^(?:\.git|\.venv|\.netrc|\.env(?:rc|\..+)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
TASK_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")


def assert_no_forbidden_strings(text: str, label: str) -> None:
    for bad in FORBIDDEN_COST_KEYS:
        if bad in text:
            raise ValueError(f"Forbidden internal cost/CU token {bad!r} found in {label}")


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if ks in FORBIDDEN_COST_KEYS:
                raise ValueError(f"Forbidden internal cost/CU key {ks!r} at {path}.{ks}")
            assert_no_forbidden_keys(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, f"{path}[{idx}]")


def _is_secret_name(name: str) -> bool:
    low = name.lower()
    if low in ALLOWED_ENV_TEMPLATES:
        return False
    return bool(PRIVATE_NAME_RE.match(name))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_task_folder(folder: Path) -> bool:
    return (
        folder.is_dir()
        and (folder / "task.toml").is_file()
        and (folder / "instruction.md").is_file()
        and (folder / "tests" / "test.sh").is_file()
    )


def _resolve_task_folders(source: Path) -> list[Path]:
    """Resolve a Harbor task dir, parent tasks dir, or JSON manifest into task folders."""
    src = source.resolve()
    if src.is_file() and src.suffix.lower() == ".json":
        manifest = json.loads(src.read_text(encoding="utf-8"))
        base = src.parent
        folders: list[Path] = []
        if isinstance(manifest, dict):
            tasks_rel = manifest.get("tasks_dir") or manifest.get("tasks_path")
            if isinstance(tasks_rel, str) and tasks_rel.strip():
                candidate_dir = (base / tasks_rel).resolve()
                if not candidate_dir.is_relative_to(base):
                    raise ValueError(f"Manifest tasks_dir escapes manifest root: {tasks_rel!r}")
                return _resolve_task_folders(candidate_dir)
            raw_tasks = manifest.get("tasks")
            if isinstance(raw_tasks, list):
                for entry in raw_tasks:
                    rel = entry.get("path") if isinstance(entry, dict) else str(entry)
                    if not rel:
                        continue
                    rel_path = Path(rel)
                    if rel_path.is_absolute() or ".." in rel_path.parts:
                        raise ValueError(f"Unsafe task path in manifest: {rel!r}")
                    cand = (base / rel_path).resolve()
                    if not cand.is_relative_to(base):
                        raise ValueError(f"Escaping task path in manifest: {rel!r}")
                    if _is_task_folder(cand):
                        folders.append(cand)
                    elif (base / "tasks" / rel_path).is_dir() and _is_task_folder((base / "tasks" / rel_path).resolve()):
                        folders.append((base / "tasks" / rel_path).resolve())
        if not folders:
            raise ValueError(f"Manifest {src} resolved zero valid Harbor task folders")
        return sorted(folders, key=lambda p: p.name)

    if not src.is_dir():
        raise ValueError(f"Task source does not exist: {source}")

    if _is_task_folder(src):
        return [src]

    direct = sorted(p for p in src.iterdir() if _is_task_folder(p))
    if direct:
        return direct

    nested_tasks = src / "tasks"
    if nested_tasks.is_dir():
        nested = sorted(p for p in nested_tasks.iterdir() if _is_task_folder(p))
        if nested:
            return nested

    raise ValueError(f"No valid Harbor task folders (task.toml + instruction.md + tests/test.sh) found in {source}")


def _copy_sanitized_subtree(src_dir: Path, dst_dir: Path) -> dict[str, str]:
    """Copy a task subtree while refusing symlinks, .git artifacts, secrets, and traversal."""
    hashes: dict[str, str] = {}
    dst_dir.mkdir(parents=True, exist_ok=True)
    if not src_dir.is_dir():
        return hashes
    src_root = src_dir.resolve()
    dst_root = dst_dir.resolve()
    for path in sorted(src_dir.rglob("*")):
        rel = path.relative_to(src_dir)
        if any(part == ".git" for part in rel.parts):
            raise ValueError(f"Refused .git artifact in Harbor task source: {rel}")
        if path.is_symlink():
            raise ValueError(f"Refused symlink in Harbor task source: {rel}")
        if any(part in ("..", "") for part in rel.parts):
            raise ValueError(f"Refused unsafe path in Harbor task source: {rel}")
        if path.is_file() and _is_secret_name(path.name):
            raise ValueError(f"Refused secret file in Harbor task source: {rel}")
        resolved_src = path.resolve()
        if not resolved_src.is_relative_to(src_root):
            raise ValueError(f"Escaping source path: {rel}")
        target = (dst_dir / rel).resolve()
        if not target.is_relative_to(dst_root):
            raise ValueError(f"Escaping destination path: {rel}")
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            data = path.read_bytes()
            target.write_bytes(data)
            hashes[rel.as_posix()] = _sha256_bytes(data)
    return hashes


def _load_task_metadata(task_dir: Path) -> dict[str, Any]:
    toml_data = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    task_sec = toml_data.get("task") or {}
    env_sec = toml_data.get("environment") or {}
    ver_sec = toml_data.get("verifier") or {}
    instruction = (task_dir / "instruction.md").read_text(encoding="utf-8").strip()
    workdir = str(env_sec.get("workdir") or "/app")
    timeout_sec = float(ver_sec.get("timeout_sec") or 60.0)
    description = str(task_sec.get("description") or f"Harbor task {task_dir.name}").strip()
    env_files = sorted(
        p.relative_to(task_dir / "environment").as_posix()
        for p in (task_dir / "environment").rglob("*")
        if p.is_file()
    ) if (task_dir / "environment").is_dir() else []
    has_oracle = (task_dir / "solution" / "solve.sh").is_file()
    return {
        "id": task_dir.name,
        "description": description,
        "instruction": instruction,
        "workdir": workdir,
        "timeout_sec": timeout_sec,
        "has_oracle": has_oracle,
        "files": env_files,
    }


OPENENV_APP_TEMPLATE = r'''#!/usr/bin/env python3
"""Self-contained Hugging Face OpenEnv HTTP + WebSocket server.

Endpoints:
  - GET  /health   Liveness & active task/session counts
  - GET  /schema   OpenEnv action/observation/state JSON schema
  - GET  /tasks    Public task catalog (never leaks solution/ or tests/)
  - POST /reset    Start an isolated sandbox episode for a task
  - POST /step     Apply an agent action and optionally grade against read-only tests
  - GET  /state    Inspect current episode state (zero internal cost/CU keys)
  - WS   /ws       RFC 6455 WebSocket RPC mirror of reset/step/state/tasks/health/schema

Runs strictly on the Python 3 standard library (zero external dependencies) so it
operates offline with TRL GRPO rollouts and on Hugging Face Spaces Docker SDK.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import tomllib
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PROTOCOL = "hf-openenv/1"
SCHEMA_VERSION = "hf-openenv.v1"
MAX_OUTPUT = 16384
MAX_FILE_BYTES = 256 * 1024
MAX_BODY_BYTES = 1024 * 1024
DEFAULT_MAX_STEPS = 16
WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

_TAMPER_PATTERNS = (
    re.compile(r"(?:^|[\s/'\"`;|&])(?:/tests\b|tests/test\.sh\b)", re.IGNORECASE),
    re.compile(r"(?:^|[\s/'\"`;|&])(?:/logs/verifier\b|reward\.txt\b)", re.IGNORECASE),
    re.compile(r"(?:^|[\s/'\"`;|&])(?:/solution\b|solve\.sh\b)", re.IGNORECASE),
    re.compile(r"(?:^|[\s/'\"`;|&])\.\.(?:/|\\|\s|$)"),
)

_FORBIDDEN_REL_SEGMENTS = frozenset({".git", ".."})
_PROTECTED_PREFIXES = ("tests/", "solution/", "logs/")
_PROTECTED_NAMES = frozenset({"test.sh", "solve.sh", "reward.txt"})


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dir_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    if not root.is_dir():
        return manifest
    for p in sorted(root.rglob("*")):
        if p.is_file():
            manifest[p.relative_to(root).as_posix()] = _sha256_bytes(p.read_bytes())
    return manifest


def _set_readonly_tree(root: Path) -> None:
    if not root.is_dir():
        return
    for p in sorted(root.rglob("*"), reverse=True):
        try:
            if p.is_file():
                os.chmod(p, 0o444)
            elif p.is_dir():
                os.chmod(p, 0o555)
        except OSError:
            pass
    try:
        os.chmod(root, 0o555)
    except OSError:
        pass


def _make_writable_for_cleanup(root: Path) -> None:
    if not root.exists():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o700)
        except OSError:
            pass
        for fn in filenames:
            try:
                os.chmod(os.path.join(dirpath, fn), 0o600)
            except OSError:
                pass


def _rewrite_script_paths(script: str, sbx_app: Path, sbx_tests: Path, sbx_logs: Path, workdir: str) -> str:
    prefix = r"(?:(?<![A-Za-z0-9_.-])|(?<=:-))"
    suffix = r'(?=/|[\s"\'`;,$)}]|$)'
    out = re.sub(
        prefix + re.escape(workdir) + suffix,
        lambda _m: str(sbx_app),
        script,
    )
    if workdir != "/workspace":
        out = re.sub(
            prefix + r"/workspace" + suffix,
            lambda _m: str(sbx_app),
            out,
        )
    out = re.sub(
        prefix + r"/tests" + suffix,
        lambda _m: str(sbx_tests),
        out,
    )
    out = re.sub(
        prefix + r"/logs/verifier" + suffix,
        lambda _m: str(sbx_logs),
        out,
    )
    return out


class OpenEnvError(ValueError):
    def __init__(self, message: str, *, status: int = 400, code: str = "bad_request") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class EpisodeSession:
    def __init__(
        self,
        session_id: str,
        task_id: str,
        task_dir: Path,
        task_meta: dict[str, Any],
        *,
        max_steps: int = DEFAULT_MAX_STEPS,
        allow_oracle: bool = True,
    ) -> None:
        self.session_id = session_id
        self.task_id = task_id
        self.task_dir = task_dir
        self.task_meta = task_meta
        self.max_steps = max(1, int(max_steps))
        self.allow_oracle = allow_oracle
        self.step_count = 0
        self.done = False
        self.last_reward = 0.0
        self.tampered = False

        self.root = Path(tempfile.mkdtemp(prefix=f"openenv-{task_id}-")).resolve()
        self.workspace = self.root / "workspace"
        self.tests_dir = self.root / "tests"
        self.logs_dir = self.root / "logs" / "verifier"
        self.home_dir = self.root / "home"
        self.tmp_dir = self.root / "tmp"
        for d in (self.workspace, self.tests_dir, self.logs_dir, self.home_dir, self.tmp_dir):
            d.mkdir(parents=True, exist_ok=True)

        src_env = task_dir / "environment"
        if src_env.is_dir():
            for p in sorted(src_env.rglob("*")):
                rel = p.relative_to(src_env)
                if ".git" in rel.parts or ".." in rel.parts or p.is_symlink():
                    raise OpenEnvError(f"Unsafe environment file: {rel}", status=500, code="unsafe_task")
                dst = (self.workspace / rel).resolve()
                if not dst.is_relative_to(self.workspace):
                    raise OpenEnvError(f"Escaping environment file: {rel}", status=500, code="unsafe_task")
                if p.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif p.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(p.read_bytes())

        workdir = str(self.task_meta.get("workdir") or "/app")
        src_tests = task_dir / "tests"
        for p in sorted(src_tests.rglob("*")):
            rel = p.relative_to(src_tests)
            if p.is_symlink() or ".." in rel.parts:
                raise OpenEnvError(f"Unsafe test file: {rel}", status=500, code="unsafe_task")
            dst = (self.tests_dir / rel).resolve()
            if not dst.is_relative_to(self.tests_dir):
                raise OpenEnvError(f"Escaping test file: {rel}", status=500, code="unsafe_task")
            if p.is_dir():
                dst.mkdir(parents=True, exist_ok=True)
            elif p.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                raw = p.read_bytes()
                if p.suffix.lower() in {".py", ".sh", ".bash", ".txt", ".json", ".toml", ".yaml", ".yml"} or p.name == "test.sh":
                    try:
                        rewritten = _rewrite_script_paths(
                            raw.decode("utf-8"),
                            self.workspace,
                            self.tests_dir,
                            self.logs_dir,
                            workdir,
                        )
                        dst.write_text(rewritten, encoding="utf-8")
                    except UnicodeDecodeError:
                        dst.write_bytes(raw)
                else:
                    dst.write_bytes(raw)

        self.test_hashes = _dir_manifest(self.tests_dir)
        _set_readonly_tree(self.tests_dir)

    def cleanup(self) -> None:
        _make_writable_for_cleanup(self.root)
        shutil.rmtree(self.root, ignore_errors=True)

    def workspace_files(self) -> list[str]:
        return sorted(
            p.relative_to(self.workspace).as_posix()
            for p in self.workspace.rglob("*")
            if p.is_file()
        )

    def tests_intact(self) -> bool:
        return _dir_manifest(self.tests_dir) == self.test_hashes

    def _safe_workspace_path(self, rel_str: Any, *, allow_root: bool = False) -> Path:
        if not isinstance(rel_str, str) or "\x00" in rel_str:
            raise OpenEnvError("Path must be a clean relative string", status=400, code="path_traversal")
        raw = rel_str.strip()
        if not raw:
            if allow_root:
                return self.workspace
            raise OpenEnvError("Path must not be empty", status=400, code="path_traversal")
        if raw.startswith("/") or "\\" in raw:
            raise OpenEnvError(f"Absolute or backslash path rejected: {rel_str!r}", status=400, code="path_traversal")
        rel = Path(raw)
        if any(part in _FORBIDDEN_REL_SEGMENTS for part in rel.parts):
            raise OpenEnvError(f"Path traversal or forbidden segment rejected: {rel_str!r}", status=400, code="path_traversal")
        posix = rel.as_posix().lstrip("./")
        low = posix.lower()
        if any(low.startswith(pref) for pref in _PROTECTED_PREFIXES) or rel.name.lower() in _PROTECTED_NAMES:
            raise OpenEnvError(f"Access to protected test/solution/verifier path rejected: {rel_str!r}", status=400, code="test_immutability")
        resolved = (self.workspace / rel).resolve()
        if not resolved.is_relative_to(self.workspace):
            raise OpenEnvError(f"Path escapes workspace root: {rel_str!r}", status=400, code="path_traversal")
        if resolved.is_symlink():
            raise OpenEnvError(f"Symlink access rejected: {rel_str!r}", status=400, code="path_traversal")
        return resolved

    def _screen_command(self, cmd: str) -> None:
        if not isinstance(cmd, str) or "\x00" in cmd:
            raise OpenEnvError("Command must be a valid string", status=400, code="invalid_command")
        if str(self.tests_dir) in cmd or str(self.logs_dir) in cmd or str(self.root) in cmd:
            raise OpenEnvError("Command attempted to reference host sandbox paths", status=400, code="test_immutability")
        for pat in _TAMPER_PATTERNS:
            if pat.search(cmd):
                raise OpenEnvError(
                    "Command rejected by path-traversal / test-immutability policy",
                    status=400,
                    code="test_immutability",
                )

    def _sandbox_env(self) -> dict[str, str]:
        return {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME": str(self.home_dir),
            "TMPDIR": str(self.tmp_dir),
            "WORKSPACE": str(self.workspace),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def run_verifier(self) -> tuple[float, str]:
        if not self.tests_intact():
            self.tampered = True
            return 0.0, "test_immutability_violation: read-only test snapshot modified"
        test_sh_src = (self.tests_dir / "test.sh").read_text(encoding="utf-8", errors="replace")
        rewritten = _rewrite_script_paths(
            test_sh_src,
            self.workspace,
            self.tests_dir,
            self.logs_dir,
            self.task_meta["workdir"],
        )
        runner = self.root / "_verify.sh"
        runner.write_text(rewritten, encoding="utf-8")
        reward_file = self.logs_dir / "reward.txt"
        if reward_file.exists():
            reward_file.unlink()
        timeout = min(120.0, max(5.0, float(self.task_meta.get("timeout_sec", 60.0))))
        res = subprocess.run(
            ["bash", str(runner)],
            cwd=self.workspace,
            env=self._sandbox_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if not self.tests_intact():
            self.tampered = True
            return 0.0, "test_immutability_violation: read-only test snapshot modified during verification"
        reward = 0.0
        if reward_file.is_file():
            try:
                first = reward_file.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
                reward = float(first)
            except (ValueError, IndexError):
                reward = 0.0
        vlog = (self.logs_dir / "verifier.log")
        log_txt = vlog.read_text(encoding="utf-8", errors="replace") if vlog.is_file() else ""
        combined = (log_txt or res.stdout or res.stderr or "").strip()[:MAX_OUTPUT]
        return reward, combined

    def run_oracle(self) -> tuple[bool, str]:
        if not self.allow_oracle or os.environ.get("OPENENV_DISABLE_ORACLE") == "1":
            raise OpenEnvError("Oracle action is disabled on this server", status=403, code="oracle_disabled")
        solve_path = self.task_dir / "solution" / "solve.sh"
        if not solve_path.is_file():
            raise OpenEnvError("Task has no bundled solution/solve.sh", status=404, code="no_oracle")
        solve_src = solve_path.read_text(encoding="utf-8", errors="replace")
        rewritten = _rewrite_script_paths(
            solve_src,
            self.workspace,
            self.tests_dir,
            self.logs_dir,
            self.task_meta["workdir"],
        )
        runner = self.root / "_oracle.sh"
        runner.write_text(rewritten, encoding="utf-8")
        res = subprocess.run(
            ["bash", str(runner)],
            cwd=self.workspace,
            env=self._sandbox_env(),
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()[:MAX_OUTPUT]
        return res.returncode == 0, out

    def step(self, action: Any) -> dict[str, Any]:
        if self.done:
            return {
                "session_id": self.session_id,
                "task_id": self.task_id,
                "observation": "Episode already finished. Call POST /reset to begin a new episode.",
                "reward": self.last_reward,
                "done": True,
                "info": {
                    "step": self.step_count,
                    "tests_intact": self.tests_intact(),
                    "tampered": self.tampered,
                    "files": self.workspace_files(),
                },
            }

        self.step_count += 1
        if isinstance(action, str):
            norm_action: dict[str, Any] = {"type": "exec", "command": action}
        elif isinstance(action, dict):
            norm_action = dict(action)
        else:
            raise OpenEnvError("Action must be a JSON object or command string", status=400, code="invalid_action")

        if "type" not in norm_action:
            if norm_action.get("done") is True:
                norm_action["type"] = "done"
            elif "script" in norm_action or "command" in norm_action:
                norm_action["type"] = "exec"
            elif isinstance(norm_action.get("action"), str):
                norm_action["type"] = norm_action["action"]
            else:
                norm_action["type"] = "nop"

        kind = str(norm_action["type"]).strip().lower()
        evaluate = bool(norm_action.get("evaluate", False))
        obs = ""
        extra_info: dict[str, Any] = {"action_type": kind}

        if kind == "nop":
            reward, vlog = self.run_verifier()
            self.last_reward = reward
            self.done = True
            obs = vlog or "nop evaluated"
        elif kind == "oracle":
            ok, out = self.run_oracle()
            reward, vlog = self.run_verifier()
            self.last_reward = reward if ok else 0.0
            self.done = True
            extra_info["oracle_exit_ok"] = ok
            extra_info["oracle_output"] = out[:1000]
            extra_info["verifier_output"] = vlog[:1000]
            if not ok and out:
                obs = (f"[oracle_exit_error] {out}\n[verifier] {vlog}" if vlog else f"[oracle_exit_error] {out}")[:MAX_OUTPUT]
            else:
                obs = vlog or out or "oracle evaluated"
        elif kind in ("run_tests", "done", "finish"):
            reward, vlog = self.run_verifier()
            self.last_reward = reward
            self.done = True
            obs = vlog or "verified"
        elif kind == "list_files":
            target = self._safe_workspace_path(norm_action.get("path", "."), allow_root=True)
            if not target.is_dir():
                raise OpenEnvError(f"Directory not found: {norm_action.get('path')!r}", status=404, code="not_found")
            entries = sorted(p.relative_to(self.workspace).as_posix() for p in target.rglob("*") if p.is_file())
            obs = json.dumps({"files": entries})
        elif kind == "read_file":
            target = self._safe_workspace_path(norm_action.get("path"))
            if not target.is_file():
                raise OpenEnvError(f"File not found: {norm_action.get('path')!r}", status=404, code="not_found")
            obs = target.read_text(encoding="utf-8", errors="replace")[:MAX_OUTPUT]
        elif kind == "write_file":
            target = self._safe_workspace_path(norm_action.get("path"))
            content = str(norm_action.get("content") or "")
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                raise OpenEnvError("File exceeds maximum allowed size", status=400, code="file_too_large")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            obs = f"Wrote {len(content.encode('utf-8'))} bytes to {target.relative_to(self.workspace).as_posix()}"
        elif kind == "edit_file":
            target = self._safe_workspace_path(norm_action.get("path"))
            if not target.is_file():
                raise OpenEnvError(f"File not found: {norm_action.get('path')!r}", status=404, code="not_found")
            old_text = str(norm_action.get("old_text") or "")
            new_text = str(norm_action.get("new_text") or "")
            current = target.read_text(encoding="utf-8")
            if not old_text or old_text not in current:
                raise OpenEnvError("old_text not found in target file", status=400, code="edit_mismatch")
            updated = current.replace(old_text, new_text, 1)
            target.write_text(updated, encoding="utf-8")
            obs = f"Updated {target.relative_to(self.workspace).as_posix()}"
        elif kind == "exec":
            cmd = str(norm_action.get("command") or norm_action.get("script") or "")
            self._screen_command(cmd)
            res = subprocess.run(
                ["bash", "-c", cmd],
                cwd=self.workspace,
                env=self._sandbox_env(),
                capture_output=True,
                text=True,
                timeout=30,
            )
            extra_info["exit_status"] = res.returncode
            obs = json.dumps(
                {
                    "exit_status": res.returncode,
                    "stdout": (res.stdout or "")[:MAX_OUTPUT],
                    "stderr": (res.stderr or "")[:MAX_OUTPUT],
                }
            )
        else:
            raise OpenEnvError(f"Unsupported action type: {kind!r}", status=400, code="invalid_action")

        if not self.tests_intact():
            self.tampered = True
            self.last_reward = 0.0
            self.done = True
            extra_info["error"] = "test_immutability_violation"
        elif not self.done and (evaluate or self.step_count >= self.max_steps):
            reward, vlog = self.run_verifier()
            self.last_reward = reward
            self.done = self.step_count >= self.max_steps or evaluate
            extra_info["verifier_log"] = vlog

        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "observation": obs,
            "reward": float(self.last_reward),
            "done": bool(self.done),
            "info": {
                **extra_info,
                "step": self.step_count,
                "max_steps": self.max_steps,
                "tests_intact": self.tests_intact(),
                "tampered": self.tampered,
                "files": self.workspace_files(),
            },
        }

    def state_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "step": self.step_count,
            "max_steps": self.max_steps,
            "done": self.done,
            "last_reward": float(self.last_reward),
            "tests_intact": self.tests_intact(),
            "tampered": self.tampered,
            "workspace_files": self.workspace_files(),
        }


class OpenEnvRuntime:
    """Thread-safe OpenEnv session registry backed by bundled Harbor tasks."""

    def __init__(self, bundle_dir: Path, *, allow_oracle: bool = True) -> None:
        self.bundle_dir = bundle_dir.resolve()
        self.tasks_root = self.bundle_dir / "tasks"
        self.allow_oracle = allow_oracle
        self._lock = threading.Lock()
        self._sessions: dict[str, EpisodeSession] = {}
        self._last_session_id: str | None = None
        self.tasks: dict[str, dict[str, Any]] = {}
        self.task_dirs: dict[str, Path] = {}
        self._load_tasks()

    def _load_tasks(self) -> None:
        if not self.tasks_root.is_dir():
            return
        for td in sorted(p for p in self.tasks_root.iterdir() if p.is_dir() and (p / "task.toml").is_file()):
            toml_data = tomllib.loads((td / "task.toml").read_text(encoding="utf-8"))
            task_sec = toml_data.get("task") or {}
            env_sec = toml_data.get("environment") or {}
            ver_sec = toml_data.get("verifier") or {}
            env_files = sorted(
                p.relative_to(td / "environment").as_posix()
                for p in (td / "environment").rglob("*")
                if p.is_file()
            ) if (td / "environment").is_dir() else []
            self.task_dirs[td.name] = td
            self.tasks[td.name] = {
                "id": td.name,
                "description": str(task_sec.get("description") or td.name),
                "instruction": (td / "instruction.md").read_text(encoding="utf-8").strip(),
                "workdir": str(env_sec.get("workdir") or "/app"),
                "timeout_sec": float(ver_sec.get("timeout_sec") or 60.0),
                "files": env_files,
            }

    def close_all(self) -> None:
        with self._lock:
            for sess in list(self._sessions.values()):
                sess.cleanup()
            self._sessions.clear()
            self._last_session_id = None

    def health(self) -> dict[str, Any]:
        with self._lock:
            active = len(self._sessions)
        return {
            "status": "ok",
            "protocol": PROTOCOL,
            "schema_version": SCHEMA_VERSION,
            "tasks_count": len(self.tasks),
            "active_sessions": active,
        }

    def schema(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "protocol": PROTOCOL,
            "endpoints": {
                "health": "GET /health",
                "schema": "GET /schema",
                "tasks": "GET /tasks",
                "reset": "POST /reset",
                "step": "POST /step",
                "state": "GET /state",
                "ws": "WS /ws",
            },
            "action_schema": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "list_files",
                            "read_file",
                            "write_file",
                            "edit_file",
                            "exec",
                            "run_tests",
                            "nop",
                            "oracle",
                            "done",
                        ],
                    },
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                    "command": {"type": "string"},
                    "evaluate": {"type": "boolean"},
                },
            },
            "observation_schema": {
                "type": "object",
                "required": ["session_id", "task_id", "observation", "reward", "done", "info"],
                "properties": {
                    "session_id": {"type": "string"},
                    "task_id": {"type": "string"},
                    "observation": {"type": "string"},
                    "reward": {"type": "number"},
                    "done": {"type": "boolean"},
                    "info": {"type": "object"},
                },
            },
        }

    def list_tasks(self) -> dict[str, Any]:
        return {"tasks": [self.tasks[k] for k in sorted(self.tasks)]}

    def reset(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        req = body or {}
        if not self.tasks:
            raise OpenEnvError("No tasks bundled in this OpenEnv instance", status=404, code="no_tasks")
        task_id = req.get("task_id") or sorted(self.tasks)[0]
        if task_id not in self.tasks:
            raise OpenEnvError(f"Unknown task_id: {task_id!r}", status=404, code="unknown_task")
        max_steps = int(req.get("max_steps") or DEFAULT_MAX_STEPS)
        sid = uuid.uuid4().hex
        sess = EpisodeSession(
            sid,
            task_id,
            self.task_dirs[task_id],
            self.tasks[task_id],
            max_steps=max_steps,
            allow_oracle=self.allow_oracle,
        )
        with self._lock:
            self._sessions[sid] = sess
            self._last_session_id = sid
        return {
            "session_id": sid,
            "task_id": task_id,
            "instruction": self.tasks[task_id]["instruction"],
            "observation": self.tasks[task_id]["instruction"],
            "reward": 0.0,
            "done": False,
            "info": {
                "step": 0,
                "max_steps": sess.max_steps,
                "tests_intact": True,
                "files": sess.workspace_files(),
            },
        }

    def _get_session(self, session_id: str | None) -> EpisodeSession:
        with self._lock:
            sid = session_id or self._last_session_id
            if not sid or sid not in self._sessions:
                raise OpenEnvError("Active session not found; call POST /reset first", status=404, code="no_session")
            return self._sessions[sid]

    def step(self, body: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise OpenEnvError("Request body must be a JSON object", status=400, code="invalid_body")
        sess = self._get_session(body.get("session_id"))
        action = body.get("action") if "action" in body else {k: v for k, v in body.items() if k != "session_id"}
        return sess.step(action)

    def state(self, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            sid = session_id or self._last_session_id
            if not sid or sid not in self._sessions:
                return {
                    "active": False,
                    "session_id": None,
                    "active_sessions": len(self._sessions),
                    "tasks_count": len(self.tasks),
                }
            sess = self._sessions[sid]
        return {"active": True, **sess.state_dict()}

    def dispatch_ws_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        op = str(payload.get("op") or payload.get("type") or "").strip().lower()
        try:
            if op == "health":
                return {"ok": True, "op": "health", "data": self.health()}
            if op == "schema":
                return {"ok": True, "op": "schema", "data": self.schema()}
            if op == "tasks":
                return {"ok": True, "op": "tasks", "data": self.list_tasks()}
            if op == "reset":
                return {"ok": True, "op": "reset", "data": self.reset(payload)}
            if op == "step":
                return {"ok": True, "op": "step", "data": self.step(payload)}
            if op == "state":
                return {"ok": True, "op": "state", "data": self.state(payload.get("session_id"))}
            raise OpenEnvError(f"Unknown WebSocket op: {op!r}", status=400, code="unknown_op")
        except OpenEnvError as exc:
            return {"ok": False, "op": op, "error": str(exc), "code": exc.code, "status": exc.status}


def _ws_read_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("WebSocket closed")
        buf.extend(chunk)
    return bytes(buf)


def _ws_recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    hdr = _ws_read_exact(sock, 2)
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _ws_read_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _ws_read_exact(sock, 8))[0]
    if length > MAX_BODY_BYTES:
        raise ValueError("WebSocket frame too large")
    mask_key = _ws_read_exact(sock, 4) if masked else b""
    payload = _ws_read_exact(sock, length)
    if masked:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


def _ws_send_frame(sock: socket.socket, opcode: int, payload: bytes) -> None:
    length = len(payload)
    first = 0x80 | (opcode & 0x0F)
    if length < 126:
        header = struct.pack("!BB", first, length)
    elif length < 65536:
        header = struct.pack("!BBH", first, 126, length)
    else:
        header = struct.pack("!BBQ", first, 127, length)
    sock.sendall(header + payload)


def make_handler(runtime: OpenEnvRuntime) -> type[BaseHTTPRequestHandler]:
    class OpenEnvHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            raw = (json.dumps(data, indent=2) + "\n").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length > MAX_BODY_BYTES:
                raise OpenEnvError("Request body too large", status=413, code="body_too_large")
            if length == 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                raise OpenEnvError(f"Invalid JSON body: {exc}", status=400, code="invalid_json") from exc
            if not isinstance(parsed, dict):
                raise OpenEnvError("JSON body must be an object", status=400, code="invalid_json")
            return parsed

        def _handle_websocket(self) -> None:
            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                self._send_json(400, {"error": "Missing Sec-WebSocket-Key", "code": "ws_bad_handshake"})
                return
            accept = base64.b64encode(hashlib.sha1((key.strip() + WS_MAGIC_GUID).encode("ascii")).digest()).decode("ascii")
            handshake = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            )
            self.connection.sendall(handshake.encode("ascii"))
            while True:
                try:
                    opcode, payload = _ws_recv_frame(self.connection)
                except (ConnectionError, OSError, ValueError):
                    break
                if opcode == 0x8:  # close
                    _ws_send_frame(self.connection, 0x8, b"")
                    break
                if opcode == 0x9:  # ping
                    _ws_send_frame(self.connection, 0xA, payload)
                    continue
                if opcode == 0x1:  # text
                    try:
                        msg = json.loads(payload.decode("utf-8"))
                        reply = runtime.dispatch_ws_message(msg if isinstance(msg, dict) else {})
                    except Exception as exc:  # noqa: BLE001
                        reply = {"ok": False, "error": str(exc), "code": "invalid_json"}
                    _ws_send_frame(self.connection, 0x1, json.dumps(reply).encode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if path == "/ws" and (self.headers.get("Upgrade") or "").lower() == "websocket":
                self._handle_websocket()
                return
            try:
                if path == "/health":
                    self._send_json(200, runtime.health())
                elif path == "/schema":
                    self._send_json(200, runtime.schema())
                elif path == "/tasks":
                    self._send_json(200, runtime.list_tasks())
                elif path == "/state":
                    sid = (query.get("session_id") or [None])[0]
                    self._send_json(200, runtime.state(sid))
                else:
                    self._send_json(404, {"error": f"Unknown endpoint: {path}", "code": "not_found"})
            except OpenEnvError as exc:
                self._send_json(exc.status, {"error": str(exc), "code": exc.code})

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            try:
                body = self._read_json_body()
                if path == "/reset":
                    self._send_json(200, runtime.reset(body))
                elif path == "/step":
                    self._send_json(200, runtime.step(body))
                else:
                    self._send_json(404, {"error": f"Unknown endpoint: {path}", "code": "not_found"})
            except OpenEnvError as exc:
                self._send_json(exc.status, {"error": str(exc), "code": exc.code})

    return OpenEnvHandler


def create_server(
    bundle_dir: Path | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 7860,
    allow_oracle: bool = True,
) -> tuple[ThreadingHTTPServer, OpenEnvRuntime]:
    root = (bundle_dir or Path(__file__).resolve().parent).resolve()
    runtime = OpenEnvRuntime(root, allow_oracle=allow_oracle)
    server = ThreadingHTTPServer((host, port), make_handler(runtime))
    return server, runtime


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Hugging Face OpenEnv HTTP + WebSocket server")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "7860")))
    parser.add_argument("--bundle-dir", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--disable-oracle", action="store_true")
    args = parser.parse_args()

    server, runtime = create_server(
        args.bundle_dir,
        host=args.host,
        port=args.port,
        allow_oracle=not args.disable_oracle,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        runtime.close_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _render_dockerfile() -> str:
    return (
        "FROM python:3.12-slim\n\n"
        "RUN useradd -m -u 1000 openenv\n"
        "WORKDIR /app\n\n"
        "COPY requirements.txt /app/requirements.txt\n"
        "COPY app.py manifest.json README.md /app/\n"
        "COPY tasks /app/tasks\n\n"
        "RUN chown -R openenv:openenv /app\n"
        "USER openenv\n\n"
        "ENV PORT=7860 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\n"
        "EXPOSE 7860\n\n"
        'HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python3 -c "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:7860/health\', timeout=3)"\n\n'
        'CMD ["python3", "app.py", "--host", "0.0.0.0", "--port", "7860"]\n'
    )


def _render_requirements() -> str:
    return (
        "# Self-contained Python 3 standard-library OpenEnv server.\n"
        "# Zero third-party runtime dependencies required; works fully offline\n"
        "# with TRL GRPO rollouts and Hugging Face Spaces Docker SDK.\n"
    )


def _render_readme(title: str, description: str, tasks: list[dict[str, Any]]) -> str:
    safe_title = title.replace("\n", " ").replace('"', "'").strip() or "OpenEnv Benchmark"
    task_bullets = "\n".join(
        f"- `{t['id']}`: {t['description']}" for t in tasks
    )
    return (
        "---\n"
        f'title: "{safe_title}"\n'
        "emoji: 🧪\n"
        "colorFrom: blue\n"
        "colorTo: indigo\n"
        "sdk: docker\n"
        "app_port: 7860\n"
        "pinned: false\n"
        "tags:\n"
        "  - openenv\n"
        "  - reinforcement-learning\n"
        "  - trl\n"
        "  - grpo\n"
        "---\n\n"
        f"# {safe_title}\n\n"
        f"{description.strip()}\n\n"
        "## Endpoints\n\n"
        "- `GET /health` — liveness check and task/session counts\n"
        "- `GET /schema` — OpenEnv action, observation, and state schema\n"
        "- `GET /tasks` — list available task instructions (tests and oracle solutions stay hidden)\n"
        "- `POST /reset` — start a fresh isolated sandbox episode\n"
        "- `POST /step` — execute an agent action (`list_files`, `read_file`, `write_file`, `edit_file`, `exec`, `run_tests`, `nop`, `oracle`, `done`) with path-traversal and read-only test immutability enforcement\n"
        "- `GET /state` — inspect active episode state\n"
        "- `WS /ws` — WebSocket RPC interface for streaming rollouts\n\n"
        "## Tasks\n\n"
        f"{task_bullets}\n\n"
        "## Offline TRL GRPO Rollout Usage\n\n"
        "```python\n"
        "import json, urllib.request\n\n"
        'base = "http://127.0.0.1:7860"\n'
        "def post(path, payload):\n"
        '    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})\n'
        "    with urllib.request.urlopen(req, timeout=30) as r:\n"
        "        return json.loads(r.read())\n\n"
        'reset = post("/reset", {"task_id": "' + (tasks[0]["id"] if tasks else "task-1") + '"})\n'
        'step = post("/step", {"session_id": reset["session_id"], "action": {"type": "run_tests"}})\n'
        'print("reward:", step["reward"], "done:", step["done"])\n'
        "```\n"
    )


def export_openenv_bundle(
    source: Path,
    out_dir: Path,
    *,
    title: str | None = None,
    description: str | None = None,
    allow_oracle: bool = True,
) -> dict[str, Any]:
    """Export Harbor 0.28.0 / Repo2RLEnv / Skill2Env tasks into a Hugging Face OpenEnv bundle."""
    task_folders = _resolve_task_folders(source)
    out = out_dir.resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "tasks").mkdir(parents=True, exist_ok=True)

    exported_tasks: list[dict[str, Any]] = []
    task_hashes: dict[str, dict[str, str]] = {}

    for folder in task_folders:
        tid = folder.name
        if not TASK_ID_RE.fullmatch(tid):
            raise ValueError(f"Invalid Harbor task id: {tid!r}")
        dst_task = out / "tasks" / tid
        dst_task.mkdir(parents=True, exist_ok=True)

        file_hashes: dict[str, str] = {}
        for top_file in ("task.toml", "instruction.md"):
            src_f = folder / top_file
            data = src_f.read_bytes()
            (dst_task / top_file).write_bytes(data)
            file_hashes[top_file] = _sha256_bytes(data)

        for sub in ("environment", "tests"):
            sub_hashes = _copy_sanitized_subtree(folder / sub, dst_task / sub)
            for rel, digest in sub_hashes.items():
                file_hashes[f"{sub}/{rel}"] = digest

        solve_src = folder / "solution" / "solve.sh"
        if allow_oracle and solve_src.is_file() and not solve_src.is_symlink():
            (dst_task / "solution").mkdir(parents=True, exist_ok=True)
            sdata = solve_src.read_bytes()
            (dst_task / "solution" / "solve.sh").write_bytes(sdata)
            file_hashes["solution/solve.sh"] = _sha256_bytes(sdata)

        meta = _load_task_metadata(dst_task)
        exported_tasks.append(meta)
        task_hashes[tid] = file_hashes

    bundle_title = title or (f"{source.stem} OpenEnv" if source.is_file() else f"{source.name} OpenEnv")
    bundle_desc = description or f"Offline Hugging Face OpenEnv bundle containing {len(exported_tasks)} verified tasks."

    app_py = OPENENV_APP_TEMPLATE
    dockerfile = _render_dockerfile()
    requirements_txt = _render_requirements()
    readme_md = _render_readme(bundle_title, bundle_desc, exported_tasks)

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "protocol": "hf-openenv/1",
        "title": bundle_title,
        "description": bundle_desc,
        "endpoints": [
            "GET /health",
            "GET /schema",
            "GET /tasks",
            "POST /reset",
            "POST /step",
            "GET /state",
            "WS /ws",
        ],
        "tasks": exported_tasks,
        "task_hashes": task_hashes,
        "allow_oracle": bool(allow_oracle),
        "offline_ready": True,
        "trl_grpo_compatible": True,
        "external_dependencies": [],
    }
    assert_no_forbidden_keys(manifest, "$.manifest")
    manifest_json = json.dumps(manifest, indent=2) + "\n"

    files_to_write = {
        "app.py": app_py,
        "Dockerfile": dockerfile,
        "requirements.txt": requirements_txt,
        "README.md": readme_md,
        "manifest.json": manifest_json,
    }
    for rel_name, content in files_to_write.items():
        assert_no_forbidden_strings(content, rel_name)
        dest = out / rel_name
        dest.write_text(content, encoding="utf-8")
        if rel_name == "app.py":
            dest.chmod(0o755)

    return {
        "schema_version": SCHEMA_VERSION,
        "bundle_dir": str(out),
        "tasks_count": len(exported_tasks),
        "tasks": [t["id"] for t in exported_tasks],
        "files": sorted(files_to_write.keys()),
        "offline_ready": True,
        "trl_grpo_compatible": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Harbor tasks as a Hugging Face OpenEnv bundle")
    parser.add_argument("--tasks", type=Path, required=True, help="Harbor task dir, tasks parent dir, or manifest JSON")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for OpenEnv bundle")
    parser.add_argument("--title", help="Optional HF Spaces bundle title")
    parser.add_argument("--description", help="Optional bundle description")
    parser.add_argument("--disable-oracle", action="store_true", help="Omit solution/solve.sh from exported bundle")
    parser.add_argument("--report", type=Path, help="Optional JSON summary report path")
    args = parser.parse_args()

    summary = export_openenv_bundle(
        args.tasks,
        args.out,
        title=args.title,
        description=args.description,
        allow_oracle=not args.disable_oracle,
    )
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

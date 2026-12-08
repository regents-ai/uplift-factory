"""Pluggable `EvaluatorAdapter` abstractions for the `uf` Tournament Runner.

Provides 4 first-class adapters so any domain — local `mlx.fast` / Yukon CLI
benchmarks, Harbor + `hf-openenv.v1` task suites, Prime Intellect `verifiers`,
or 60 Hz Rust -> WebAssembly Vercel Racing — plugs directly into the exact same
Successive Halving + `ABBA` + `eval_rigor` + `failure_autopsy` engine:
  1. `CommandAdapter` — arbitrary CLI/binary benchmark (e.g. `mlx.fast`, Yukon).
  2. `HarborOpenEnvAdapter` — exported `hf-openenv.v1` task bundle + `reward_probes`.
  3. `VerifiersAdapter` — Verifiers / JSONL rollout callable & trace evaluator.
  4. `VrcRacingAdapter` — 60 Hz Rust -> WASM Vercel Racing (`vrc_sim.py`),
     supporting both live remote Colab VM execution (`rustc` + `wasmtime`) and
     local Python mirror execution.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

from .vrc_sim import (
    RUST_DRIVER_BODIES,
    TRACKS,
    evaluate_rust_driver_suite,
    get_rust_driver_source,
)


class EvaluatorAdapter(ABC):
    """Unified evaluator contract for pluggable multi-domain tournaments."""

    adapter_name: str = "base"

    @abstractmethod
    def evaluate_trial(
        self,
        candidate: dict[str, Any],
        item: dict[str, Any],
        repeat_idx: int,
        *,
        session: Any = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run one `(candidate, item, repeat_idx)` trial and return a standardized record."""


class CommandAdapter(EvaluatorAdapter):
    """Wraps any CLI/binary evaluator (`mlx.fast`, Yukon, Swift/C++/Rust bench)."""

    adapter_name = "cmd"

    def __init__(
        self,
        command_template: str,
        *,
        timeout_seconds: float = 300.0,
        cwd: Path | None = None,
        score_key: str = "reward",
        solved_key: str = "solved",
        pass_threshold: float = 1.0,
    ) -> None:
        self.command_template = command_template
        self.timeout_seconds = float(timeout_seconds)
        self.cwd = Path(cwd).resolve() if cwd is not None else None
        self.score_key = score_key
        self.solved_key = solved_key
        self.pass_threshold = float(pass_threshold)

    def evaluate_trial(
        self,
        candidate: dict[str, Any],
        item: dict[str, Any],
        repeat_idx: int,
        *,
        session: Any = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cid = str(candidate.get("id") or candidate.get("candidate_id") or "cand")
        item_id = str(item.get("id") or item.get("case_id") or "item")
        # Targeted placeholder substitution avoids choking on awk/python/JSON `{...}` braces.
        cmd_str = (
            self.command_template.replace("{candidate_id}", shlex.quote(cid))
            .replace("{candidate_path}", shlex.quote(str(candidate.get("path", ""))))
            .replace("{item_id}", shlex.quote(item_id))
            .replace("{repeat}", str(repeat_idx))
        )
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                ["bash", "-lc", cmd_str],
                cwd=str(self.cwd) if self.cwd else None,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
            elapsed = round(time.monotonic() - t0, 4)
            stdout = proc.stdout.strip()
            stderr = proc.stderr.strip()
            parsed: dict[str, Any] = {}
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        parsed = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
            if proc.returncode != 0:
                return {
                    "case_id": item_id,
                    "arm": cid,
                    "repeat": repeat_idx,
                    "solved": False,
                    "reward": 0.0,
                    "elapsed_seconds": elapsed,
                    "error": stderr[-800:] or stdout[-800:] or f"Command exited {proc.returncode}",
                    "metadata": dict(item.get("metadata") or {}),
                }
            reward = float(parsed.get(self.score_key, 1.0 if proc.returncode == 0 else 0.0))
            solved = bool(parsed.get(self.solved_key, reward >= self.pass_threshold))
            return {
                "case_id": item_id,
                "arm": cid,
                "repeat": repeat_idx,
                "solved": solved,
                "reward": reward,
                "elapsed_seconds": elapsed,
                "metrics": parsed,
                "metadata": dict(item.get("metadata") or {}),
            }
        except subprocess.TimeoutExpired:
            return {
                "case_id": item_id,
                "arm": cid,
                "repeat": repeat_idx,
                "solved": False,
                "reward": None,
                "elapsed_seconds": self.timeout_seconds,
                "error": f"Command timed out after {self.timeout_seconds}s",
                "metadata": dict(item.get("metadata") or {}),
            }


class HarborOpenEnvAdapter(EvaluatorAdapter):
    """Runs candidates against an exported `hf-openenv.v1` bundle with read-only test integrity."""

    adapter_name = "harbor_openenv"

    def __init__(
        self,
        bundle_dir: Path,
        *,
        sound_bar: float = 1.0,
        policy_fn: Callable[[dict[str, Any], dict[str, Any]], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.bundle_dir = Path(bundle_dir).resolve()
        self.sound_bar = float(sound_bar)
        self.policy_fn = policy_fn

    def evaluate_trial(
        self,
        candidate: dict[str, Any],
        item: dict[str, Any],
        repeat_idx: int,
        *,
        session: Any = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        import importlib.util
        import threading
        import urllib.request

        cid = str(candidate.get("id") or "cand")
        task_id = str(item.get("task_id") or item.get("id"))
        app_path = self.bundle_dir / "app.py"
        spec = importlib.util.spec_from_file_location(f"uf_openenv_{cid}", app_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load OpenEnv app.py from {app_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        allow_oracle = bool(candidate.get("use_oracle", False))
        server, _rt = mod.create_server(self.bundle_dir, host="127.0.0.1", port=0, allow_oracle=allow_oracle)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()

        def _post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
            req = urllib.request.Request(
                f"{base}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))

        t0 = time.monotonic()
        try:
            r0 = _post("/reset", {"task_id": task_id})
            sid = r0["session_id"]
            if self.policy_fn is not None:
                actions = self.policy_fn(candidate, r0)
            elif candidate.get("actions"):
                actions = list(candidate["actions"])
            elif allow_oracle:
                actions = [{"type": "oracle"}]
            else:
                actions = [{"type": "nop"}]

            last: dict[str, Any] = r0
            trajectory: list[dict[str, Any]] = []
            for act in actions:
                last = _post("/step", {"session_id": sid, "action": act})
                trajectory.append({"source": "agent", "action": act, "reward": last.get("reward"), "done": last.get("done")})
                if last.get("done"):
                    break
            if not last.get("done"):
                last = _post("/step", {"session_id": sid, "action": {"type": "run_tests"}})
            reward = float(last.get("reward") or 0.0)
            elapsed = round(time.monotonic() - t0, 4)
            return {
                "case_id": task_id,
                "arm": cid,
                "repeat": repeat_idx,
                "solved": reward >= self.sound_bar,
                "reward": reward,
                "elapsed_seconds": elapsed,
                "trajectory": trajectory,
                "metadata": dict(item.get("metadata") or {}),
            }
        finally:
            server.shutdown()
            server.server_close()


class VerifiersAdapter(EvaluatorAdapter):
    """Wraps Prime Intellect `verifiers` or deterministic rollout callables."""

    adapter_name = "verifiers"

    def __init__(
        self,
        rollout_fn: Callable[[dict[str, Any], dict[str, Any], int], dict[str, Any]],
        *,
        pass_threshold: float = 1.0,
    ) -> None:
        self.rollout_fn = rollout_fn
        self.pass_threshold = float(pass_threshold)

    def evaluate_trial(
        self,
        candidate: dict[str, Any],
        item: dict[str, Any],
        repeat_idx: int,
        *,
        session: Any = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cid = str(candidate.get("id") or "cand")
        item_id = str(item.get("id") or item.get("case_id") or "item")
        t0 = time.monotonic()
        raw = dict(self.rollout_fn(candidate, item, repeat_idx))
        elapsed = round(time.monotonic() - t0, 4)
        reward = raw.get("reward")
        solved = raw.get("solved")
        if solved is None and isinstance(reward, (int, float)):
            solved = float(reward) >= self.pass_threshold
        raw.setdefault("case_id", item_id)
        raw.setdefault("arm", cid)
        raw.setdefault("repeat", repeat_idx)
        raw["solved"] = bool(solved)
        raw.setdefault("elapsed_seconds", elapsed)
        raw.setdefault("prompt", str(item.get("prompt") or item.get("instruction") or ""))
        raw.setdefault("answer", str(item.get("answer") or ""))
        raw.setdefault("metadata", dict(item.get("metadata") or {}))
        return raw


class VrcRacingAdapter(EvaluatorAdapter):
    """Evaluates Rust -> WebAssembly 60 Hz racing drivers locally or on remote Colab VMs."""

    adapter_name = "vrc_rust_wasm"

    def __init__(
        self,
        *,
        use_wasm: bool = True,
        remote_sim_path: str = "/content/uf_vrc/vrc_sim.py",
    ) -> None:
        self.use_wasm = bool(use_wasm)
        self.remote_sim_path = remote_sim_path
        self._upload_lock = threading.Lock()
        self._uploaded_sessions: set[str] = set()

    def _ensure_remote_sim(self, session: Any) -> None:
        sess_name = getattr(session, "name", "")
        with self._upload_lock:
            if sess_name in self._uploaded_sessions:
                return
        local_sim = Path(__file__).resolve().parent / "vrc_sim.py"
        remote_dir = str(Path(self.remote_sim_path).parent)
        session.exec_python(
            f"from pathlib import Path; Path({remote_dir!r}).mkdir(parents=True, exist_ok=True)",
            echo=False,
        )
        session.upload(local_sim, self.remote_sim_path)
        with self._upload_lock:
            self._uploaded_sessions.add(sess_name)

    def evaluate_batch_on_session(
        self,
        candidate: dict[str, Any],
        track_ids: list[str],
        *,
        session: Any = None,
    ) -> dict[str, Any]:
        """Compile driver once and evaluate across `track_ids` (remote Colab VM or local)."""
        driver_id = str(candidate.get("driver_id") or candidate.get("id"))
        rust_src = candidate.get("rust_source") or get_rust_driver_source(driver_id)

        if session is not None and hasattr(session, "exec_python") and self.use_wasm:
            self._ensure_remote_sim(session)
            remote_dir = str(Path(self.remote_sim_path).parent)
            code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {remote_dir!r})
import vrc_sim
res = vrc_sim.evaluate_rust_driver_suite(
    {driver_id!r},
    {list(track_ids)!r},
    rust_source={rust_src!r},
    use_wasm=True,
    work_dir=Path({remote_dir!r}) / "wasm_out",
)
print("UF_VRC_RESULT:" + json.dumps(res), flush=True)
"""
            out = session.exec_python(code, echo=False, retries=3, exec_timeout=45, subprocess_timeout=70.0)
            for line in reversed(out.splitlines()):
                if line.startswith("UF_VRC_RESULT:"):
                    return json.loads(line[len("UF_VRC_RESULT:") :])
            raise RuntimeError(f"Remote VRC run missed UF_VRC_RESULT marker: {out[-400:]!r}")

        return evaluate_rust_driver_suite(
            driver_id,
            track_ids,
            rust_source=rust_src,
            use_wasm=self.use_wasm,
        )

    def evaluate_trial(
        self,
        candidate: dict[str, Any],
        item: dict[str, Any],
        repeat_idx: int,
        *,
        session: Any = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        driver_id = str(candidate.get("driver_id") or candidate.get("id"))
        track_id = str(item.get("track_id") or item.get("id"))
        t0 = time.monotonic()
        suite = self.evaluate_batch_on_session(candidate, [track_id], session=session)
        elapsed = round(time.monotonic() - t0, 4)
        tr = suite["tracks"][0]
        track_spec = TRACKS[track_id]

        # Build concise episode telemetry so failure_autopsy can pinpoint crash/wall causes!
        verifier_log = (
            f"lap_time_s={tr['lap_time_s']} target={tr['target_lap_s']} "
            f"wall_hits={tr['wall_hits']} off_track_ticks={tr['off_track_ticks']} "
            f"finished={tr['finished']}"
        )
        return {
            "case_id": track_id,
            "arm": driver_id,
            "repeat": repeat_idx,
            "solved": bool(tr["solved"]),
            "reward": float(tr["reward"]),
            "lap_time_s": float(tr["lap_time_s"]),
            "target_lap_s": float(tr["target_lap_s"]),
            "wall_hits": int(tr["wall_hits"]),
            "off_track_ticks": int(tr["off_track_ticks"]),
            "finished": bool(tr["finished"]),
            "runtime_backend": suite["runtime_backend"],
            "wasm_artifact": suite.get("wasm_artifact"),
            "elapsed_seconds": elapsed,
            "prompt": f"Drive 60Hz deterministic lap on {track_id} ({track_spec.description})",
            "verifier_log": verifier_log,
            "crash_points": tr.get("crash_points", []),
            "metadata": {
                "category": track_spec.split,
                "difficulty": track_spec.difficulty,
                "domain": "vrc_rust_wasm",
                "condition": track_id,
            },
        }

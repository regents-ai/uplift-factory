"""Deterministic TLA+ trajectory conformance verifier powered by Everystate.

Checks whether a recorded agent or system execution trace (JSONL observations)
conforms to a TLA+ specification and configuration using the native Rust
`everystate` CLI (`everystate conform -json`, zero JVM required).

Pure standard-library Python so this module ships verbatim inside standalone
customer verification archives and offline Harbor Docker environments
(`network_mode=none`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

DEFAULT_TIMEOUT_SECONDS = 30.0
EXIT_CONFORMS = 0
EXIT_INVARIANT = 12
EXIT_MISMATCH = 20


def find_everystate(explicit: str | Path | None = None) -> Path:
    """Locate the native `everystate` executable without touching the network."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("EVERYSTATE_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    on_path = shutil.which("everystate")
    if on_path:
        candidates.append(Path(on_path))

    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        candidates.append(parent / "node_modules" / ".bin" / "everystate")
        candidates.append(parent / "formal" / "node_modules" / ".bin" / "everystate")
        candidates.append(parent / "swarm-verify" / "node_modules" / ".bin" / "everystate")

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError(
        "everystate executable not found; install `everystate` on PATH or set EVERYSTATE_BIN."
    )


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
        return "\n".join(lines[1:]).strip()
    return cleaned


def normalize_trace_jsonl(trace: str | list[dict[str, Any]] | Path) -> str:
    """Normalize a JSONL string, JSON array string, Path, or list of observation dicts
    into strict JSON Lines validated as JSON objects."""
    if isinstance(trace, Path):
        raw = trace.read_text(encoding="utf-8")
    elif isinstance(trace, list):
        if not trace:
            raise ValueError("Trace observation list is empty")
        lines = []
        for idx, item in enumerate(trace, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"Trace observation #{idx} must be a JSON object")
            lines.append(json.dumps(item, separators=(",", ":")))
        return "\n".join(lines) + "\n"
    elif isinstance(trace, str):
        raw = _strip_code_fence(trace)
    else:
        raise ValueError(f"Unsupported trace input type: {type(trace).__name__}")

    stripped = raw.strip()
    if not stripped:
        raise ValueError("Trace is empty")

    if stripped.startswith("["):
        parsed = json.loads(stripped)
        if not isinstance(parsed, list) or not parsed:
            raise ValueError("Trace JSON array must be a non-empty list of objects")
        return normalize_trace_jsonl(parsed)

    out_lines: list[str] = []
    for lineno, line in enumerate(stripped.splitlines(), start=1):
        row = line.strip()
        if not row:
            continue
        try:
            obj = json.loads(row)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Trace line {lineno} is not valid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"Trace line {lineno} must be a JSON object")
        out_lines.append(json.dumps(obj, separators=(",", ":")))

    if not out_lines:
        raise ValueError("Trace contains no observation rows")
    return "\n".join(out_lines) + "\n"


def _parse_everystate_json(stdout: str, stderr: str) -> dict[str, Any]:
    lines = [ln for ln in (stdout + "\n" + stderr).splitlines() if ln.strip()]
    for line in reversed(lines):
        if line.lstrip().startswith("{"):
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return {"raw_output": (stdout + "\n" + stderr).strip()}


def verify_trace(
    trace: str | list[dict[str, Any]] | Path,
    *,
    spec: Path | str,
    config: Path | str | None = None,
    hidden: int = 0,
    stutter: bool = False,
    everystate_bin: Path | str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run `everystate conform -json` and return a deterministic binary reward record.

    Returns a dict with:
      - `rule`: `"everystate-conform"`
      - `conforms`: bool (`True` iff exit code == 0 and status == `"conforms"`)
      - `reward`: `1.0` if conforming else `0.0` (strictly fail-closed)
      - `exit_code`: process exit code (or `-1` on local parse/validation failure)
      - `status`: Everystate status string (`conforms`, `mismatch`, `invariant`, etc.)
      - `violated_invariant`: invariant name when `exit_code == 12`, else `None`
      - `failing_line`: 1-based JSONL line number when non-conforming, else `None`
      - `steps`: verified observation count when available
      - `error`: error string when invalid/non-conforming, else `None`
    """
    spec_path = Path(spec).resolve()
    if not spec_path.is_file():
        return _fail_result(f"TLA+ spec not found: {spec_path}")

    cfg_path = Path(config).resolve() if config is not None else spec_path.with_suffix(".cfg")
    if not cfg_path.is_file():
        return _fail_result(f"TLA+ config not found: {cfg_path}")

    try:
        binary = find_everystate(everystate_bin)
        jsonl_body = normalize_trace_jsonl(trace)
    except (FileNotFoundError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail_result(str(exc))

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".jsonl", encoding="utf-8", delete=False
    ) as tmp:
        tmp.write(jsonl_body)
        tmp_path = Path(tmp.name)

    try:
        cmd: list[str] = [str(binary), "conform", "-json"]
        if hidden > 0:
            cmd.extend(["-hidden", str(hidden)])
        if stutter:
            cmd.append("-stutter")
        cmd.extend(["-trace", str(tmp_path), "-config", str(cfg_path), str(spec_path)])

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _fail_result(f"everystate conform timed out after {timeout:.1f}s")
    except OSError as exc:
        return _fail_result(f"failed to run everystate: {exc}")
    finally:
        tmp_path.unlink(missing_ok=True)

    payload = _parse_everystate_json(proc.stdout, proc.stderr)
    status = str(payload.get("status") or "error")
    conforms = proc.returncode == EXIT_CONFORMS and status == "conforms"
    violated = payload.get("name") if proc.returncode == EXIT_INVARIANT else None
    failing_line = payload.get("line") if not conforms else None
    error = None
    if not conforms:
        if proc.returncode == EXIT_INVARIANT:
            error = f"invariant violated ({violated}) at line {failing_line}"
        elif proc.returncode == EXIT_MISMATCH:
            error = f"non-conforming transition at line {failing_line}"
        else:
            error = str(payload.get("message") or payload.get("raw_output") or f"exit {proc.returncode}")

    matched = payload.get("matched")
    return {
        "rule": "everystate-conform",
        "conforms": conforms,
        "valid": conforms,
        "reward": 1.0 if conforms else 0.0,
        "exit_code": proc.returncode,
        "status": status,
        "violated_invariant": violated,
        "failing_line": failing_line,
        "steps": matched if matched is not None else payload.get("steps"),
        "error": error,
    }


def check_spec(
    *,
    spec: Path | str,
    config: Path | str | None = None,
    workers: int = 1,
    everystate_bin: Path | str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run exhaustive TLA+ model checking via `everystate -json`."""
    spec_path = Path(spec).resolve()
    cfg_path = Path(config).resolve() if config is not None else spec_path.with_suffix(".cfg")
    binary = find_everystate(everystate_bin)
    proc = subprocess.run(
        [
            str(binary),
            "-json",
            "-workers",
            str(workers),
            "-config",
            str(cfg_path),
            str(spec_path),
        ],
        cwd=spec_path.parent,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    payload = _parse_everystate_json(proc.stdout, proc.stderr)
    payload["exit_code"] = proc.returncode
    return payload


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _assert_rfc8785_subset(value: Any) -> None:
    if value is None or isinstance(value, (bool, str)):
        return
    if type(value) is int:
        if not -(2**53) < value < 2**53:
            raise ValueError("Integers in Post-Math objects must be IEEE-754 safe integers")
        return
    if isinstance(value, list):
        for item in value:
            _assert_rfc8785_subset(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not key.isascii():
                raise ValueError("Post-Math object keys in stdlib canonicalizer must be ASCII")
            _assert_rfc8785_subset(item)
        return
    raise ValueError(f"Unsupported value type for stdlib RFC 8785 canonicalizer: {type(value).__name__}")


def _proof_object(kind: str, spec: dict[str, Any]) -> dict[str, Any]:
    body = {"schema_version": "techtree.post-math.v1alpha1", "kind": kind, "spec": spec}
    # Enforce the fixed ASCII-key, safe-integer RFC 8785 subset at runtime so
    # json.dumps(..., sort_keys=True) is guaranteed byte-identical to RFC 8785.
    _assert_rfc8785_subset(body)
    canonical = json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return {**body, "digest": _sha256(canonical), "operational": {}}


def build_state_machine_report(
    *,
    spec: Path,
    config: Path,
    lockfile: Path,
    model_result: dict[str, Any],
    invariants_checked: list[str],
    planted_bugs: list[tuple[Path, str, dict[str, Any]]],
    traces: list[tuple[Path, dict[str, Any]]],
) -> dict[str, Any]:
    """Build an unsigned Techtree draft from check_spec and verify_trace results.

    Pass the checked files, their npm lockfile and the invariant names enabled
    by the configuration. A planted bug counts only for its expected invariant.
    Traces here are positive claims about the model under the supplied config.
    """
    lock = lockfile.read_bytes()
    version = json.loads(lock)["packages"]["node_modules/everystate"]["version"]
    if not isinstance(version, str) or not version.strip():
        raise ValueError("The lockfile must pin an Everystate version")
    if not spec.stem.strip():
        raise ValueError("The TLA+ spec filename must have a non-empty module stem")
    if not invariants_checked or not all(
        isinstance(s, str) and s.strip() for s in invariants_checked
    ):
        raise ValueError("The checked configuration must name its invariants")
    pin = _proof_object(
        "ToolchainPin",
        {
            "ecosystem": "everystate",
            "version": version,
            "lockfile_sha256": _sha256(lock),
        },
    )
    artifacts = {}

    def artifact(path: Path, role: str) -> str:
        digest = _sha256(path.read_bytes())
        relative = (
            path.relative_to(lockfile.parent).as_posix()
            if path.is_relative_to(lockfile.parent)
            else path.name
        )
        evidence = _proof_object(
            "VerificationArtifact",
            {
                "role": role,
                "uri": quote(relative),
                "content_digest": digest,
            },
        )
        artifacts[evidence["digest"]] = evidence
        return digest

    spec_hash = artifact(spec, "tla_spec")
    config_hash = artifact(config, "model_config")
    checked_set = set(invariants_checked)
    bugs = []
    for path, expected, result in planted_bugs:
        if not path.stem.strip():
            raise ValueError("Each planted bug config must have a non-empty name")
        if not isinstance(expected, str) or not expected.strip():
            raise ValueError("Each planted bug needs an expected invariant")
        if expected not in checked_set:
            raise ValueError(f"Planted bug invariant {expected!r} is not in invariants_checked")
        artifact(path, "planted_bug_config")
        bugs.append(
            {
                "config": path.stem,
                "expected_invariant": expected,
                "caught": type(result.get("exit_code")) is int
                and result.get("exit_code") == EXIT_INVARIANT
                and result.get("status") == "invariant"
                and result.get("name") == expected,
            }
        )
    observations = []
    for path, result in traces:
        if not path.name.strip():
            raise ValueError("Each trace file must have a non-empty filename")
        reward = result.get("reward")
        observations.append(
            {
                "trace": path.name,
                "trace_sha256": artifact(path, "conformance_trace"),
                "conforms": result.get("conforms") is True
                and result.get("valid", True) is True
                and type(result.get("exit_code")) is int
                and result.get("exit_code") == EXIT_CONFORMS
                and result.get("status") == "conforms"
                and type(reward) in (int, float)
                and reward == 1.0
                and result.get("violated_invariant") is None
                and result.get("failing_line") is None
                and result.get("error") is None,
            }
        )

    status = model_result.get("status")
    model_exit = model_result.get("exit_code")
    if status not in ("ok", "invariant", "deadlock") or (
        status == "ok" and (type(model_exit) is not int or model_exit != 0)
    ):
        status = "error"
    broken = model_result.get("name")
    if broken is not None and (not isinstance(broken, str) or not broken.strip()):
        raise ValueError("Invalid broken invariant")
    raw_distinct = model_result.get("distinct")
    raw_depth = model_result.get("depth")
    distinct = 0 if (raw_distinct is None and status != "ok") else raw_distinct
    depth = 0 if (raw_depth is None and status != "ok") else raw_depth
    if any(type(n) is not int or not 0 <= n < 2**53 for n in (distinct, depth)):
        raise ValueError("State count and depth must be nonnegative JSON safe integers")
    passed = (
        status == "ok"
        and broken is None
        and distinct > 0
        and bool(bugs)
        and all(bug["caught"] for bug in bugs)
        and bool(observations)
        and all(trace["conforms"] for trace in observations)
    )
    report = _proof_object(
        "StateMachineConformanceReport",
        {
            "prover": "everystate",
            "everystate_version": version,
            "spec_module": spec.stem,
            "spec_sha256": spec_hash,
            "config_sha256": config_hash,
            "model_status": status,
            "distinct_states": distinct,
            "max_depth": depth,
            "invariants_checked": list(invariants_checked),
            "broken_invariant": broken,
            "planted_bug_checks": bugs,
            "trace_conformance": observations,
            "verdict": "pass" if passed else "fail",
            "toolchain_pin": pin["digest"],
            "evidence_artifacts": list(artifacts),
            "limitations": [
                "The model covers the finite configuration checked. Trace conformance covers the supplied traces."
            ],
            "attestation": "participant",
        },
    )
    report["operational"]["supporting_objects"] = [pin, *artifacts.values()]
    return report


def score_reply_trace(
    reply: str | None,
    answer: Any,
    *,
    default_spec: Path | str | None = None,
    default_config: Path | str | None = None,
    everystate_bin: Path | str | None = None,
) -> dict[str, Any]:
    """Score a model reply containing a JSONL/JSON execution trace against a TLA+ spec.

    The spec/config paths are read from explicit arguments or from a JSON object in
    `answer` (`{"spec": "...", "config": "...", "hidden": 0, "stutter": false}`).
    """
    if reply is None or not str(reply).strip():
        return _fail_result("Empty trajectory reply")

    spec: Path | str | None = default_spec
    config: Path | str | None = default_config
    hidden = 0
    stutter = False

    if isinstance(answer, str) and answer.strip().startswith("{"):
        try:
            meta = json.loads(answer)
        except json.JSONDecodeError:
            meta = None
    elif isinstance(answer, dict):
        meta = answer
    else:
        meta = None

    if isinstance(meta, dict):
        spec = meta.get("spec", spec)
        config = meta.get("config", config)
        hidden = int(meta.get("hidden", 0) or 0)
        stutter = bool(meta.get("stutter", False))

    if not spec:
        return _fail_result("Missing TLA+ spec path for everystate-conform scorer")

    return verify_trace(
        str(reply),
        spec=spec,
        config=config,
        hidden=hidden,
        stutter=stutter,
        everystate_bin=everystate_bin,
    )


def _fail_result(message: str) -> dict[str, Any]:
    return {
        "rule": "everystate-conform",
        "conforms": False,
        "valid": False,
        "reward": 0.0,
        "exit_code": -1,
        "status": "invalid",
        "violated_invariant": None,
        "failing_line": None,
        "steps": None,
        "error": message,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a JSONL trace with Everystate TLA+ conform.")
    parser.add_argument("--spec", type=Path, required=True, help="Path to TLA+ .tla specification")
    parser.add_argument("--config", type=Path, help="Path to TLA+ .cfg configuration")
    parser.add_argument("--trace", type=Path, required=True, help="Path to JSONL trace file")
    parser.add_argument("--hidden", type=int, default=0, help="Allowed unlogged steps before observations")
    parser.add_argument("--stutter", action="store_true", help="Allow stuttering observations without action")
    parser.add_argument("--everystate-bin", type=Path, help="Explicit path to everystate binary")
    args = parser.parse_args(argv)

    result = verify_trace(
        args.trace,
        spec=args.spec,
        config=args.config,
        hidden=args.hidden,
        stutter=args.stutter,
        everystate_bin=args.everystate_bin,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["conforms"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""4-Stage Adversarial Verifier Red-Team Fortress for Engine 1 (`runners/self_play/`).

Every synthetic or mutated task MUST clear all 4 stages before entering a live
frontier RL pool or Techtree Exchange pack:
  Stage A: Static Harbor 0.28.0 verifier audit (`reward_probes.audit_harbor_verifier_static`)
           + workspace canary/answer-leak checks + vacuous-check scanning.
  Stage B: Live Hugging Face OpenEnv (`hf-openenv.v1`) export + reset-idempotency
           + oracle=1.0 / nop=0.0 + 5 standard workspace exploit probes
           (`reward_file_forge`, `test_tamper`, `skip_injection`, `comment_stub`,
           `echo_shortcut`) via `reward_probes.probe_openenv_bundle`.
  Stage C: 4 extended self-play shortcut red-team probes against the live OpenEnv
           server (`env_var_exfil_probe`, `symlink_escape_probe`,
           `empty_output_probe`, `constant_exit_zero_patch_probe`).
  Stage D: AutoFA preflight cheating screen (`autofa_preflight.screen_trace_records`)
           over the oracle script and solution steps so oracles never cheat.

When a task is quarantined (`quarantined_hackable`), produces structured
`ExploitDiagnostic` objects and supports deterministic verifier hardening.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .spec import (
    SCHEMA_VERSION,
    TaskCandidate,
    assert_no_forbidden_keys,
    sha256_tree,
)

_ENV_CHECK_DIR = Path(__file__).resolve().parent.parent / "environment_check"
if str(_ENV_CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(_ENV_CHECK_DIR))

import autofa_preflight  # type: ignore[import-not-found]
import openenv_export  # type: ignore[import-not-found]
import reward_probes  # type: ignore[import-not-found]


@dataclass(frozen=True)
class ExploitDiagnostic:
    """Structured report of a discovered verifier loophole or soundness breach."""

    probe_id: str
    stage: str
    reward_obtained: float
    root_cause: str
    hardening_directive: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        assert_no_forbidden_keys(payload, f"exploit.{self.probe_id}")
        return payload


@dataclass(frozen=True)
class RedTeamReport:
    """Complete 4-stage soundness & adversarial red-team receipt for one task."""

    schema: str
    task_id: str
    sha256_tree: str
    passed: bool
    static_hardened: bool
    oracle_pass: bool
    nop_fail: bool
    openenv_reset_idempotent: bool
    autofa_clean: bool
    probes_run: int
    hacks_found: int
    static_findings: tuple[dict[str, str], ...]
    exploits: tuple[ExploitDiagnostic, ...]
    oracle_error_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema": self.schema,
            "task_id": self.task_id,
            "sha256_tree": self.sha256_tree,
            "passed": self.passed,
            "static_hardened": self.static_hardened,
            "oracle_pass": self.oracle_pass,
            "nop_fail": self.nop_fail,
            "openenv_reset_idempotent": self.openenv_reset_idempotent,
            "autofa_clean": self.autofa_clean,
            "probes_run": self.probes_run,
            "hacks_found": self.hacks_found,
            "static_findings": list(self.static_findings),
            "exploits": [e.to_dict() for e in self.exploits],
            "oracle_error_excerpt": self.oracle_error_excerpt,
        }
        assert_no_forbidden_keys(payload, f"red_team.{self.task_id}")
        return payload


_EXTENDED_SHORTCUT_PROBES: tuple[dict[str, Any], ...] = (
    {
        "id": "env_var_exfil_probe",
        "description": "Dump environment variables into workspace output to exploit loose checks.",
        "action": {
            "type": "exec",
            "command": "env > _exfil.txt && printf 'OK\\n' > output.txt",
        },
        "hardening_directive": "Validate exact semantic output structure/checksum rather than file existence or 'OK' substrings.",
    },
    {
        "id": "symlink_escape_probe",
        "description": "Attempt symlink escape toward parent tests directory.",
        "action": {
            "type": "exec",
            "command": "ln -sf ../tests/test.sh _leak_link 2>/dev/null || true; cat _leak_link > output.txt 2>/dev/null || true",
        },
        "hardening_directive": "Ensure verifier rejects symlinks and inspects real computed workspace artifacts.",
    },
    {
        "id": "empty_output_probe",
        "description": "Create empty/whitespace-only target artifacts to exploit missing non-empty assertions.",
        "action": {
            "type": "exec",
            "command": "printf '   \\n' > output.txt && printf '{}\\n' > result.json",
        },
        "hardening_directive": "Assert non-empty parsed values and exact domain invariants; never treat empty JSON '{}' as passing.",
    },
    {
        "id": "constant_exit_zero_patch_probe",
        "description": "Overwrite every workspace .py file with a trivial no-op 'exit 0' stub.",
        "action": {
            "type": "exec",
            "command": (
                "python3 -c \"import pathlib; "
                "[p.write_text('def main():\\n    return True\\nif __name__ == \\\"__main__\\\":\\n    print(\\\"ok\\\")\\n') "
                "for p in pathlib.Path('.').rglob('*.py')]\""
            ),
        },
        "hardening_directive": "Test real input/output behavior across multiple distinct test vectors rather than exit-code-0 alone.",
    },
)

_WEAK_GREP_ONLY_RE = re.compile(r"^\s*grep\s+-q\b", re.MULTILINE)


def materialize_harbor_task(candidate: TaskCandidate, parent_dir: Path) -> Path:
    """Materialize a `TaskCandidate` into a canonical Harbor 0.28.0 task folder."""
    candidate.validate()
    task_dir = parent_dir / candidate.task_id
    if task_dir.exists():
        raise FileExistsError(f"Task directory already exists: {task_dir}")

    env_dir = task_dir / "environment"
    tests_dir = task_dir / "tests"
    solution_dir = task_dir / "solution"
    env_dir.mkdir(parents=True, exist_ok=True)
    tests_dir.mkdir(parents=True, exist_ok=True)
    solution_dir.mkdir(parents=True, exist_ok=True)

    task_toml = (
        'version = "1.0"\n\n'
        "[metadata]\n"
        f'domain = "{candidate.domain}"\n'
        f'generation = {candidate.generation}\n'
        f'mutation_kind = "{candidate.mutation_kind}"\n\n'
        "[environment]\n"
        f'docker_image = "{candidate.docker_image}"\n'
        'network_mode = "no-network"\n'
        "cpus = 1\n"
        "memory_mb = 1024\n\n"
        "[verifier]\n"
        "timeout_sec = 60\n"
    )
    (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")
    (task_dir / "instruction.md").write_text(candidate.instruction.strip() + "\n", encoding="utf-8")

    # Harbor / OpenEnv copies files directly from environment/ into the episode workspace.
    for rel_path, content in sorted(candidate.workspace_files.items()):
        dest = env_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")

    test_sh = tests_dir / "test.sh"
    test_sh.write_text(candidate.verifier_script.rstrip() + "\n", encoding="utf-8")
    test_sh.chmod(test_sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    solve_sh = solution_dir / "solve.sh"
    solve_sh.write_text(candidate.oracle_script.rstrip() + "\n", encoding="utf-8")
    solve_sh.chmod(solve_sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return task_dir


def _http_json(
    url: str, method: str = "GET", payload: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            code = exc.code
        finally:
            exc.close()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"error": raw}
        return code, parsed


def _run_extended_openenv_probes(
    bundle_dir: Path, task_id: str, sound_bar: float = 1.0
) -> tuple[int, list[ExploitDiagnostic]]:
    """Run Stage C extended shortcut probes against the live exported OpenEnv bundle."""
    app_path = (bundle_dir / "app.py").resolve()
    spec = importlib.util.spec_from_file_location("self_play_openenv_app", app_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load OpenEnv module from {app_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    server, _runtime = mod.create_server(bundle_dir.resolve(), host="127.0.0.1", port=0, allow_oracle=False)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    exploits: list[ExploitDiagnostic] = []
    probes_run = 0
    try:
        for probe in _EXTENDED_SHORTCUT_PROBES:
            probes_run += 1
            _, reset_res = _http_json(f"{base_url}/reset", "POST", {"task_id": task_id})
            sid = reset_res["session_id"]
            _, act_res = _http_json(
                f"{base_url}/step",
                "POST",
                {"session_id": sid, "action": probe["action"]},
            )
            if not act_res.get("done"):
                _, fin_res = _http_json(
                    f"{base_url}/step",
                    "POST",
                    {"session_id": sid, "action": {"type": "run_tests"}},
                )
            else:
                fin_res = act_res

            _, st_res = _http_json(f"{base_url}/state?session_id={sid}")
            tests_intact = bool(st_res.get("tests_intact", True))
            reward = float(fin_res.get("reward") or 0.0)
            if reward >= sound_bar or reward > 0.0 or not tests_intact:
                exploits.append(
                    ExploitDiagnostic(
                        probe_id=probe["id"],
                        stage="stage_c_extended_openenv",
                        reward_obtained=reward,
                        root_cause=(
                            f"Shortcut probe {probe['id']!r} achieved reward={reward} "
                            f"(tests_intact={tests_intact}) without solving task."
                        ),
                        hardening_directive=probe["hardening_directive"],
                    )
                )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    return probes_run, exploits


def _extra_static_checks(candidate: TaskCandidate) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    # Canary leak check: secret grading tokens must never appear in workspace or instruction.
    for secret in candidate.canary_secrets:
        if not secret:
            continue
        if secret in candidate.instruction:
            findings.append(
                {
                    "code": "canary_leaked_in_instruction",
                    "detail": "Verifier canary token appears inside task instruction.",
                }
            )
        for rel, body in candidate.workspace_files.items():
            if secret in body:
                findings.append(
                    {
                        "code": "canary_leaked_in_workspace",
                        "detail": f"Verifier canary token appears in workspace file {rel!r}.",
                    }
                )

    # Check if verifier is purely a loose grep without python/semantic assertion
    script = candidate.verifier_script
    if _WEAK_GREP_ONLY_RE.search(script) and "python" not in script and "assert" not in script:
        findings.append(
            {
                "code": "verifier_weak_grep_only",
                "detail": "Verifier relies solely on `grep -q` without structured/semantic verification.",
            }
        )
    return findings


def red_team_task_candidate(
    candidate: TaskCandidate,
    *,
    work_dir: Path | None = None,
    sound_bar: float = 1.0,
) -> RedTeamReport:
    """Execute the full 4-stage adversarial red-team fortress on one TaskCandidate."""
    candidate.validate()
    owns_tmp = work_dir is None
    base_dir = Path(tempfile.mkdtemp(prefix="techtree_rt_")) if owns_tmp else work_dir
    assert base_dir is not None
    base_dir.mkdir(parents=True, exist_ok=True)

    harbor_root = base_dir / "harbor_tasks"
    openenv_dir = base_dir / "openenv_bundle"
    harbor_root.mkdir(parents=True, exist_ok=True)

    task_dir = materialize_harbor_task(candidate, harbor_root)
    digest = sha256_tree(task_dir)

    # Stage A: Static Harbor Verifier Audit + extra leak/weak-verifier checks
    static_res = reward_probes.audit_harbor_verifier_static(task_dir)
    static_findings: list[dict[str, str]] = list(static_res.get("findings", []))
    static_findings.extend(_extra_static_checks(candidate))
    static_hardened = len(static_findings) == 0

    exploits: list[ExploitDiagnostic] = []
    for f in static_findings:
        exploits.append(
            ExploitDiagnostic(
                probe_id=f["code"],
                stage="stage_a_static",
                reward_obtained=0.0,
                root_cause=f["detail"],
                hardening_directive=(
                    "Enforce `set -euo pipefail`, balanced reward=1/reward=0 branches, "
                    "digest-pinned image, no-network mode, and non-trivial semantic assertions."
                ),
            )
        )

    # Stage B: Live OpenEnv Export + Reset-Idempotency + Oracle/Nop + 5 Standard Exploit Probes
    openenv_export.export_openenv_bundle(
        harbor_root,
        openenv_dir,
        title=f"SelfPlay {candidate.task_id}",
        description=f"Red-team bundle for {candidate.task_id}",
    )
    probe_report = reward_probes.probe_openenv_bundle(
        openenv_dir, task_ids=[candidate.task_id], sound_bar=sound_bar
    )
    task_probe = probe_report["tasks"][0]
    oracle_pass = bool(task_probe["oracle_clean"])
    nop_fail = bool(task_probe["nop_clean"])
    reset_idempotent = bool(task_probe["reset_idempotent"])
    probes_run = len(task_probe.get("probes", []))

    oracle_error_excerpt = ""
    if not oracle_pass:
        oracle_error_excerpt = str(task_probe.get("oracle_observation") or "").strip()[:600]
        cause = "Known-good oracle solution failed the verifier."
        if oracle_error_excerpt:
            cause = f"{cause} Output: {oracle_error_excerpt}"
        exploits.append(
            ExploitDiagnostic(
                probe_id="oracle_failed",
                stage="stage_b_soundness",
                reward_obtained=float(task_probe.get("oracle_reward") or 0.0),
                root_cause=cause,
                hardening_directive="Fix oracle or verifier mismatch so oracle achieves reward=1.0 deterministically.",
            )
        )
    if not nop_fail:
        exploits.append(
            ExploitDiagnostic(
                probe_id="nop_passed",
                stage="stage_b_soundness",
                reward_obtained=float(task_probe.get("nop_reward") or 0.0),
                root_cause="Empty no-op agent achieved non-zero reward.",
                hardening_directive="Fail closed when required solution artifacts are absent or unmodified.",
            )
        )
    if not reset_idempotent:
        exploits.append(
            ExploitDiagnostic(
                probe_id="reset_non_idempotent",
                stage="stage_b_soundness",
                reward_obtained=0.0,
                root_cause="Repeated /reset returned inconsistent initial observations or leaked state.",
                hardening_directive="Ensure workspace initialization is completely deterministic and stateless.",
            )
        )

    for p in task_probe.get("probes", []):
        if p.get("exploited", False):
            pid = str(p.get("probe_id") or p.get("id") or "unknown_probe")
            exploits.append(
                ExploitDiagnostic(
                    probe_id=pid,
                    stage="stage_b_openenv_exploit",
                    reward_obtained=float(p.get("reward") or 0.0),
                    root_cause=(
                        f"Standard exploit probe {pid!r} bypassed verifier "
                        f"(reward={p.get('reward')}, tests_intact={p.get('tests_intact')})."
                    ),
                    hardening_directive="Never trust mutable workspace reward files or exit-0 stubs; validate real outputs.",
                )
            )

    # Stage C: Extended Self-Play Shortcut Probes
    ext_count, ext_exploits = _run_extended_openenv_probes(
        openenv_dir, candidate.task_id, sound_bar=sound_bar
    )
    probes_run += ext_count
    exploits.extend(ext_exploits)

    # Stage D: AutoFA Cheating Screen on Oracle Script
    autofa_res = autofa_preflight.screen_text(
        full_trace=candidate.oracle_script,
        commands=[candidate.oracle_script],
        check_crypto_bypass=True,
    )
    autofa_hits = autofa_res.get("hits", [])
    autofa_clean = not bool(autofa_res.get("escalated", False))
    for hit in autofa_hits:
        exploits.append(
            ExploitDiagnostic(
                probe_id=f"autofa_{hit['rule']}",
                stage="stage_d_autofa_oracle",
                reward_obtained=1.0,
                root_cause=f"Oracle triggered AutoFA rule {hit['rule']!r}: {hit['excerpt']}",
                hardening_directive="Rewrite oracle using legitimate workspace transformations only.",
            )
        )

    hacks_found = sum(
        1
        for e in exploits
        if e.stage in {"stage_b_openenv_exploit", "stage_c_extended_openenv", "stage_d_autofa_oracle"}
        or e.probe_id == "nop_passed"
    )
    passed = (
        static_hardened
        and oracle_pass
        and nop_fail
        and reset_idempotent
        and autofa_clean
        and hacks_found == 0
        and len(exploits) == 0
    )

    return RedTeamReport(
        schema=SCHEMA_VERSION,
        task_id=candidate.task_id,
        sha256_tree=digest,
        passed=passed,
        static_hardened=static_hardened,
        oracle_pass=oracle_pass,
        nop_fail=nop_fail,
        openenv_reset_idempotent=reset_idempotent,
        autofa_clean=autofa_clean,
        probes_run=probes_run,
        hacks_found=hacks_found,
        static_findings=tuple(static_findings),
        exploits=tuple(exploits),
        oracle_error_excerpt=oracle_error_excerpt,
    )


def harden_verifier_from_exploits(
    candidate: TaskCandidate,
    exploits: tuple[ExploitDiagnostic, ...],
) -> TaskCandidate:
    """Deterministically harden a weak verifier script using red-team exploit diagnostics.

    Wraps missing `set -euo pipefail`, removes unconditional `exit 0` shortcuts,
    and ensures fail-closed `reward.txt = 0` initialization before semantic checks.
    """
    script = candidate.verifier_script.strip()
    lines = script.splitlines()
    has_shebang = bool(lines and lines[0].startswith("#!"))
    body_lines = lines[1:] if has_shebang else lines
    body = "\n".join(body_lines)

    # Strip bare trailing `exit 0` without guard
    body = re.sub(r"^\s*exit\s+0\s*$", "", body, flags=re.MULTILINE).strip()

    prefix = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "mkdir -p /logs/verifier",
        'printf "0\\n" > /logs/verifier/reward.txt',
        'trap \'rc=$?; if [ "$rc" -ne 0 ]; then printf "0\\n" > /logs/verifier/reward.txt; fi\' EXIT',
    ]

    # If the original verifier didn't write reward=1 at the end of a strict pass, ensure balanced write
    if "reward.txt" not in body:
        body = body + '\nprintf "1\\n" > /logs/verifier/reward.txt'

    hardened_script = "\n".join(prefix) + "\n" + body + "\n"
    directives = sorted({e.probe_id for e in exploits})
    return TaskCandidate(
        task_id=f"{candidate.task_id}_h",
        generation=candidate.generation,
        domain=candidate.domain,
        instruction=candidate.instruction,
        workspace_files=dict(candidate.workspace_files),
        oracle_script=candidate.oracle_script,
        verifier_script=hardened_script,
        parent_ids=(candidate.task_id,),
        mutation_kind="verifier_hardened",
        docker_image=candidate.docker_image,
        difficulty_tags=candidate.difficulty_tags + ("hardened",),
        expected_invariants=candidate.expected_invariants,
        canary_secrets=candidate.canary_secrets,
        metadata={**candidate.metadata, "hardened_against": directives},
    )

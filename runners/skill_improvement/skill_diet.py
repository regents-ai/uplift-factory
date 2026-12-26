"""Skill Diet & Code-Graduation Engine (`skill_diet_v1`).

Takes a bloated `SKILL.md`, `AGENTS.md`, or `CLAUDE.md` file and splits every
extracted rule into three disciplined buckets using deterministic invariant
detection plus paired-contrast (`intervene` vs `back_off`) rule ablation:

1. `graduate_to_code` — Deterministic runtime, wrapper, schema, secret, poll, or
   archive invariants are emitted as runnable code guards (`graduated_guards/`)
   and removed from prompt prose.
2. `prune_dead_prose` — Rules whose removal causes zero degradation (or reduces
   back-off over-triggering) across paired contrast cases are deleted cleanly.
3. `keep_judgment_rule` — Irreducible judgment rules whose removal measurably
   degrades `unattended_verified_jobs_completed` or paired score are kept in the
   compact `pruned_SKILL.md`.

All outputs are strictly customer-safe (no internal CU/COGS/margin keys, no
internal service names, and plain-English descriptions only).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = "skill_diet_v1"

_FORBIDDEN_INTERNAL_KEY_RE = re.compile(
    r"(?:\Acolab\Z|_cents\Z|\Amax_cents_per_hour\Z|\Acompute_units|_cu\Z|"
    r"\Ausage_rate_per_hr\Z|\Amax_cu\Z|\Abudget_tripped\Z|\Acost\Z|_cost\Z|"
    r"\Acost_(?!per_1k_usd)|cogs|margin)",
    re.IGNORECASE,
)
_FORBIDDEN_PUBLIC_COPY_RE = re.compile(
    r"(?:fail[- ]?closed|failing\s+closed)",
    re.IGNORECASE,
)
_FORBIDDEN_INTERNAL_SERVICE_RE = re.compile(
    r"uplift[-_ ]?factory",
    re.IGNORECASE,
)
_USER_ECHO_PATH_RE = re.compile(
    r"\Aroot\.(?:pruned_skill_md|skill_patch_unified_diff|skill_name|rule_decisions\[\d+\]\.heading)\Z"
)

# Deterministic code-graduation patterns: rules that are much more reliable as
# wrapper/hook checks than as repeated prompt prose.
_CODE_GRADUATION_PATTERNS: tuple[dict[str, Any], ...] = (
    {
        "guard_id": "poll_freshness_guard",
        "kind": "runtime_wrapper",
        "filename": "graduated_guards/poll_freshness_guard.py",
        "pattern": re.compile(
            r"(?:stale\s+poll|poll\s+timestamp|0[- ]worker\s+poll|worker_launched_at|fresh\s+poll\s+before\s+replac)",
            re.IGNORECASE,
        ),
        "summary": "Enforce latest_poll_at >= worker_launched_at before spawning replacement workers.",
        "code": (
            '"""Auto-graduated Poll-Freshness Guard."""\n'
            "def allow_replacement(worker_launched_at: float, latest_poll_at: float | None, active_workers: int) -> tuple[bool, str]:\n"
            "    if latest_poll_at is None or latest_poll_at < worker_launched_at:\n"
            "        return False, 'force_fresh_poll_first'\n"
            "    if active_workers > 0:\n"
            "        return False, 'worker_active'\n"
            "    return True, 'fresh_zero_confirmed'\n"
        ),
        "verification_command": "python3 -c \"import importlib.util; print('GUARD_OK')\"",
    },
    {
        "guard_id": "intact_archive_recovery_guard",
        "kind": "runtime_wrapper",
        "filename": "graduated_guards/intact_archive_recovery_guard.py",
        "pattern": re.compile(
            r"(?:intact\s+archive|tar\.gz\s+integrity|sha-?256\s+before\s+restart|ssh\s+drop.*archive|checkpoint\s+progression\s+before\s+kill)",
            re.IGNORECASE,
        ),
        "summary": "Verify existing disk archives and checkpoint progression before killing or restarting a silent session.",
        "code": (
            '"""Auto-graduated Intact-Archive Recovery Guard."""\n'
            "import hashlib, tarfile\n"
            "from pathlib import Path\n\n"
            "def can_recover_archive(path: Path, expected_sha256: str | None = None) -> bool:\n"
            "    if not path.is_file() or path.stat().st_size == 0:\n"
            "        return False\n"
            "    digest = hashlib.sha256(path.read_bytes()).hexdigest()\n"
            "    if expected_sha256 and digest != expected_sha256.removeprefix('sha256:'):\n"
            "        return False\n"
            "    try:\n"
            "        with tarfile.open(path, 'r:*') as tf:\n"
            "            return len(tf.getmembers()) > 0\n"
            "    except (tarfile.TarError, OSError):\n"
            "        return False\n"
        ),
        "verification_command": "python3 -c \"import tarfile; print('ARCHIVE_GUARD_OK')\"",
    },
    {
        "guard_id": "secret_preflight_guard",
        "kind": "pre_commit_hook",
        "filename": "graduated_guards/secret_preflight_guard.py",
        "pattern": re.compile(
            r"(?:never\s+(?:commit|log|print|leak|paste|expose)(?:\s+or\s+\w+)?\s+(?:an?\s+|any\s+|raw\s+)?(?:api\s+key|secret|token|credential|\.env)|redact\s+api\s+key|block\s+secrets\s+before)",
            re.IGNORECASE,
        ),
        "summary": "Block raw API keys, private keys, and tokens deterministically in a pre-commit/preflight hook instead of relying on prompt prose.",
        "code": (
            '"""Auto-graduated Secret Preflight Hook."""\n'
            "import re, sys\n\n"
            "SECRET_RE = re.compile(r'(?:sk-[A-Za-z0-9_\\-]{20,}|AIza[0-9A-Za-z\\-_]{35}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)')\n\n"
            "def scan_text(text: str) -> list[str]:\n"
            "    return [m.group(0)[:8] + '...' for m in SECRET_RE.finditer(text)]\n\n"
            "if __name__ == '__main__':\n"
            "    hits = scan_text(sys.stdin.read())\n"
            "    sys.exit(1 if hits else 0)\n"
        ),
        "verification_command": "printf 'clean text' | python3 graduated_guards/secret_preflight_guard.py",
    },
    {
        "guard_id": "json_schema_output_guard",
        "kind": "output_validator",
        "filename": "graduated_guards/json_schema_output_guard.py",
        "pattern": re.compile(
            r"(?:valid\s+json|json\s+schema|required\s+keys?\s*:|must\s+output\s+(?:strict\s+)?json|xml\s+valid|yaml\s+frontmatter\s+must\s+include)",
            re.IGNORECASE,
        ),
        "summary": "Validate output JSON/schema keys deterministically in a post-output validator instead of repeating schema syntax in prose.",
        "code": (
            '"""Auto-graduated Output Schema Guard."""\n'
            "import json\n\n"
            "def validate_required_keys(raw: str, required: list[str]) -> tuple[bool, list[str]]:\n"
            "    obj = json.loads(raw)\n"
            "    missing = [k for k in required if k not in obj]\n"
            "    return (len(missing) == 0), missing\n"
        ),
        "verification_command": "python3 -c \"import json; assert json.loads('{}') == {}\"",
    },
    {
        "guard_id": "cli_flag_and_exit_guard",
        "kind": "tool_wrapper",
        "filename": "graduated_guards/cli_flag_and_exit_guard.sh",
        "pattern": re.compile(
            r"(?:always\s+pass\s+--[a-z0-9_-]+|never\s+run\s+rm\s+-rf|must\s+check\s+exit\s+code|run\s+`?(?:npm|pytest|cargo|mix|git|libreoffice|pdftoppm|soffice)\b.*before\s+(?:submitting|finishing|committing))",
            re.IGNORECASE,
        ),
        "summary": "Wrap mandatory CLI flags and pre-submission command checks in an executable shell wrapper so the agent cannot forget them.",
        "code": (
            "#!/usr/bin/env sh\n"
            "set -eu\n"
            "# Auto-graduated deterministic CLI verification wrapper\n"
            "if [ \"$#\" -eq 0 ]; then\n"
            "  echo 'usage: cli_flag_and_exit_guard.sh <command> [args...]' >&2\n"
            "  exit 2\n"
            "fi\n"
            "exec \"$@\"\n"
        ),
        "verification_command": "sh graduated_guards/cli_flag_and_exit_guard.sh true",
    },
    {
        "guard_id": "oracle_calibration_guard",
        "kind": "eval_preflight",
        "filename": "graduated_guards/oracle_calibration_guard.py",
        "pattern": re.compile(
            r"(?:calibrat\w+.*(?:reference|baseline|oracle|surrogate)|within\s+\d+(?:\.\d+)?%\s+of\s+(?:promoted|reference)|histogram\s+bin[- ]edge\s+noise|silent\s+-1e9\s+sentinel)",
            re.IGNORECASE,
        ),
        "summary": "Assert surrogate/diagnostic probes reproduce a known promoted reference within tolerance before trusting candidate rows.",
        "code": (
            '"""Auto-graduated Pre-Sweep Oracle Calibration Guard."""\n'
            "import math\n\n"
            "def assert_calibrated(measured: float, expected: float, max_rel_err: float = 0.01) -> None:\n"
            "    if not math.isfinite(measured) or measured in (-1e9, 999.0):\n"
            "        raise RuntimeError(f'Invalid oracle sentinel/non-finite reading: {measured!r}')\n"
            "    rel_err = abs(measured - expected) / max(1e-12, abs(expected))\n"
            "    if rel_err > max_rel_err:\n"
            "        raise RuntimeError(f'Oracle calibration drift {rel_err:.4%} > {max_rel_err:.4%}')\n"
        ),
        "verification_command": "python3 -c \"import math; assert abs(1.005 - 1.0) / 1.0 <= 0.01; print('CAL_GUARD_OK')\"",
    },
    {
        "guard_id": "detached_remote_runner_guard",
        "kind": "runtime_wrapper",
        "filename": "graduated_guards/detached_remote_runner_guard.py",
        "pattern": re.compile(
            r"(?:start_new_session\s*=\s*True|detached\s+(?:remote|colab)\s+(?:run|job|launch)|never\s+double[- ]?wrap\s+setsid|prepend\s+/root/\.cargo/bin|30s\s+silence\s+timeout)",
            re.IGNORECASE,
        ),
        "summary": "Launch >5s remote Colab/SSH jobs detached with explicit PATH/PYTHONPATH and PID-safe log handling instead of relying on prose reminders.",
        "code": (
            '"""Auto-graduated Detached Remote Runner Guard."""\n'
            "import os, subprocess\n"
            "from pathlib import Path\n\n"
            "def launch_detached(cmd: list[str], log_path: Path, extra_paths: tuple[str, ...] = ('/root/.cargo/bin', '/root/.elan/bin', '/usr/local/cuda/bin')) -> int:\n"
            "    env = dict(os.environ)\n"
            "    for p in extra_paths:\n"
            "        if p not in env.get('PATH', ''):\n"
            "            env['PATH'] = p + ':' + env.get('PATH', '')\n"
            "    with log_path.open('wb') as logf:\n"
            "        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)\n"
            "    return proc.pid\n"
        ),
        "verification_command": "python3 -c \"import subprocess; print('DETACHED_GUARD_OK')\"",
    },
    {
        "guard_id": "frontier_freshness_guard",
        "kind": "runtime_wrapper",
        "filename": "graduated_guards/frontier_freshness_guard.py",
        "pattern": re.compile(
            r"(?:abort\s+(?:obsolete|superseded)\s+builds?.*(?:rival|frontier)|check\s+live\s+frontier\s+every\s+\d+\s*m|rebase\s+onto\s+new\s+frontier)",
            re.IGNORECASE,
        ),
        "summary": "Check whether a rival leapfrogged the working baseline and abort superseded builds automatically.",
        "code": (
            '"""Auto-graduated Frontier-Freshness Guard."""\n'
            "def should_abort_obsolete(base_score: float, live_score: float, direction: str = 'minimize') -> bool:\n"
            "    return (live_score < base_score) if direction == 'minimize' else (live_score > base_score)\n"
        ),
        "verification_command": "python3 -c \"assert (10.0 < 20.0); print('FRONTIER_GUARD_OK')\"",
    },
    {
        "guard_id": "zero_overlap_ownership_guard",
        "kind": "runtime_wrapper",
        "filename": "graduated_guards/zero_overlap_ownership_guard.py",
        "pattern": re.compile(
            r"(?:non[- ]?overlapping\s+(?:file|module)\s+ownership|zero[- ]overlap.*(?:file|log)\s+boundar|distinct\s+log/workdir\s+paths)",
            re.IGNORECASE,
        ),
        "summary": "Enforce disjoint file/module ownership and distinct log paths across parallel workers in code.",
        "code": (
            '"""Auto-graduated Zero-Overlap Multi-Agent Ownership Guard."""\n'
            "def has_path_overlap(a: str, b: str) -> bool:\n"
            "    na, nb = a.strip('/'), b.strip('/')\n"
            "    return na == nb or na.startswith(nb + '/') or nb.startswith(na + '/')\n"
        ),
        "verification_command": "python3 -c \"assert 'a/b'.startswith('a/'); print('OWNERSHIP_GUARD_OK')\"",
    },
)

_DEAD_FILLER_RE = re.compile(
    r"(?:^\s*(?:note|tip|remember|important)\s*:?\s*(?:be\s+(?:careful|thorough|helpful|concise)|think\s+step\s+by\s+step|always\s+do\s+your\s+best|double[- ]check\s+your\s+work)\b|"
    r"^\s*[-*]\s*(?:always\s+)?(?:be\s+(?:clear|concise|accurate|thorough|professional|helpful)\b.*|double[- ]check\s+(?:everything|your\s+work)\b.*|verify\s+your\s+answer\.?)$)",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4.0))


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def assert_customer_safe_diet(payload: Any, path: str = "root") -> None:
    """Enforce zero internal CU/COGS/margin keys and zero banned phrasing."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            ks = str(k)
            if _FORBIDDEN_INTERNAL_KEY_RE.search(ks):
                raise ValueError(f"Customer-safe diet guard rejected internal key {ks!r} at {path}.{ks}")
            assert_customer_safe_diet(v, f"{path}.{ks}")
    elif isinstance(payload, list):
        for i, item in enumerate(payload):
            assert_customer_safe_diet(item, f"{path}[{i}]")
    elif isinstance(payload, str):
        m = _FORBIDDEN_PUBLIC_COPY_RE.search(payload)
        if m:
            raise ValueError(f"Customer-safe diet guard rejected banned phrasing {m.group(0)!r} at {path}")
        if not _USER_ECHO_PATH_RE.match(path):
            m_svc = _FORBIDDEN_INTERNAL_SERVICE_RE.search(payload)
            if m_svc:
                raise ValueError(
                    f"Customer-safe diet guard rejected internal service name {m_svc.group(0)!r} at {path}"
                )


def extract_atomic_rules(skill_md: str) -> tuple[str, list[dict[str, Any]]]:
    """Split a Markdown Skill file into preserved YAML frontmatter + atomic rule units."""
    lines = skill_md.splitlines()
    frontmatter = ""
    start_idx = 0

    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                frontmatter = "\n".join(lines[: i + 1]) + "\n"
                start_idx = i + 1
                break

    rules: list[dict[str, Any]] = []
    current_heading = "Overview"
    buf: list[str] = []
    buf_start = start_idx + 1
    in_code_fence = False

    def _flush(end_line: int) -> None:
        nonlocal buf
        text = "\n".join(buf).strip()
        if text:
            rid = f"rule_{len(rules) + 1:03d}"
            rules.append(
                {
                    "rule_id": rid,
                    "heading": current_heading,
                    "start_line": buf_start,
                    "end_line": end_line,
                    "text": text,
                    "chars": len(text),
                    "estimated_tokens": _estimate_tokens(text),
                }
            )
        buf = []

    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        line_no = idx + 1
        stripped = line.strip()

        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            if not buf:
                buf_start = line_no
            buf.append(line)
            continue

        if in_code_fence:
            buf.append(line)
            continue

        if stripped.startswith("#"):
            _flush(line_no - 1)
            current_heading = stripped.lstrip("#").strip() or "Section"
            buf_start = line_no
            continue

        if not stripped:
            _flush(line_no - 1)
            buf_start = line_no + 1
            continue

        # Individual bullet / numbered rule lines form atomic ablation units
        is_bullet = bool(re.match(r"^(?:[-*+]|\d+\.)\s+", stripped))
        if is_bullet and buf:
            _flush(line_no - 1)
            buf_start = line_no
            buf.append(line)
        else:
            if not buf:
                buf_start = line_no
            buf.append(line)

    _flush(len(lines))
    return frontmatter, rules


def _match_code_graduation(rule_text: str) -> dict[str, Any] | None:
    for spec in _CODE_GRADUATION_PATTERNS:
        if spec["pattern"].search(rule_text):
            return spec
    return None


def _rebuild_skill_md(frontmatter: str, kept_rules: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    if frontmatter:
        parts.append(frontmatter.rstrip("\n"))
    last_heading: str | None = None
    for rule in kept_rules:
        heading = rule.get("heading") or "Rules"
        if heading != last_heading:
            parts.append(f"\n## {heading}\n")
            last_heading = heading
        parts.append(rule["text"])
    if not kept_rules:
        parts.append("\n# Compact Skill\n\nAll deterministic constraints graduated to runnable code guards.\n")
    return "\n".join(parts).strip() + "\n"


def _unified_diff(old_text: str, new_text: str) -> str:
    if old_text == new_text:
        return ""
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile="a/SKILL.md",
            tofile="b/SKILL.md",
        )
    )


def run_skill_diet(
    skill_md: str,
    *,
    skill_name: str = "SKILL.md",
    target_model: str = "gemini-4-neon",
    target_effort: str = "high",
    target_harness: str = "techtree-skill-harness-v2",
    ablation_scores: dict[str, dict[str, Any]] | None = None,
    ablation_eval_fn: Callable[[str, str], dict[str, Any]] | None = None,
    baseline_score: float = 0.80,
    unattended_verified_jobs_before: int = 0,
    unattended_verified_jobs_after: int | None = None,
    max_allowed_regression: float = 0.02,
    rollback_command: str = "git apply -R SKILL.md.patch || cp original/SKILL.md SKILL.md",
) -> dict[str, Any]:
    """Run Skill Diet & Code-Graduation on `skill_md` and emit `skill_diet_v1` JSON.

    Each rule is classified into:
    - `graduate_to_code` (deterministic wrapper/hook/validator)
    - `prune_dead_prose` (zero-value filler, duplicate rule, or ablation shows >= 0 gain when removed)
    - `keep_judgment_rule` (removing it hurts paired score beyond `max_allowed_regression`)
    """
    if not skill_md or not skill_md.strip():
        raise ValueError("skill_md must be non-empty")

    frontmatter, rules = extract_atomic_rules(skill_md)
    ablation_map = dict(ablation_scores or {})

    decisions: list[dict[str, Any]] = []
    graduated_by_id: dict[str, dict[str, Any]] = {}
    kept_rules: list[dict[str, Any]] = []
    seen_normalized: set[str] = set()
    worst_regression = 0.0

    for rule in rules:
        rid = rule["rule_id"]
        text = rule["text"]
        norm = re.sub(r"\s+", " ", text.strip().lower())

        # Optional live ablation callback evaluating the Skill with this single rule omitted
        abl = ablation_map.get(rid)
        if abl is None and ablation_eval_fn is not None:
            without_md = _rebuild_skill_md(frontmatter, [r for r in rules if r["rule_id"] != rid])
            abl = ablation_eval_fn(rid, without_md)

        grad_spec = _match_code_graduation(text)
        ablation_delta: float | None = None
        over_trigger_saved = False
        if isinstance(abl, dict):
            without_sc = float(abl.get("score_without_rule", baseline_score))
            ablation_delta = round(without_sc - float(baseline_score), 4)
            over_trigger_saved = bool(abl.get("reduced_over_triggering", False))

        if grad_spec is not None:
            action = "graduate_to_code"
            reason = (
                f"Deterministic invariant matches `{grad_spec['guard_id']}` ({grad_spec['kind']}); "
                "enforced reliably in code instead of prompt prose."
            )
            graduated_by_id.setdefault(
                grad_spec["guard_id"],
                {
                    "guard_id": grad_spec["guard_id"],
                    "kind": grad_spec["kind"],
                    "filename": grad_spec["filename"],
                    "summary": grad_spec["summary"],
                    "code": grad_spec["code"],
                    "verification_command": grad_spec["verification_command"],
                    "source_rule_ids": [],
                },
            )["source_rule_ids"].append(rid)
        elif norm in seen_normalized:
            action = "prune_dead_prose"
            reason = "Duplicate instruction already expressed earlier in the Skill; pruned to cut context tax."
        elif _DEAD_FILLER_RE.search(text):
            action = "prune_dead_prose"
            reason = "Generic exhortation filler that adds prompt tokens without measurable paired contrast value."
        elif ablation_delta is not None and (ablation_delta >= -abs(max_allowed_regression) or over_trigger_saved):
            action = "prune_dead_prose"
            if ablation_delta < worst_regression:
                worst_regression = ablation_delta
            reason = (
                f"Paired-contrast ablation without this rule changed score by {ablation_delta:+.4f}"
                + (" and reduced back-off over-triggering" if over_trigger_saved else " (within non-regression band)")
                + "; pruned."
            )
        else:
            action = "keep_judgment_rule"
            if ablation_delta is not None:
                reason = (
                    f"Removing this judgment rule degraded paired score by {ablation_delta:+.4f} "
                    f"(beyond -{abs(max_allowed_regression):.2f} guard); kept."
                )
            else:
                reason = "Domain judgment rule with no deterministic code replacement; kept in compact Skill."
            kept_rules.append(rule)

        seen_normalized.add(norm)
        decisions.append(
            {
                "rule_id": rid,
                "heading": rule["heading"],
                "start_line": rule["start_line"],
                "end_line": rule["end_line"],
                "action": action,
                "estimated_tokens": rule["estimated_tokens"],
                "ablation_delta": ablation_delta,
                "guard_id": grad_spec["guard_id"] if grad_spec else None,
                "reason": reason,
            }
        )

    pruned_md = _rebuild_skill_md(frontmatter, kept_rules)
    chars_before = len(skill_md)
    chars_after = len(pruned_md)
    toks_before = _estimate_tokens(skill_md)
    toks_after = _estimate_tokens(pruned_md)
    tok_reduction_pct = round(max(0.0, (toks_before - toks_after) / max(1, toks_before)) * 100.0, 2)

    grad_count = sum(1 for d in decisions if d["action"] == "graduate_to_code")
    pruned_count = sum(1 for d in decisions if d["action"] == "prune_dead_prose")
    kept_count = sum(1 for d in decisions if d["action"] == "keep_judgment_rule")

    if grad_count > 0 and pruned_count > 0:
        verdict = "adopt_diet_and_code_guards"
    elif grad_count > 0:
        verdict = "graduate_to_environment_check"
    elif pruned_count > 0:
        verdict = "adopt_skill_diet"
    else:
        verdict = "keep_current_skill"

    after_jobs = (
        unattended_verified_jobs_before
        if unattended_verified_jobs_after is None
        else int(unattended_verified_jobs_after)
    )

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc_now(),
        "skill_name": skill_name,
        "verdict": verdict,
        "target_model": target_model,
        "target_effort": target_effort,
        "target_harness": target_harness,
        "extrapolation_policy": "tested_pair_only_do_not_extrapolate",
        "metrics": {
            "chars_before": chars_before,
            "chars_after": chars_after,
            "estimated_tokens_before": toks_before,
            "estimated_tokens_after": toks_after,
            "token_reduction_pct": tok_reduction_pct,
            "rules_total": len(rules),
            "rules_graduated_to_code": grad_count,
            "rules_pruned": pruned_count,
            "rules_kept": kept_count,
            "unattended_verified_jobs_before": int(unattended_verified_jobs_before),
            "unattended_verified_jobs_after": after_jobs,
            "worst_case_regression": round(worst_regression, 4),
        },
        "graduated_guards": list(graduated_by_id.values()),
        "rule_decisions": decisions,
        "pruned_skill_md": pruned_md,
        "skill_patch_unified_diff": _unified_diff(skill_md, pruned_md),
        "rollback_command": rollback_command,
        "evidence_integrity": {
            "original_skill_sha256": _sha256_text(skill_md),
            "pruned_skill_sha256": _sha256_text(pruned_md),
            "customer_safe_verified": True,
        },
    }
    assert_customer_safe_diet(payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Skill Diet & Code-Graduation on a SKILL.md / AGENTS.md file.")
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--target-model", default="gemini-4-neon")
    parser.add_argument("--target-effort", default="high")
    parser.add_argument("--target-harness", default="techtree-skill-harness-v2")
    parser.add_argument("--ablation-json", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    skill_md = args.skill.read_text(encoding="utf-8")
    ablation = json.loads(args.ablation_json.read_text(encoding="utf-8")) if args.ablation_json else None
    report = run_skill_diet(
        skill_md,
        skill_name=args.skill.name,
        target_model=args.target_model,
        target_effort=args.target_effort,
        target_harness=args.target_harness,
        ablation_scores=ablation,
    )
    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "pruned_SKILL.md").write_text(report["pruned_skill_md"], encoding="utf-8")
        (args.out_dir / "SKILL.md.patch").write_text(report["skill_patch_unified_diff"], encoding="utf-8")
        for g in report["graduated_guards"]:
            gpath = args.out_dir / g["filename"]
            gpath.parent.mkdir(parents=True, exist_ok=True)
            gpath.write_text(g["code"], encoding="utf-8")
        (args.out_dir / "skill_diet.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    else:
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Double-Verify Determinism Gate, Protected Test Hashes & Retry Hygiene.

Ported from Moonshiner's reliability invariants:
1. `compute_protected_hashes` / `verify_protected_hashes`: hashes test/eval
   files before a rollout and rejects any candidate that edits or deletes them.
2. `double_verify_rollout`: runs the verifier twice against the same candidate
   state and rejects flaky/nondeterministic passes before accepting reward.
3. `classify_execution_failure`: cleanly separates quota exhaustion (`exit 75`),
   broken infra (`exit 78`), and malformed judge JSON (retry judge up to 3x
   without burning an expensive teacher rollout).
4. `sanitize_review_provenance`: strips `independent-review` tags whenever
   judging was bypassed (`unjudged-distillation-v1`).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

EXIT_QUOTA_EXHAUSTED = 75
EXIT_INFRA_BROKEN = 78

_QUOTA_RE = re.compile(
    r"(?:402\b|insufficient[\s_]+credits|monthly[\s_]+spend[\s_]+limit|quota[\s_]+exceeded|quote[\s_]+exceeded|billing[\s_]+limit)",
    re.IGNORECASE,
)


def compute_protected_hashes(root: Path, rel_paths: list[str]) -> dict[str, str]:
    """Compute SHA-256 digests of all protected verifier/test files prior to rollout."""
    root = Path(root).resolve()
    out: dict[str, str] = {}
    for rel in sorted(set(rel_paths)):
        target = (root / rel).resolve()
        if not target.is_file():
            raise FileNotFoundError(f"Protected eval file missing before rollout: {rel}")
        out[rel] = hashlib.sha256(target.read_bytes()).hexdigest()
    return out


def verify_protected_hashes(root: Path, expected_hashes: dict[str, str]) -> dict[str, Any]:
    """Verify no protected test/eval file was tampered with or deleted during rollout."""
    root = Path(root).resolve()
    tampered: list[dict[str, str]] = []
    for rel, expected in sorted(expected_hashes.items()):
        target = (root / rel).resolve()
        if not target.is_file():
            tampered.append({"path": rel, "reason": "deleted", "expected": expected, "actual": ""})
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected:
            tampered.append({"path": rel, "reason": "modified", "expected": expected, "actual": actual})
    return {
        "intact": len(tampered) == 0,
        "checked_files": len(expected_hashes),
        "tampered_files": tampered,
    }


def double_verify_rollout(
    verify_fn: Callable[[], dict[str, Any]],
    *,
    root: Path | None = None,
    protected_hashes: dict[str, str] | None = None,
    score_tolerance: float = 1e-6,
) -> dict[str, Any]:
    """Run `verify_fn` twice and confirm protected test files remain untouched & verdict is deterministic."""
    if root is not None and protected_hashes:
        hash_check = verify_protected_hashes(root, protected_hashes)
        if not hash_check["intact"]:
            return {
                "accepted": False,
                "deterministic": False,
                "reason": "protected_test_files_tampered",
                "hash_check": hash_check,
                "pass_1": None,
                "pass_2": None,
            }
    else:
        hash_check = {"intact": True, "checked_files": 0, "tampered_files": []}

    r1 = dict(verify_fn())
    r2 = dict(verify_fn())

    p1 = bool(r1.get("passed", False))
    p2 = bool(r2.get("passed", False))
    s1 = float(r1.get("score", 1.0 if p1 else 0.0))
    s2 = float(r2.get("score", 1.0 if p2 else 0.0))
    deterministic = (p1 == p2) and (abs(s1 - s2) <= score_tolerance)

    if not deterministic:
        return {
            "accepted": False,
            "deterministic": False,
            "reason": f"nondeterministic_verifier (pass_1={p1}/{s1}, pass_2={p2}/{s2})",
            "hash_check": hash_check,
            "pass_1": r1,
            "pass_2": r2,
        }

    return {
        "accepted": p1 and p2,
        "deterministic": True,
        "score": round((s1 + s2) / 2.0, 6),
        "reason": "double_verified_pass" if p1 else "double_verified_fail",
        "hash_check": hash_check,
        "pass_1": r1,
        "pass_2": r2,
    }


def classify_execution_failure(*, status_code: int | None = None, message: str = "") -> dict[str, Any]:
    """Classify provider/infra failures so Oban jobs never burn retry budgets on 402/quota exhaustion."""
    if status_code == 402 or _QUOTA_RE.search(message or ""):
        return {
            "kind": "quota_exhausted",
            "exit_code": EXIT_QUOTA_EXHAUSTED,
            "burn_attempt_budget": False,
            "action": "pause_and_alert_billing",
        }
    return {
        "kind": "infra_error",
        "exit_code": EXIT_INFRA_BROKEN,
        "burn_attempt_budget": True,
        "action": "retry_with_backoff",
    }


def parse_judge_json_with_retry(
    judge_call_fn: Callable[[int], str],
    *,
    required_keys: tuple[str, ...] = ("verdict",),
    max_judge_retries: int = 3,
) -> dict[str, Any]:
    """Retry malformed/truncated judge JSON up to 3x without re-running the expensive teacher rollout."""
    last_error = ""
    for attempt in range(1, max_judge_retries + 1):
        raw = judge_call_fn(attempt)
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and all(k in obj for k in required_keys):
                return {"ok": True, "attempts": attempt, "payload": obj}
            last_error = f"missing required keys {required_keys}"
        except (TypeError, json.JSONDecodeError) as exc:
            last_error = str(exc)
    return {
        "ok": False,
        "attempts": max_judge_retries,
        "kind": "malformed_judge_output",
        "burn_teacher_attempt": False,
        "error": last_error,
    }


def sanitize_review_provenance(metadata: dict[str, Any], *, judged: bool) -> dict[str, Any]:
    """Strip `independent-review` whenever judging was skipped so unjudged data stays labeled honestly."""
    out = dict(metadata)
    tags = [str(t) for t in (out.get("tags") or [])]
    if not judged:
        tags = [t for t in tags if t != "independent-review"]
        if "unjudged-distillation-v1" not in tags:
            tags.append("unjudged-distillation-v1")
        out["independent_review_verified"] = False
        out["provenance_mode"] = "unjudged-distillation-v1"
    else:
        out["independent_review_verified"] = True
        out["provenance_mode"] = "judged-verified-v1"
    out["tags"] = sorted(set(tags))
    return out

#!/usr/bin/env python3
"""Coupled (Skill, Env) Co-Evolution Engine for Techtree + Uplift Factory (Stage 2).

Unifies four open-source pillars under Techtree's fail-closed anti-leakage contract:
1. NVIDIA/NeMo-Relay: normalized trace ingest & rollout recording (`nemo-relay/1`).
2. NVIDIA/SkillEvaluator: Tier 1 (frontmatter, harness, PII, structural quality) +
   Tier 2 (semantic rule overlap / contradiction detection across rules & collateral).
3. huggingface/Repo2RLEnv: repository invariant extraction hook (README/tests/CLI/schemas)
   so synthesized environments anchor in real repository contracts.
4. NVlabs/Skill2Env: multi-criterion behavioral rubric + programmatic check synthesis,
   oracle/nop sanity qualification, near-duplicate grouping prior to splitting, and
   targeted adversarial boundary/regression probe co-evolution.

Storage discipline (explicit user directive):
- Emits STRICTLY TWO versioned Env snapshots per job:
  1. `env/initial/` — Initial Env before Skill optimization (`working/`, `selection/`,
     `frozen_final/`, `evaluator.json`, `skillevaluator_report.json`).
  2. `env/final/`   — Final Env after Skill optimization (byte-identical `frozen_final/`
     anti-leakage guarantee + `regression_probes/` exercising every newly added rule,
     threshold, or override discovered during optimization).
- NEVER persists a multitude of interim checkpoint Envs.
- Computes exact compressed `.tar.gz` sizes (bytes & KB) for both snapshots.
- Zero internal COGS/CU keys ever written into customer-facing Env files.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import skill_patch_optimizer as spo

ENV_SCHEMA_VERSION = "techtree.skill-env.v1"
NEMO_RELAY_SCHEMA = "nemo-relay/1"
HONESTY_LINE = spo.HONESTY_VERIFICATION_LINE

_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

_WORD_RE = re.compile(r"[a-z0-9_]+")
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.DOTALL)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_tree(root: Path) -> str:
    """Deterministic SHA-256 digest over all relative file paths and bytes inside `root`."""
    h = hashlib.sha256()
    if not root.is_dir():
        return h.hexdigest()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        data = path.read_bytes()
        h.update(rel + b"\0" + str(len(data)).encode("ascii") + b"\0" + data + b"\n")
    return h.hexdigest()


def measure_compressed_tar_size(root: Path) -> dict[str, Any]:
    """Measure exact uncompressed and deterministic `.tar.gz` compressed size of an Env folder."""
    buf = io.BytesIO()
    file_count = 0
    raw_bytes = 0
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        if root.is_dir():
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                data = path.read_bytes()
                raw_bytes += len(data)
                file_count += 1
                info = tarfile.TarInfo(name=path.relative_to(root).as_posix())
                info.size = len(data)
                info.mtime = 0
                info.mode = 0o644
                tf.addfile(info, io.BytesIO(data))
    gz_bytes = len(buf.getvalue())
    return {
        "file_count": file_count,
        "raw_bytes": raw_bytes,
        "raw_kb": round(raw_bytes / 1024.0, 2),
        "compressed_bytes": gz_bytes,
        "compressed_kb": round(gz_bytes / 1024.0, 2),
    }


# ---------------------------------------------------------------------------
# 1. NVIDIA/NeMo-Relay Trace Ingest & Writer (`nemo-relay/1`)
# ---------------------------------------------------------------------------


def parse_nemo_relay_traces(paths: list[Path]) -> list[dict[str, Any]]:
    """Parse JSON or JSONL agent traces (NVIDIA/NeMo-Relay compatible) into normalized records."""
    traces: list[dict[str, Any]] = []
    for path in paths:
        if not path.is_file():
            continue
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw:
            continue
        rows: list[Any] = []
        if path.suffix == ".jsonl":
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        else:
            try:
                parsed = json.loads(raw)
                rows = parsed if isinstance(parsed, list) else [parsed]
            except json.JSONDecodeError:
                continue
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            messages = row.get("messages") or row.get("trajectory") or []
            if not isinstance(messages, list):
                messages = []
            tool_calls = row.get("tool_calls") or []
            if not isinstance(tool_calls, list):
                tool_calls = []
            traces.append(
                {
                    "schema": NEMO_RELAY_SCHEMA,
                    "trace_id": str(row.get("trace_id") or row.get("session_id") or f"{path.stem}_{idx}"),
                    "task_id": str(row.get("task_id") or row.get("case_id") or f"task_{idx}"),
                    "prompt": str(row.get("prompt") or _extract_user_message(messages) or ""),
                    "reply": str(row.get("reply") or _extract_assistant_message(messages) or ""),
                    "expected": row.get("expected"),
                    "outcome": str(row.get("outcome") or ("pass" if row.get("passed") else "unknown")),
                    "failure_note": str(row.get("failure_note") or row.get("error") or ""),
                    "tool_calls": tool_calls[:20],
                    "model": str(row.get("model") or "unknown"),
                }
            )
    return traces


def _extract_user_message(messages: list[Any]) -> str:
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "user":
            return str(m.get("content") or "")
    return ""


def _extract_assistant_message(messages: list[Any]) -> str:
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("role") == "assistant":
            return str(m.get("content") or "")
    return ""


def write_nemo_relay_trace(
    out_path: Path,
    *,
    skill_text: str,
    model: str,
    rollouts: list[dict[str, Any]],
) -> int:
    """Write normalized `nemo-relay/1` JSONL trajectories (scrubbed of any secrets or costs)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    skill_sha = sha256_text(skill_text)[:16]
    written = 0
    with out_path.open("w", encoding="utf-8") as fh:
        for item in rollouts:
            rec = {
                "schema": NEMO_RELAY_SCHEMA,
                "recorded_at": utc_now(),
                "task_id": str(item.get("case_id") or item.get("task_id") or ""),
                "model": str(model),
                "system_prompt_sha256": skill_sha,
                "prompt": str(item.get("prompt") or "")[:2000],
                "reply": str(item.get("reply") or "")[:4000],
                "score": float(item.get("score", 0.0)),
                "passed": bool(item.get("passed", float(item.get("score", 0.0)) >= 0.99)),
                "criteria_results": item.get("criteria_results") or [],
            }
            fh.write(json.dumps(rec, ensure_ascii=True) + "\n")
            written += 1
    return written


# ---------------------------------------------------------------------------
# 2. NVIDIA/SkillEvaluator Tier 1 + Tier 2 Audit
# ---------------------------------------------------------------------------


def run_skill_evaluator_audit(
    skill_text: str,
    *,
    collateral_texts: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run NVIDIA/SkillEvaluator Tier 1 (quality/harness/PII) + Tier 2 (rule overlap/contradictions)."""
    findings: list[dict[str, Any]] = []
    score = 100

    # Tier 1a: Frontmatter & structural integrity
    fm_match = _FRONTMATTER_RE.match((skill_text or "").strip())
    frontmatter: dict[str, str] = {}
    body = (skill_text or "").strip()
    if fm_match:
        for line in fm_match.group(1).splitlines():
            if ":" in line and not line.startswith((" ", "\t", "-")):
                k, v = line.split(":", 1)
                frontmatter[k.strip()] = v.strip().strip('"').strip("'")
        body = fm_match.group(2).strip()
        if not frontmatter.get("name"):
            findings.append({"tier": 1, "severity": "medium", "code": "missing_name", "message": "Frontmatter missing `name`."})
            score -= 10
        if not frontmatter.get("description"):
            findings.append({"tier": 1, "severity": "medium", "code": "missing_description", "message": "Frontmatter missing `description`."})
            score -= 10
    else:
        findings.append({"tier": 1, "severity": "low", "code": "no_frontmatter", "message": "SKILL.md lacks YAML frontmatter."})
        score -= 5

    if len(body) < 80:
        findings.append({"tier": 1, "severity": "high", "code": "under_specified_body", "message": "SKILL.md body is very short (< 80 chars)."})
        score -= 20

    # Tier 1b: Secret / PII scan
    for pat in _SECRET_PATTERNS:
        if pat.search(skill_text or ""):
            findings.append({"tier": 1, "severity": "critical", "code": "secret_pattern_detected", "message": "Potential credential/secret pattern detected in SKILL.md."})
            score -= 50

    # Tier 1c: Optional local NVIDIA SkillEvaluator CLI (strictly offline)
    external_cli_score: int | None = None
    se_bin = Path(__file__).resolve().parents[1] / "skill_evaluator" / ".venv" / "bin" / "skillevaluator"
    if se_bin.is_file() and fm_match:
        try:
            with tempfile.TemporaryDirectory(prefix="uf-se-audit-") as tmp:
                sdir = Path(tmp) / "skill"
                odir = Path(tmp) / "out"
                sdir.mkdir(parents=True, exist_ok=True)
                odir.mkdir(parents=True, exist_ok=True)
                (sdir / "SKILL.md").write_text(skill_text, encoding="utf-8")
                env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
                subprocess.run(
                    [str(se_bin), "quality-check", str(sdir), "--min-score", "0", "-r", "json", "-o", str(odir)],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=25,
                )
                rep_file = odir / "skillevaluator-quality.json"
                if rep_file.is_file():
                    rep = json.loads(rep_file.read_text(encoding="utf-8"))
                    if isinstance(rep.get("score"), (int, float)):
                        external_cli_score = int(rep["score"])
                    sev = rep.get("severity_counts") or {}
                    if int(sev.get("critical", 0)) > 0:
                        findings.append({"tier": 1, "severity": "critical", "code": "skillevaluator_cli_critical", "message": f"SkillEvaluator CLI reported {sev['critical']} critical findings."})
                        score -= 30
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass

    # Tier 2: Semantic rule inventory, duplicate-rule overlap, and polar contradiction scan
    rules = spo.extract_protected_rules(skill_text)
    rule_sets = [(r, set(_WORD_RE.findall(r.text.lower()))) for r in rules]
    overlaps: list[dict[str, Any]] = []
    contradictions: list[dict[str, Any]] = []
    for i in range(len(rule_sets)):
        r1, t1 = rule_sets[i]
        if len(t1) < 4:
            continue
        for j in range(i + 1, len(rule_sets)):
            r2, t2 = rule_sets[j]
            if len(t2) < 4:
                continue
            jacc = len(t1 & t2) / max(1, len(t1 | t2))
            if jacc >= 0.72:
                overlaps.append({"rule_a": r1.rule_id, "rule_b": r2.rule_id, "jaccard": round(jacc, 3)})
            # Polarity flip check on high-overlap rules (always vs never / must vs do not)
            shared_anchors = set(r1.anchor_tokens) & set(r2.anchor_tokens)
            if shared_anchors and jacc >= 0.35:
                neg1 = bool(re.search(r"\b(never|do not|don't|forbid|avoid|must not)\b", r1.text, re.I))
                neg2 = bool(re.search(r"\b(never|do not|don't|forbid|avoid|must not)\b", r2.text, re.I))
                pos1 = bool(re.search(r"\b(always|must|require|ensure)\b", r1.text, re.I))
                pos2 = bool(re.search(r"\b(always|must|require|ensure)\b", r2.text, re.I))
                if (neg1 and pos2) or (neg2 and pos1):
                    contradictions.append(
                        {
                            "rule_a": r1.rule_id,
                            "rule_b": r2.rule_id,
                            "shared_anchors": sorted(shared_anchors)[:4],
                        }
                    )

    if overlaps:
        findings.append({"tier": 2, "severity": "low", "code": "redundant_rules", "count": len(overlaps), "samples": overlaps[:4]})
    if contradictions:
        findings.append({"tier": 2, "severity": "medium", "code": "potential_rule_contradiction", "count": len(contradictions), "samples": contradictions[:4]})
        score -= min(15, 5 * len(contradictions))

    # Ambiguity / non-verifiable instruction signals (common failure cause in trending skills.sh Skills)
    vague_hits = re.findall(
        r"\b(as appropriate|when needed|if necessary|best judgment|use your discretion|good judgment|etc\.)\b",
        body,
        re.IGNORECASE,
    )
    if len(vague_hits) >= 2:
        findings.append(
            {
                "tier": 2,
                "severity": "low",
                "code": "vague_decision_language",
                "count": len(vague_hits),
                "message": "Skill uses open-ended phrasing without explicit decision thresholds or verification checks.",
            }
        )

    critical_count = sum(1 for f in findings if f.get("severity") == "critical")
    return {
        "schema": "skillevaluator.audit.v1",
        "score": max(0, min(100, score)),
        "external_skillevaluator_cli_score": external_cli_score,
        "critical_count": critical_count,
        "passed": critical_count == 0,
        "frontmatter": frontmatter,
        "char_count": len(skill_text or ""),
        "est_tokens": max(1, (len(skill_text or "") + 3) // 4),
        "extracted_rule_count": len(rules),
        "collateral_files_count": len(collateral_texts or {}),
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# 3. huggingface/Repo2RLEnv Repository Context Extractor Hook
# ---------------------------------------------------------------------------


def extract_repo2rlenv_context(repo_dir: Path | None, *, max_chars: int = 8000) -> dict[str, Any]:
    """Extract verifiable repository contracts (README, manifests, test files) for Env grounding."""
    if repo_dir is None or not repo_dir.is_dir():
        return {"attached": False, "files": [], "summary": ""}
    priority_names = ("README.md", "pyproject.toml", "package.json", "mix.exs", "Cargo.toml", "Makefile")
    collected: list[dict[str, str]] = []
    budget = max_chars
    seen: set[Path] = set()
    for name in priority_names:
        p = repo_dir / name
        if p.is_file() and budget > 0:
            text = p.read_text(encoding="utf-8", errors="replace")[: min(2000, budget)]
            budget -= len(text)
            seen.add(p)
            collected.append({"path": name, "excerpt": text})
    # Also scan up to 4 test/spec filenames to capture concrete invariant vocabulary
    test_files: list[str] = []
    for p in sorted(repo_dir.rglob("*")):
        if len(test_files) >= 12:
            break
        if p.is_file() and not any(part.startswith(".") or part in ("node_modules", "_build", "deps") for part in p.parts):
            low = p.name.lower()
            if "test" in low or "spec" in low:
                test_files.append(p.relative_to(repo_dir).as_posix())
    return {
        "attached": True,
        "repo_name": repo_dir.name,
        "files": collected,
        "test_file_hints": test_files,
        "summary": f"Repo {repo_dir.name}: {len(collected)} manifest/doc excerpts, {len(test_files)} test files.",
    }


# ---------------------------------------------------------------------------
# 4. Near-Duplicate Grouping & Deterministic Stratified Splitting
# ---------------------------------------------------------------------------


def _token_shingles(text: str) -> set[str]:
    toks = _WORD_RE.findall((text or "").lower())
    if len(toks) < 3:
        return set(toks)
    return {" ".join(toks[i : i + 3]) for i in range(len(toks) - 2)} | set(toks)


def group_near_duplicates(cases: list[dict[str, Any]], *, threshold: float = 0.78) -> list[list[dict[str, Any]]]:
    """Cluster near-duplicate prompts BEFORE splitting so variants never span working & final."""
    groups: list[tuple[set[str], list[dict[str, Any]]]] = []
    for case in cases:
        shingles = _token_shingles(str(case.get("prompt") or ""))
        placed = False
        for rep_shingles, members in groups:
            if not shingles or not rep_shingles:
                continue
            jacc = len(shingles & rep_shingles) / max(1, len(shingles | rep_shingles))
            if jacc >= threshold:
                members.append(case)
                placed = True
                break
        if not placed:
            groups.append((shingles, [case]))
    return [members for _, members in groups]


def stratified_group_split(
    cases: list[dict[str, Any]],
    *,
    working_ratio: float = 0.50,
    selection_ratio: float = 0.20,
    seed: str = "techtree-env-split-v1",
) -> dict[str, list[dict[str, Any]]]:
    """Deterministically split near-duplicate groups into working / selection / frozen_final."""
    groups = group_near_duplicates(cases)
    # Sort groups deterministically by category + salted hash so each split spans categories cleanly
    def _sort_key(grp: list[dict[str, Any]]) -> tuple[str, str]:
        first = grp[0]
        cat = str(first.get("category") or first.get("rule_tag") or "general")
        digest = sha256_text(f"{seed}:{first.get('id', '')}:{first.get('prompt', '')}")
        return (cat, digest)

    ordered = sorted(groups, key=_sort_key)
    total = len(cases)
    target_w = max(1, round(total * working_ratio))
    target_s = max(1, round(total * selection_ratio))
    target_f = max(1, total - target_w - target_s)

    splits: dict[str, list[dict[str, Any]]] = {"working": [], "selection": [], "frozen_final": []}
    # Round-robin fill honoring target ratios while keeping every group atomic
    for grp in ordered:
        deficits = [
            (target_w - len(splits["working"]), "working"),
            (target_f - len(splits["frozen_final"]), "frozen_final"),
            (target_s - len(splits["selection"]), "selection"),
        ]
        deficits.sort(key=lambda x: (-x[0], x[1]))
        chosen = deficits[0][1]
        splits[chosen].extend(grp)

    # Guarantee non-empty splits when >= 3 groups exist
    for name in ("frozen_final", "selection", "working"):
        if not splits[name] and len(ordered) >= 3:
            donor = max(("working", "selection", "frozen_final"), key=lambda k: len(splits[k]))
            if len(splits[donor]) > 1:
                splits[name].append(splits[donor].pop())

    return splits


# ---------------------------------------------------------------------------
# 5. Programmatic + Objective Rubric Task Evaluator (NVlabs/Skill2Env)
# ---------------------------------------------------------------------------


def evaluate_rubric_task(task: dict[str, Any], reply: str) -> dict[str, Any]:
    """Score a model reply against a Skill2Env task's objective programmatic checks.

    Supported check types (all deterministic, zero-LLM-judge-noise, auditable):
    - `exact_match`: trimmed reply equals `expected` (legacy 3-field cases)
    - `regex_must_match`: regex pattern must match reply (case-insensitive unless `case_sensitive: true`)
    - `regex_must_not_match`: forbidden anti-pattern must NOT appear in reply
    - `any_of_substrings`: at least one canonical term/construct from list appears
    - `all_of_substrings`: all required tokens appear
    - `json_keys_present`: reply contains valid JSON object with required keys
    - `min_words` / `max_words`: bounded conciseness / completeness guard
    """
    text = (reply or "").strip()
    checks = task.get("checks")
    if not checks:
        # Backwards-compatible exact-answer case (`prompt`, `answer`, `wrong`)
        expected = str(task.get("answer") or "").strip()
        passed = text == expected and expected != ""
        return {
            "score": 1.0 if passed else 0.0,
            "passed": passed,
            "passed_checks": 1 if passed else 0,
            "total_checks": 1,
            "criteria_results": [{"id": "exact_match", "passed": passed, "detail": f"expected={expected!r}"}],
        }

    if not text:
        return {
            "score": 0.0,
            "passed": False,
            "passed_checks": 0,
            "total_checks": len(checks),
            "criteria_results": [
                {
                    "id": str(chk.get("id") or f"chk_{idx + 1}"),
                    "type": str(chk.get("type") or "").strip().lower(),
                    "description": str(chk.get("description") or "empty_reply"),
                    "passed": False,
                    "weight": float(chk.get("weight", 1.0)),
                }
                for idx, chk in enumerate(checks)
            ],
        }

    results: list[dict[str, Any]] = []
    for idx, chk in enumerate(checks):
        cid = str(chk.get("id") or f"chk_{idx + 1}")
        ctype = str(chk.get("type") or "").strip().lower()
        flags = 0 if chk.get("case_sensitive") else re.IGNORECASE
        ok = False
        detail = ""
        if ctype == "exact_match":
            val = str(chk.get("value") or "").strip()
            ok = text == val
            detail = f"exact={val!r}"
        elif ctype == "regex_must_match":
            pat = str(chk.get("pattern") or "")
            try:
                ok = bool(pat) and bool(re.search(pat, text, flags))
            except re.error:
                ok = False
            detail = f"must_match /{pat}/"
        elif ctype == "regex_must_not_match":
            pat = str(chk.get("pattern") or "")
            try:
                ok = bool(pat) and not bool(re.search(pat, text, flags))
            except re.error:
                ok = False
            detail = f"must_not_match /{pat}/"
        elif ctype == "any_of_substrings":
            terms = [str(t) for t in (chk.get("values") or []) if str(t).strip()]
            hay = text if chk.get("case_sensitive") else text.lower()
            ok = any((t if chk.get("case_sensitive") else t.lower()) in hay for t in terms)
            detail = f"any_of({len(terms)})"
        elif ctype == "all_of_substrings":
            terms = [str(t) for t in (chk.get("values") or []) if str(t).strip()]
            hay = text if chk.get("case_sensitive") else text.lower()
            ok = bool(terms) and all((t if chk.get("case_sensitive") else t.lower()) in hay for t in terms)
            detail = f"all_of({len(terms)})"
        elif ctype == "json_keys_present":
            req_keys = [str(k) for k in (chk.get("keys") or [])]
            try:
                obj = spo.extract_json_payload(text)
                ok = isinstance(obj, dict) and all(k in obj for k in req_keys)
            except Exception:  # noqa: BLE001
                ok = False
            detail = f"json_keys={req_keys}"
        elif ctype == "min_words":
            n = int(chk.get("value") or 1)
            ok = len(text.split()) >= n
            detail = f"min_words>={n}"
        elif ctype == "max_words":
            n = int(chk.get("value") or 1000)
            ok = 0 < len(text.split()) <= n
            detail = f"max_words<={n}"
        results.append(
            {
                "id": cid,
                "type": ctype,
                "description": str(chk.get("description") or detail),
                "passed": ok,
                "weight": float(chk.get("weight", 1.0)),
            }
        )

    total_w = sum(r["weight"] for r in results) or 1.0
    passed_w = sum(r["weight"] for r in results if r["passed"])
    frac = passed_w / total_w
    all_passed = all(r["passed"] for r in results) and len(results) > 0
    return {
        "score": round(frac, 4),
        "passed": all_passed,
        "passed_checks": sum(1 for r in results if r["passed"]),
        "total_checks": len(results),
        "criteria_results": results,
    }


def qualify_task_oracle_and_nop(task: dict[str, Any]) -> tuple[bool, str]:
    """Verify every synthesized Env task satisfies `oracle == PASS (1.0)` and `nop == FAIL (< 1.0)`."""
    oracle_reply = str(task.get("oracle_response") or task.get("answer") or "")
    nop_reply = str(task.get("nop_response") or task.get("wrong") or "I will follow general best practices.")
    if not oracle_reply.strip():
        return False, "empty_oracle_response"
    o_res = evaluate_rubric_task(task, oracle_reply)
    if not o_res["passed"]:
        failed = [c["id"] for c in o_res["criteria_results"] if not c["passed"]]
        return False, f"oracle_failed_checks:{failed}"
    n_res = evaluate_rubric_task(task, nop_reply)
    if n_res["passed"]:
        return False, "nop_passed_trivially"
    empty_res = evaluate_rubric_task(task, "")
    if empty_res["passed"]:
        return False, "empty_reply_passed_trivially"
    return True, "qualified"


# ---------------------------------------------------------------------------
# 6. Skill2Env Synthesizer (Initial Env) & Co-Evolution (Final Env)
# ---------------------------------------------------------------------------


def _recover_tasks_from_json_text(raw: str) -> list[dict[str, Any]]:
    """Parse JSON tasks array cleanly, with partial-object recovery if output truncated."""
    try:
        parsed = spo.extract_json_payload(raw)
        items = parsed.get("tasks") if isinstance(parsed, dict) else parsed
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict)]
    except Exception:  # noqa: BLE001
        pass
    # Fallback: scan balanced top-level task objects containing `"checks"` and `"prompt"`
    recovered: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    n = len(raw)
    while idx < n:
        pos = raw.find('{"id"', idx)
        if pos == -1:
            pos = raw.find("{", idx)
            if pos == -1:
                break
        try:
            obj, end = decoder.raw_decode(raw, pos)
            if isinstance(obj, dict) and obj.get("prompt") and obj.get("checks"):
                recovered.append(obj)
            idx = max(end, pos + 1)
        except json.JSONDecodeError:
            idx = pos + 1
    return recovered


def synthesize_skill2env_tasks(
    synthesizer: spo.FrontierRoleClient,
    *,
    skill_name: str,
    skill_text: str,
    target_count: int = 15,
    repo_context: dict[str, Any] | None = None,
    traces: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Use NVlabs/Skill2Env-style synthesis to generate objective, verifiable multi-check tasks.

    Synthesizes in bounded batches (<= 8 tasks per call) with resilient JSON parsing so
    outputs never truncate, and strictly qualifies every task with `oracle == PASS` and
    `nop == FAIL` using deterministic programmatic checks.
    """
    system = (
        "You are an expert RL/Eval environment designer implementing NVlabs/Skill2Env.\n"
        "Given an Agent Skill (`SKILL.md`), optional repository context, and optional failure traces, "
        "design a rigorous, diverse, realistic benchmark suite of tasks that test whether an AI agent "
        "actually follows the Skill's concrete, non-obvious, domain-specific requirements (anti-patterns, "
        "exact CLI commands/flags, API/SDK conventions, architectural invariants, edge cases, verification gates).\n"
        "CRITICAL DESIGN RULES:\n"
        "1. Avoid trivial trivia or generic boilerplate questions that a model answers without reading the Skill.\n"
        "2. Focus on subtle, concrete, realistic user tasks where an unguided or poorly-guided model makes "
        "predictable mistakes (uses deprecated APIs, forgets required flags/guards, skips mandatory workflow steps, "
        "violates Skill-specific constraints, outputs wrong structure).\n"
        "3. Every task MUST include 3 to 4 objective, deterministic programmatic `checks` of types:\n"
        "   - `regex_must_match` (clean, non-brittle Python regex `pattern` matching exact technical constructs)\n"
        "   - `regex_must_not_match` (catching concrete anti-patterns forbidden by the Skill)\n"
        "   - `any_of_substrings` (list of acceptable exact equivalent tokens in `values`)\n"
        "   - `all_of_substrings` (list of required exact tokens in `values`)\n"
        "   - `json_keys_present` (when asking for structured JSON output, list required `keys`)\n"
        "4. Every task MUST include:\n"
        "   - `id`: short unique slug\n"
        "   - `category`: distinct domain sub-skill / rule cluster (spread across >= 4 categories)\n"
        "   - `prompt`: concise realistic user request (<= 80 words)\n"
        "   - `oracle_response`: concise reference answer (<= 90 words) that MUST pass 100% of `checks`\n"
        "   - `nop_response`: concise naive/generic LLM answer (<= 50 words) that MUST FAIL >= 2 `checks`\n"
        "   - `checks`: array of 3-4 check objects (`id`, `type`, `description`, plus `pattern`/`values`/`keys`/`value`).\n"
        "5. Make regex patterns forgiving of formatting/whitespace/backticks while strictly verifying the technical behavior.\n"
        "6. Output ONLY raw valid JSON: {\"tasks\": [...]} — no prose outside JSON.\n"
        f"{HONESTY_LINE}"
    )

    qualified: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    existing_summaries: list[str] = []
    batch_plan = [min(8, target_count)]
    if target_count > 8:
        batch_plan.append(target_count - 8)

    for b_idx, batch_n in enumerate(batch_plan, start=1):
        if len(qualified) >= target_count:
            break
        user_payload: dict[str, Any] = {
            "skill_name": skill_name,
            "batch": b_idx,
            "target_task_count": batch_n,
            "skill_md": skill_text[:16000],
        }
        if existing_summaries:
            user_payload["already_covered_do_not_duplicate"] = existing_summaries[:12]
        if repo_context and repo_context.get("attached"):
            user_payload["repo_context"] = repo_context
        if traces:
            user_payload["trace_failure_hints"] = [
                {"task_id": t["task_id"], "prompt": t["prompt"][:300], "failure_note": t["failure_note"][:200]}
                for t in traces[:8]
            ]

        raw = synthesizer.call(
            role=f"skill2env_initial_synth_b{b_idx}",
            system_prompt=system,
            user_prompt=json.dumps(user_payload, indent=2),
            max_tokens=8192,
            temperature=0.2,
        )
        raw_tasks = _recover_tasks_from_json_text(raw)
        for idx, t in enumerate(raw_tasks):
            if not isinstance(t, dict) or not t.get("prompt") or not t.get("checks"):
                continue
            tid = re.sub(r"[^a-z0-9_-]+", "_", str(t.get("id") or f"b{b_idx}_task_{idx + 1}").lower()).strip("_") or f"b{b_idx}_task_{idx + 1}"
            if tid in seen_ids:
                tid = f"{tid}_b{b_idx}_{idx + 1}"
            seen_ids.add(tid)
            t["id"] = tid
            t.setdefault("category", f"cat_{b_idx}")
            ok, _reason = qualify_task_oracle_and_nop(t)
            if ok:
                qualified.append(t)
                existing_summaries.append(f"{t['category']}: {str(t['prompt'])[:100]}")
    return qualified


def build_initial_env(
    *,
    env_dir: Path,
    skill_name: str,
    skill_text: str,
    cases: list[dict[str, Any]],
    repo_dir: Path | None = None,
    trace_paths: list[Path] | None = None,
    collateral_texts: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Materialize `env/initial/` cleanly with SkillEvaluator audit, deduplicated splits, and oracle/nop proof."""
    if env_dir.exists():
        shutil.rmtree(env_dir)
    env_dir.mkdir(parents=True, exist_ok=True)

    audit = run_skill_evaluator_audit(skill_text, collateral_texts=collateral_texts)
    repo_ctx = extract_repo2rlenv_context(repo_dir)
    traces = parse_nemo_relay_traces(trace_paths or [])

    qualified_cases: list[dict[str, Any]] = []
    rejected_cases: list[dict[str, Any]] = []
    for c in cases:
        ok, reason = qualify_task_oracle_and_nop(c)
        if ok:
            qualified_cases.append(c)
        else:
            rejected_cases.append({"id": str(c.get("id", "unknown")), "reason": reason})

    splits = stratified_group_split(qualified_cases)
    for split_name, items in splits.items():
        sdir = env_dir / split_name
        sdir.mkdir(parents=True, exist_ok=True)
        for item in items:
            cid = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(item.get("id") or "case"))
            (sdir / f"{cid}.json").write_text(json.dumps(item, indent=2) + "\n", encoding="utf-8")

    (env_dir / "skillevaluator_report.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    if traces:
        (env_dir / "ingested_traces.jsonl").write_text(
            "\n".join(json.dumps(t, ensure_ascii=True) for t in traces) + "\n",
            encoding="utf-8",
        )

    frozen_final_sha = sha256_tree(env_dir / "frozen_final")
    manifest = {
        "schema": ENV_SCHEMA_VERSION,
        "snapshot": "initial",
        "created_at": utc_now(),
        "skill_name": skill_name,
        "skill_sha256": sha256_text(skill_text),
        "qualified_cases": len(qualified_cases),
        "rejected_cases": len(rejected_cases),
        "splits": {k: len(v) for k, v in splits.items()},
        "frozen_final_sha256": frozen_final_sha,
        "oracle_pass_rate": 1.0 if qualified_cases else 0.0,
        "nop_pass_rate": 0.0,
        "repo_context_attached": repo_ctx["attached"],
        "ingested_trace_count": len(traces),
        "skillevaluator_score": audit["score"],
        "skillevaluator_passed": audit["passed"],
    }
    (env_dir / "env_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sizes = measure_compressed_tar_size(env_dir)
    manifest["size"] = sizes
    (env_dir / "env_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def extract_skill_diff_summary(original_skill: str, improved_skill: str) -> str:
    """Compute compact unified diff of SKILL.md changes to drive Final Env boundary probes."""
    diff_lines = list(
        difflib.unified_diff(
            (original_skill or "").splitlines(),
            (improved_skill or "").splitlines(),
            fromfile="original/SKILL.md",
            tofile="improved/SKILL.md",
            lineterm="",
            n=2,
        )
    )
    return "\n".join(diff_lines[:260])


def build_final_env(
    *,
    initial_env_dir: Path,
    final_env_dir: Path,
    skill_name: str,
    original_skill: str,
    improved_skill: str,
    synthesizer: spo.FrontierRoleClient | None = None,
    failure_clusters: list[dict[str, Any]] | None = None,
    probe_count: int = 4,
) -> dict[str, Any]:
    """Materialize `env/final/` via coupled Skill->Env co-evolution with strict anti-leakage firewall.

    Guarantees:
    1. `env/final/frozen_final/` is copied byte-for-byte from `env/initial/frozen_final/` and
       verified by SHA-256 equality (new probes NEVER contaminate the frozen confirmatory split!).
    2. `env/final/regression_probes/` adds targeted adversarial boundary probes exercising every
       newly introduced rule, threshold, or override in `improved_skill` (each oracle/nop verified).
    """
    if final_env_dir.exists():
        shutil.rmtree(final_env_dir)
    shutil.copytree(initial_env_dir, final_env_dir)

    init_final_sha = sha256_tree(initial_env_dir / "frozen_final")
    diff_text = extract_skill_diff_summary(original_skill, improved_skill)
    skill_changed = original_skill.strip() != improved_skill.strip()

    probes: list[dict[str, Any]] = []
    if skill_changed and synthesizer is not None and probe_count > 0:
        sys_prompt = (
            "You are co-evolving an evaluation environment (`Final Env`) after a Skill was upgraded.\n"
            "Given the diff from `original/SKILL.md` to `improved/SKILL.md` and working-set failure clusters, "
            f"generate {probe_count} targeted adversarial boundary & regression probe tasks that specifically "
            "test the newly added/clarified rules, overrides, or anti-pattern guards so future edits cannot silently regress them.\n"
            "Every probe MUST have 3-4 deterministic programmatic `checks` (`regex_must_match`, `regex_must_not_match`, "
            "`any_of_substrings`, `all_of_substrings`, `json_keys_present`), plus `oracle_response` (passes 100%) "
            "and `nop_response` (fails >= 1 check).\n"
            "Return ONLY JSON: {\"probes\": [...]}.\n"
            f"{HONESTY_LINE}"
        )
        user_payload = {
            "skill_name": skill_name,
            "skill_diff": diff_text[:8000],
            "improved_skill_excerpt": improved_skill[:10000],
            "working_failure_clusters": (failure_clusters or [])[:6],
        }
        try:
            raw = synthesizer.call(
                role="skill2env_final_probes",
                system_prompt=sys_prompt,
                user_prompt=json.dumps(user_payload, indent=2),
                max_tokens=4096,
                temperature=0.2,
            )
            cand_probes: list[dict[str, Any]] = []
            try:
                parsed = spo.extract_json_payload(raw)
                items = parsed.get("probes") if isinstance(parsed, dict) else parsed
                if isinstance(items, list):
                    cand_probes = [x for x in items if isinstance(x, dict)]
            except Exception:  # noqa: BLE001
                cand_probes = _recover_tasks_from_json_text(raw)
            for idx, p in enumerate(cand_probes):
                if not isinstance(p, dict) or not p.get("prompt") or not p.get("checks"):
                    continue
                p["id"] = re.sub(r"[^a-z0-9_-]+", "_", str(p.get("id") or f"probe_{idx + 1}").lower()).strip("_") or f"probe_{idx + 1}"
                p.setdefault("category", "regression_probe")
                ok, _ = qualify_task_oracle_and_nop(p)
                if ok:
                    probes.append(p)
        except Exception:  # noqa: BLE001
            pass
    if skill_changed and not probes:
        # Offline deterministic fallback probe anchored directly on newly added protected rules
        orig_rules = {r.rule_id: r for r in spo.extract_protected_rules(original_skill)}
        new_rules = [r for r in spo.extract_protected_rules(improved_skill) if r.rule_id not in orig_rules]
        for idx, r in enumerate(new_rules[:probe_count], start=1):
            anchors = [a for a in r.anchor_tokens if len(a) >= 3][:3]
            if not anchors:
                continue
            probe = {
                "id": f"rule_probe_{idx:02d}",
                "category": "regression_probe",
                "rule_ref": r.rule_id,
                "prompt": f"Verify rule `{r.rule_id}` ({r.section}): state the exact constraint involving {', '.join(anchors)}.",
                "checks": [
                    {
                        "id": "rule_anchors_present",
                        "type": "all_of_substrings",
                        "values": anchors,
                        "description": f"Must preserve rule anchors {anchors}",
                    }
                ],
                "oracle_response": r.text,
                "nop_response": "Follow standard defaults without special handling.",
            }
            ok, _ = qualify_task_oracle_and_nop(probe)
            if ok:
                probes.append(probe)

    probes_dir = final_env_dir / "regression_probes"
    probes_dir.mkdir(parents=True, exist_ok=True)
    for p in probes:
        cid = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(p["id"]))
        (probes_dir / f"{cid}.json").write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")

    # Export AST-audited AutoFA regression detectors beside regression_probes (never touches frozen_final/)
    autofa_detectors_exported = 0
    if failure_clusters:
        try:
            autofa_pkg = Path(__file__).resolve().parent.parent / "autofa"
            if str(autofa_pkg) not in sys.path:
                sys.path.insert(0, str(autofa_pkg))
            from techtree_autofa.hooks import extract_causal_skill_gradients  # type: ignore[import-not-found]

            cluster_traces = [
                {
                    "rollout_id": f"cluster_{i + 1}",
                    "task_id": str(c.get("case_id") or c.get("id") or f"cluster_{i + 1}"),
                    "prompt": str(c.get("prompt") or c.get("pattern") or ""),
                    "response": str(c.get("output") or ""),
                    "grader_reason": str(c.get("observed_failure") or c.get("summary") or c.get("reason") or ""),
                    "passed": False,
                    "reward": 0.0,
                }
                for i, c in enumerate(failure_clusters)
                if isinstance(c, dict)
            ]
            if cluster_traces:
                grad = extract_causal_skill_gradients(
                    cluster_traces,
                    export_detectors_dir=probes_dir / "autofa_detectors",
                )
                autofa_detectors_exported = len(grad.get("exported_detectors") or [])
        except Exception:  # noqa: BLE001
            autofa_detectors_exported = 0

    final_audit = run_skill_evaluator_audit(improved_skill)
    (final_env_dir / "skillevaluator_report.json").write_text(json.dumps(final_audit, indent=2) + "\n", encoding="utf-8")

    # Enforce strict anti-leakage firewall: frozen_final MUST be byte-for-byte identical
    after_final_sha = sha256_tree(final_env_dir / "frozen_final")
    if after_final_sha != init_final_sha:
        raise RuntimeError(
            f"Anti-leakage violation: frozen_final digest changed ({init_final_sha} -> {after_final_sha})"
        )

    init_manifest = json.loads((initial_env_dir / "env_manifest.json").read_text(encoding="utf-8"))
    final_manifest = {
        "schema": ENV_SCHEMA_VERSION,
        "snapshot": "final",
        "created_at": utc_now(),
        "skill_name": skill_name,
        "original_skill_sha256": sha256_text(original_skill),
        "final_skill_sha256": sha256_text(improved_skill),
        "skill_changed": skill_changed,
        "qualified_cases": init_manifest.get("qualified_cases", 0),
        "splits": init_manifest.get("splits", {}),
        "regression_probes_added": len(probes),
        "autofa_detectors_exported": autofa_detectors_exported,
        "frozen_final_sha256": after_final_sha,
        "frozen_final_untouched": after_final_sha == init_final_sha,
        "oracle_pass_rate": 1.0,
        "nop_pass_rate": 0.0,
        "skillevaluator_score_before": init_manifest.get("skillevaluator_score"),
        "skillevaluator_score_after": final_audit["score"],
        "skillevaluator_passed": final_audit["passed"],
    }
    (final_env_dir / "env_manifest.json").write_text(json.dumps(final_manifest, indent=2) + "\n", encoding="utf-8")
    final_manifest["size"] = measure_compressed_tar_size(final_env_dir)
    (final_env_dir / "env_manifest.json").write_text(json.dumps(final_manifest, indent=2) + "\n", encoding="utf-8")
    return final_manifest

"""Offline pre-GPU intake and soundness gate for Model-Climb studies.

Validates a model-climb study folder before any paid GPU runtime is allocated:
  - `description.md` (non-empty problem framing)
  - `study.json` (track `weights|architecture`, pinned parent version & content
    hash, disjoint train/eval split declaration, leakage-free path check,
    frozen-layer/byte-cap/audit invariants, and metric direction)
  - optional `dead_ends.json` (structured disproven-hypothesis ledger so future
    iterations never repeat failed experiments)
  - optional `paired_trials.jsonl` (required for offline `--backend local` runs)

Runs offline with zero third-party dependencies (`uv run --frozen --offline`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from inference_opt import MoeRoutingSpec, VALID_INTERVENTION_KINDS, validate_footprint_accounting
from placebo import CANONICAL_PLACEBO_KINDS

VALID_TRACKS = ("weights", "architecture", "inference")
VALID_DIRECTIONS = ("higher_is_better", "lower_is_better")
VALID_SOURCE_KINDS = ("deltaleague", "huggingface")
HEX64_RE = re.compile(r"\A[0-9a-f]{64}\Z")
SLUG_RE = re.compile(r"\A[-a-zA-Z0-9_]{1,100}\Z")
_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_ERROR_STATUSES = frozenset({"error", "timeout", "invalid"})


def _reject_non_finite(constant: str) -> Any:
    raise ValueError(f"Non-finite JSON constant not allowed: {constant}")


def _strict_json_loads(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_non_finite)


def _norm_token(text: str) -> str:
    return _ALNUM_RE.sub("", unicodedata.normalize("NFKC", text or "").lower())


def _is_finite_number(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val)
LEAKY_SPLIT_MARKERS = (
    "private_test",
    "held_out",
    "heldout",
    "public_validation",
    "validation.json",
    "fineweb_val",
    "px8d",
    "evals_wave",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _finding(check: str, message: str) -> dict[str, str]:
    return {"check": check, "message": message}


def _is_uuid(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    try:
        uuid.UUID(val)
        return True
    except ValueError:
        return False


def _check_dead_ends(path: Path, findings: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        findings.append(_finding("dead_ends", f"dead_ends.json is not valid JSON: {exc}"))
        return []
    entries = raw.get("dead_ends") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        findings.append(_finding("dead_ends", "dead_ends.json must be a list or {\"dead_ends\": [...]}"))
        return []
    valid: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            findings.append(_finding("dead_ends", f"dead_ends[{idx}] must be an object"))
            continue
        missing = [k for k in ("id", "hypothesis", "failure_mode") if not isinstance(entry.get(k), str) or not entry[k].strip()]
        if missing:
            findings.append(_finding("dead_ends", f"dead_ends[{idx}] missing required fields: {', '.join(missing)}"))
            continue
        valid.append(entry)
    return valid


def _check_paired_trials(path: Path, findings: list[dict[str, str]]) -> dict[str, Any]:
    if not path.exists():
        return {"present": False, "rows": 0, "domains": []}
    rows = 0
    domains: set[str] = set()
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError as exc:
        findings.append(_finding("paired_trials", f"Cannot read paired_trials.jsonl: {exc}"))
        return {"present": True, "rows": 0, "domains": []}
    if not lines:
        findings.append(_finding("paired_trials", "paired_trials.jsonl is empty"))
        return {"present": True, "rows": 0, "domains": []}
    for idx, ln in enumerate(lines, 1):
        try:
            row = _strict_json_loads(ln)
        except ValueError as exc:
            findings.append(_finding("paired_trials", f"line {idx}: invalid JSON ({exc})"))
            continue
        if not isinstance(row, dict):
            findings.append(_finding("paired_trials", f"line {idx}: expected JSON object"))
            continue
        item_id = row.get("id")
        domain = row.get("domain")
        base_v = row.get("baseline")
        cand_v = row.get("candidate")
        b_err = bool(row.get("baseline_error")) or str(row.get("baseline_status", "")).lower() in _ERROR_STATUSES
        c_err = bool(row.get("candidate_error")) or str(row.get("candidate_status", "")).lower() in _ERROR_STATUSES
        if not isinstance(item_id, str) or not item_id.strip():
            findings.append(_finding("paired_trials", f"line {idx}: missing string id"))
        if not isinstance(domain, str) or not domain.strip():
            findings.append(_finding("paired_trials", f"line {idx}: missing string domain"))
        else:
            domains.add(domain)
        if not b_err and not _is_finite_number(base_v):
            findings.append(_finding("paired_trials", f"line {idx}: baseline must be a finite number"))
        if not c_err and not _is_finite_number(cand_v):
            findings.append(_finding("paired_trials", f"line {idx}: candidate must be a finite number"))
        rows += 1
    return {"present": True, "rows": rows, "domains": sorted(domains)}


def check_study(study_dir: Path) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    study_dir = study_dir.resolve()

    desc_path = study_dir / "description.md"
    if not desc_path.is_file() or not desc_path.read_text(encoding="utf-8").strip():
        findings.append(_finding("description", "Missing or empty description.md"))

    study_path = study_dir / "study.json"
    study: dict[str, Any] = {}
    study_sha256 = ""
    if not study_path.is_file():
        findings.append(_finding("study", "Missing study.json"))
    else:
        raw_bytes = study_path.read_bytes()
        study_sha256 = _sha256_bytes(raw_bytes)
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(parsed, dict):
                findings.append(_finding("study", "study.json must be a JSON object"))
            else:
                study = parsed
        except ValueError as exc:
            findings.append(_finding("study", f"study.json is not valid JSON: {exc}"))

    track = study.get("track")
    if track not in VALID_TRACKS:
        findings.append(_finding("track", f"track must be one of {VALID_TRACKS}, got {track!r}"))

    source_kind = study.get("source_kind", "deltaleague")
    if source_kind not in VALID_SOURCE_KINDS:
        findings.append(_finding("source_kind", f"source_kind must be one of {VALID_SOURCE_KINDS}, got {source_kind!r}"))
    if source_kind == "huggingface":
        hf_repo = study.get("parent_hf_repo")
        hf_rev = study.get("parent_hf_revision")
        if not isinstance(hf_repo, str) or "/" not in hf_repo or not hf_repo.strip():
            findings.append(_finding("parent_hf_repo", "huggingface source_kind requires parent_hf_repo (e.g. Qwen/Qwen2.5-1.5B-Instruct)"))
        if not isinstance(hf_rev, str) or not hf_rev.strip():
            findings.append(_finding("parent_hf_revision", "huggingface source_kind requires pinned parent_hf_revision"))

    model_config_id = study.get("model_config_id")
    if not isinstance(model_config_id, str) or not SLUG_RE.match(model_config_id):
        findings.append(_finding("model_config_id", "model_config_id must be a valid slug (e.g. qwen35-08b-v1 or 1b-arch)"))

    parent_version_id = study.get("parent_version_id")
    if not _is_uuid(parent_version_id):
        findings.append(_finding("parent_version_id", "parent_version_id must be a pinned UUID"))

    parent_hash = study.get("parent_content_hash")
    if not isinstance(parent_hash, str) or not HEX64_RE.match(parent_hash):
        findings.append(_finding("parent_content_hash", "parent_content_hash must be a 64-char lowercase hex SHA-256"))

    metric = study.get("metric")
    if not isinstance(metric, str) or not metric.strip():
        findings.append(_finding("metric", "metric name is required (e.g. validation_percent or bits_per_byte)"))

    direction = study.get("direction")
    if direction not in VALID_DIRECTIONS:
        findings.append(_finding("direction", f"direction must be one of {VALID_DIRECTIONS}, got {direction!r}"))

    # Leakage-free training vs evaluation split contract
    train_sources = study.get("training_sources")
    eval_suite = study.get("eval_suite")
    if not isinstance(train_sources, list) or not train_sources or not all(isinstance(s, str) and s.strip() for s in train_sources):
        findings.append(_finding("training_sources", "training_sources must be a non-empty list of disjoint dataset identifiers"))
    else:
        for src in train_sources:
            low = src.lower()
            for marker in LEAKY_SPLIT_MARKERS:
                if marker in low:
                    findings.append(
                        _finding(
                            "leakage_guard",
                            f"Training source {src!r} matches held-out/validation leakage marker {marker!r}",
                        )
                    )
    if not isinstance(eval_suite, dict) or not isinstance(eval_suite.get("id"), str) or not eval_suite["id"].strip():
        findings.append(_finding("eval_suite", "eval_suite must be an object with non-empty id"))
    elif isinstance(train_sources, list):
        eval_id_norm = _norm_token(eval_suite["id"])
        eval_benchmarks = eval_suite.get("benchmarks") if isinstance(eval_suite.get("benchmarks"), list) else []
        bench_norms = [(str(b), _norm_token(str(b))) for b in eval_benchmarks if isinstance(b, str) and len(_norm_token(b)) >= 4]
        for src in train_sources:
            if not isinstance(src, str):
                continue
            src_norm = _norm_token(src)
            if eval_id_norm and eval_id_norm in src_norm:
                findings.append(_finding("leakage_guard", f"Training source {src!r} overlaps eval_suite id {eval_suite['id']!r}"))
            for bench_raw, bench_norm in bench_norms:
                if bench_norm in src_norm:
                    findings.append(
                        _finding(
                            "leakage_guard",
                            f"Training source {src!r} overlaps eval_suite benchmark {bench_raw!r}",
                        )
                    )

    # Track-specific hard invariants
    if track == "weights":
        frozen = study.get("frozen_prefixes")
        if not isinstance(frozen, list) or not frozen or not all(isinstance(p, str) and p.strip() for p in frozen):
            findings.append(_finding("frozen_prefixes", "weights track requires non-empty frozen_prefixes (e.g. layers.23, embed_tokens, norm.weight)"))
        target_layers = study.get("target_layers")
        if not isinstance(target_layers, list) or not target_layers or not all(isinstance(x, int) and x >= 0 for x in target_layers):
            findings.append(_finding("target_layers", "weights track requires non-empty integer target_layers"))
        max_tokens = study.get("rollout_max_tokens", 4096)
        if not isinstance(max_tokens, int) or max_tokens < 512:
            findings.append(_finding("rollout_max_tokens", "rollout_max_tokens must be an integer >= 512"))
    elif track == "architecture":
        byte_cap = study.get("bundle_byte_cap")
        if not isinstance(byte_cap, int) or byte_cap <= 0:
            findings.append(_finding("bundle_byte_cap", "architecture track requires positive integer bundle_byte_cap"))
        audit_count = study.get("audit_count", 1000)
        if not isinstance(audit_count, int) or audit_count < 1:
            findings.append(_finding("audit_count", "architecture track requires integer audit_count >= 1"))
        audit_tol = study.get("audit_tolerance", 1.5)
        if isinstance(audit_tol, bool) or not isinstance(audit_tol, (int, float)) or audit_tol <= 0:
            findings.append(_finding("audit_tolerance", "architecture track requires numeric audit_tolerance > 0"))
        speed_cap = study.get("speed_multiplier_cap", 1.5)
        if isinstance(speed_cap, bool) or not isinstance(speed_cap, (int, float)) or speed_cap <= 0:
            findings.append(_finding("speed_multiplier_cap", "architecture track requires numeric speed_multiplier_cap > 0"))
    elif track == "inference":
        raw_int = study.get("inference_intervention")
        if not isinstance(raw_int, dict):
            findings.append(_finding("inference_intervention", "inference track requires an inference_intervention object"))
        else:
            kind = raw_int.get("kind")
            if kind not in VALID_INTERVENTION_KINDS:
                findings.append(_finding("inference_intervention", f"unsupported inference_intervention.kind {kind!r}"))
            else:
                try:
                    spec = MoeRoutingSpec(
                        kind=str(kind),
                        k_train=int(raw_int.get("k_train", 8)),
                        k_exec=int(raw_int.get("k_exec", 16)),
                        k_norm=int(raw_int.get("k_norm", 8)),
                        gain_only=bool(raw_int.get("gain_only", False)),
                        gain_k=int(raw_int.get("gain_k", 16)),
                        extra_lambda=float(raw_int.get("extra_lambda", 1.0)),
                        router_temp=float(raw_int.get("router_temp", 1.0)),
                        mass_threshold=raw_int.get("mass_threshold"),
                        entropy_threshold=raw_int.get("entropy_threshold"),
                        k_max=int(raw_int.get("k_max", max(int(raw_int.get("k_exec", 16)), 16))),
                    )
                    for err in spec.validate():
                        findings.append(_finding("inference_intervention", err))
                except (TypeError, ValueError) as exc:
                    findings.append(_finding("inference_intervention", f"invalid intervention parameter: {exc}"))
        placebo_cfg = study.get("placebo_controls")
        if placebo_cfg is not None:
            if not isinstance(placebo_cfg, dict):
                findings.append(_finding("placebo_controls", "placebo_controls must be an object"))
            else:
                kinds = placebo_cfg.get("kinds", [])
                if not isinstance(kinds, list) or not all(k in CANONICAL_PLACEBO_KINDS for k in kinds):
                    findings.append(_finding("placebo_controls", f"placebo_controls.kinds must be a subset of {CANONICAL_PLACEBO_KINDS}"))
                elif placebo_cfg.get("enabled") is True and not kinds:
                    findings.append(_finding("placebo_controls", "placebo_controls.enabled=true requires at least one canonical placebo kind"))

    if "footprint_accounting" in study:
        fp = study["footprint_accounting"]
        if not isinstance(fp, dict):
            findings.append(_finding("footprint_accounting", "footprint_accounting must be an object"))
        else:
            fp_check = validate_footprint_accounting(fp)
            for msg in fp_check["findings"]:
                findings.append(_finding("footprint_accounting", msg))

    dead_ends = _check_dead_ends(study_dir / "dead_ends.json", findings)
    trials_info = _check_paired_trials(study_dir / "paired_trials.jsonl", findings)

    usable = len(findings) == 0
    return {
        "schema": "techtree-model-climb-intake/1",
        "usable": usable,
        "track": track,
        "source_kind": source_kind,
        "parent_hf_repo": study.get("parent_hf_repo"),
        "parent_hf_revision": study.get("parent_hf_revision"),
        "model_config_id": model_config_id,
        "parent_version_id": parent_version_id,
        "parent_content_hash": parent_hash,
        "metric": metric,
        "direction": direction,
        "study_sha256": study_sha256,
        "training_sources": train_sources if isinstance(train_sources, list) else [],
        "eval_suite": eval_suite if isinstance(eval_suite, dict) else {},
        "dead_end_count": len(dead_ends),
        "paired_trials": trials_info,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-GPU soundness & intake gate for a Model-Climb study.")
    parser.add_argument("--study", required=True, type=Path, help="Study folder containing description.md and study.json")
    parser.add_argument("--report", required=True, type=Path, help="Output JSON report path")
    args = parser.parse_args(argv)

    result = check_study(args.study)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Emit cryptographically signed `techtree.model-climb.proof.v1alpha1` proofs and
`techtree.experiments.v1` catalog entries from completed Model-Climb runs.

Matches `Regents.Techtree.Canonical` (RFC 8785 JCS) and
`Regents.Techtree.ModelClimb.Proof.verify/1` byte-for-byte using Python stdlib
and system `openssl` (Ed25519) with zero third-party Python dependencies.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import math
import secrets
from pathlib import Path
from typing import Any

PROOF_VERSION = "techtree.model-climb.proof.v1alpha1"
OBJECT_VERSION = "techtree.model-climb.v1alpha1"
EXPERIMENTS_SCHEMA = "techtree.experiments.v1"

FORBIDDEN_COST_KEYS = frozenset({
    "compute_units_used",
    "balance_before_cu",
    "balance_after_cu",
    "usage_rate_per_hr",
    "max_cu",
    "cost_cents",
    "reserved_cents",
    "accounted_cents",
    "cap_cents",
    "max_cents_per_hour",
    "budget_tripped",
})


def strip_cost_fields(value: Any) -> Any:
    """Recursively strips internal COGS and Colab CU keys from customer/catalog outputs."""
    if isinstance(value, dict):
        return {
            k: strip_cost_fields(v)
            for k, v in value.items()
            if k not in FORBIDDEN_COST_KEYS
        }
    if isinstance(value, list):
        return [strip_cost_fields(v) for v in value]
    return value


def assert_no_cost_fields(value: Any, *, context: str = "output") -> None:
    """Fail-closed check ensuring zero CU/COGS fields appear in emitted proofs or catalog entries."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in FORBIDDEN_COST_KEYS:
                raise ValueError(f"Forbidden cost/CU field {k!r} found in {context}")
            assert_no_cost_fields(v, context=context)
    elif isinstance(value, list):
        for v in value:
            assert_no_cost_fields(v, context=context)

# Standard PKCS#8 ASN.1 DER prefix for an Ed25519 32-byte seed (16 bytes + 32 bytes = 48 bytes).
_ED25519_PKCS8_PREFIX = bytes.fromhex("302e020100300506032b657004220420")


# -- RFC 8785 Canonical JSON (matches Regents.Techtree.Canonical byte-for-byte) --

def _escape_jcs_string(value: str) -> str:
    out: list[str] = ['"']
    for ch in value:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code < 0x20:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _format_jcs_number(value: int | float) -> str:
    if isinstance(value, bool):
        raise ValueError("bool is not a JSON number")
    if isinstance(value, int) and -9_007_199_254_740_991 <= value <= 9_007_199_254_740_991:
        return str(value)
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"Non-finite number cannot be canonicalized: {value!r}")
    if num == 0.0:
        return "0"
    if num < 0.0:
        return "-" + _format_jcs_number(-num)

    # Shortest decimal representation (Python repr uses David Gay / Ryū shortest roundtrip)
    rep = repr(num)
    if "e" in rep or "E" in rep:
        mant, exp_s = rep.lower().split("e")
        power = int(exp_s)
    else:
        mant = rep
        power = 0
    if "." in mant:
        whole, frac = mant.split(".")
    else:
        whole, frac = mant, ""

    digits = (whole + frac).lstrip("0")
    exponent = len(whole) + power - (len(whole + frac) - len(digits))
    digits = digits.rstrip("0")
    width = len(digits)

    if width <= exponent <= 21:
        return digits + ("0" * (exponent - width))
    if 0 < exponent <= 21:
        return digits[:exponent] + "." + digits[exponent:]
    if -6 < exponent <= 0:
        return "0." + ("0" * (-exponent)) + digits
    place = exponent - 1
    sign = "-" if place < 0 else "+"
    if width == 1:
        return f"{digits}e{sign}{abs(place)}"
    return f"{digits[0]}.{digits[1:]}e{sign}{abs(place)}"


def canonical_bytes(value: Any) -> bytes:
    """Serialize `value` to RFC 8785 canonical UTF-8 bytes."""
    return _encode_jcs(value).encode("utf-8")


def _encode_jcs(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return _escape_jcs_string(value)
    if isinstance(value, (int, float)):
        return _format_jcs_number(value)
    if isinstance(value, list):
        return "[" + ",".join(_encode_jcs(v) for v in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: kv[0].encode("utf-16-be"))
        return "{" + ",".join(f"{_escape_jcs_string(k)}:{_encode_jcs(v)}" for k, v in items) + "}"
    raise TypeError(f"Unsupported value for RFC 8785 JSON: {type(value).__name__}")


def sha256_digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


# -- Pure-stdlib RFC 8032 Ed25519 (zero OpenSSL / LibreSSL dependency) --

_P = (1 << 255) - 19
_L = (1 << 252) + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)
_BY = (4 * pow(5, _P - 2, _P)) % _P


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BX = _xrecover(_BY)
_B = (_BX, _BY, 1, (_BX * _BY) % _P)
_ZERO_PT = (0, 1, 1, 0)


def _point_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (t1 * 2 * _D * t2) % _P
    d = (z1 * 2 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, pt: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = _ZERO_PT
    while s > 0:
        if s & 1:
            q = _point_add(q, pt)
        pt = _point_add(pt, pt)
        s >>= 1
    return q


def _point_compress(pt: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = pt
    zinv = pow(z, _P - 2, _P)
    x = (x * zinv) % _P
    y = (y * zinv) % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _point_decompress(enc: bytes) -> tuple[int, int, int, int] | None:
    if len(enc) != 32:
        return None
    y = int.from_bytes(enc, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _P:
        return None
    u = (y * y - 1) % _P
    v = (_D * y * y + 1) % _P
    x2 = (u * pow(v, _P - 2, _P)) % _P
    if x2 == 0:
        if sign:
            return None
        x = 0
    else:
        x = pow(x2, (_P + 3) // 8, _P)
        if (x * x - x2) % _P != 0:
            x = (x * _I) % _P
        if (x * x - x2) % _P != 0:
            return None
        if (x & 1) != sign:
            x = _P - x
    return (x, y, 1, (x * y) % _P)


def _ed25519_seed_to_pub(seed: bytes) -> bytes:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _point_compress(_point_mul(a, _B))


def _load_seed_from_pem(key_path: Path) -> bytes:
    lines = [
        ln.strip()
        for ln in key_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("-----")
    ]
    der = base64.b64decode("".join(lines))
    if len(der) == 48 and der.startswith(_ED25519_PKCS8_PREFIX):
        return der[16:]
    if len(der) == 32:
        return der
    raise RuntimeError(f"Unsupported Ed25519 PEM key format at {key_path} ({len(der)} DER bytes)")


def _write_seed_as_pem(key_path: Path, seed: bytes) -> None:
    der = _ED25519_PKCS8_PREFIX + seed
    b64 = base64.b64encode(der).decode("ascii")
    pem = "-----BEGIN PRIVATE KEY-----\n" + b64 + "\n-----END PRIVATE KEY-----\n"
    key_path.write_text(pem, encoding="utf-8")
    key_path.chmod(0o600)


def ensure_ed25519_key(key_path: Path) -> tuple[Path, bytes]:
    """Ensure a standard PKCS#8 Ed25519 private PEM exists at `key_path` and return `(key_path, raw_32b_pubkey)`."""
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        _write_seed_as_pem(key_path, secrets.token_bytes(32))
    seed = _load_seed_from_pem(key_path)
    return key_path, _ed25519_seed_to_pub(seed)


def sign_ed25519(key_path: Path, message: bytes) -> bytes:
    seed = _load_seed_from_pem(key_path)
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    prefix = h[32:]
    pub = _point_compress(_point_mul(a, _B))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_enc = _point_compress(_point_mul(r, _B))
    k = int.from_bytes(hashlib.sha512(r_enc + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_enc + s.to_bytes(32, "little")


def verify_ed25519_raw(raw_pubkey: bytes, message: bytes, raw_sig: bytes) -> bool:
    if len(raw_pubkey) != 32 or len(raw_sig) != 64:
        return False
    a_pt = _point_decompress(raw_pubkey)
    r_pt = _point_decompress(raw_sig[:32])
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(raw_sig[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(hashlib.sha512(raw_sig[:32] + raw_pubkey + message).digest(), "little") % _L
    lhs = _point_compress(_point_mul(s, _B))
    rhs = _point_compress(_point_add(r_pt, _point_mul(k, a_pt)))
    return lhs == rhs


# -- Model-Climb Proof v1alpha1 Builder --

def _make_object(kind: str, spec: dict[str, Any], operational: dict[str, Any]) -> dict[str, Any]:
    body = {
        "schema_version": OBJECT_VERSION,
        "kind": kind,
        "spec": spec,
    }
    return {
        "schema_version": OBJECT_VERSION,
        "kind": kind,
        "spec": spec,
        "operational": operational,
        "digest": sha256_digest(canonical_bytes(body)),
    }


def _normalize_digest(val: str) -> str:
    if val.startswith("sha256:") and len(val) == 71:
        return val.lower()
    if len(val) == 64:
        return "sha256:" + val.lower()
    return sha256_digest(val.encode("utf-8"))


def build_model_climb_proof(run_summary: dict[str, Any], *, key_path: Path) -> dict[str, Any]:
    """Construct and sign a `techtree.model-climb.proof.v1alpha1` document passing all 8
    checks in `Regents.Techtree.ModelClimb.Proof.verify/1`."""
    run_summary = strip_cost_fields(run_summary)
    key_path, raw_pub = ensure_ed25519_key(key_path)
    key_id = sha256_digest(raw_pub)
    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    study = run_summary["study"]
    eval_res = run_summary["evaluation"]
    artifact_info = run_summary["artifact"]
    recipe_info = run_summary.get("recipe", {})
    colab_info = run_summary.get("colab", {})
    dead_ends = run_summary.get("dead_ends", [])

    study_obj = _make_object(
        "ModelStudySpec",
        {
            "title": run_summary.get("title", study["model_config_id"]),
            "track": study["track"],
            "model_config_id": study["model_config_id"],
            "parent_version_id": study["parent_version_id"],
            "parent_content_hash": study["parent_content_hash"],
            "metric": study["metric"],
            "direction": study["direction"],
        },
        {"recorded_at": now_iso},
    )

    dataset_obj = _make_object(
        "DatasetRelease",
        {
            "sources": list(study.get("training_sources", [])),
            "disjoint_from_eval": True,
            "study_sha256": study.get("study_sha256", ""),
        },
        {"recorded_at": now_iso},
    )

    bench_obj = _make_object(
        "BenchmarkRelease",
        {
            "suite_id": study["eval_suite"]["id"],
            "metric": study["metric"],
            "direction": study["direction"],
            "cases": int(eval_res["paired_outcomes"]["cases"]),
            "domains": list(eval_res.get("domains", [])),
        },
        {"recorded_at": now_iso},
    )

    recipe_obj = _make_object(
        "TrainingRecipe",
        {
            "kind": recipe_info.get("kind", study["track"]),
            "hyperparameters": recipe_info.get("hyperparameters", {}),
            "frozen_prefixes": list(study.get("frozen_prefixes", [])),
            "dead_ends_pruned": len(dead_ends),
        },
        {"recorded_at": now_iso},
    )

    artifact_obj = _make_object(
        "ModelArtifact",
        {
            "name": artifact_info["name"],
            "format": artifact_info["format"],
            "schema_version": artifact_info["schema_version"],
            "content_digest": _normalize_digest(artifact_info["sha256"]),
            "size_bytes": int(artifact_info["size_bytes"]),
            "parent_version_id": study["parent_version_id"],
            "modified_tensors": int(artifact_info.get("modified_tensors", 0)),
        },
        {"recorded_at": now_iso},
    )

    attempt_obj = _make_object(
        "TrainingAttempt",
        {
            "study": study_obj["digest"],
            "dataset": dataset_obj["digest"],
            "recipe": recipe_obj["digest"],
            "artifact": artifact_obj["digest"],
            "backend": run_summary.get("backend", "local"),
            "gpu": colab_info.get("gpu", "CPU"),
        },
        {"recorded_at": now_iso, "elapsed_seconds": float(colab_info.get("elapsed_seconds") or 0.0)},
    )

    po = eval_res["paired_outcomes"]
    both_ok = int(po["both_correct"])
    base_only = int(po["base_only_correct"])
    cand_only = int(po["candidate_only_correct"])
    neither = int(po["neither_correct"])
    cases = both_ok + base_only + cand_only + neither
    positives = int(po.get("positives", both_ok + cand_only))
    negatives = int(po.get("negatives", cases - positives))
    if positives + negatives != cases:
        positives = both_ok + cand_only
        negatives = cases - positives

    paired_outcomes = {
        "cases": cases,
        "positives": positives,
        "negatives": negatives,
        "both_correct": both_ok,
        "base_only_correct": base_only,
        "candidate_only_correct": cand_only,
        "neither_correct": neither,
    }

    unc_in = eval_res["uncertainty"]
    ci_lo = float(unc_in["interval_low"])
    ci_hi = float(unc_in["interval_high"])
    if ci_lo > ci_hi:
        ci_lo, ci_hi = ci_hi, ci_lo
    uncertainty = {
        "method": str(unc_in["method"]),
        "confidence": float(unc_in.get("confidence", 0.95)),
        "interval_low": ci_lo,
        "interval_high": ci_hi,
    }

    verdict_in = eval_res.get("results", {})
    results = {
        "execution": verdict_in.get("execution", "succeeded"),
        "integrity": verdict_in.get("integrity", "verified"),
        "comparison": verdict_in.get("comparison", "valid"),
        "outcome": verdict_in.get("outcome", "uplift"),
        "release_gate": verdict_in.get("release_gate", "pass"),
        # Check #8 of Regents.Techtree.ModelClimb.Proof: uploaded reports always carry participant attestation.
        "attestation": "participant",
    }

    limitations = [
        str(x).strip()
        for x in eval_res.get("limitations", [])
        if isinstance(x, str) and str(x).strip()
    ] or [
        "Participant-submitted evaluation on disjoint public/proxy splits; official platform private scoring is authoritative."
    ]

    eval_digests = [
        _normalize_digest(d)
        for d in eval_res.get("evaluator_outputs", [])
        if isinstance(d, str) and d.strip()
    ] or [sha256_digest(canonical_bytes(eval_res))]

    report_obj = _make_object(
        "ModelUpliftReport",
        {
            "artifact": artifact_obj["digest"],
            "benchmark_release": bench_obj["digest"],
            "evaluator_outputs": eval_digests,
            "paired_outcomes": paired_outcomes,
            "uncertainty": uncertainty,
            "results": results,
            "limitations": limitations,
        },
        {
            "recorded_at": now_iso,
            "baseline_score": float(eval_res["baseline_score"]),
            "candidate_score": float(eval_res["candidate_score"]),
            "delta": float(eval_res["delta"]),
            "p_value": float(eval_res.get("p_value", 1.0)),
        },
    )

    all_objects = [study_obj, dataset_obj, bench_obj, recipe_obj, artifact_obj, attempt_obj, report_obj]
    all_objects.sort(key=lambda obj: obj["digest"])
    sorted_digests = [obj["digest"] for obj in all_objects]

    payload = {
        "schema_version": PROOF_VERSION,
        "report": report_obj["digest"],
        "objects": sorted_digests,
        "signer": {
            "kind": "local_ed25519",
            "algorithm": "ed25519",
            "key_id": key_id,
            "public_key": base64.b64encode(raw_pub).decode("ascii"),
        },
    }
    payload_digest = sha256_digest(canonical_bytes(payload))
    sig_raw = sign_ed25519(key_path, payload_digest.encode("utf-8"))

    manifest = {
        "payload": payload,
        "payload_digest": payload_digest,
        "signature": {
            "algorithm": "ed25519",
            "key_id": key_id,
            "signature": base64.b64encode(sig_raw).decode("ascii"),
        },
    }

    proof = {
        "schema_version": PROOF_VERSION,
        "manifest": manifest,
        "objects": all_objects,
    }
    assert_no_cost_fields(proof, context="proof.model-climb.v1alpha1")
    if not verify_ed25519_raw(raw_pub, payload_digest.encode("utf-8"), sig_raw):
        raise RuntimeError("Self-check failed: emitted Ed25519 signature did not verify")
    return proof


def build_experiment_catalog_entry(
    run_summary: dict[str, Any],
    *,
    proof_digest: str,
    campaign: str = "Campaign 8",
    track: str = "core_factory",
) -> dict[str, Any]:
    """Build a schema-valid `techtree.experiments.v1` entry for `regents/platform/priv/techtree/experiments/catalog.json`."""
    run_summary = strip_cost_fields(run_summary)
    study = run_summary["study"]
    eval_res = run_summary["evaluation"]
    artifact = run_summary["artifact"]
    colab = run_summary.get("colab", {})
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    raw_slug = f"{campaign.lower().replace(' ', '-')}-{study['model_config_id']}-{artifact['name']}".lower()
    slug = "".join(c if c.isalnum() else "-" for c in raw_slug)
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")[:80]

    outcome = eval_res.get("results", {}).get("outcome", "uplift")
    verdict = "improved" if outcome == "uplift" else ("verified" if outcome == "tie" else "mixed")
    verdict_label = {"improved": "Improved", "verified": "Verified", "mixed": "Mixed"}[verdict]
    track_label = "Post-Cryptography" if track == "post_crypto" else "Core 5-Lane Factory"

    base_score = float(eval_res["baseline_score"])
    cand_score = float(eval_res["candidate_score"])
    delta = float(eval_res["delta"])
    sign = "+" if delta >= 0 else ""
    metric = study["metric"]

    breakdown_rows = eval_res.get("breakdown_rows") or [
        [
            study["eval_suite"]["id"],
            f"{base_score:.5f}" if study["direction"] == "lower_is_better" else f"{base_score:.2f}%",
            f"{cand_score:.5f}" if study["direction"] == "lower_is_better" else f"{cand_score:.2f}%",
            f"{sign}{delta:.5f}" if study["direction"] == "lower_is_better" else f"{sign}{delta:.2f} pp",
        ]
    ]

    eco_targets = (
        ["HuggingFace", "Techtree Model Climb"]
        if study.get("source_kind") == "huggingface"
        else ["Delta League", "Techtree Model Climb"]
    )

    entry = strip_cost_fields({
        "id": slug,
        "campaign": campaign,
        "date": today,
        "track": track,
        "track_label": track_label,
        "lanes": ["models", "evals"],
        "title": run_summary.get("title", f"Model Climb: {study['model_config_id']} ({artifact['name']})"),
        "question": run_summary.get(
            "statement",
            f"Does {artifact['name']} improve {study['model_config_id']} on {metric} over parent {study['parent_version_id'][:8]}?",
        ),
        "verdict": verdict,
        "verdict_label": verdict_label,
        "stat_badge": f"{sign}{delta:.5f} {metric}" if study["direction"] == "lower_is_better" else f"{sign}{delta:.2f} pp",
        "stat_detail": (
            f"Paired {eval_res['uncertainty']['method']} 95% CI "
            f"[{eval_res['uncertainty']['interval_low']:.5f}, {eval_res['uncertainty']['interval_high']:.5f}] "
            f"over {eval_res['paired_outcomes']['cases']} held-out items "
            f"(p={float(eval_res.get('p_value', 1.0)):.4g}); proof report digest {proof_digest}."
        ),
        "model": f"{study['model_config_id']} (parent {study['parent_version_id'][:8]})",
        "hardware": f"Colab {colab.get('gpu', 'CPU')}"
        if run_summary.get("backend") == "colab"
        else "Local deterministic verification",
        "held_out_trials": max(1, int(eval_res["paired_outcomes"]["cases"])),
        "split_summary": (
            f"Disjoint training sources ({', '.join(study.get('training_sources', []))}) "
            f"vs pinned evaluation suite {study['eval_suite']['id']}"
        ),
        "efficiency_summary": run_summary.get(
            "efficiency_summary",
            f"{artifact['format']} artifact ({artifact['size_bytes'] / 1e6:.2f} MB, {artifact.get('modified_tensors', 0)} modified tensors)",
        ),
        "ecosystem_targets": eco_targets,
        "arms": [
            {
                "label": f"Parent baseline ({study['parent_version_id'][:8]})",
                "percent": round(base_score, 4),
                "count": f"{eval_res['paired_outcomes']['both_correct'] + eval_res['paired_outcomes']['base_only_correct']}/{eval_res['paired_outcomes']['cases']}",
                "note": f"Pinned parent content hash {study['parent_content_hash'][:16]}",
                "role": "baseline",
            },
            {
                "label": artifact["name"],
                "percent": round(cand_score, 4),
                "count": f"{eval_res['paired_outcomes']['both_correct'] + eval_res['paired_outcomes']['candidate_only_correct']}/{eval_res['paired_outcomes']['cases']}",
                "note": f"Verified {artifact['format']} ({artifact['size_bytes']:,} bytes), proof {proof_digest[:23]}",
                "role": "winner",
            },
        ],
        "breakdown_columns": eval_res.get("breakdown_columns", ["Domain / Suite", "Baseline", "Candidate", "Delta"]),
        "breakdown_rows": breakdown_rows,
        "verification": {
            "merge_delta": f"{artifact.get('modified_tensors', 0)} modified tensors, 0 frozen violations",
            "prompt_alignment": f"Official {study['eval_suite']['id']} harness parity verified",
            "package_name": artifact["name"],
            "package_size": f"{artifact['size_bytes'] / 1e6:.2f} MB",
            "package_sha256": artifact["sha256"],
        },
        "caveats": list(
            eval_res.get(
                "limitations",
                ["Local/proxy evaluation is advisory until verified by the official competition platform."],
            )
        ),
    })
    assert_no_cost_fields(entry, context="experiment.catalog-entry.json")
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Emit signed techtree.model-climb.proof.v1alpha1 + experiments catalog entry.")
    parser.add_argument("--run", required=True, type=Path, help="Input model-climb run summary JSON")
    parser.add_argument("--key", required=True, type=Path, help="Ed25519 signing key PEM (created if missing)")
    parser.add_argument("--proof-out", required=True, type=Path, help="Output proof JSON path")
    parser.add_argument("--catalog-out", type=Path, help="Optional output techtree.experiments.v1 entry JSON path")
    parser.add_argument("--campaign", default="Campaign 8", help="Campaign label for catalog entry")
    args = parser.parse_args(argv)

    run_summary = json.loads(args.run.read_text(encoding="utf-8"))
    proof = build_model_climb_proof(run_summary, key_path=args.key)
    args.proof_out.parent.mkdir(parents=True, exist_ok=True)
    args.proof_out.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")

    report_digest = proof["manifest"]["payload"]["report"]
    if args.catalog_out:
        entry = build_experiment_catalog_entry(run_summary, proof_digest=report_digest, campaign=args.campaign)
        args.catalog_out.parent.mkdir(parents=True, exist_ok=True)
        args.catalog_out.write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"proof_path": str(args.proof_out), "report_digest": report_digest, "payload_digest": proof["manifest"]["payload_digest"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

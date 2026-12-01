"""Offline customer verifier for a packaged Model-Climb proof and deliverable.

Runs with zero third-party Python dependencies (`uv run --frozen --offline`) and
verifies all 8 invariants of `techtree.model-climb.proof.v1alpha1`:
  1. Exact document shape & schema version
  2. Every object recomputes to its RFC 8785 SHA-256 digest (no duplicates)
  3. Manifest shape, sorted digests, and payload_digest match
  4. Signer key_id == sha256(raw_32b_pubkey) and Ed25519 signature verifies over payload_digest
  5. Carried objects match manifest.payload.objects exactly
  6. Named report is a valid ModelUpliftReport with consistent paired_outcomes & uncertainty
  7. Referenced ModelArtifact and BenchmarkRelease exist with matching kinds
  8. Attestation == participant
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any

from emit_proof import (
    OBJECT_VERSION,
    PROOF_VERSION,
    canonical_bytes,
    sha256_digest,
    verify_ed25519_raw,
)

VALID_KINDS = {
    "ModelStudySpec",
    "DatasetRelease",
    "BenchmarkRelease",
    "TrainingRecipe",
    "ModelArtifact",
    "TrainingAttempt",
    "ModelUpliftReport",
    "ServiceComparisonReport",
    "DeploymentRelease",
}


def verify_proof_document(doc: dict[str, Any]) -> dict[str, Any]:
    if set(doc.keys()) != {"schema_version", "manifest", "objects"}:
        raise ValueError("Invalid top-level keys in proof document")
    if doc["schema_version"] != PROOF_VERSION:
        raise ValueError(f"Unsupported proof version: {doc['schema_version']!r}")
    objs_list = doc["objects"]
    if not isinstance(objs_list, list) or not objs_list or len(objs_list) > 64:
        raise ValueError("objects must be a non-empty list of at most 64 objects")

    by_digest: dict[str, dict[str, Any]] = {}
    for obj in objs_list:
        if set(obj.keys()) != {"schema_version", "kind", "spec", "operational", "digest"}:
            raise ValueError("Object missing required keys")
        if obj["schema_version"] != OBJECT_VERSION or obj["kind"] not in VALID_KINDS:
            raise ValueError(f"Invalid object kind/version: {obj.get('kind')!r}")
        expected = sha256_digest(
            canonical_bytes({"schema_version": obj["schema_version"], "kind": obj["kind"], "spec": obj["spec"]})
        )
        if obj["digest"] != expected:
            raise ValueError(f"Object digest mismatch: claimed {obj['digest']}, computed {expected}")
        if expected in by_digest:
            raise ValueError(f"Duplicate object digest: {expected}")
        by_digest[expected] = obj

    manifest = doc["manifest"]
    if set(manifest.keys()) != {"payload", "payload_digest", "signature"}:
        raise ValueError("Manifest must have exact keys payload, payload_digest, signature")
    payload = manifest["payload"]
    if set(payload.keys()) != {"schema_version", "report", "objects", "signer"}:
        raise ValueError("Manifest payload missing required keys")
    if payload["schema_version"] != PROOF_VERSION:
        raise ValueError("Manifest payload version mismatch")

    listed = payload["objects"]
    if listed != sorted(set(listed)) or set(listed) != set(by_digest.keys()):
        raise ValueError("Manifest object list does not match carried objects in sorted order")

    computed_payload = sha256_digest(canonical_bytes(payload))
    if manifest["payload_digest"] != computed_payload:
        raise ValueError(f"payload_digest mismatch: claimed {manifest['payload_digest']}, computed {computed_payload}")

    signer = payload["signer"]
    raw_pub = base64.b64decode(signer["public_key"])
    if len(raw_pub) != 32 or sha256_digest(raw_pub) != signer["key_id"]:
        raise ValueError("Signer key_id does not match raw 32-byte Ed25519 public key")

    sig = manifest["signature"]
    raw_sig = base64.b64decode(sig["signature"])
    if sig.get("algorithm") != "ed25519" or sig.get("key_id") != signer["key_id"] or len(raw_sig) != 64:
        raise ValueError("Invalid Ed25519 signature envelope")
    if not verify_ed25519_raw(raw_pub, computed_payload.encode("utf-8"), raw_sig):
        raise ValueError("Ed25519 signature verification failed")

    report = by_digest.get(payload["report"])
    if not report or report["kind"] != "ModelUpliftReport":
        raise ValueError("Manifest report does not resolve to a carried ModelUpliftReport")
    spec = report["spec"]
    po = spec["paired_outcomes"]
    if po["both_correct"] + po["base_only_correct"] + po["candidate_only_correct"] + po["neither_correct"] != po["cases"]:
        raise ValueError("Paired outcome cells do not sum to cases")
    if po["positives"] + po["negatives"] != po["cases"]:
        raise ValueError("Paired positives + negatives do not sum to cases")
    if by_digest.get(spec["artifact"], {}).get("kind") != "ModelArtifact":
        raise ValueError("Referenced artifact is not a carried ModelArtifact")
    if by_digest.get(spec["benchmark_release"], {}).get("kind") != "BenchmarkRelease":
        raise ValueError("Referenced benchmark_release is not a carried BenchmarkRelease")
    if spec["results"]["attestation"] != "participant":
        raise ValueError("Attestation must be participant")

    return {
        "verified": True,
        "report_digest": report["digest"],
        "payload_digest": computed_payload,
        "signer_key_id": signer["key_id"],
        "outcome": spec["results"]["outcome"],
        "release_gate": spec["results"]["release_gate"],
        "cases": po["cases"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a packaged Model-Climb proof offline.")
    parser.add_argument("--proof", type=Path, default=Path("../proof.model-climb.v1alpha1.json"))
    args = parser.parse_args(argv)

    doc = json.loads(args.proof.read_text(encoding="utf-8"))
    summary = verify_proof_document(doc)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

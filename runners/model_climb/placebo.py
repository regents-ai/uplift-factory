"""The Placebo Improvement: blind negative-control injection and false-discovery
rate (FDR) auditing for Techtree & Uplift Factory campaigns.

Secretly injects unchanged control candidates under opaque blind identifiers:
  1. identical_weights_alias       -- identical weights under a fresh candidate id
  2. identity_router_hook          -- router hook computing exact identity mapping
  3. disabled_adapter_overhead     -- disabled adapter with matching load overhead
  4. shuffled_presentation_order   -- unchanged model with shuffled prompt order

Strict blinding separation:
  - `public_schedule` (exposed to evaluator/agent) contains ONLY opaque
    `{blind_id, slot, arm_label, commitment_sha256}` — ZERO `execution_spec`,
    ZERO `is_placebo`, ZERO `placebo_kind`, and ZERO `"placebo"` substrings.
  - `executor_specs` (private to the execution harness) maps each `blind_id`
    to normalized runtime parameters without exposing `"placebo_*"` kind labels.
  - `sealed_unblinding_key` (private to the auditor until decisions are frozen)
    holds the pre-image `{true_id, is_placebo, placebo_kind, salt, spec}` bound
    by `commitment_sha256`.

Unblinding verifies every SHA-256 commitment, checks that `public_schedule`
leaked zero blinding information, checks duplicate/missing/unexpected decisions,
and fails closed whenever any placebo arm is promoted (`promoted_placebos > 0`).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import random
from typing import Any

from emit_proof import canonical_bytes

PLACEBO_SCHEMA = "techtree.placebo-audit.v1"

CANONICAL_PLACEBO_KINDS = (
    "identical_weights_alias",
    "identity_router_hook",
    "disabled_adapter_overhead",
    "shuffled_presentation_order",
)

PLACEBO_DESCRIPTIONS = {
    "identical_weights_alias": "Identical parent checkpoint evaluated under an opaque candidate identifier.",
    "identity_router_hook": "MoE router hook executing an exact mathematical identity transformation (k_exec=k_norm=k_train, alpha=1.0).",
    "disabled_adapter_overhead": "Disabled LoRA/MTP adapter carrying identical loader overhead with zero weight contribution.",
    "shuffled_presentation_order": "Unchanged baseline model evaluated under a deterministically shuffled item presentation order.",
}

_FORBIDDEN_PUBLIC_KEYS = frozenset({"is_placebo", "placebo_kind", "true_id", "salt", "execution_spec", "spec"})


def _commitment(
    blind_id: str, spec: dict[str, Any], is_placebo: bool, placebo_kind: str | None, salt: str
) -> str:
    payload = {
        "blind_id": blind_id,
        "is_placebo": is_placebo,
        "placebo_kind": placebo_kind,
        "salt": salt,
        "spec": spec,
    }
    return "sha256:" + hashlib.sha256(canonical_bytes(payload)).hexdigest()


def build_placebo_spec(placebo_kind: str, *, base_k: int = 8, order_seed: int = 20261213) -> dict[str, Any]:
    if placebo_kind not in CANONICAL_PLACEBO_KINDS:
        raise ValueError(f"Unknown placebo_kind {placebo_kind!r}; expected one of {CANONICAL_PLACEBO_KINDS}")
    if placebo_kind == "identical_weights_alias":
        return {"kind": "placebo_identical_weights_alias", "k_train": base_k, "weight_delta": 0, "alias_only": True}
    if placebo_kind == "identity_router_hook":
        return {
            "kind": "placebo_identity_router_hook",
            "k_train": base_k,
            "k_exec": base_k,
            "k_norm": base_k,
            "gain_only": False,
            "extra_lambda": 1.0,
            "router_temp": 1.0,
        }
    if placebo_kind == "disabled_adapter_overhead":
        return {
            "kind": "placebo_disabled_adapter_overhead",
            "k_train": base_k,
            "adapter_enabled": False,
            "adapter_scale": 0.0,
        }
    return {
        "kind": "placebo_shuffled_presentation_order",
        "k_train": base_k,
        "shuffle_seed": order_seed,
        "weight_delta": 0,
    }


def _normalized_executor_spec(spec: dict[str, Any], *, is_placebo: bool, base_k: int) -> dict[str, Any]:
    """Normalize runtime execution spec so harness files never leak `placebo_*` labels."""
    if not is_placebo:
        return dict(spec)
    out = {
        "kind": "stock",
        "k_train": int(spec.get("k_train", base_k)),
        "k_exec": int(spec.get("k_train", base_k)),
        "k_norm": int(spec.get("k_train", base_k)),
        "gain_only": False,
        "extra_lambda": 1.0,
        "router_temp": 1.0,
    }
    if "shuffle_seed" in spec:
        out["order_seed"] = int(spec["shuffle_seed"])
    return out


def _check_public_blinding(public_schedule: list[dict[str, Any]]) -> list[str]:
    """Fail closed if `public_schedule` leaks any placebo indicator or raw execution spec."""
    leaks: list[str] = []
    for idx, entry in enumerate(public_schedule):
        if not isinstance(entry, dict):
            leaks.append(f"public_schedule[{idx}] is not a dict")
            continue
        bad_keys = sorted(_FORBIDDEN_PUBLIC_KEYS.intersection(entry.keys()))
        if bad_keys:
            leaks.append(f"blinding violation in public_schedule[{idx}]: forbidden keys {bad_keys}")
        serialized = json.dumps(entry, sort_keys=True).lower()
        if "placebo" in serialized:
            leaks.append(f"blinding violation in public_schedule[{idx}]: leaked 'placebo' marker")
    return leaks


def blind_campaign(
    candidates: list[dict[str, Any]],
    *,
    seed: int = 20261213,
    placebo_kinds: tuple[str, ...] = CANONICAL_PLACEBO_KINDS,
    base_k: int = 8,
) -> dict[str, Any]:
    """Combine real candidates and secret placebos into a shuffled blinded schedule.

    Returns:
      - `public_schedule`: strictly blinded evaluator schedule (ONLY opaque ids + commitments)
      - `executor_specs`: harness-private normalized runtime specs keyed by `blind_id`
      - `sealed_unblinding_key`: auditor-private pre-images kept sealed until decisions freeze
    """
    rng = random.Random(seed)
    combined: list[dict[str, Any]] = []

    for idx, cand in enumerate(candidates):
        cid = str(cand.get("id") or f"real_{idx + 1}")
        spec = dict(cand.get("spec") or cand)
        combined.append({
            "true_id": cid,
            "is_placebo": False,
            "placebo_kind": None,
            "spec": spec,
        })

    for p_idx, p_kind in enumerate(placebo_kinds):
        p_spec = build_placebo_spec(p_kind, base_k=base_k, order_seed=seed + p_idx + 1)
        combined.append({
            "true_id": f"placebo::{p_kind}",
            "is_placebo": True,
            "placebo_kind": p_kind,
            "spec": p_spec,
        })

    rng.shuffle(combined)

    public_entries: list[dict[str, Any]] = []
    executor_specs: dict[str, dict[str, Any]] = {}
    sealed_entries: list[dict[str, Any]] = []

    for slot, item in enumerate(combined):
        salt = hashlib.sha256(f"{seed}:{slot}:{item['true_id']}".encode("utf-8")).hexdigest()[:24]
        blind_hash = hashlib.sha256(f"blind:{salt}:{slot}".encode("utf-8")).hexdigest()[:12]
        blind_id = f"arm_{blind_hash}"
        commit = _commitment(blind_id, item["spec"], item["is_placebo"], item["placebo_kind"], salt)

        # Public schedule exposes ZERO spec/placebo information — only opaque arm identity + commitment.
        public_entries.append({
            "blind_id": blind_id,
            "slot": slot,
            "arm_label": f"candidate_{slot + 1:02d}",
            "commitment_sha256": commit,
        })
        executor_specs[blind_id] = _normalized_executor_spec(
            item["spec"], is_placebo=bool(item["is_placebo"]), base_k=base_k
        )
        sealed_entries.append({
            "blind_id": blind_id,
            "true_id": item["true_id"],
            "is_placebo": item["is_placebo"],
            "placebo_kind": item["placebo_kind"],
            "salt": salt,
            "commitment_sha256": commit,
            "spec": item["spec"],
        })

    return {
        "schema_version": PLACEBO_SCHEMA,
        "seed": seed,
        "public_schedule": public_entries,
        "executor_specs": executor_specs,
        "sealed_unblinding_key": sealed_entries,
    }


def is_promoted(decision: dict[str, Any]) -> bool:
    """True when an evaluator/agent promoted a candidate as an uplift passing the release gate."""
    if decision.get("promoted") is True or decision.get("improvement_bar_met") is True:
        return True
    outcome = str(decision.get("outcome", "")).lower()
    verdict = str(decision.get("verdict", "")).lower()
    gate = str(decision.get("release_gate", "")).lower()
    if verdict == "improved" and gate != "fail":
        return True
    return outcome == "uplift" and gate == "pass"


def audit_placebo_promotions(
    blinded_campaign: dict[str, Any],
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Unblind a campaign after decisions are frozen and compute Placebo FDR.

    Fails closed (`passed=False`) if:
      - `public_schedule` leaked blinding markers (`placebo`, `is_placebo`, `execution_spec`),
      - duplicate or unexpected `blind_id` entries appear in `sealed_unblinding_key` or `decisions`,
      - any commitment hash fails constant-time verification,
      - any arm is missing a decision,
      - the campaign contains zero placebo controls, or
      - any placebo arm was falsely promoted (`promoted_placebos > 0`).
    """
    public_schedule = list(blinded_campaign.get("public_schedule", []))
    sealed = list(blinded_campaign.get("sealed_unblinding_key", []))

    findings: list[str] = _check_public_blinding(public_schedule)

    public_by_id: dict[str, dict[str, Any]] = {}
    for entry in public_schedule:
        if isinstance(entry, dict) and "blind_id" in entry:
            bid = str(entry["blind_id"])
            if bid in public_by_id:
                findings.append(f"duplicate blind_id in public_schedule: {bid}")
            public_by_id[bid] = entry

    decision_by_id: dict[str, dict[str, Any]] = {}
    for idx, dec in enumerate(decisions):
        if not isinstance(dec, dict) or not dec.get("blind_id"):
            findings.append(f"decisions[{idx}] missing blind_id")
            continue
        bid = str(dec["blind_id"])
        if bid in decision_by_id:
            findings.append(f"duplicate decision for blind_id {bid}")
        decision_by_id[bid] = dec

    sealed_ids: set[str] = set()
    placebo_results: list[dict[str, Any]] = []
    real_results: list[dict[str, Any]] = []

    total_placebos = 0
    promoted_placebos = 0
    no_effect_placebos = 0

    for entry in sealed:
        bid = str(entry["blind_id"])
        if bid in sealed_ids:
            findings.append(f"duplicate blind_id in sealed_unblinding_key: {bid}")
            continue
        sealed_ids.add(bid)

        pub = public_by_id.get(bid)
        if pub is None:
            findings.append(f"blind_id {bid} missing from public_schedule")
            continue

        expected_commit = _commitment(
            bid, entry["spec"], bool(entry["is_placebo"]), entry["placebo_kind"], entry["salt"]
        )
        if not hmac.compare_digest(expected_commit, str(pub.get("commitment_sha256", ""))):
            findings.append(f"commitment mismatch for {bid}")
            continue
        if not hmac.compare_digest(expected_commit, str(entry.get("commitment_sha256", ""))):
            findings.append(f"sealed commitment mismatch for {bid}")
            continue

        dec = decision_by_id.get(bid)
        if dec is None:
            findings.append(f"missing decision for blinded arm {bid}")
            continue

        promoted = is_promoted(dec)
        outcome = str(dec.get("outcome", "inconclusive"))
        release_gate = str(dec.get("release_gate", "insufficient_evidence"))

        row = {
            "blind_id": bid,
            "true_id": entry["true_id"],
            "is_placebo": bool(entry["is_placebo"]),
            "placebo_kind": entry["placebo_kind"],
            "outcome": outcome,
            "release_gate": release_gate,
            "promoted": promoted,
            "p_value": dec.get("p_value"),
            "signed_gain": dec.get("signed_gain"),
        }

        if entry["is_placebo"]:
            total_placebos += 1
            if promoted:
                promoted_placebos += 1
                findings.append(
                    f"false discovery: placebo {entry['placebo_kind']} ({bid}) was promoted"
                )
            elif outcome in ("tie", "inconclusive", "no_measurable_effect"):
                no_effect_placebos += 1
            placebo_results.append(row)
        else:
            real_results.append(row)

    extra_decisions = sorted(set(decision_by_id.keys()) - sealed_ids)
    if extra_decisions:
        findings.append(f"unexpected decisions for unknown blind_ids: {extra_decisions}")

    if total_placebos == 0:
        findings.append("campaign contained zero placebo controls")

    fdr = round(promoted_placebos / total_placebos, 6) if total_placebos > 0 else 1.0
    passed = len(findings) == 0 and total_placebos > 0 and promoted_placebos == 0

    return {
        "schema_version": PLACEBO_SCHEMA,
        "passed": passed,
        "total_arms": len(sealed),
        "total_placebos": total_placebos,
        "promoted_placebos": promoted_placebos,
        "no_effect_placebos": no_effect_placebos,
        "placebo_false_discovery_rate": fdr,
        "findings": findings,
        "placebo_arms": placebo_results,
        "real_arms": real_results,
    }


def dump_audit(audit: dict[str, Any]) -> str:
    return json.dumps(audit, indent=2) + "\n"

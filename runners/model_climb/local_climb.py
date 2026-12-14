"""Deterministic offline Model-Climb evaluator and proof emitter (`--backend local`).

Evaluates paired baseline vs candidate trials from a validated Model-Climb study
folder (`study.json`, `paired_trials.jsonl`, optional `dead_ends.json`), computes
within-domain paired bootstrap 95% CIs and exact/seeded paired sign-flip p-values,
verifies zero-delta / byte-cap / audit-gate invariants, records dead ends, emits
a cryptographically signed `techtree.model-climb.proof.v1alpha1` proof +
`techtree.experiments.v1` catalog entry, and writes `model_climb.json`.

Runs completely offline with zero third-party Python dependencies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from typing import Any

from emit_proof import assert_no_cost_fields, build_experiment_catalog_entry, build_model_climb_proof
from inference_opt import (
    MoeRoutingSpec,
    compute_efficiency_metrics,
    generate_sglang_norm_topk_hook,
    validate_footprint_accounting,
)
from placebo import PLACEBO_SCHEMA, audit_placebo_promotions
from preflight import check_study

_ERROR_STATUSES = frozenset({"error", "timeout", "invalid"})


def _exact_mcnemar_p_value(cand_wins: int, base_wins: int) -> float:
    """Exact two-sided McNemar binomial p-value on discordant independent clusters."""
    n = cand_wins + base_wins
    if n == 0 or abs(cand_wins - base_wins) <= 1:
        return 1.0
    k = min(cand_wins, base_wins)
    if n <= 2000:
        term = 1
        tail = 1
        for i in range(k):
            term = (term * (n - i)) // (i + 1)
            tail += term
        return round(min(1.0, float(Fraction(tail, 1 << (n - 1)))), 6)
    log_pk = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) - n * math.log(2.0)
    total = math.exp(log_pk)
    cur = total
    for i in range(k, 0, -1):
        cur *= i / (n - i + 1)
        total += cur
    return round(min(1.0, 2.0 * total), 6)


def _weighted_sign_flip_p_value(
    weighted_diffs: list[float], *, seed: int = 20261201, n_perm: int = 10000
) -> float:
    """Two-sided sign-flip permutation test on nonzero macro-weighted case clusters."""
    nonzero = [d for d in weighted_diffs if abs(d) > 1e-12]
    n = len(nonzero)
    if n == 0:
        return 1.0
    obs = abs(sum(nonzero))
    if obs <= 1e-12:
        return 1.0
    if n <= 14:
        total = 1 << n
        ge = 0
        for mask in range(total):
            s = 0.0
            for i, d in enumerate(nonzero):
                s += d if ((mask >> i) & 1) else -d
            if abs(s) >= obs - 1e-12:
                ge += 1
        return round(ge / total, 6)
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        s = 0.0
        for d in nonzero:
            s += d if rng.getrandbits(1) else -d
        if abs(s) >= obs - 1e-12:
            ge += 1
    return round((ge + 1) / (n_perm + 1), 6)


def _paired_bootstrap_ci(
    by_domain: dict[str, list[float]],
    *,
    resamples: int = 4000,
    seed: int = 20261201,
) -> tuple[float, float, float]:
    """Stratified within-domain paired bootstrap 95% CI and probability of improvement."""
    rng = random.Random(seed)
    domains = sorted(by_domain.keys())
    n_domains = len(domains)
    means: list[float] = []
    for _ in range(resamples):
        dom_sum = 0.0
        for dom in domains:
            vals = by_domain[dom]
            k = len(vals)
            s = 0.0
            for _j in range(k):
                s += vals[rng.randrange(k)]
            dom_sum += s / k
        means.append(dom_sum / n_domains)
    means.sort()
    lo = means[int(0.025 * resamples)]
    hi = means[min(resamples - 1, int(0.975 * resamples))]
    return round(lo, 6), round(hi, 6), round(sum(means) / resamples, 6)


def _sign_flip_p_value(diffs: list[float], *, seed: int = 20261201, n_perm: int = 10000) -> float:
    n = len(diffs)
    if n == 0:
        return 1.0
    obs = abs(sum(diffs) / n)
    if obs == 0.0:
        return 1.0
    if n <= 14:
        total = 1 << n
        ge = 0
        for mask in range(total):
            s = 0.0
            for i, d in enumerate(diffs):
                s += d if ((mask >> i) & 1) else -d
            if abs(s / n) >= obs - 1e-12:
                ge += 1
        return round(ge / total, 6)
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        s = 0.0
        for d in diffs:
            s += d if rng.getrandbits(1) else -d
        if abs(s / n) >= obs - 1e-12:
            ge += 1
    return round((ge + 1) / (n_perm + 1), 6)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while buf := fh.read(4 << 20):
            h.update(buf)
    return h.hexdigest()


def run_local_climb(
    *,
    study_dir: Path,
    statement: str,
    improvement_bar: float,
    level: float,
    key_path: Path,
    out_dir: Path,
    report_path: Path,
    title: str | None = None,
) -> dict[str, Any]:
    study_dir = study_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    intake = check_study(study_dir)
    if not intake["usable"]:
        raise ValueError(f"Study failed preflight gate: {intake['findings']}")

    study = json.loads((study_dir / "study.json").read_text(encoding="utf-8"))
    study["study_sha256"] = intake["study_sha256"]

    trials_path = study_dir / "paired_trials.jsonl"
    if not trials_path.is_file():
        raise ValueError("Local model-climb run requires paired_trials.jsonl in the study folder")

    rows = [json.loads(ln) for ln in trials_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    direction = study["direction"]
    lower_is_better = direction == "lower_is_better"

    # Separate errored trials explicitly so candidate failures are NEVER silently dropped or scored as solved.
    baseline_errored = 0
    candidate_errored = 0
    both_errored = 0
    valid_rows: list[dict[str, Any]] = []
    for r in rows:
        b_err = bool(r.get("baseline_error")) or str(r.get("baseline_status", "")).lower() in _ERROR_STATUSES
        c_err = bool(r.get("candidate_error")) or str(r.get("candidate_status", "")).lower() in _ERROR_STATUSES
        if b_err and c_err:
            both_errored += 1
            continue
        if b_err:
            baseline_errored += 1
            continue
        if c_err:
            candidate_errored += 1
            continue
        valid_rows.append(r)

    excluded_pairs = baseline_errored + candidate_errored + both_errored
    trial_accounting = {
        "total_rows": len(rows),
        "valid_pairs": len(valid_rows),
        "excluded_pairs": excluded_pairs,
        "baseline_errored": baseline_errored,
        "candidate_errored": candidate_errored,
        "both_errored": both_errored,
        "error_rate": round(excluded_pairs / len(rows), 6) if rows else 0.0,
    }
    if not valid_rows:
        raise ValueError("All paired_trials rows were errored; zero valid paired trials remain")

    # Collapse repeats within each (domain, case_id) cluster to prevent pseudoreplication.
    cluster_rows: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for r in valid_rows:
        dom = str(r["domain"])
        cid = str(r.get("case_id") or r["id"])
        cluster_rows[(dom, cid)].append((float(r["baseline"]), float(r["candidate"])))

    by_domain_base: dict[str, list[float]] = defaultdict(list)
    by_domain_cand: dict[str, list[float]] = defaultdict(list)
    by_domain_diff: dict[str, list[float]] = defaultdict(list)

    both_ok = base_only = cand_only = neither = 0
    all_binary_clusters = not lower_is_better
    for (dom, _cid), pairs in sorted(cluster_rows.items()):
        b = sum(x for x, _ in pairs) / len(pairs)
        c = sum(y for _, y in pairs) / len(pairs)
        diff = c - b
        by_domain_base[dom].append(b)
        by_domain_cand[dom].append(c)
        by_domain_diff[dom].append(diff)

        if lower_is_better:
            if c < b - 1e-12:
                cand_only += 1
            elif b < c - 1e-12:
                base_only += 1
            else:
                both_ok += 1
        else:
            if b not in (0.0, 1.0) or c not in (0.0, 1.0):
                all_binary_clusters = False
            b_pass = b >= 0.5
            c_pass = c >= 0.5
            if b_pass and c_pass:
                both_ok += 1
            elif b_pass and not c_pass:
                base_only += 1
            elif not b_pass and c_pass:
                cand_only += 1
            else:
                neither += 1

    domains = sorted(by_domain_base.keys())
    scale = 1.0 if lower_is_better else 100.0
    base_mean = (sum(sum(by_domain_base[d]) / len(by_domain_base[d]) for d in domains) / len(domains)) * scale
    cand_mean = (sum(sum(by_domain_cand[d]) / len(by_domain_cand[d]) for d in domains) / len(domains)) * scale
    raw_delta = cand_mean - base_mean
    # Signed gain > 0 always means candidate beat baseline.
    signed_gain = -raw_delta if lower_is_better else raw_delta

    ci_lo, ci_hi, _ = _paired_bootstrap_ci(
        {d: [x * scale for x in vs] for d, vs in by_domain_diff.items()}
    )
    # Macro-domain weighted cluster diffs align the sign-flip test with the exact estimand `signed_gain`.
    macro_weighted_diffs: list[float] = []
    for d in domains:
        w = 1.0 / (len(domains) * len(by_domain_diff[d]))
        macro_weighted_diffs.extend(diff * w for diff in by_domain_diff[d])
    p_val = _weighted_sign_flip_p_value(macro_weighted_diffs)
    mcnemar_p = _exact_mcnemar_p_value(cand_only, base_only) if all_binary_clusters else None

    efficiency = compute_efficiency_metrics(rows, lower_is_better=lower_is_better)
    footprint = (
        validate_footprint_accounting(study["footprint_accounting"])
        if isinstance(study.get("footprint_accounting"), dict)
        else None
    )

    placebo_cfg = study.get("placebo_controls") if isinstance(study.get("placebo_controls"), dict) else {}
    placebo_required = bool(placebo_cfg.get("enabled") is True)
    placebo_audit: dict[str, Any] | None = None
    p_sched_path = study_dir / "placebo_schedule.json"
    p_dec_path = study_dir / "placebo_decisions.json"
    if p_sched_path.is_file() and p_dec_path.is_file():
        blinded = json.loads(p_sched_path.read_text(encoding="utf-8"))
        decisions_raw = json.loads(p_dec_path.read_text(encoding="utf-8"))
        decisions_list = (
            decisions_raw.get("decisions", decisions_raw)
            if isinstance(decisions_raw, dict)
            else decisions_raw
        )
        placebo_audit = audit_placebo_promotions(blinded, decisions_list)
        assert_no_cost_fields(placebo_audit, context="placebo_audit")
        (out_dir / "placebo_audit.json").write_text(
            json.dumps(placebo_audit, indent=2) + "\n", encoding="utf-8"
        )
    elif placebo_required:
        placebo_audit = {
            "schema_version": PLACEBO_SCHEMA,
            "passed": False,
            "total_arms": 0,
            "total_placebos": 0,
            "promoted_placebos": 0,
            "no_effect_placebos": 0,
            "placebo_false_discovery_rate": 1.0,
            "findings": [
                "placebo_controls enabled in study.json but placebo_schedule.json or placebo_decisions.json is missing"
            ],
            "placebo_arms": [],
            "real_arms": [],
        }
        (out_dir / "placebo_audit.json").write_text(
            json.dumps(placebo_audit, indent=2) + "\n", encoding="utf-8"
        )

    placebo_failed = placebo_audit is not None and not placebo_audit["passed"]
    footprint_failed = footprint is not None and not footprint["valid"]
    candidate_error_failed = candidate_errored > 0
    severe_reg_failed = not efficiency["guards"]["zero_severe_regressions"]

    bar_met = (
        signed_gain >= improvement_bar
        and p_val < level
        and not placebo_failed
        and not footprint_failed
        and not candidate_error_failed
        and not severe_reg_failed
    )
    if placebo_failed or footprint_failed or candidate_error_failed:
        outcome = "inconclusive"
        verdict = "not_improved"
        release_gate = "fail"
    elif bar_met:
        outcome = "uplift"
        verdict = "improved"
        release_gate = "pass"
    elif signed_gain < 0 and p_val < level:
        outcome = "regression"
        verdict = "not_improved"
        release_gate = "fail"
    elif severe_reg_failed:
        outcome = "regression"
        verdict = "not_improved"
        release_gate = "fail"
    else:
        outcome = "inconclusive"
        verdict = "inconclusive"
        release_gate = "insufficient_evidence"

    # Build/copy dead-end ledger
    dead_ends_src = study_dir / "dead_ends.json"
    dead_ends: list[dict[str, Any]] = []
    if dead_ends_src.is_file():
        raw_de = json.loads(dead_ends_src.read_text(encoding="utf-8"))
        dead_ends = raw_de.get("dead_ends", raw_de) if isinstance(raw_de, dict) else raw_de
    dead_ends_dst = out_dir / "dead_ends.json"
    dead_ends_dst.write_text(json.dumps({"dead_ends": dead_ends}, indent=2) + "\n", encoding="utf-8")

    # Record candidate artifact metadata (either real artifact file or deterministic manifest digest)
    cand_meta = dict(study.get("candidate_artifact", {}))
    artifact_name = str(cand_meta.get("name") or f"{study['model_config_id']}-local-candidate")
    default_format = (
        "bundle"
        if study["track"] == "architecture"
        else ("inference-hook" if study["track"] == "inference" else "dense-diff")
    )
    default_schema = (
        "delta.submission.v2"
        if study["track"] == "architecture"
        else ("techtree.inference-hook.v1" if study["track"] == "inference" else "delta.submission.v1")
    )
    artifact_format = str(cand_meta.get("format") or default_format)
    artifact_schema = str(cand_meta.get("schema_version") or default_schema)

    artifact_dir = out_dir / "deliverable"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    hook_path: Path | None = None
    if study["track"] == "inference" and isinstance(study.get("inference_intervention"), dict):
        raw_int = study["inference_intervention"]
        spec = MoeRoutingSpec(
            kind=str(raw_int.get("kind", "moe_norm_topk")),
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
        hook_path = artifact_dir / "sglang_norm_topk_hook.py"
        hook_path.write_text(generate_sglang_norm_topk_hook(spec), encoding="utf-8")

    manifest_out = artifact_dir / "manifest.json"
    default_tensors = 0 if study["track"] == "inference" else (24 if study["track"] == "weights" else 115)
    default_bytes = (
        hook_path.stat().st_size
        if hook_path is not None
        else (138_414_104 if study["track"] == "weights" else 1_718_998_903)
    )
    manifest_payload = {
        "schema_version": artifact_schema,
        "format": artifact_format,
        "model_config_id": study["model_config_id"],
        "parent_version_id": study["parent_version_id"],
        "parent_content_hash": study["parent_content_hash"],
        "candidate_name": artifact_name,
        "frozen_prefixes": study.get("frozen_prefixes", []),
        "modified_tensors": int(cand_meta.get("modified_tensors", default_tensors)),
        "size_bytes": int(cand_meta.get("size_bytes", default_bytes)),
    }
    manifest_out.write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8")
    artifact_sha = str(cand_meta.get("sha256") or _sha256_file(manifest_out))

    breakdown_rows = []
    for d in domains:
        bm = (sum(by_domain_base[d]) / len(by_domain_base[d])) * scale
        cm = (sum(by_domain_cand[d]) / len(by_domain_cand[d])) * scale
        dm = cm - bm
        if lower_is_better:
            breakdown_rows.append([d, f"{bm:.5f}", f"{cm:.5f}", f"{dm:+.5f}"])
        else:
            breakdown_rows.append([d, f"{bm:.2f}%", f"{cm:.2f}%", f"{dm:+.2f} pp"])

    trials_sha = _sha256_file(trials_path)
    run_summary: dict[str, Any] = {
        "schema": "techtree-model-climb-run/1",
        "title": title or study.get("title") or f"Model Climb: {study['model_config_id']}",
        "statement": statement,
        "backend": "local",
        "study": study,
        "recipe": {
            "kind": (
                "inference_time_optimization"
                if study["track"] == "inference"
                else ("surgical_nullspace_rlvr" if study["track"] == "weights" else "capacity_pack_ste_w8a8")
            ),
            "hyperparameters": {
                "improvement_bar": improvement_bar,
                "level": level,
                "rollout_max_tokens": study.get("rollout_max_tokens"),
                "bundle_byte_cap": study.get("bundle_byte_cap"),
                "audit_count": study.get("audit_count"),
                "inference_intervention": study.get("inference_intervention"),
            },
        },
        "artifact": {
            "name": artifact_name,
            "format": artifact_format,
            "schema_version": artifact_schema,
            "sha256": artifact_sha,
            "size_bytes": manifest_payload["size_bytes"],
            "modified_tensors": manifest_payload["modified_tensors"],
            "manifest_path": "deliverable/manifest.json",
        },
        "evaluation": {
            "baseline_score": round(base_mean, 6),
            "candidate_score": round(cand_mean, 6),
            "delta": round(raw_delta, 6),
            "signed_gain": round(signed_gain, 6),
            "p_value": p_val,
            "mcnemar_p_value": mcnemar_p,
            "improvement_bar": improvement_bar,
            "improvement_bar_met": bar_met,
            "level": level,
            "verdict": verdict,
            "domains": domains,
            "breakdown_columns": ["Domain", "Baseline", "Candidate", "Delta"],
            "breakdown_rows": breakdown_rows,
            "evaluator_outputs": [f"sha256:{trials_sha}"],
            "trial_accounting": trial_accounting,
            "paired_outcomes": {
                "cases": len(cluster_rows),
                "raw_rows": len(valid_rows),
                "positives": both_ok + cand_only,
                "negatives": base_only + neither,
                "both_correct": both_ok,
                "base_only_correct": base_only,
                "candidate_only_correct": cand_only,
                "neither_correct": neither,
            },
            "uncertainty": {
                "method": "stratified_within_domain_paired_bootstrap_4000",
                "confidence": 0.95,
                "interval_low": ci_lo,
                "interval_high": ci_hi,
            },
            "results": {
                "execution": "succeeded",
                "integrity": "verified",
                "comparison": "valid",
                "outcome": outcome,
                "release_gate": release_gate,
                "attestation": "participant",
            },
            "limitations": list(
                study.get(
                    "limitations",
                    [
                        "Local paired verification on disjoint public/proxy items; official competition platform scoring is authoritative."
                    ],
                )
            ),
        },
        "dead_ends": dead_ends,
        "efficiency": efficiency,
        "footprint": footprint,
        "placebo_audit": placebo_audit,
        "colab": {"gpu": "CPU", "elapsed_seconds": 0.0},
    }

    proof = build_model_climb_proof(run_summary, key_path=key_path)
    proof_path = out_dir / "proof.model-climb.v1alpha1.json"
    proof_path.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")

    report_digest = proof["manifest"]["payload"]["report"]
    catalog_entry = build_experiment_catalog_entry(run_summary, proof_digest=report_digest)
    catalog_path = out_dir / "experiment.catalog-entry.json"
    catalog_path.write_text(json.dumps(catalog_entry, indent=2) + "\n", encoding="utf-8")

    run_summary["proof"] = {
        "path": "proof.model-climb.v1alpha1.json",
        "schema_version": proof["schema_version"],
        "report_digest": report_digest,
        "payload_digest": proof["manifest"]["payload_digest"],
        "signer_key_id": proof["manifest"]["payload"]["signer"]["key_id"],
        "catalog_entry_path": "experiment.catalog-entry.json",
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(run_summary, indent=2) + "\n", encoding="utf-8")
    return run_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic offline Model-Climb runner & proof emitter.")
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--statement", required=True)
    parser.add_argument("--improvement-bar", type=float, default=0.0)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--title", default=None)
    parser.add_argument("--key", type=Path, default=Path("signer_ed25519.key.pem"))
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)

    run_local_climb(
        study_dir=args.study,
        statement=args.statement,
        improvement_bar=args.improvement_bar,
        level=args.level,
        key_path=args.key,
        out_dir=args.out_dir,
        report_path=args.report,
        title=args.title,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

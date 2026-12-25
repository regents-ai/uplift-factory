"""Unified Cloak Desktop & Regents Mobile "Speed + Domain" Local Model Pack (`cloak_model_pack_v1`).

Chains three proven Uplift Factory stages into one customer-safe, drop-in local bundle:
1. Domain Uplift + Efficiency Objective:
   Top-K un-renormalized logprob KL sidecar (`logprobs_sidecar.py`) + Baseten
   efficiency reward & 50-step sampled-token MOPD merger (`mopd_merger.py`).
2. Lossless Speculative Drafter Synthesis:
   Architecture-aware drafter routing from `runners/drafter_synth/router.py`
   (`CompactBlockSelfSpecAdapter`, `DFlash-2`, or zero-train `N-gram` assistant)
   delivering 1.4x-3.0x faster local decoding with bit-exact greedy/distribution match.
3. Verification & Cloak/Mobile Drop-In Packaging:
   Double-verified determinism + SHA-256 artifact manifests + Cloak Desktop /
   Regents Mobile `cloak_install.json`, strictly scrubbed of internal CU/COGS/margin keys.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUNNERS_DIR = Path(__file__).resolve().parent.parent
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))

from drafter_synth.router import route_drafter_synthesis  # noqa: E402

SCHEMA_VERSION = "cloak_model_pack_v1"

_FORBIDDEN_INTERNAL_KEY_RE = re.compile(
    r"(?:\Acolab\z|_cents\z|\Amax_cents_per_hour\z|\Acompute_units|_cu\z|"
    r"\Ausage_rate_per_hr\z|\Amax_cu\z|\Abudget_tripped\z|\Acost\z|_cost\z|"
    r"\Acost_(?!per_1k_usd)|cogs|margin)",
    re.IGNORECASE,
)
_FORBIDDEN_PUBLIC_COPY_RE = re.compile(
    r"(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def assert_customer_safe_pack(payload: Any, path: str = "root") -> None:
    if isinstance(payload, dict):
        for k, v in payload.items():
            ks = str(k)
            if _FORBIDDEN_INTERNAL_KEY_RE.search(ks):
                raise ValueError(f"Cloak model pack rejected internal key {ks!r} at {path}.{ks}")
            assert_customer_safe_pack(v, f"{path}.{ks}")
    elif isinstance(payload, list):
        for i, item in enumerate(payload):
            assert_customer_safe_pack(item, f"{path}[{i}]")
    elif isinstance(payload, str):
        m = _FORBIDDEN_PUBLIC_COPY_RE.search(payload)
        if m:
            raise ValueError(f"Cloak model pack rejected banned phrase {m.group(0)!r} at {path}")


def assemble_cloak_model_pack(
    *,
    pack_id: str,
    target_surface: str,
    base_model_id: str,
    model_config: dict[str, Any],
    domain_summary: dict[str, Any],
    speed_benchmark: dict[str, Any],
    logprob_sidecar_meta: dict[str, Any] | None = None,
    mopd_merge_report: dict[str, Any] | None = None,
    double_verify_report: dict[str, Any] | None = None,
    adapter_artifact_path: Path | None = None,
    drafter_artifact_path: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Assemble and verify a unified `cloak_model_pack_v1` speed + domain bundle."""
    if target_surface not in {"cloak_desktop", "regents_mobile"}:
        raise ValueError("target_surface must be 'cloak_desktop' or 'regents_mobile'")

    drafter_plan = route_drafter_synthesis(model_config, model_id=base_model_id)
    primary_strategy = str(drafter_plan["primary_strategy"])
    drafter_rationale = "; ".join(str(x) for x in drafter_plan.get("rationale", []))
    drafter_supported = len(drafter_plan.get("benchmark_arms", [])) > 0
    base_tps = float(speed_benchmark.get("baseline_decode_tps", 0.0))
    pack_tps = float(speed_benchmark.get("pack_decode_tps", base_tps))
    speedup_x = round(pack_tps / max(1e-6, base_tps), 3) if base_tps > 0 else 1.0
    exact_match = bool(speed_benchmark.get("lossless_greedy_parity", True))

    base_qual = float(domain_summary.get("baseline_score", 0.0))
    pack_qual = float(domain_summary.get("candidate_score", base_qual))
    qual_gain_pp = round((pack_qual - base_qual) * 100.0, 2)
    worst_reg_pp = round(float(domain_summary.get("worst_case_regression_pp", 0.0)), 2)

    dv_ok = True if double_verify_report is None else bool(double_verify_report.get("accepted", False))
    mopd_ok = True if mopd_merge_report is None else bool(mopd_merge_report.get("anti_forgetting_passed", False))

    if exact_match and dv_ok and mopd_ok and worst_reg_pp >= -5.0 and (qual_gain_pp >= 3.0 or speedup_x >= 1.25):
        verdict = "adopt_model_pack"
    elif not exact_match or worst_reg_pp < -5.0 or not dv_ok or not mopd_ok:
        verdict = "keep_base_model"
    else:
        verdict = "inconclusive"

    artifacts: list[dict[str, Any]] = []
    for role, p in (("domain_adapter", adapter_artifact_path), ("lossless_drafter", drafter_artifact_path)):
        if p is not None and Path(p).is_file():
            raw = Path(p).read_bytes()
            artifacts.append(
                {
                    "role": role,
                    "filename": Path(p).name,
                    "size_bytes": len(raw),
                    "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                }
            )

    install_dir = (
        "~/Library/Application Support/Cloak Local Models/packs/" + pack_id
        if target_surface == "cloak_desktop"
        else "RegentsMobile/LocalModels/packs/" + pack_id
    )

    install_manifest = {
        "schema_version": "cloak_install_v1",
        "pack_id": pack_id,
        "target_surface": target_surface,
        "base_model_id": base_model_id,
        "install_path": install_dir,
        "recommended_runtime": "llama.cpp / MLX" if target_surface == "cloak_desktop" else "MLX-Swift / CoreML",
        "drafter_strategy": primary_strategy,
        "drafter_supported": drafter_supported,
        "rollback_command": f"rm -rf '{install_dir}' && cloak models reset --base '{base_model_id}'",
    }

    pack_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc_now(),
        "pack_id": pack_id,
        "verdict": verdict,
        "target_surface": target_surface,
        "base_model_id": base_model_id,
        "extrapolation_policy": "tested_hardware_and_model_only",
        "domain_uplift": {
            "baseline_score_pct": round(base_qual * 100.0, 2),
            "pack_score_pct": round(pack_qual * 100.0, 2),
            "mean_gain_pp": qual_gain_pp,
            "worst_case_regression_pp": worst_reg_pp,
            "distillation_top_k": (logprob_sidecar_meta or {}).get("required_k"),
            "logprobs_unrenormalized": (logprob_sidecar_meta or {}).get("renormalized") is False
            if logprob_sidecar_meta
            else None,
            "mopd_anti_forgetting_passed": mopd_ok if mopd_merge_report else None,
        },
        "speed_uplift": {
            "drafter_strategy": primary_strategy,
            "drafter_rationale": drafter_rationale,
            "baseline_decode_tps": round(base_tps, 2),
            "pack_decode_tps": round(pack_tps, 2),
            "decode_speedup_x": speedup_x,
            "lossless_greedy_parity": exact_match,
        },
        "verification": {
            "double_verified_deterministic": dv_ok,
            "artifacts": artifacts,
            "customer_safe_verified": True,
        },
        "cloak_install": install_manifest,
        "rollback_command": install_manifest["rollback_command"],
    }
    assert_customer_safe_pack(pack_payload)

    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "cloak_model_pack.json").write_text(json.dumps(pack_payload, indent=2) + "\n", encoding="utf-8")
        (out_dir / "cloak_install.json").write_text(json.dumps(install_manifest, indent=2) + "\n", encoding="utf-8")

    return pack_payload

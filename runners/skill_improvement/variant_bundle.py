"""Portable Multi-Variant Skill Bundle (`skill_variant_bundle_v1`).

Packages one or more `(model, effort, harness)`-tuned Skill variants for the same
Skill + Env into a single portable customer directory:

  variants/manifest.json
  variants/select-skill.mjs
  variants/<variant_id>/SKILL.md
  variants/<variant_id>/adoption_gate.json

Example: ordering `media-use` for both `gpt-6.3-astra @ high` and
`gpt-6.3-astra @ low` produces:
  - `variants/media-use_Astra_6_3_high/SKILL.md` (`model_tier: "frontier"`)
  - `variants/media-use_Astra_6_3_low/SKILL.md`  (`model_tier: "frontier"`)
plus a zero-dependency Node/ESM selector (`variants/select-skill.mjs`) and
Python resolver (`select_variant`) so Cloak, `regents-cli`, or any agent harness
automatically picks the right variant whenever the user switches models or effort.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adoption_gate import (
    VALID_EFFORT_LEVELS,
    VALID_MODEL_TIERS,
    assert_customer_safe_adoption_gate,
    infer_model_tier,
    skill_variant_id,
)

BUNDLE_SCHEMA_VERSION = "skill_variant_bundle_v1"

ROUTING_ORDER = [
    "exact_model_effort_harness",
    "exact_model_effort",
    "exact_model_any_effort",
    "same_tier_fallback",
    "default_variant",
]

SELECT_SKILL_MJS = """#!/usr/bin/env node
// Zero-dependency Skill variant router for skill_variant_bundle_v1 manifests.
// Usage:
//   node variants/select-skill.mjs --model gpt-6.3-astra --effort low [--harness claude-code] [--print]
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const manifestPath = path.join(here, "manifest.json");

function norm(v) {
  return String(v || "").trim().toLowerCase();
}

export function selectVariant(manifest, { model = "", effort = "default", harness = "", tier = "" } = {}) {
  const list = Array.isArray(manifest.variants) ? manifest.variants : [];
  if (list.length === 0) return null;
  const m = norm(model);
  const e = norm(effort || "default");
  const h = norm(harness);
  const t = norm(tier);

  const exactMEH = h && list.find((v) => norm(v.target_model) === m && norm(v.target_effort) === e && norm(v.target_harness) === h);
  if (exactMEH) return { variant: exactMEH, matched_by: "exact_model_effort_harness" };

  const exactME = m && list.find((v) => norm(v.target_model) === m && norm(v.target_effort) === e);
  if (exactME) return { variant: exactME, matched_by: "exact_model_effort" };

  const exactM = m && list.find((v) => norm(v.target_model) === m);
  if (exactM) return { variant: exactM, matched_by: "exact_model_any_effort" };

  const sameTier = t && list.find((v) => norm(v.model_tier) === t);
  if (sameTier) return { variant: sameTier, matched_by: "same_tier_fallback" };

  const def = list.find((v) => v.variant_id === manifest.default_variant_id) || list[0];
  return { variant: def, matched_by: "default_variant" };
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url))) {
  const args = process.argv.slice(2);
  const flag = (k) => {
    const i = args.indexOf(k);
    return i >= 0 && i + 1 < args.length ? args[i + 1] : "";
  };
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  const picked = selectVariant(manifest, {
    model: flag("--model"),
    effort: flag("--effort") || "default",
    harness: flag("--harness"),
    tier: flag("--tier"),
  });
  if (!picked) {
    process.stderr.write("No variants found in manifest.json\\n");
    process.exit(1);
  }
  const bundleRoot = path.dirname(here);
  const resolvedPath = path.join(bundleRoot, picked.variant.skill_path);
  if (args.includes("--print")) {
    process.stdout.write(fs.readFileSync(resolvedPath, "utf8"));
  } else {
    process.stdout.write(JSON.stringify({ ...picked, resolved_path: resolvedPath }, null, 2) + "\\n");
  }
}
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_variant_bundle(
    *,
    skill_name: str,
    variants: list[dict[str, Any]],
    default_variant_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build `(manifest_dict, relative_path_to_utf8_content)` for a multi-variant Skill bundle."""
    if not variants:
        raise ValueError("variants must contain at least one (model, effort) entry")

    manifest_entries: list[dict[str, Any]] = []
    files: dict[str, str] = {"variants/select-skill.mjs": SELECT_SKILL_MJS}
    seen_ids: set[str] = set()

    for item in variants:
        model = str(item.get("target_model") or "").strip()
        if not model:
            raise ValueError("Each variant requires target_model")
        effort = str(item.get("target_effort") or "default").strip().lower() or "default"
        if effort not in VALID_EFFORT_LEVELS:
            raise ValueError(f"Unsupported target_effort {effort!r}")
        harness = str(item.get("target_harness") or "claude-code").strip() or "claude-code"
        raw_tier = str(item.get("model_tier") or "").strip().lower()
        tier = raw_tier if raw_tier in VALID_MODEL_TIERS else infer_model_tier(model)
        skill_md = str(item.get("skill_md") or "")
        if not skill_md.strip():
            raise ValueError(f"Variant for ({model}, {effort}) requires non-empty skill_md")

        vid = str(item.get("variant_id") or skill_variant_id(skill_name, model, effort, skill_md=skill_md))
        if vid in seen_ids:
            vid = f"{vid}_{harness.replace('-', '_')}"
        seen_ids.add(vid)

        skill_rel = f"variants/{vid}/SKILL.md"
        files[skill_rel] = skill_md

        gate = item.get("adoption_gate")
        gate_rel: str | None = None
        verdict = str(item.get("verdict") or "inconclusive")
        mean_gain = item.get("mean_gain")
        worst_reg = item.get("worst_case_regression")
        if isinstance(gate, dict):
            assert_customer_safe_adoption_gate(gate)
            gate_rel = f"variants/{vid}/adoption_gate.json"
            files[gate_rel] = json.dumps(gate, indent=2) + "\n"
            verdict = str(gate.get("verdict") or verdict)
            mean_gain = gate.get("mean_gain", mean_gain)
            worst_reg = gate.get("worst_case_regression", worst_reg)

        manifest_entries.append(
            {
                "variant_id": vid,
                "target_model": model,
                "target_effort": effort,
                "model_tier": tier,
                "target_harness": harness,
                "skill_path": skill_rel,
                "gate_path": gate_rel,
                "skill_sha256": _sha256_text(skill_md),
                "skill_words": len(skill_md.split()),
                "verdict": verdict,
                "mean_gain": round(float(mean_gain), 6) if isinstance(mean_gain, (int, float)) else None,
                "worst_case_regression": (
                    round(float(worst_reg), 6) if isinstance(worst_reg, (int, float)) else None
                ),
            }
        )

    chosen_default = (
        default_variant_id
        if default_variant_id in seen_ids
        else manifest_entries[0]["variant_id"]
    )
    manifest: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "generated_at": _utc_now(),
        "skill_name": str(skill_name).strip() or "skill",
        "default_variant_id": chosen_default,
        "routing_order": list(ROUTING_ORDER),
        "selector_script": "variants/select-skill.mjs",
        "variant_count": len(manifest_entries),
        "variants": manifest_entries,
    }
    assert_customer_safe_adoption_gate(manifest)
    files["variants/manifest.json"] = json.dumps(manifest, indent=2) + "\n"
    return manifest, files


def write_variant_bundle(
    dest_dir: Path,
    *,
    skill_name: str,
    variants: list[dict[str, Any]],
    default_variant_id: str | None = None,
) -> dict[str, Any]:
    """Write all bundle files under `dest_dir` and return the validated manifest."""
    manifest, files = build_variant_bundle(
        skill_name=skill_name,
        variants=variants,
        default_variant_id=default_variant_id,
    )
    for rel, content in files.items():
        p = dest_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return manifest


def select_variant(
    manifest: dict[str, Any],
    *,
    model: str = "",
    effort: str = "default",
    harness: str = "",
    tier: str = "",
) -> dict[str, Any] | None:
    """Deterministic Python variant selector matching `variants/select-skill.mjs` 1:1."""
    variants = manifest.get("variants") or []
    if not variants:
        return None
    m = str(model or "").strip().lower()
    e = str(effort or "default").strip().lower() or "default"
    h = str(harness or "").strip().lower()
    t = str(tier or "").strip().lower() or (infer_model_tier(m) if m else "")

    if h:
        for v in variants:
            if (
                str(v.get("target_model", "")).lower() == m
                and str(v.get("target_effort", "")).lower() == e
                and str(v.get("target_harness", "")).lower() == h
            ):
                return {"variant": v, "matched_by": "exact_model_effort_harness"}
    if m:
        for v in variants:
            if str(v.get("target_model", "")).lower() == m and str(v.get("target_effort", "")).lower() == e:
                return {"variant": v, "matched_by": "exact_model_effort"}
        for v in variants:
            if str(v.get("target_model", "")).lower() == m:
                return {"variant": v, "matched_by": "exact_model_any_effort"}
    if t:
        for v in variants:
            if str(v.get("model_tier", "")).lower() == t:
                return {"variant": v, "matched_by": "same_tier_fallback"}

    default_id = manifest.get("default_variant_id")
    for v in variants:
        if v.get("variant_id") == default_id:
            return {"variant": v, "matched_by": "default_variant"}
    return {"variant": variants[0], "matched_by": "default_variant"}

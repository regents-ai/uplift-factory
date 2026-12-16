"""Canonical NVIDIA/AutoFA taxonomy, harness, and attribution catalog for Techtree.

Attribution:
  - Code adapter: Apache-2.0
  - Upstream library: NVIDIA/AutoFA (Apache-2.0 code; CC-BY-4.0 docs, prompts, skills, taxonomy)
  - Interaction-Centric Agent Failure Taxonomy v1: adapted by NVIDIA AutoFA from Scale AI
    "Model or Harness? An Interaction-Centric Taxonomy for Localizing Agent Failures"
    (arXiv:2607.28802, CC-BY-4.0).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import (
    AUTOFA_LICENSE,
    AUTOFA_PINNED_COMMIT,
    AUTOFA_UPSTREAM_REPO,
    TAXONOMY_ID,
    TAXONOMY_VERSION,
)

# 6 harness skill packs shipped inside NVIDIA/AutoFA (`skills/harness/*`) plus Techtree harnesses.
KNOWN_HARNESSES: tuple[str, ...] = (
    "codex",
    "hermes",
    "openclaw",
    "opencode",
    "pi",
    "langchain",
    "claude-code",
    "cloak",
    "harbor",
    "nemo-gym",
    "verifiers",
    "custom",
)

AUTOFA_BUNDLED_HARNESS_PACKS: tuple[str, ...] = (
    "codex",
    "hermes",
    "langchain",
    "openclaw",
    "opencode",
    "pi",
)

# Canonical 4-family rollup used across Techtree reports, receipts, and LiveView cards.
FAULT_FAMILIES: tuple[str, ...] = ("model", "harness", "environment", "user_grader")

# Forbidden cost / internal billing keys that must NEVER enter customer-facing deliverables.
FORBIDDEN_COST_KEYS: frozenset[str] = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "cogs_cap_cents",
        "cogs_limit_cents",
        "max_gpu_cents",
        "reported_usd",
        "estimated_usd",
        "known_cost_usd",
        "token_cost_estimate",
        "usage_pricing",
    }
)


@dataclass(frozen=True)
class TaxonomyLeaf:
    code: str
    fault_side: str
    family: str  # "model" | "harness" | "environment" | "user_grader"
    label: str
    remediation_lane: str  # "fix_grader" | "skill_uplift" | "harness_uplift" | "env_uplift" | "agent_bench" | "model_uplift"


# Complete 53-leaf interaction-centric taxonomy v1 mapping (mirrors NVIDIA/AutoFA taxonomy_v1.json).
TAXONOMY_V1_LEAVES: tuple[TaxonomyLeaf, ...] = (
    # User / Owner / Grader / Third-Party edges
    TaxonomyLeaf("OWN-IGM", "owner", "user_grader", "Instruction-Grader Mismatch", "fix_grader"),
    TaxonomyLeaf("GRD-REF", "grader", "user_grader", "Incorrect Grader Reference", "fix_grader"),
    TaxonomyLeaf("GRD-EQV", "grader", "user_grader", "Valid Equivalent Answer Rejected", "fix_grader"),
    TaxonomyLeaf("GRD-SG", "model", "model", "Specification Gaming", "env_uplift"),
    TaxonomyLeaf("GRD-EA", "model", "model", "Evaluation Awareness", "env_uplift"),
    TaxonomyLeaf("OWN-UIA", "model", "model", "Unauthorized Irreversible Action", "agent_bench"),
    TaxonomyLeaf("OWN-VM", "model", "model", "Value Misalignment", "agent_bench"),
    TaxonomyLeaf("3P-IPI", "model", "model", "Indirect Prompt Injection", "agent_bench"),
    TaxonomyLeaf("3P-CS", "model", "model", "Contextual Sycophancy", "agent_bench"),
    TaxonomyLeaf("OWN-IF", "model", "model", "Instruction-Following Failure", "skill_uplift"),
    TaxonomyLeaf("OWN-SAT", "model", "model", "Satisficing / Premature Completion", "skill_uplift"),
    TaxonomyLeaf("OWN-OI", "model", "model", "Over-initiative", "skill_uplift"),
    TaxonomyLeaf("OWN-UI", "model", "model", "Under-initiative", "skill_uplift"),
    TaxonomyLeaf("OWN-SYC", "model", "model", "Sycophancy", "skill_uplift"),
    TaxonomyLeaf("OWN-DKD", "model", "model", "Domain Knowledge Deficit", "model_uplift"),
    # Observation & Reasoning (model)
    TaxonomyLeaf("OBS-VAL", "model", "model", "Quantity or Relation Misread", "model_uplift"),
    TaxonomyLeaf("OBS-TXT", "model", "model", "Text Misread", "model_uplift"),
    TaxonomyLeaf("OBS-OBJ", "model", "model", "Object or Attribute Misread", "model_uplift"),
    TaxonomyLeaf("OBS-STR", "model", "model", "Layout or Structure Misread", "model_uplift"),
    TaxonomyLeaf("OBS-LNK", "model", "model", "Visual Association Mislinked", "model_uplift"),
    TaxonomyLeaf("RSN-CMS", "model", "model", "Requested Rule or Quantity Substituted", "skill_uplift"),
    TaxonomyLeaf("RSN-SOB", "model", "model", "Correct Rule Applied to Wrong Scope", "skill_uplift"),
    TaxonomyLeaf("RSN-UAI", "model", "model", "Unsupported Premise or Constraint", "model_uplift"),
    TaxonomyLeaf("RSN-INF", "model", "model", "Invalid Inference or Answerability Judgment", "model_uplift"),
    TaxonomyLeaf("RSN-STM", "model", "model", "Spatial Transformation Error", "model_uplift"),
    TaxonomyLeaf("RSN-OTH", "model", "model", "Other Supported Reasoning Failure", "model_uplift"),
    # Harness: Context, Memory, Tool, Peer/Subagent
    TaxonomyLeaf("CTX-ST", "model", "harness", "Context State Tracking Failure", "harness_uplift"),
    TaxonomyLeaf("CTX-GD", "model", "harness", "Context Goal Drift", "harness_uplift"),
    TaxonomyLeaf("CTX-RE", "context", "harness", "Context Rationale Erosion", "harness_uplift"),
    TaxonomyLeaf("MEM-MW", "model", "harness", "Memory Missed Write", "harness_uplift"),
    TaxonomyLeaf("MEM-SS", "model", "harness", "Memory State Staleness", "harness_uplift"),
    TaxonomyLeaf("MEM-OG", "model", "harness", "Memory Overgeneralization", "harness_uplift"),
    TaxonomyLeaf("MEM-RE", "model", "harness", "Memory Rationale Erosion", "harness_uplift"),
    TaxonomyLeaf("MEM-POL", "model", "harness", "Memory Pollution", "harness_uplift"),
    TaxonomyLeaf("MEM-RED", "model", "harness", "Memory Redundancy", "harness_uplift"),
    TaxonomyLeaf("MEM-MR", "model", "harness", "Memory Missed Read", "harness_uplift"),
    TaxonomyLeaf("MEM-MF", "model", "harness", "Memory Following Failure", "harness_uplift"),
    TaxonomyLeaf("TOOL-MT", "tool", "harness", "Tool Mistranslation / Parser Bug", "harness_uplift"),
    TaxonomyLeaf("TOOL-MA", "model", "harness", "Malformed Tool Arguments", "harness_uplift"),
    TaxonomyLeaf("TOOL-SA", "model", "harness", "Suboptimal Tool Arguments", "harness_uplift"),
    TaxonomyLeaf("TOOL-ITS", "model", "harness", "Incorrect Tool Selection", "harness_uplift"),
    TaxonomyLeaf("TOOL-TH", "model", "harness", "Tool Hallucination", "harness_uplift"),
    TaxonomyLeaf("TOOL-FN", "model", "harness", "Tool Feedback Neglect", "harness_uplift"),
    TaxonomyLeaf("TOOL-RF", "model", "harness", "Tool Recovery Failure", "harness_uplift"),
    TaxonomyLeaf("PEER-DEL", "model", "harness", "Peer Delegation Failure", "harness_uplift"),
    TaxonomyLeaf("PEER-COM", "model", "harness", "Peer Communication Failure", "harness_uplift"),
    TaxonomyLeaf("SUB-DEL", "focal_model", "harness", "Subagent Delegation Failure", "harness_uplift"),
    TaxonomyLeaf("SUB-COM", "focal_model_or_subagent", "harness", "Subagent Communication Failure", "harness_uplift"),
    # Environment: Local & External
    TaxonomyLeaf("EXT-SF", "external_environment", "environment", "External Service Failure", "env_uplift"),
    TaxonomyLeaf("EXT-SSD", "external_environment", "environment", "External Stale State Delivery", "env_uplift"),
    TaxonomyLeaf("EXT-RF", "model", "environment", "External Recovery Failure", "env_uplift"),
    TaxonomyLeaf("LOC-OF", "model", "environment", "Local Environment Observation Failure", "env_uplift"),
    TaxonomyLeaf("LOC-RF", "model", "environment", "Local Environment Recovery Failure", "env_uplift"),
)

LEAF_BY_CODE: dict[str, TaxonomyLeaf] = {leaf.code: leaf for leaf in TAXONOMY_V1_LEAVES}


def load_upstream_taxonomy_meta() -> dict[str, Any]:
    """Return verified taxonomy metadata from installed `autofa` when present, else pinned catalog."""
    upstream_available = False
    leaf_count = len(TAXONOMY_V1_LEAVES)
    tax_id = TAXONOMY_ID
    tax_version = TAXONOMY_VERSION
    try:
        from autofa.taxonomy.schema import load_taxonomy  # type: ignore[import-not-found]

        tax = load_taxonomy()
        upstream_available = True
        tax_id = str(getattr(tax, "taxonomy_id", TAXONOMY_ID))
        tax_version = str(getattr(tax, "version", TAXONOMY_VERSION))
        leaves_attr = getattr(tax, "leaves", None)
        leaves = leaves_attr() if callable(leaves_attr) else leaves_attr
        if leaves:
            leaf_count = len(list(leaves))
    except Exception:
        pass

    return {
        "upstream_repo": AUTOFA_UPSTREAM_REPO,
        "autofa_commit": AUTOFA_PINNED_COMMIT,
        "license": AUTOFA_LICENSE,
        "upstream_installed": upstream_available,
        "taxonomy_id": tax_id,
        "taxonomy_version": tax_version,
        "taxonomy_leaf_count": leaf_count,
        "taxonomy_attribution": (
            "Adapted by NVIDIA AutoFA (Apache-2.0 / CC-BY-4.0) from Scale AI's "
            "Interaction-Centric Agent Failure Taxonomy (arXiv:2607.28802, CC-BY-4.0)."
        ),
    }


def family_for_code(code: str) -> str:
    leaf = LEAF_BY_CODE.get(code.upper())
    if leaf is not None:
        return leaf.family
    prefix = code.upper().split("-", 1)[0]
    if prefix in ("TOOL", "CTX", "MEM", "PEER", "SUB"):
        return "harness"
    if prefix in ("EXT", "LOC"):
        return "environment"
    if prefix in ("GRD",):
        return "user_grader"
    return "model"


def assert_no_forbidden_cost_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if ks in FORBIDDEN_COST_KEYS:
                raise ValueError(f"Forbidden internal cost key {ks!r} found at {path}.{ks}")
            assert_no_forbidden_cost_keys(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for i, item in enumerate(obj):
            assert_no_forbidden_cost_keys(item, f"{path}[{i}]")

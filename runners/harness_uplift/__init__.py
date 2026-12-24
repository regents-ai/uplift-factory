"""Engine 3: Full-Stack Harness Uplift & Bitter-Lesson Distillation Cascade (`techtree.harness_uplift.v1`).

Co-optimizes all 4 enterprise Diffusion (Path 1A) levers inside one blind-verified
adoption package:
  1. `SKILL.md` procedural instructions (protected-rule guarded)
  2. Bundled deterministic `scripts/` code offload (AST-audited & executed)
  3. MCP tool descriptions, parameter schemas, and actionable error hints
  4. Cloak / OpenShell pre- & post-action runtime guardrails

When frontier accuracy crosses the distillation readiness bar, automatically
bridges verified frontier trajectories into `runners/model_goal/` (Path 1C) for
0-prompt-token local/mobile specialist distillation (`regents-cloak-*`, `regents-mobile-*`).
"""

from .distill_bridge import (
    DistillationCascadeError,
    prepare_frontier_to_local_distillation,
)
from .optimizer import (
    HarnessCase,
    HarnessUpliftEngine,
    component_digests,
    propose_and_select,
    sample_harness_problem,
    verify_skill_only_axis,
)
from .spec import (
    SCHEMA_VERSION,
    HarnessBundle,
    HarnessInvariantError,
    verify_bundled_scripts_safe,
    verify_mcp_tool_schemas,
    verify_protected_rules_preserved,
)

__all__ = [
    "DistillationCascadeError",
    "HarnessBundle",
    "HarnessCase",
    "HarnessInvariantError",
    "HarnessUpliftEngine",
    "SCHEMA_VERSION",
    "component_digests",
    "prepare_frontier_to_local_distillation",
    "propose_and_select",
    "sample_harness_problem",
    "verify_bundled_scripts_safe",
    "verify_mcp_tool_schemas",
    "verify_protected_rules_preserved",
    "verify_skill_only_axis",
]

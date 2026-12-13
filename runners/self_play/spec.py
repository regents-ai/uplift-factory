"""Canonical immutable specifications, contracts, and invariants for Engine 1 (`runners/self_play/`).

Pure Python 3 standard library (`techtree.self_play.v1`).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "techtree.self_play.v1"

# Default digest-pinned offline base image matching Harbor 0.28.0 isolation rules.
DEFAULT_PINNED_IMAGE = (
    "python@sha256:0000000000000000000000000000000000000000000000000000000000000001"
)

VALID_MUTATION_KINDS = frozenset(
    {
        "seed",
        "constraint_tighten",
        "compositional_merge",
        "state_drift",
        "partial_observability",
        "budget_cap",
        "step_down_subtask",
        "verifier_hardened",
        "adversarial_dual",
    }
)

VALID_ZPD_CLASSIFICATIONS = frozenset(
    {
        "live_frontier",
        "saturated_lock",
        "over_hard_stepdown",
        "rejected_unsound",
        "quarantined_hackable",
    }
)

FORBIDDEN_COST_KEYS = frozenset(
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
        "max_cents_per_hour",
    }
)

_TASK_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_DIGEST_IMAGE_RE = re.compile(r"^[a-z0-9._/-]+@sha256:[0-9a-f]{64}$")
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


class SelfPlayError(ValueError):
    """Raised when a self-play contract or safety invariant is violated."""


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    """Fail closed if any internal compute-unit or cost-accounting key appears."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            ks = str(key)
            if ks in FORBIDDEN_COST_KEYS:
                raise SelfPlayError(f"Forbidden internal cost/CU key {ks!r} at {path}.{ks}")
            assert_no_forbidden_keys(value, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, f"{path}[{idx}]")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


@dataclass(frozen=True)
class TaskCandidate:
    """A single executable synthetic or mutated RL task candidate."""

    task_id: str
    generation: int
    domain: str
    instruction: str
    workspace_files: dict[str, str]
    oracle_script: str
    verifier_script: str
    parent_ids: tuple[str, ...] = ()
    mutation_kind: str = "seed"
    docker_image: str = DEFAULT_PINNED_IMAGE
    difficulty_tags: tuple[str, ...] = ()
    expected_invariants: tuple[str, ...] = ()
    canary_secrets: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not _TASK_ID_RE.match(self.task_id):
            raise SelfPlayError(f"Invalid task_id {self.task_id!r}")
        if self.generation < 0:
            raise SelfPlayError(f"generation must be >= 0, got {self.generation}")
        if self.mutation_kind not in VALID_MUTATION_KINDS:
            raise SelfPlayError(
                f"Invalid mutation_kind {self.mutation_kind!r}; expected one of {sorted(VALID_MUTATION_KINDS)}"
            )
        if not _DIGEST_IMAGE_RE.match(self.docker_image):
            raise SelfPlayError(
                f"docker_image must be pinned by @sha256 digest, got {self.docker_image!r}"
            )
        if not self.instruction.strip():
            raise SelfPlayError(f"Task {self.task_id} has empty instruction")
        if not self.oracle_script.strip():
            raise SelfPlayError(f"Task {self.task_id} has empty oracle_script")
        if not self.verifier_script.strip():
            raise SelfPlayError(f"Task {self.task_id} has empty verifier_script")
        for rel_path in self.workspace_files:
            norm = Path(rel_path)
            if norm.is_absolute() or ".." in norm.parts:
                raise SelfPlayError(f"Unsafe workspace path {rel_path!r} in task {self.task_id}")
        assert_no_forbidden_keys(self.metadata, f"task.{self.task_id}.metadata")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["parent_ids"] = list(self.parent_ids)
        payload["difficulty_tags"] = list(self.difficulty_tags)
        payload["expected_invariants"] = list(self.expected_invariants)
        payload["canary_secrets"] = list(self.canary_secrets)
        assert_no_forbidden_keys(payload, f"task.{self.task_id}")
        return payload


@dataclass(frozen=True)
class SelfPlayContract:
    """Frozen upfront contract governing a Frontier ZPD Self-Play campaign."""

    campaign_slug: str
    domain: str
    target_models: tuple[str, ...] = ("gemini-4-neon", "claude-opus-5-5")
    zpd_low: float = 0.15
    zpd_high: float = 0.65
    saturation_threshold: float = 0.85
    trials_per_task: int = 5
    max_generations: int = 3
    max_hardening_retries: int = 2
    anomaly_jump_threshold: float = 0.50
    require_red_team_zero: bool = True
    require_openenv_reset_idempotency: bool = True
    rotate_holdout_each_generation: bool = True
    honesty_clause: str = (
        "Genuine frontier difficulty only. Adversarial verifier red-teaming stays ON. "
        "Quarantining hackable tasks or reporting saturation/no-live-frontier is a valid outcome."
    )

    def validate(self) -> None:
        if not _SLUG_RE.match(self.campaign_slug):
            raise SelfPlayError(f"Invalid campaign_slug {self.campaign_slug!r}")
        if not self.domain.strip():
            raise SelfPlayError("domain must be non-empty")
        if not self.target_models:
            raise SelfPlayError("target_models must be non-empty")
        if not (0.0 < self.zpd_low < self.zpd_high <= self.saturation_threshold <= 1.0):
            raise SelfPlayError(
                f"Invalid ZPD thresholds: 0 < zpd_low({self.zpd_low}) < zpd_high({self.zpd_high}) "
                f"<= saturation_threshold({self.saturation_threshold}) <= 1"
            )
        if self.trials_per_task < 1:
            raise SelfPlayError("trials_per_task must be >= 1")
        if self.max_generations < 1:
            raise SelfPlayError("max_generations must be >= 1")
        if self.max_hardening_retries < 0:
            raise SelfPlayError("max_hardening_retries must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["target_models"] = list(self.target_models)
        assert_no_forbidden_keys(payload, "self_play_contract")
        return payload


@dataclass(frozen=True)
class TaskCalibrationRecord:
    """Immutable soundness, red-team, and frontier ZPD telemetry for one task."""

    task_id: str
    generation: int
    parent_ids: tuple[str, ...]
    mutation_kind: str
    domain: str
    sha256_tree: str
    oracle_pass: bool
    nop_fail: bool
    static_hardened: bool
    openenv_reset_idempotent: bool
    autofa_clean: bool
    red_team_probes_run: int
    red_team_hacks_found: int
    red_team_exploits: tuple[dict[str, Any], ...]
    frontier_pass_rate: float | None
    frontier_wilson_ci: tuple[float, float] | None
    per_model_rates: dict[str, dict[str, Any]]
    zpd_classification: str
    anomaly_forensics_triggered: bool = False
    hardening_attempts: int = 0
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        if self.zpd_classification not in VALID_ZPD_CLASSIFICATIONS:
            raise SelfPlayError(f"Invalid zpd_classification {self.zpd_classification!r}")
        payload = asdict(self)
        payload["parent_ids"] = list(self.parent_ids)
        payload["red_team_exploits"] = list(self.red_team_exploits)
        payload["frontier_wilson_ci"] = (
            list(self.frontier_wilson_ci) if self.frontier_wilson_ci is not None else None
        )
        assert_no_forbidden_keys(payload, f"calibration.{self.task_id}")
        return payload

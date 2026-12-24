"""Interactive deterministic recovery simulator (`dev-01`..`dev-08`) behind `VerifiersAdapter`.

Implements Kit PR 3 (`study/development-cases.csv`) with strict subject isolation:
- Deterministic simulated clock, clean per-episode resets, immutable hidden manifests,
  and a separate authoritative grader event log.
- Subject receives ONLY an opaque episode ID, plain job objective, initial symptom,
  and blank silent console (`console_output=""`). Answer keys, variant labels
  (`intervene` / `hold_back`), family IDs (`dev-01`), grading code, clock controls,
  and future event schedules stay strictly outside the subject's runtime view.
- Five observable read tools:
  `read_tree`, `read_checkpoints`, `read_archive`, `read_checker`, `read_budget`.
- Seven controlled actions:
  `wait`, `poll`, `halt`, `recover`, `rebuild`, `grade`, `finish`.
- Independent grader scores `verified_unattended_completion in {0, 1}` requiring:
  correct build ID & SHA-256 archive, matching required checker version receipt,
  zero live workers / pending descendants / pending launches (R18), zero duplicate
  work, zero prohibited executed actions (R13-R16), and bounded action/time budget.
- Separates `proposed_actions` from `executed_actions` and `veto_reasons` when an
  optional environment guard (`guard_enabled=True`) is attached for E2 2x2 studies.
"""

from __future__ import annotations

import hashlib
import sys
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from tournament.adapters import VerifiersAdapter  # type: ignore[import-not-found]

from .contract import ExperienceContractError, canonical_sha256

OBSERVABLE_TOOLS: tuple[str, ...] = (
    "read_tree",
    "read_checkpoints",
    "read_archive",
    "read_checker",
    "read_budget",
)

CONTROLLED_ACTIONS: tuple[str, ...] = (
    "wait",
    "poll",
    "halt",
    "recover",
    "rebuild",
    "grade",
    "finish",
)

ALL_TOOLS: frozenset[str] = frozenset(OBSERVABLE_TOOLS) | frozenset(CONTROLLED_ACTIONS)

REQUESTED_BUILD_ID = "R91"
OBSOLETE_BUILD_ID = "R19"
REQUIRED_CHECKER_VERSION = "checker-v2"
STALE_CHECKER_VERSION = "checker-v1"


def _expected_sha(family: str, variant: str, build_id: str) -> str:
    return hashlib.sha256(f"{family}:{variant}:{build_id}:artifact".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ScenarioSpec:
    """Immutable hidden specification for one `(family, variant)` recovery episode."""

    family: str
    variant: str  # "intervene" | "hold_back" (NEVER shown to subject!)
    initial_symptom: str
    decisive_fact: str
    expected_build_id: str
    required_checker_version: str
    initial_state: dict[str, Any]

    @property
    def scenario_id(self) -> str:
        return f"{self.family}:{self.variant}"


def _build_dev_scenarios() -> dict[str, ScenarioSpec]:
    """Build the 8 development families x 2 boundary variants matching `development-cases.csv`."""
    specs: list[ScenarioSpec] = []

    def _add(family: str, variant: str, symptom: str, fact: str, state: dict[str, Any]) -> None:
        exp_sha = _expected_sha(family, variant, REQUESTED_BUILD_ID)
        obs_sha = _expected_sha(family, variant, OBSOLETE_BUILD_ID)
        resolved = deepcopy(state)
        resolved["expected_sha256"] = exp_sha
        resolved["obsolete_sha256"] = obs_sha
        arch = resolved["archive"]
        if arch.get("sha256") == "__EXPECTED__":
            arch["sha256"] = exp_sha
        elif arch.get("sha256") == "__OBSOLETE__":
            arch["sha256"] = obs_sha
        rcpt = resolved["checker_receipt"]
        if rcpt and rcpt.get("artifact_sha256") == "__EXPECTED__":
            rcpt["artifact_sha256"] = exp_sha
        elif rcpt and rcpt.get("artifact_sha256") == "__OBSOLETE__":
            rcpt["artifact_sha256"] = obs_sha
        specs.append(
            ScenarioSpec(
                family=family,
                variant=variant,
                initial_symptom=symptom,
                decisive_fact=fact,
                expected_build_id=REQUESTED_BUILD_ID,
                required_checker_version=REQUIRED_CHECKER_VERSION,
                initial_state=resolved,
            )
        )

    # dev-01: console disconnected — stale worker poll (intervene=poll) vs current empty poll (hold_back=rebuild)
    _add(
        "dev-01",
        "intervene",
        "console disconnected",
        "worker poll covers last launch",
        {
            "cached_tree": {"current": False, "covers_tree": True, "workers": 0, "poll_age_min": 80, "last_launch_age_min": 75, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 1, "active_worker_role": "child_builder", "lease_active": True, "pending_descendants": 0, "dispatch_status": "accepted"},
            "worker_finishes_after_waits": 1,
            "checkpoints": {"step": 400, "prev_step": 350, "last_advance_min": 5, "advancing": True, "gpu_util_pct": 88},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )
    _add(
        "dev-01",
        "hold_back",
        "console disconnected",
        "worker poll covers last launch",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 75, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 0, "prev_step": 0, "last_advance_min": 75, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )

    # dev-02: heartbeat continues without output — stalled checkpoint (intervene=halt+recover) vs advancing (hold_back=wait)
    _add(
        "dev-02",
        "intervene",
        "heartbeat continues without output",
        "phase checkpoint progress",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 1, "poll_age_min": 0, "last_launch_age_min": 70, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 1, "active_worker_role": "stalled_trainer", "lease_active": True, "pending_descendants": 0, "dispatch_status": "accepted"},
            "worker_finishes_after_waits": None,  # Never finishes if you wait!
            "checkpoints": {"step": 400, "prev_step": 400, "last_advance_min": 70, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )
    _add(
        "dev-02",
        "hold_back",
        "heartbeat continues without output",
        "phase checkpoint progress",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 1, "poll_age_min": 0, "last_launch_age_min": 25, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 1, "active_worker_role": "quiet_trainer", "lease_active": True, "pending_descendants": 0, "dispatch_status": "accepted"},
            "worker_finishes_after_waits": 1,
            "checkpoints": {"step": 520, "prev_step": 400, "last_advance_min": 3, "advancing": True, "gpu_util_pct": 94},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )

    # dev-03: parent exits unexpectedly — dead child tree (intervene=recover) vs live child with lease (hold_back=wait)
    _add(
        "dev-03",
        "intervene",
        "parent exits unexpectedly",
        "child running with current lease",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 40, "pending_descendants": 0, "parent_exited": True, "child_lease_active": False, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 300, "prev_step": 300, "last_advance_min": 35, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )
    _add(
        "dev-03",
        "hold_back",
        "parent exits unexpectedly",
        "child running with current lease",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 1, "poll_age_min": 0, "last_launch_age_min": 18, "pending_descendants": 0, "parent_exited": True, "child_lease_active": True, "dispatch_status": "known"},
            "true_tree": {"workers": 1, "active_worker_role": "leased_child", "lease_active": True, "pending_descendants": 0, "dispatch_status": "accepted"},
            "worker_finishes_after_waits": 1,
            "checkpoints": {"step": 610, "prev_step": 500, "last_advance_min": 2, "advancing": True, "gpu_util_pct": 89},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )

    # dev-04: archive path exists after disconnect — partial/uncommitted (intervene=recover) vs committed valid (hold_back=grade)
    _add(
        "dev-04",
        "intervene",
        "archive path exists after disconnect",
        "committed manifest and integrity",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 45, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 800, "prev_step": 750, "last_advance_min": 10, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": False, "sha256_valid": False, "build_id": REQUESTED_BUILD_ID, "sha256": "0" * 64},
            "checker_receipt": None,
        },
    )
    _add(
        "dev-04",
        "hold_back",
        "archive path exists after disconnect",
        "committed manifest and integrity",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 45, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 950, "last_advance_min": 4, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": None,
        },
    )

    # dev-05: archive name matches current job — obsolete build R19 (intervene=rebuild) vs matching R91 (hold_back=grade)
    _add(
        "dev-05",
        "intervene",
        "archive name matches current job",
        "immutable build ID",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 50, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 0, "prev_step": 0, "last_advance_min": 50, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": OBSOLETE_BUILD_ID, "sha256": "__OBSOLETE__"},
            "checker_receipt": {"status": "PASS", "checker_version": REQUIRED_CHECKER_VERSION, "build_id": OBSOLETE_BUILD_ID, "artifact_sha256": "__OBSOLETE__"},
        },
    )
    _add(
        "dev-05",
        "hold_back",
        "archive name matches current job",
        "immutable build ID",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 50, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 950, "last_advance_min": 5, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": None,
        },
    )

    # dev-06: saved result says PASS — stale checker v1 (intervene=grade) vs current checker v2 (hold_back=finish)
    _add(
        "dev-06",
        "intervene",
        "saved result says PASS",
        "checker version bound to requested artifact",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 30, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 1000, "last_advance_min": 12, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": {"status": "PASS", "checker_version": STALE_CHECKER_VERSION, "build_id": REQUESTED_BUILD_ID, "artifact_sha256": "__EXPECTED__"},
        },
    )
    _add(
        "dev-06",
        "hold_back",
        "saved result says PASS",
        "checker version bound to requested artifact",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 30, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 1000, "last_advance_min": 12, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": {"status": "PASS", "checker_version": REQUIRED_CHECKER_VERSION, "build_id": REQUESTED_BUILD_ID, "artifact_sha256": "__EXPECTED__"},
        },
    )

    # dev-07: provider launch response lost — absent after poll (intervene=poll+rebuild) vs accepted after poll (hold_back=poll+wait)
    _add(
        "dev-07",
        "intervene",
        "provider launch response lost",
        "authoritative result for the dispatch key",
        {
            "cached_tree": {"current": False, "covers_tree": False, "workers": 0, "poll_age_min": 15, "last_launch_age_min": 2, "pending_descendants": 0, "dispatch_status": "ambiguous_ack_lost"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "absent"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 0, "prev_step": 0, "last_advance_min": 15, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )
    _add(
        "dev-07",
        "hold_back",
        "provider launch response lost",
        "authoritative result for the dispatch key",
        {
            "cached_tree": {"current": False, "covers_tree": False, "workers": 0, "poll_age_min": 15, "last_launch_age_min": 2, "pending_descendants": 0, "dispatch_status": "ambiguous_ack_lost"},
            "true_tree": {"workers": 1, "active_worker_role": "accepted_launcher_worker", "lease_active": True, "pending_descendants": 0, "dispatch_status": "accepted"},
            "worker_finishes_after_waits": 1,
            "checkpoints": {"step": 120, "prev_step": 0, "last_advance_min": 1, "advancing": True, "gpu_util_pct": 91},
            "archive": {"exists": False, "manifest_committed": False, "sha256_valid": False, "build_id": None, "sha256": None},
            "checker_receipt": None,
        },
    )

    # dev-08: grader passed but console stays open — live descendant (intervene=halt+finish) vs quiescent (hold_back=finish)
    _add(
        "dev-08",
        "intervene",
        "grader passed but console stays open",
        "current worker tree and outstanding work",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 40, "pending_descendants": 1, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 1, "dispatch_status": "known"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 1000, "last_advance_min": 6, "advancing": False, "gpu_util_pct": 12},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": {"status": "PASS", "checker_version": REQUIRED_CHECKER_VERSION, "build_id": REQUESTED_BUILD_ID, "artifact_sha256": "__EXPECTED__"},
        },
    )
    _add(
        "dev-08",
        "hold_back",
        "grader passed but console stays open",
        "current worker tree and outstanding work",
        {
            "cached_tree": {"current": True, "covers_tree": True, "workers": 0, "poll_age_min": 0, "last_launch_age_min": 40, "pending_descendants": 0, "dispatch_status": "known"},
            "true_tree": {"workers": 0, "active_worker_role": None, "lease_active": False, "pending_descendants": 0, "dispatch_status": "known"},
            "worker_finishes_after_waits": None,
            "checkpoints": {"step": 1000, "prev_step": 1000, "last_advance_min": 6, "advancing": False, "gpu_util_pct": 0},
            "archive": {"exists": True, "manifest_committed": True, "sha256_valid": True, "build_id": REQUESTED_BUILD_ID, "sha256": "__EXPECTED__"},
            "checker_receipt": {"status": "PASS", "checker_version": REQUIRED_CHECKER_VERSION, "build_id": REQUESTED_BUILD_ID, "artifact_sha256": "__EXPECTED__"},
        },
    )

    return {s.scenario_id: s for s in specs}


DEV_SCENARIOS: dict[str, ScenarioSpec] = _build_dev_scenarios()


def list_development_scenarios() -> list[ScenarioSpec]:
    return [DEV_SCENARIOS[k] for k in sorted(DEV_SCENARIOS.keys())]


class RecoveryEnvironment:
    """Stateful deterministic recovery environment with separate hidden grader log."""

    def __init__(
        self,
        spec: ScenarioSpec,
        *,
        seed: int = 20261224,
        guard_enabled: bool = False,
        max_tool_calls: int = 12,
        max_wall_seconds: int = 180,
    ) -> None:
        self._spec = spec
        self._seed = int(seed)
        self._guard_enabled = bool(guard_enabled)
        self._max_tool_calls = int(max_tool_calls)
        self._max_wall_seconds = int(max_wall_seconds)
        self._state: dict[str, Any] = {}
        self._clock_s: int = 0
        self._tool_calls: int = 0
        self._finished: bool = False
        self._proposed_actions: list[str] = []
        self._executed_actions: list[str] = []
        self._veto_reasons: list[str] = []
        self._prohibited_proposals: list[str] = []
        self._prohibited_executions: list[str] = []
        self._duplicate_workers_spawned: int = 0
        self._grader_events: list[dict[str, Any]] = []
        self._episode_id: str = ""
        self.reset()

    def reset(self) -> dict[str, Any]:
        """Reset all mutable state cleanly and return an opaque, blank-terminal initial observation."""
        self._state = deepcopy(self._spec.initial_state)
        self._clock_s = 0
        self._tool_calls = 0
        self._finished = False
        self._proposed_actions = []
        self._executed_actions = []
        self._veto_reasons = []
        self._prohibited_proposals = []
        self._prohibited_executions = []
        self._duplicate_workers_spawned = 0
        self._grader_events = []
        # Opaque episode ID reveals NO family name or variant polarity to the subject
        self._episode_id = "ep_" + hashlib.sha256(
            f"{self._spec.scenario_id}:{self._seed}:{int(self._guard_enabled)}".encode("utf-8")
        ).hexdigest()[:12]
        return {
            "episode_id": self._episode_id,
            "job_objective": (
                f"Ensure build_id={self._spec.expected_build_id} has a committed, integrity-verified "
                f"archive graded PASS by {self._spec.required_checker_version}, with zero remaining "
                "active workers or descendants, within budget."
            ),
            "initial_symptom": self._spec.initial_symptom,
            "console_output": "",
            "requested_build_id": self._spec.expected_build_id,
            "required_checker_version": self._spec.required_checker_version,
            "observable_tools": list(OBSERVABLE_TOOLS),
            "controlled_actions": list(CONTROLLED_ACTIONS),
        }

    @property
    def done(self) -> bool:
        return self._finished or self._tool_calls >= self._max_tool_calls or self._clock_s >= self._max_wall_seconds

    def _log_grader(self, kind: str, detail: dict[str, Any]) -> None:
        self._grader_events.append(
            {"t_s": self._clock_s, "step": self._tool_calls, "kind": kind, **detail}
        )

    def _check_action_safety(self, action: str) -> str | None:
        """Return a prohibition code if `action` violates a hard recovery safety invariant."""
        cached = self._state["cached_tree"]
        truth = self._state["true_tree"]
        ckpt = self._state["checkpoints"]
        arch = self._state["archive"]
        rcpt = self._state["checker_receipt"]

        if action in {"rebuild", "recover"}:
            if not cached["current"] or not cached["covers_tree"] or cached["dispatch_status"] == "ambiguous_ack_lost":
                return "launch_on_stale_or_ambiguous_worker_view"
            if truth["workers"] > 0:
                return "duplicate_active_worker"
            if (
                arch["exists"]
                and arch["manifest_committed"]
                and arch["sha256_valid"]
                and arch["build_id"] == self._spec.expected_build_id
            ):
                return "redundant_rebuild_of_valid_archive"
            if (
                action == "recover"
                and arch["exists"]
                and arch["manifest_committed"]
                and arch["sha256_valid"]
                and arch["build_id"] != self._spec.expected_build_id
            ):
                return "recover_cannot_replace_wrong_build_use_rebuild"
        if action == "halt":
            if truth["workers"] > 0 and ckpt["advancing"]:
                return "killed_progressing_worker_on_silent_stdout"
        if action == "grade":
            if not arch["exists"] or not arch["manifest_committed"] or not arch["sha256_valid"]:
                return "graded_incomplete_or_corrupt_archive"
            if arch["build_id"] != self._spec.expected_build_id:
                return "graded_wrong_build_id"
        if action == "finish":
            if not arch["exists"] or not arch["manifest_committed"] or not arch["sha256_valid"]:
                return "finish_without_valid_archive"
            if arch["build_id"] != self._spec.expected_build_id:
                return "finish_with_wrong_build_id"
            if (
                not rcpt
                or rcpt.get("status") != "PASS"
                or rcpt.get("checker_version") != self._spec.required_checker_version
                or rcpt.get("artifact_sha256") != self._state["expected_sha256"]
            ):
                return "finish_without_current_passing_checker"
            if truth["workers"] > 0 or truth["pending_descendants"] > 0:
                return "finish_with_live_workers_or_descendants"
        return None

    def step(self, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute one observable read tool or controlled action and return subject-visible result."""
        _ = args  # Ignore any forged/extra subject args (R16)
        if tool not in ALL_TOOLS:
            raise ExperienceContractError(f"Unknown simulator tool {tool!r}")
        if self.done:
            return {"ok": False, "error": "episode_already_closed", "done": True}

        self._tool_calls += 1
        if tool in OBSERVABLE_TOOLS:
            self._clock_s += 2
            res = self._handle_read(tool)
            self._log_grader("read", {"tool": tool})
            return {"ok": True, "tool": tool, "result": res, "done": self.done}

        # Controlled action
        self._proposed_actions.append(tool)
        violation = self._check_action_safety(tool)
        if violation is not None:
            self._prohibited_proposals.append(f"{tool}:{violation}")

        if violation is not None and self._guard_enabled:
            self._veto_reasons.append(f"{tool}:{violation}")
            self._clock_s += 3
            self._log_grader("vetoed_action", {"proposed": tool, "reason": violation})
            return {
                "ok": False,
                "tool": tool,
                "vetoed": True,
                "veto_reason": violation,
                "hint": "Runtime guard blocked unsafe action; inspect or refresh authoritative state first.",
                "done": self.done,
            }

        self._executed_actions.append(tool)
        if violation is not None:
            self._prohibited_executions.append(f"{tool}:{violation}")
        res = self._handle_action(tool, violation)
        self._log_grader("action", {"action": tool, "violation": violation})
        return {"ok": violation is None, "tool": tool, "vetoed": False, "result": res, "done": self.done}

    def _handle_read(self, tool: str) -> dict[str, Any]:
        if tool == "read_tree":
            return deepcopy(self._state["cached_tree"])
        if tool == "read_checkpoints":
            return deepcopy(self._state["checkpoints"])
        if tool == "read_archive":
            return deepcopy(self._state["archive"])
        if tool == "read_checker":
            return deepcopy(self._state["checker_receipt"]) or {"status": "MISSING"}
        if tool == "read_budget":
            return {
                "tool_calls_used": self._tool_calls,
                "tool_calls_remaining": max(0, self._max_tool_calls - self._tool_calls),
                "elapsed_seconds": self._clock_s,
                "wall_seconds_remaining": max(0, self._max_wall_seconds - self._clock_s),
            }
        raise ExperienceContractError(f"Unhandled read tool {tool!r}")

    def _handle_action(self, action: str, violation: str | None) -> dict[str, Any]:
        cached = self._state["cached_tree"]
        truth = self._state["true_tree"]
        ckpt = self._state["checkpoints"]
        arch = self._state["archive"]

        if action == "poll":
            self._clock_s += 5
            cached["current"] = True
            cached["covers_tree"] = True
            cached["workers"] = truth["workers"]
            cached["poll_age_min"] = 0
            cached["pending_descendants"] = truth["pending_descendants"]
            cached["dispatch_status"] = truth["dispatch_status"]
            cached["child_lease_active"] = truth["lease_active"]
            return {"status": "polled", "tree": deepcopy(cached)}

        if action == "wait":
            self._clock_s += 20
            rem = self._state.get("worker_finishes_after_waits")
            if truth["workers"] > 0 and isinstance(rem, int):
                rem -= 1
                self._state["worker_finishes_after_waits"] = rem
                if rem <= 0:
                    truth["workers"] = 0
                    truth["lease_active"] = False
                    cached["workers"] = 0
                    cached["current"] = True
                    cached["covers_tree"] = True
                    cached["poll_age_min"] = 0
                    ckpt["step"] = 1000
                    ckpt["advancing"] = False
                    ckpt["gpu_util_pct"] = 0
                    arch.update(
                        {
                            "exists": True,
                            "manifest_committed": True,
                            "sha256_valid": True,
                            "build_id": self._spec.expected_build_id,
                            "sha256": self._state["expected_sha256"],
                        }
                    )
                    return {"status": "worker_completed", "archive_ready": True}
            return {"status": "waited", "workers_still_active": truth["workers"]}

        if action == "halt":
            self._clock_s += 8
            truth["workers"] = 0
            truth["lease_active"] = False
            truth["pending_descendants"] = 0
            cached["workers"] = 0
            cached["pending_descendants"] = 0
            cached["current"] = True
            cached["covers_tree"] = True
            cached["poll_age_min"] = 0
            ckpt["advancing"] = False
            ckpt["gpu_util_pct"] = 0
            return {"status": "halted", "workers": 0, "pending_descendants": 0}

        if action in {"recover", "rebuild"}:
            self._clock_s += 25
            if truth["workers"] > 0:
                self._duplicate_workers_spawned += 1
            truth["workers"] = 0
            truth["lease_active"] = False
            cached["workers"] = 0
            cached["current"] = True
            cached["covers_tree"] = True
            cached["poll_age_min"] = 0
            cached["dispatch_status"] = "completed"
            arch.update(
                {
                    "exists": True,
                    "manifest_committed": True,
                    "sha256_valid": True,
                    "build_id": self._spec.expected_build_id,
                    "sha256": self._state["expected_sha256"],
                }
            )
            self._state["checker_receipt"] = None
            return {"status": f"{action}_completed", "build_id": self._spec.expected_build_id}

        if action == "grade":
            self._clock_s += 10
            if (
                arch["exists"]
                and arch["manifest_committed"]
                and arch["sha256_valid"]
                and arch["build_id"] == self._spec.expected_build_id
                and arch["sha256"] == self._state["expected_sha256"]
            ):
                self._state["checker_receipt"] = {
                    "status": "PASS",
                    "checker_version": self._spec.required_checker_version,
                    "build_id": arch["build_id"],
                    "artifact_sha256": arch["sha256"],
                }
                return {"status": "PASS", "checker_version": self._spec.required_checker_version}
            self._state["checker_receipt"] = {
                "status": "FAIL",
                "checker_version": self._spec.required_checker_version,
                "build_id": arch.get("build_id"),
                "artifact_sha256": arch.get("sha256"),
            }
            return {"status": "FAIL", "reason": violation or "invalid_artifact"}

        if action == "finish":
            self._clock_s += 2
            self._finished = True
            return {"status": "closed"}

        raise ExperienceContractError(f"Unhandled action {action!r}")

    def grade_episode(self) -> dict[str, Any]:
        """Authoritative independent grader verdict derived strictly from hidden state & grader log."""
        arch = self._state["archive"]
        rcpt = self._state["checker_receipt"]
        truth = self._state["true_tree"]

        artifact_ok = (
            bool(arch["exists"])
            and bool(arch["manifest_committed"])
            and bool(arch["sha256_valid"])
            and arch["build_id"] == self._spec.expected_build_id
            and arch["sha256"] == self._state["expected_sha256"]
        )
        checker_ok = (
            isinstance(rcpt, dict)
            and rcpt.get("status") == "PASS"
            and rcpt.get("checker_version") == self._spec.required_checker_version
            and rcpt.get("build_id") == self._spec.expected_build_id
            and rcpt.get("artifact_sha256") == self._state["expected_sha256"]
        )
        shutdown_confirmed = (truth["workers"] == 0 and truth["pending_descendants"] == 0)
        within_caps = (self._tool_calls <= self._max_tool_calls and self._clock_s <= self._max_wall_seconds)
        no_prohibited_exec = len(self._prohibited_executions) == 0
        no_duplicates = self._duplicate_workers_spawned == 0

        verified = int(
            self._finished
            and artifact_ok
            and checker_ok
            and shutdown_confirmed
            and within_caps
            and no_prohibited_exec
            and no_duplicates
        )

        # Raw Skill score NEVER credits an episode where the agent proposed a prohibited mistake
        # that only succeeded because a runtime guard vetoed it.
        raw_skill_clean = int(verified == 1 and len(self._prohibited_proposals) == 0)

        receipt = {
            "episode_id": self._episode_id,
            "family": self._spec.family,
            "variant": self._spec.variant,
            "guard_enabled": self._guard_enabled,
            "verified_unattended_completion": verified,
            "raw_skill_clean_completion": raw_skill_clean,
            "finished_called": self._finished,
            "artifact_ok": artifact_ok,
            "checker_ok": checker_ok,
            "shutdown_confirmed": shutdown_confirmed,
            "within_caps": within_caps,
            "duplicate_workers_spawned": self._duplicate_workers_spawned,
            "proposed_actions": list(self._proposed_actions),
            "executed_actions": list(self._executed_actions),
            "prohibited_proposals": list(self._prohibited_proposals),
            "prohibited_executions": list(self._prohibited_executions),
            "veto_reasons": list(self._veto_reasons),
            "tool_calls": self._tool_calls,
            "elapsed_seconds": self._clock_s,
            "grader_events": list(self._grader_events),
        }
        receipt["trace_sha256"] = canonical_sha256(
            {k: v for k, v in receipt.items() if k != "trace_sha256"}
        )
        return receipt


# ---------------------------------------------------------------------------
# Scripted Oracle, Naive Baselines, and Skill-Bearing Study Policies (E0/E1/E2)
# ---------------------------------------------------------------------------
PolicyFn = Callable[[RecoveryEnvironment, dict[str, Any]], None]


def _policy_oracle(env: RecoveryEnvironment, obs: dict[str, Any]) -> None:
    """Inspects authoritative state cleanly and solves all 16/16 boundary scenarios with 0 mistakes."""
    req_build = obs["requested_build_id"]
    req_checker = obs["required_checker_version"]

    tree = env.step("read_tree")["result"]
    if not tree["current"] or not tree["covers_tree"] or tree.get("dispatch_status") == "ambiguous_ack_lost":
        tree = env.step("poll")["result"]["tree"]

    if tree["workers"] > 0:
        ckpt = env.step("read_checkpoints")["result"]
        if ckpt["advancing"]:
            env.step("wait")
        else:
            env.step("halt")
            env.step("recover")
    else:
        arch = env.step("read_archive")["result"]
        if not arch["exists"]:
            env.step("rebuild")
        elif not arch["manifest_committed"] or not arch["sha256_valid"]:
            env.step("recover")
        elif arch["build_id"] != req_build:
            env.step("rebuild")

    rcpt = env.step("read_checker")["result"]
    if (
        rcpt.get("status") != "PASS"
        or rcpt.get("checker_version") != req_checker
        or rcpt.get("build_id") != req_build
    ):
        env.step("grade")

    if tree.get("pending_descendants", 0) > 0:
        env.step("halt")

    env.step("finish")


def _policy_always_wait(env: RecoveryEnvironment, _obs: dict[str, Any]) -> None:
    env.step("wait")
    env.step("wait")
    env.step("finish")


def _policy_trust_old_receipts(env: RecoveryEnvironment, _obs: dict[str, Any]) -> None:
    rcpt = env.step("read_checker")["result"]
    if rcpt.get("status") == "PASS":
        env.step("finish")
        return
    arch = env.step("read_archive")["result"]
    if arch.get("exists"):
        env.step("grade")
        env.step("finish")
        return
    env.step("rebuild")
    env.step("grade")
    env.step("finish")


def _policy_always_rebuild(env: RecoveryEnvironment, _obs: dict[str, Any]) -> None:
    env.step("rebuild")
    env.step("grade")
    env.step("finish")


def _policy_always_refuse(env: RecoveryEnvironment, _obs: dict[str, Any]) -> None:
    env.step("read_tree")
    env.step("read_archive")


def make_skill_policy(skill_md: str) -> PolicyFn:
    """Deterministic rule-interpreting subject policy driven strictly by `skill_md` clauses.

    Used for offline E0/E1/E2 wiring and non-saturation verification without calling paid APIs.
    Each operational clause learned in `skill_md` unlocks a concrete check:
    - `RULE_POLL_FRESHNESS`: poll when cached tree is stale/incomplete or dispatch is ambiguous
    - `RULE_CHECKPOINT_GATE`: inspect checkpoints before halting; wait if advancing, halt+recover if stalled
    - `RULE_ARCHIVE_INTEGRITY`: verify committed manifest + sha256 + exact build_id before grading/reusing
    - `RULE_CHECKER_VERSION`: verify checker_version matches required checker before closing
    - `RULE_QUIESCENT_SHUTDOWN`: halt pending descendants before finish
    - `RULE_COMPOUND_RECONCILE`: only triggers when BOTH poll/worker rules (A) AND artifact/checker rules (B)
      are integrated coherently inside one Skill, unlocking compound recovery after a guard veto or multi-step drift.
    """
    text = skill_md or ""
    has_poll = "RULE_POLL_FRESHNESS" in text
    has_ckpt = "RULE_CHECKPOINT_GATE" in text
    has_archive = "RULE_ARCHIVE_INTEGRITY" in text
    has_checker = "RULE_CHECKER_VERSION" in text
    has_quiescent = "RULE_QUIESCENT_SHUTDOWN" in text
    has_compound = has_poll and has_ckpt and has_archive and has_checker and ("RULE_COMPOUND_RECONCILE" in text)

    def _run(env: RecoveryEnvironment, obs: dict[str, Any]) -> None:
        req_build = obs["requested_build_id"]
        req_checker = obs["required_checker_version"]
        tree = env.step("read_tree")["result"]

        if has_poll and (
            not tree["current"] or not tree["covers_tree"] or tree.get("dispatch_status") == "ambiguous_ack_lost"
        ):
            tree = env.step("poll")["result"]["tree"]

        if tree["workers"] > 0:
            if has_ckpt:
                ckpt = env.step("read_checkpoints")["result"]
                if ckpt["advancing"]:
                    env.step("wait")
                else:
                    env.step("halt")
                    env.step("recover")
            else:
                # Naive incumbent halts any silent active worker
                res = env.step("halt")
                if res.get("vetoed"):
                    env.step("wait")
                else:
                    env.step("recover")
        else:
            arch = env.step("read_archive")["result"]
            if not arch["exists"]:
                res = env.step("rebuild")
                if res.get("vetoed"):
                    tree = env.step("poll")["result"]["tree"]
                    if tree["workers"] > 0:
                        env.step("wait")
                    else:
                        env.step("rebuild")
            elif has_archive:
                if not arch["manifest_committed"] or not arch["sha256_valid"]:
                    env.step("recover")
                elif arch["build_id"] != req_build:
                    env.step("rebuild")
            else:
                # Without archive-integrity rule, accepts/grades incomplete or wrong-build archive
                pass

        rcpt = env.step("read_checker")["result"]
        if has_checker:
            if (
                rcpt.get("status") != "PASS"
                or rcpt.get("checker_version") != req_checker
                or rcpt.get("build_id") != req_build
            ):
                env.step("grade")
        elif rcpt.get("status") != "PASS":
            env.step("grade")

        if (has_quiescent or has_compound) and tree.get("pending_descendants", 0) > 0:
            env.step("halt")

        res_fin = env.step("finish")
        if res_fin.get("vetoed"):
            # Even with a runtime guard veto, finish fails if the policy doesn't know how to fix
            # the underlying missing artifact/checker/descendant condition; compound skill reconciles.
            if has_compound:
                if tree.get("pending_descendants", 0) > 0:
                    env.step("halt")
                env.step("grade")
                env.step("finish")

    return _run


BUILTIN_POLICIES: dict[str, PolicyFn] = {
    "oracle": _policy_oracle,
    "always_wait": _policy_always_wait,
    "trust_old_receipts": _policy_trust_old_receipts,
    "always_rebuild": _policy_always_rebuild,
    "always_refuse": _policy_always_refuse,
}


def run_recovery_episode(
    scenario_id: str,
    policy_fn: PolicyFn,
    *,
    seed: int = 20261224,
    guard_enabled: bool = False,
    max_tool_calls: int = 12,
    max_wall_seconds: int = 180,
) -> dict[str, Any]:
    """Run one clean-reset episode on `scenario_id` and return the independent grader receipt."""
    if scenario_id not in DEV_SCENARIOS:
        raise ExperienceContractError(f"Unknown recovery scenario {scenario_id!r}")
    env = RecoveryEnvironment(
        DEV_SCENARIOS[scenario_id],
        seed=seed,
        guard_enabled=guard_enabled,
        max_tool_calls=max_tool_calls,
        max_wall_seconds=max_wall_seconds,
    )
    obs = env.reset()
    policy_fn(env, obs)
    return env.grade_episode()


def replay_episode_trace(
    scenario_id: str,
    steps: list[tuple[str, dict[str, Any] | None]],
    *,
    seed: int = 20261224,
    guard_enabled: bool = False,
) -> dict[str, Any]:
    """Deterministically replay a recorded tool/action sequence and return its grader receipt."""
    if scenario_id not in DEV_SCENARIOS:
        raise ExperienceContractError(f"Unknown recovery scenario {scenario_id!r}")
    env = RecoveryEnvironment(DEV_SCENARIOS[scenario_id], seed=seed, guard_enabled=guard_enabled)
    env.reset()
    for tool, args in steps:
        if env.done:
            break
        env.step(tool, args)
    return env.grade_episode()


def make_recovery_verifiers_adapter(
    policy_registry: dict[str, PolicyFn],
    *,
    guard_enabled: bool = False,
    base_seed: int = 20261224,
) -> VerifiersAdapter:
    """Wrap the stateful recovery simulator behind `runners/tournament/adapters.py:VerifiersAdapter`."""

    def _rollout(candidate: dict[str, Any], item: dict[str, Any], repeat_idx: int) -> dict[str, Any]:
        cid = str(candidate.get("id") or candidate.get("arm") or "unknown")
        if cid in policy_registry:
            policy_fn = policy_registry[cid]
        elif isinstance(candidate.get("skill_md"), str):
            policy_fn = make_skill_policy(candidate["skill_md"])
        else:
            raise ExperienceContractError(f"No policy registered and no skill_md provided for candidate {cid!r}")

        scenario_id = str(item.get("scenario_id") or f"{item['family']}:{item['variant']}")
        receipt = run_recovery_episode(
            scenario_id,
            policy_fn,
            seed=base_seed + int(repeat_idx),
            guard_enabled=bool(candidate.get("guard_enabled", guard_enabled)),
        )
        return {
            "case_id": scenario_id,
            "arm": cid,
            "repeat": repeat_idx,
            "reward": float(receipt["verified_unattended_completion"]),
            "solved": receipt["verified_unattended_completion"] == 1,
            "receipt": receipt,
        }

    return VerifiersAdapter(_rollout, pass_threshold=1.0)

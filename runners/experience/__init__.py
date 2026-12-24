"""Offline Techtree Experience Study contracts, replay receipts, scheduler, and CLI.

Keeps release verdicts independent from compounding verdicts:
- `contract.py`: canonical cross-language digests, scoped Observation/Lesson/Release/Study/Attempt
  records, root-family split grouping, cross-tenant denial, idempotent event ingestion,
  lesson revocation, and strict study-design validation.
- `receipts.py`: offline recovery fixture replay (`recovery-v1`) separating raw agent
  proposals from retrospective scheduling checks and verifying SHA-256 manifests before scoring.
- `schedule.py`: reproducible even Williams 8-arm balanced design (`128` cells), strict
  cell validation, family-clustered contrasts including interaction `I`, simultaneous
  familywise Bonferroni cluster-bootstrap CIs, and five synthetic arithmetic sanity patterns.
- `cli.py`: offline CLI (`replay`, `plan`) reproducing all outputs without credentials or GPU.
"""

from .contract import (
    DESIGN_SCHEMA,
    LESSON_SCHEMA,
    AttemptRecord,
    ExperienceContractError,
    LessonRecord,
    LessonStore,
    ObservationRecord,
    ReleaseRecord,
    RootFamilyRegistry,
    StudyRecord,
    canonical_json_bytes,
    canonical_sha256,
    load_study_design,
    validate_lesson_payload,
)
from .live_pilot import (
    LIVE_NATURAL_SKILLS,
    make_chat_transport,
    parse_tool_choice,
    run_live_e0_pilot,
    run_live_e1_pilot,
    run_live_e2_pilot,
    run_live_recovery_episode,
)
from .presentation import (
    assert_plain_public_copy,
    render_plain_markdown_report,
    summarize_e0_for_users,
    summarize_e1_for_users,
    summarize_e2_for_users,
)
from .receipts import (
    DEFAULT_FIXTURE_ROOT,
    replay_recovery_fixture,
    score_choices,
    verify_recovery_manifests,
    worker_check,
)
from .recovery import (
    BUILTIN_POLICIES,
    CONTROLLED_ACTIONS,
    DEV_SCENARIOS,
    OBSERVABLE_TOOLS,
    RecoveryEnvironment,
    ScenarioSpec,
    list_development_scenarios,
    make_recovery_verifiers_adapter,
    make_skill_policy,
    replay_episode_trace,
    run_recovery_episode,
)
from .schedule import (
    SYNTHETIC_PATTERNS,
    build_schedule,
    cell_key,
    plan_study_schedule,
    summarize_panel,
    synthetic_panel,
)
from .study_runner import (
    default_offline_arm_bundles,
    run_e0_calibration,
    run_e1_fixed_panel,
    run_e2_skill_vs_guard,
)

__all__ = [
    "AttemptRecord",
    "BUILTIN_POLICIES",
    "CONTROLLED_ACTIONS",
    "DEFAULT_FIXTURE_ROOT",
    "DESIGN_SCHEMA",
    "DEV_SCENARIOS",
    "ExperienceContractError",
    "LESSON_SCHEMA",
    "LIVE_NATURAL_SKILLS",
    "LessonRecord",
    "LessonStore",
    "OBSERVABLE_TOOLS",
    "ObservationRecord",
    "RecoveryEnvironment",
    "ReleaseRecord",
    "RootFamilyRegistry",
    "SYNTHETIC_PATTERNS",
    "ScenarioSpec",
    "StudyRecord",
    "assert_plain_public_copy",
    "build_schedule",
    "canonical_json_bytes",
    "canonical_sha256",
    "cell_key",
    "default_offline_arm_bundles",
    "list_development_scenarios",
    "load_study_design",
    "make_chat_transport",
    "make_recovery_verifiers_adapter",
    "make_skill_policy",
    "parse_tool_choice",
    "plan_study_schedule",
    "render_plain_markdown_report",
    "replay_episode_trace",
    "replay_recovery_fixture",
    "run_e0_calibration",
    "run_e1_fixed_panel",
    "run_e2_skill_vs_guard",
    "run_live_e0_pilot",
    "run_live_e1_pilot",
    "run_live_e2_pilot",
    "run_live_recovery_episode",
    "run_recovery_episode",
    "score_choices",
    "summarize_e0_for_users",
    "summarize_e1_for_users",
    "summarize_e2_for_users",
    "summarize_panel",
    "synthetic_panel",
    "validate_lesson_payload",
    "verify_recovery_manifests",
    "worker_check",
]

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
from .receipts import (
    DEFAULT_FIXTURE_ROOT,
    replay_recovery_fixture,
    score_choices,
    verify_recovery_manifests,
    worker_check,
)
from .schedule import (
    SYNTHETIC_PATTERNS,
    build_schedule,
    cell_key,
    plan_study_schedule,
    summarize_panel,
    synthetic_panel,
)

__all__ = [
    "AttemptRecord",
    "DEFAULT_FIXTURE_ROOT",
    "DESIGN_SCHEMA",
    "ExperienceContractError",
    "LESSON_SCHEMA",
    "LessonRecord",
    "LessonStore",
    "ObservationRecord",
    "ReleaseRecord",
    "RootFamilyRegistry",
    "SYNTHETIC_PATTERNS",
    "StudyRecord",
    "build_schedule",
    "canonical_json_bytes",
    "canonical_sha256",
    "cell_key",
    "load_study_design",
    "plan_study_schedule",
    "replay_recovery_fixture",
    "score_choices",
    "summarize_panel",
    "synthetic_panel",
    "validate_lesson_payload",
    "verify_recovery_manifests",
    "worker_check",
]

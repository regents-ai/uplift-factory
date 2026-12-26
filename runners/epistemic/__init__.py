"""Epistemic Search & Idea-Basin-Exit apparatus backed by UpliftFactory.Epistemic."""

from .backend import (
    EpistemicBackend,
    EpistemicContract,
    EpistemicError,
    run_verification_check,
    validate_verification_check,
)
from .colab_orchestrator import EpistemicColabOrchestrator
from .engines import (
    BasinExitEngine,
    BlindReviewRouter,
    ColabBurnAllocator,
    ControlEvolutionProbe,
    SaturationMonitor,
    TwoSessionReviewerCalibrator,
    validate_zero_overlap_ownership,
)
from .reviewer_gauntlet import (
    GauntletFixture,
    build_default_gauntlet_fixtures,
    compute_reviewer_utility,
    run_calibration_gauntlet,
    select_best_reviewers,
)
from .traces_loop import (
    VERIFIERS_TRACE_SCHEMA,
    TraceStore,
    VerifiersV1Trace,
    feed_failures_to_epistemic_campaign,
    mine_failure_clusters,
)

__all__ = [
    "BasinExitEngine",
    "BlindReviewRouter",
    "ColabBurnAllocator",
    "ControlEvolutionProbe",
    "EpistemicBackend",
    "EpistemicColabOrchestrator",
    "EpistemicContract",
    "EpistemicError",
    "GauntletFixture",
    "SaturationMonitor",
    "TraceStore",
    "TwoSessionReviewerCalibrator",
    "VERIFIERS_TRACE_SCHEMA",
    "VerifiersV1Trace",
    "build_default_gauntlet_fixtures",
    "compute_reviewer_utility",
    "feed_failures_to_epistemic_campaign",
    "mine_failure_clusters",
    "run_calibration_gauntlet",
    "run_verification_check",
    "select_best_reviewers",
    "validate_verification_check",
    "validate_zero_overlap_ownership",
]

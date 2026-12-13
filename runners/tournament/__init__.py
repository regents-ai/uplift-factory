"""Pluggable `uf` Tournament Runner & 60 Hz Rust->WASM Racing Suite."""

from .adapters import (
    CommandAdapter,
    EvaluatorAdapter,
    HarborOpenEnvAdapter,
    VerifiersAdapter,
    VrcRacingAdapter,
)
from .runner import (
    MatchedConditionError,
    RewardProbeError,
    SplitLeakageError,
    check_host_health,
    compute_fixed_budget_scorecard,
    record_dead_ends,
    run_tournament,
    schedule_abba,
    verify_matched_conditions,
)
from .vrc_sim import (
    HELD_OUT_TRACK_IDS,
    OBS_LEN,
    RUST_DRIVER_BODIES,
    TRACKS,
    WORKING_TRACK_IDS,
    RacingEnv,
    compile_rust_driver_to_wasm,
    evaluate_driver_on_track,
    evaluate_rust_driver_suite,
    get_rust_driver_source,
)

__all__ = [
    "CommandAdapter",
    "EvaluatorAdapter",
    "HELD_OUT_TRACK_IDS",
    "HarborOpenEnvAdapter",
    "MatchedConditionError",
    "OBS_LEN",
    "RUST_DRIVER_BODIES",
    "RacingEnv",
    "RewardProbeError",
    "SplitLeakageError",
    "TRACKS",
    "VerifiersAdapter",
    "VrcRacingAdapter",
    "WORKING_TRACK_IDS",
    "check_host_health",
    "compile_rust_driver_to_wasm",
    "compute_fixed_budget_scorecard",
    "evaluate_driver_on_track",
    "evaluate_rust_driver_suite",
    "get_rust_driver_source",
    "record_dead_ends",
    "run_tournament",
    "schedule_abba",
    "verify_matched_conditions",
]

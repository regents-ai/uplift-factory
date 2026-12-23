"""Architecture-aware lossless speculative drafter synthesis for Uplift Factory."""

from .ngram_index import NgramIndex
from .paired_bench import (
    BENCHMARK_SCHEMA_VERSION,
    audit_lossless_parity,
    summarize_paired_benchmark,
)
from .router import (
    DRAFTER_STRATEGIES,
    SCHEMA_VERSION as PLAN_SCHEMA_VERSION,
    ModelArchitectureProfile,
    estimate_specdec_speedup,
    inspect_model_config,
    recommend_block_tap_layers,
    recommend_early_exit_depths,
    route_drafter_synthesis,
)

__all__ = [
    "BENCHMARK_SCHEMA_VERSION",
    "DRAFTER_STRATEGIES",
    "ModelArchitectureProfile",
    "NgramIndex",
    "PLAN_SCHEMA_VERSION",
    "audit_lossless_parity",
    "estimate_specdec_speedup",
    "inspect_model_config",
    "recommend_block_tap_layers",
    "recommend_early_exit_depths",
    "route_drafter_synthesis",
    "summarize_paired_benchmark",
]

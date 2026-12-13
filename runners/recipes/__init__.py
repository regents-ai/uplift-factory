"""Composable 3-layer TOML recipes, train-serve parity contracts, and preflight fit checks."""

from .composer import (
    CATALOG_SCHEMA_VERSION,
    FORBIDDEN_CATALOG_KEYS,
    build_recipe_catalog,
    compose_recipe_files,
    deep_merge,
    parse_dotted_overrides,
)
from .parity_contract import (
    ParityCheckReport,
    TrainServeParityContract,
    run_tool_call_smoke_check,
    validate_train_serve_parity,
)
from .preflight_fit import (
    PreflightFitReport,
    build_remote_fake_fit_driver,
    check_completion_only_survival,
    estimate_vram_fit,
    run_preflight_fit,
)

__all__ = [
    "CATALOG_SCHEMA_VERSION",
    "FORBIDDEN_CATALOG_KEYS",
    "ParityCheckReport",
    "PreflightFitReport",
    "TrainServeParityContract",
    "build_recipe_catalog",
    "build_remote_fake_fit_driver",
    "check_completion_only_survival",
    "compose_recipe_files",
    "deep_merge",
    "estimate_vram_fit",
    "parse_dotted_overrides",
    "run_preflight_fit",
    "run_tool_call_smoke_check",
    "validate_train_serve_parity",
]

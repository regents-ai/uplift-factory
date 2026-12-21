"""Prime-RL-inspired RL primitives for Uplift Factory: IPO loss, 3-weight wire (OPD/OPSD/GRPO), length penalty."""

from .algo_wire import (
    FrozenModelConfig,
    TokenTrainingSample,
    compile_echo_sample,
    compile_grpo_group,
    compile_opd_sample,
    compile_opsd_sample,
    compile_reinforce_k_group,
    compile_sft_sample,
    compute_three_component_loss,
)
from .ipo_loss import (
    IPODiagnostics,
    compute_ipo_mask,
    compute_ipo_vs_icepop_diagnostics,
    ipo_policy_loss,
    reinforce_k_policy_loss,
    replay_eps_calibration,
)
from .length_penalty import (
    InflightConcurrencyGuard,
    LengthPenaltyConfig,
    apply_pass_rate_scaled_length_penalty,
)

__all__ = [
    "FrozenModelConfig",
    "IPODiagnostics",
    "InflightConcurrencyGuard",
    "LengthPenaltyConfig",
    "TokenTrainingSample",
    "apply_pass_rate_scaled_length_penalty",
    "compile_echo_sample",
    "compile_grpo_group",
    "compile_opd_sample",
    "compile_opsd_sample",
    "compile_reinforce_k_group",
    "compile_sft_sample",
    "compute_ipo_mask",
    "compute_ipo_vs_icepop_diagnostics",
    "compute_three_component_loss",
    "ipo_policy_loss",
    "reinforce_k_policy_loss",
    "replay_eps_calibration",
]

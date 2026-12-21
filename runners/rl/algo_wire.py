"""Algorithm-Blind 3-Weight Wire Protocol + OPD / OPSD / GRPO / SFT / Echo (`runners/rl/algo_wire.py`).

Implements Lesson 5 from Prime Intellect's `prime-rl/algorithms.md`:
  - The trainer is strictly **algorithm-blind**: every sample on the wire carries per-token
    `(rl_weights, ce_weights, ref_kl_weights, advantages, inference_logprobs, ref_logprobs)`
    and the trainer computes a global-token-normalized 3-component loss (`rl + ce + ref_kl`).
  - Adding `grpo`, `sft`, `opd` (On-Policy Distillation from a frozen teacher endpoint),
    `opsd` (On-Policy Self-Distillation from the live policy conditioned on a demonstration),
    or `echo` (weighted CE on observation tokens) happens purely on the orchestrator side.
  - `FrozenModelConfig` structurally forbids setting `"policy"` as an `opd` teacher (which would
    produce an identically-zero KL).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Sequence

from .ipo_loss import ipo_policy_loss, reinforce_k_policy_loss


@dataclass(frozen=True)
class FrozenModelConfig:
    """Typed external frozen OpenAI-compatible teacher/reference endpoint (never 'policy')."""

    name: str
    base_url: str
    api_key_env: str = "OPENAI_API_KEY"

    def __post_init__(self) -> None:
        if self.name.strip().lower() == "policy" or not self.name.strip():
            raise ValueError("FrozenModelConfig.name must be a frozen model identifier, never 'policy'.")
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError(f"FrozenModelConfig.base_url must be http(s)://..., got {self.base_url!r}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TokenTrainingSample:
    """Algorithm-blind wire sample consumed identically by any trainer regardless of algorithm."""

    sample_id: str
    algorithm: str
    token_ids: list[int]
    rl_weights: list[float]
    ce_weights: list[float]
    ref_kl_weights: list[float]
    advantages: list[float]
    inference_logprobs: list[float]
    ref_logprobs: list[float] | None = None
    observation_mask: list[bool] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        n = len(self.token_ids)
        for fname in ("rl_weights", "ce_weights", "ref_kl_weights", "advantages", "inference_logprobs"):
            arr = getattr(self, fname)
            if len(arr) != n:
                raise ValueError(f"Wire field {fname} length {len(arr)} != token_ids length {n}")
        if self.ref_logprobs is not None and len(self.ref_logprobs) != n:
            raise ValueError(f"ref_logprobs length {len(self.ref_logprobs)} != {n}")
        if any(w > 0.0 for w in self.ref_kl_weights) and self.ref_logprobs is None:
            raise ValueError("Non-zero ref_kl_weights require ref_logprobs on the wire.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compile_grpo_group(
    group_id: str,
    rollouts: list[dict[str, Any]],
    *,
    std_normalize: bool = False,
    ref_kl_coef: float = 0.0,
) -> list[TokenTrainingSample]:
    """Compile a group of rollouts into GRPO/Dr.GRPO wire samples (unbiased Dr.GRPO default: std_normalize=False)."""
    if not rollouts:
        return []
    rewards = [float(r["reward"]) for r in rollouts]
    mean_r = sum(rewards) / len(rewards)
    var_r = sum((r - mean_r) ** 2 for r in rewards) / max(1, len(rewards))
    std_r = math.sqrt(var_r) if std_normalize and var_r > 1e-12 else 1.0

    samples: list[TokenTrainingSample] = []
    for idx, r in enumerate(rollouts):
        tids = list(r["token_ids"])
        n = len(tids)
        obs_mask = list(r.get("observation_mask") or [False] * n)
        adv_val = (float(r["reward"]) - mean_r) / max(1e-8, std_r)
        action_w = [0.0 if is_obs else 1.0 for is_obs in obs_mask]
        ref_lp = r.get("ref_logprobs")
        kl_w = [ref_kl_coef * w if ref_lp is not None else 0.0 for w in action_w]
        s = TokenTrainingSample(
            sample_id=f"{group_id}:{idx}",
            algorithm="grpo",
            token_ids=tids,
            rl_weights=action_w,
            ce_weights=[0.0] * n,
            ref_kl_weights=kl_w,
            advantages=[adv_val] * n,
            inference_logprobs=list(r["inference_logprobs"]),
            ref_logprobs=list(ref_lp) if ref_lp is not None else None,
            observation_mask=obs_mask,
            metadata={"reward": float(r["reward"]), "group_mean": mean_r},
        )
        s.validate()
        samples.append(s)
    return samples


def compile_sft_sample(
    sample_id: str,
    token_ids: Sequence[int],
    *,
    observation_mask: Sequence[bool] | None = None,
    ce_weight: float = 1.0,
) -> TokenTrainingSample:
    """Compile a supervised completion-only demonstration into the identical 3-weight wire format."""
    tids = list(token_ids)
    n = len(tids)
    obs = list(observation_mask) if observation_mask is not None else [False] * n
    ce_w = [0.0 if is_obs else float(ce_weight) for is_obs in obs]
    s = TokenTrainingSample(
        sample_id=sample_id,
        algorithm="sft",
        token_ids=tids,
        rl_weights=[0.0] * n,
        ce_weights=ce_w,
        ref_kl_weights=[0.0] * n,
        advantages=[0.0] * n,
        inference_logprobs=[0.0] * n,
        ref_logprobs=None,
        observation_mask=obs,
    )
    s.validate()
    return s


def compile_opd_sample(
    sample_id: str,
    *,
    teacher: FrozenModelConfig,
    token_ids: Sequence[int],
    student_inference_logprobs: Sequence[float],
    teacher_prefill_logprobs: Sequence[float],
    observation_mask: Sequence[bool] | None = None,
    kl_weight: float = 1.0,
    outcome_reward_advantage: float = 0.0,
    rl_weight: float = 0.0,
) -> TokenTrainingSample:
    """Compile On-Policy Distillation (OPD): student generates rollouts, frozen teacher scores prefill logprobs.

    Distills student toward frozen teacher via reverse KL (`ref_kl_weights`) on the student's own
    on-policy rollouts (optionally blended with outcome-reward RL advantages).
    """
    if not isinstance(teacher, FrozenModelConfig):
        raise TypeError("OPD requires a typed FrozenModelConfig teacher (never 'policy').")
    tids = list(token_ids)
    n = len(tids)
    obs = list(observation_mask) if observation_mask is not None else [False] * n
    act = [0.0 if is_obs else 1.0 for is_obs in obs]
    s = TokenTrainingSample(
        sample_id=sample_id,
        algorithm="opd",
        token_ids=tids,
        rl_weights=[float(rl_weight) * w for w in act],
        ce_weights=[0.0] * n,
        ref_kl_weights=[float(kl_weight) * w for w in act],
        advantages=[float(outcome_reward_advantage)] * n,
        inference_logprobs=list(student_inference_logprobs),
        ref_logprobs=list(teacher_prefill_logprobs),
        observation_mask=obs,
        metadata={"teacher": teacher.to_dict()},
    )
    s.validate()
    return s


def compile_opsd_sample(
    sample_id: str,
    *,
    token_ids: Sequence[int],
    student_inference_logprobs: Sequence[float],
    conditioned_live_policy_logprobs: Sequence[float],
    observation_mask: Sequence[bool] | None = None,
    kl_weight: float = 1.0,
) -> TokenTrainingSample:
    """Compile On-Policy Self-Distillation (OPSD): live policy conditioned on a demonstration scores student rollouts."""
    tids = list(token_ids)
    n = len(tids)
    obs = list(observation_mask) if observation_mask is not None else [False] * n
    act = [0.0 if is_obs else 1.0 for is_obs in obs]
    s = TokenTrainingSample(
        sample_id=sample_id,
        algorithm="opsd",
        token_ids=tids,
        rl_weights=[0.0] * n,
        ce_weights=[0.0] * n,
        ref_kl_weights=[float(kl_weight) * w for w in act],
        advantages=[0.0] * n,
        inference_logprobs=list(student_inference_logprobs),
        ref_logprobs=list(conditioned_live_policy_logprobs),
        observation_mask=obs,
        metadata={"self_distillation": True},
    )
    s.validate()
    return s


def compile_echo_sample(
    sample_id: str,
    *,
    token_ids: Sequence[int],
    inference_logprobs: Sequence[float],
    observation_mask: Sequence[bool],
    advantage: float,
    observation_ce_weight: float = 0.1,
) -> TokenTrainingSample:
    """Compile `echo`: RL loss on action tokens + weighted CE loss on environment observation tokens."""
    tids = list(token_ids)
    n = len(tids)
    obs = list(observation_mask)
    rl_w = [0.0 if is_obs else 1.0 for is_obs in obs]
    ce_w = [float(observation_ce_weight) if is_obs else 0.0 for is_obs in obs]
    s = TokenTrainingSample(
        sample_id=sample_id,
        algorithm="echo",
        token_ids=tids,
        rl_weights=rl_w,
        ce_weights=ce_w,
        ref_kl_weights=[0.0] * n,
        advantages=[float(advantage)] * n,
        inference_logprobs=list(inference_logprobs),
        ref_logprobs=None,
        observation_mask=obs,
    )
    s.validate()
    return s


def compile_reinforce_k_group(
    group_id: str,
    rollouts: list[dict[str, Any]],
    *,
    std_normalize: bool = False,
    kl_beta: float = 0.05,
    ref_kl_coef: float = 0.0,
) -> list[TokenTrainingSample]:
    """Compile an asynchronous REINFORCE-K rollout group onto the algorithm-blind wire.

    Uses group-centered advantages (default `std_normalize=False`, Dr.GRPO/REINFORCE style)
    and stores `kl_beta` in sample metadata so the trainer applies rollout-referenced KL
    against `inference_logprobs` without needing a separate frozen reference model pass.
    """
    samples = compile_grpo_group(
        group_id,
        rollouts,
        std_normalize=std_normalize,
        ref_kl_coef=ref_kl_coef,
    )
    for s in samples:
        s.algorithm = "reinforce_k"
        s.metadata["reinforce_k_kl_beta"] = float(kl_beta)
    return samples


def compute_three_component_loss(
    samples: list[TokenTrainingSample],
    trainer_logprobs_per_sample: list[Sequence[float]],
    *,
    ipo_eps: float = 0.3,
    policy_loss_mode: str = "ipo",
    reinforce_k_beta: float = 0.05,
    reinforce_k_estimator: str = "k3",
) -> dict[str, Any]:
    """Algorithm-blind global-token-normalized 3-component loss (`rl + ce + ref_kl`) with IPO or REINFORCE-K."""
    if policy_loss_mode not in ("ipo", "reinforce_k"):
        raise ValueError(f"policy_loss_mode must be 'ipo' or 'reinforce_k'; got {policy_loss_mode!r}")
    if len(samples) != len(trainer_logprobs_per_sample):
        raise ValueError("samples and trainer_logprobs_per_sample length mismatch")

    rl_lp_t: list[float] = []
    rl_lp_i: list[float] = []
    rl_adv: list[float] = []
    rl_w: list[float] = []

    ce_num = 0.0
    ce_den = 0.0
    kl_num = 0.0
    kl_den = 0.0

    for s, t_lps in zip(samples, trainer_logprobs_per_sample):
        s.validate()
        if len(t_lps) != len(s.token_ids):
            raise ValueError(f"Sample {s.sample_id}: trainer logprobs len {len(t_lps)} != {len(s.token_ids)}")
        ref_lps = s.ref_logprobs
        for idx, lp_t in enumerate(t_lps):
            if s.rl_weights[idx] > 0.0:
                rl_lp_t.append(float(lp_t))
                rl_lp_i.append(float(s.inference_logprobs[idx]))
                rl_adv.append(float(s.advantages[idx]))
                rl_w.append(float(s.rl_weights[idx]))
            if s.ce_weights[idx] > 0.0:
                ce_num += -float(s.ce_weights[idx]) * float(lp_t)
                ce_den += float(s.ce_weights[idx])
            if s.ref_kl_weights[idx] > 0.0 and ref_lps is not None:
                # Reverse KL (student -> teacher/ref) via non-negative Schulman k3 estimator
                diff = float(ref_lps[idx]) - float(lp_t)
                ratio = math.exp(max(-20.0, min(20.0, diff)))
                kl_tok = max(0.0, ratio - 1.0 - diff)
                kl_num += float(s.ref_kl_weights[idx]) * kl_tok
                kl_den += float(s.ref_kl_weights[idx])

    if rl_lp_t:
        if policy_loss_mode == "reinforce_k":
            rl_res = reinforce_k_policy_loss(
                rl_lp_t,
                rl_lp_i,
                rl_adv,
                token_weights=rl_w,
                kl_beta=reinforce_k_beta,
                kl_estimator=reinforce_k_estimator,
            )
        else:
            rl_res = ipo_policy_loss(rl_lp_t, rl_lp_i, rl_adv, token_weights=rl_w, eps=ipo_eps)
    else:
        rl_res = {"loss": 0.0, "masked_fraction": 0.0, "active_weight_sum": 0.0}
    ce_loss = ce_num / ce_den if ce_den > 0.0 else 0.0
    ref_kl_loss = kl_num / kl_den if kl_den > 0.0 else 0.0
    total_loss = float(rl_res["loss"]) + ce_loss + ref_kl_loss
    out = {
        "total_loss": round(total_loss, 6),
        "rl_loss": round(float(rl_res["loss"]), 6),
        "ce_loss": round(ce_loss, 6),
        "ref_kl_loss": round(ref_kl_loss, 6),
        "policy_loss_mode": policy_loss_mode,
        "ipo_masked_fraction": rl_res["masked_fraction"],
        "rl_active_tokens": rl_res["active_weight_sum"],
        "ce_active_tokens": round(ce_den, 4),
        "ref_kl_active_tokens": round(kl_den, 4),
    }
    if policy_loss_mode == "reinforce_k":
        out["rollout_kl_loss"] = rl_res.get("rollout_kl_loss", 0.0)
        out["is_ratio_variance"] = rl_res.get("is_ratio_variance", 0.0)
        out["effective_sample_size_ratio"] = rl_res.get("effective_sample_size_ratio", 1.0)
    return out

"""Pass-Rate-Scaled Linear Length Penalty & Hung-Rollout Concurrency Guard (`runners/rl/length_penalty.py`).

Implements Lesson 6 from Prime Intellect's `recipes/data/rl/swe.toml`:
  - Applies a small linear penalty on output tokens, input tokens, and turns **scaled by the
    group's pass rate** so concise winning episodes beat verbose winning episodes inside mixed
    groups WITHOUT penalizing exploration on hard prompts where pass_rate == 0!
  - Directly solves the `+83.6`-word verbosity drift observed in Track T2 Wave-2 Seed 2 Dr.GRPO.
  - Enforces `max_inflight` KV cache concurrency caps and `rollout_timeout_sec` so hung sandboxes
    never starve an async RL pipeline.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class LengthPenaltyConfig:
    num_output_tokens_weight: float = 0.01
    num_input_tokens_weight: float = 0.01
    num_turns_weight: float = 0.01
    pass_rate_scaled: bool = True
    pass_threshold: float = 0.5
    max_output_tokens: int = 4096
    max_input_tokens: int = 32768
    max_turns: int = 32

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def apply_pass_rate_scaled_length_penalty(
    group_rollouts: list[dict[str, Any]],
    cfg: LengthPenaltyConfig | None = None,
) -> list[dict[str, Any]]:
    """Shape rewards in a GRPO group with a pass-rate-scaled linear length/turn penalty.

    Each rollout dict expects: `reward` (float), `output_tokens` (int), and optional
    `input_tokens` (int), `turns` (int).
    """
    c = cfg or LengthPenaltyConfig()
    if not group_rollouts:
        return []

    passes = [1.0 if float(r.get("reward", 0.0)) >= c.pass_threshold else 0.0 for r in group_rollouts]
    pass_rate = sum(passes) / len(passes)
    scale = pass_rate if c.pass_rate_scaled else 1.0

    shaped: list[dict[str, Any]] = []
    for r in group_rollouts:
        raw_r = float(r.get("reward", 0.0))
        out_frac = min(1.0, max(0.0, float(r.get("output_tokens", 0)) / max(1, c.max_output_tokens)))
        in_frac = min(1.0, max(0.0, float(r.get("input_tokens", 0)) / max(1, c.max_input_tokens)))
        turn_frac = min(1.0, max(0.0, float(r.get("turns", 0)) / max(1, c.max_turns)))
        penalty = scale * (
            c.num_output_tokens_weight * out_frac
            + c.num_input_tokens_weight * in_frac
            + c.num_turns_weight * turn_frac
        )
        out_r = dict(r)
        out_r["raw_reward"] = raw_r
        out_r["length_penalty"] = round(penalty, 6)
        out_r["group_pass_rate"] = round(pass_rate, 4)
        out_r["shaped_reward"] = round(raw_r - penalty, 6)
        shaped.append(out_r)
    return shaped


class InflightConcurrencyGuard:
    """Tracks active rollouts against KV-cache `max_inflight` cap and reaps hung episodes."""

    def __init__(self, *, max_inflight: int = 768, rollout_timeout_sec: float = 3600.0) -> None:
        if max_inflight <= 0:
            raise ValueError("max_inflight must be > 0")
        if rollout_timeout_sec <= 0:
            raise ValueError("rollout_timeout_sec must be > 0")
        self.max_inflight = int(max_inflight)
        self.rollout_timeout_sec = float(rollout_timeout_sec)
        self._active: dict[str, float] = {}
        self.timed_out_ids: list[str] = []

    @property
    def active_count(self) -> int:
        return len(self._active)

    def reap_hung(self, now_sec: float) -> list[str]:
        expired = [rid for rid, started in self._active.items() if (now_sec - started) > self.rollout_timeout_sec]
        for rid in expired:
            del self._active[rid]
            self.timed_out_ids.append(rid)
        return expired

    def try_admit(self, rollout_id: str, now_sec: float) -> bool:
        self.reap_hung(now_sec)
        if rollout_id in self._active:
            return True
        if len(self._active) >= self.max_inflight:
            return False
        self._active[rollout_id] = float(now_sec)
        return True

    def finish(self, rollout_id: str) -> None:
        self._active.pop(rollout_id, None)

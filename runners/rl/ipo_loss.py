"""IPO (Total-Variation) Off-Policy Mismatch Loss & Epsilon Replay Calibrator (`runners/rl/ipo_loss.py`).

Implements Prime Intellect's IPO off-policy mismatch mask (`|pi_train(y_t) - pi_infer(y_t)| > eps`,
default `eps = 0.3`), replacing ratio-based IcePop (`pi_train / pi_infer not in [alpha, beta]`).

Why IPO beats IcePop in async RL (documented on GLM-4.5-Air 100B SWE RL, `max_staleness = 64`):
  - Ratio masking over-masks rare tokens (`0.01 -> 0.06` has ratio 6x but moved only 0.05 mass)
  - Ratio masking fails to mask high-probability tokens that collapsed (`0.90 -> 0.20` has ratio 0.22
    inside `[0.2, 5]` despite losing 0.70 probability mass!), causing KL explosion after ~1,200 steps.
  - IPO masks uniformly on total-variation distance `|pi_train - pi_infer| > eps` (double-sided,
    independent of advantage sign), masking ~0.25% tail tokens at `eps = 0.3` and stabilizing KL.

Supports both pure-Python sequences (zero external dependencies for fast offline unit tests and
replay calibration) and optional PyTorch tensors when `torch` is installed on GPU workers.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class IPODiagnostics:
    eps: float
    total_tokens: int
    ipo_masked_tokens: int
    ipo_masked_fraction: float
    icepop_masked_tokens: int
    icepop_masked_fraction: float
    mean_tv_distance: float
    max_tv_distance: float
    approx_mismatch_kl: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_ipo_mask(
    trainer_logprobs: Sequence[float],
    inference_logprobs: Sequence[float],
    *,
    eps: float = 0.3,
) -> list[bool]:
    """Return True for tokens that MUST BE MASKED (`|exp(lp_train) - exp(lp_infer)| > eps`)."""
    if eps <= 0.0 or eps >= 1.0:
        raise ValueError(f"IPO eps must be in (0, 1); got {eps}")
    if len(trainer_logprobs) != len(inference_logprobs):
        raise ValueError("trainer_logprobs and inference_logprobs must have equal length")
    return [abs(math.exp(lt) - math.exp(li)) > eps for lt, li in zip(trainer_logprobs, inference_logprobs)]


def compute_ipo_vs_icepop_diagnostics(
    trainer_logprobs: Sequence[float],
    inference_logprobs: Sequence[float],
    *,
    eps: float = 0.3,
    icepop_alpha: float = 0.2,
    icepop_beta: float = 5.0,
) -> IPODiagnostics:
    """Compare IPO total-variation masking vs IcePop ratio masking and compute mismatch KL."""
    n = len(trainer_logprobs)
    if n == 0:
        return IPODiagnostics(eps, 0, 0, 0.0, 0, 0.0, 0.0, 0.0, 0.0)
    if n != len(inference_logprobs):
        raise ValueError("Logprob length mismatch")

    ipo_masked = 0
    ice_masked = 0
    tv_sum = 0.0
    tv_max = 0.0
    kl_sum = 0.0
    for lt, li in zip(trainer_logprobs, inference_logprobs):
        pt = math.exp(lt)
        pi = math.exp(li)
        tv = abs(pt - pi)
        tv_sum += tv
        if tv > tv_max:
            tv_max = tv
        if tv > eps:
            ipo_masked += 1
        ratio = math.exp(max(-40.0, min(40.0, lt - li)))
        if ratio < icepop_alpha or ratio > icepop_beta:
            ice_masked += 1
        # Schulman k3 non-negative KL estimator on inference-sampled tokens: r - 1 - log(r)
        kl_sum += max(0.0, ratio - 1.0 - (lt - li))

    return IPODiagnostics(
        eps=eps,
        total_tokens=n,
        ipo_masked_tokens=ipo_masked,
        ipo_masked_fraction=round(ipo_masked / n, 6),
        icepop_masked_tokens=ice_masked,
        icepop_masked_fraction=round(ice_masked / n, 6),
        mean_tv_distance=round(tv_sum / n, 6),
        max_tv_distance=round(tv_max, 6),
        approx_mismatch_kl=round(kl_sum / n, 6),
    )


def ipo_policy_loss(
    trainer_logprobs: Sequence[float],
    inference_logprobs: Sequence[float],
    advantages: Sequence[float],
    *,
    token_weights: Sequence[float] | None = None,
    eps: float = 0.3,
) -> dict[str, Any]:
    """Compute IPO-masked off-policy importance-sampled RL loss (supports Python floats or PyTorch tensors)."""
    # PyTorch tensor fast path (differentiable!) when called inside GPU training loop
    try:
        import torch  # type: ignore[import-not-found]

        if isinstance(trainer_logprobs, torch.Tensor):
            inf_lp = inference_logprobs if isinstance(inference_logprobs, torch.Tensor) else torch.as_tensor(inference_logprobs, device=trainer_logprobs.device, dtype=trainer_logprobs.dtype)
            adv = advantages if isinstance(advantages, torch.Tensor) else torch.as_tensor(advantages, device=trainer_logprobs.device, dtype=trainer_logprobs.dtype)
            w = (
                torch.ones_like(trainer_logprobs)
                if token_weights is None
                else (token_weights if isinstance(token_weights, torch.Tensor) else torch.as_tensor(token_weights, device=trainer_logprobs.device, dtype=trainer_logprobs.dtype))
            )
            probs_diff = (torch.exp(trainer_logprobs) - torch.exp(inf_lp)).abs()
            keep_mask = (probs_diff <= eps).to(trainer_logprobs.dtype)
            # Detached importance ratio for gradient stability on retained tokens (CISPO / IPO style)
            ratio = torch.exp((trainer_logprobs - inf_lp).clamp(-20.0, 20.0)).detach()
            eff_w = w * keep_mask
            denom = eff_w.sum().clamp_min(1.0)
            loss = -(eff_w * ratio * adv * trainer_logprobs).sum() / denom
            masked_frac = float((1.0 - keep_mask).mean().item())
            return {"loss": loss, "masked_fraction": masked_frac, "active_weight_sum": float(eff_w.sum().item())}
    except ImportError:
        pass

    n = len(trainer_logprobs)
    if n == 0:
        return {"loss": 0.0, "masked_fraction": 0.0, "active_weight_sum": 0.0}
    w_seq = [1.0] * n if token_weights is None else list(token_weights)
    masked = compute_ipo_mask(trainer_logprobs, inference_logprobs, eps=eps)

    loss_num = 0.0
    w_sum = 0.0
    n_masked = 0
    for lt, li, adv, w, is_m in zip(trainer_logprobs, inference_logprobs, advantages, w_seq, masked):
        if is_m:
            n_masked += 1
            continue
        if w <= 0.0:
            continue
        ratio = math.exp(max(-20.0, min(20.0, lt - li)))
        loss_num += -(w * ratio * adv * lt)
        w_sum += w
    return {
        "loss": loss_num / max(1.0, w_sum),
        "masked_fraction": round(n_masked / n, 6),
        "active_weight_sum": round(w_sum, 6),
    }


def replay_eps_calibration(
    trainer_logprobs: Sequence[float],
    inference_logprobs: Sequence[float],
    *,
    candidates: Sequence[float] = (0.1, 0.2, 0.3, 0.4, 0.5),
    target_mask_fraction: float = 0.0025,
) -> dict[str, Any]:
    """Replay logged token probabilities to pick IPO `eps` without running a full multi-run sweep."""
    table = []
    best_eps = 0.3
    best_dist = float("inf")
    for eps in candidates:
        diag = compute_ipo_vs_icepop_diagnostics(trainer_logprobs, inference_logprobs, eps=float(eps))
        dist = abs(diag.ipo_masked_fraction - target_mask_fraction)
        if dist < best_dist:
            best_dist = dist
            best_eps = float(eps)
        table.append(
            {
                "eps": float(eps),
                "masked_fraction": diag.ipo_masked_fraction,
                "masked_tokens": diag.ipo_masked_tokens,
            }
        )
    return {
        "recommended_eps": best_eps,
        "target_mask_fraction": target_mask_fraction,
        "total_tokens": len(trainer_logprobs),
        "sweep": table,
    }

"""Starter baseline PD driver (slow constant 22 m/s, fails target lap time)."""


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def drive(obs: list[float]) -> tuple[float, float, float, float]:
    v = obs[0] * 80.0
    d_norm = obs[1]
    head_err = obs[2]
    cur_k = obs[8]
    steer = _clamp(cur_k * 22.22 - head_err * 2.4 - d_norm * 0.55, -1.0, 1.0)
    target_v = 22.0
    if v < target_v:
        return (_clamp((target_v - v) * 0.16, 0.0, 1.0), 0.0, steer, 0.0)
    return (0.0, _clamp((v - target_v) * 0.18, 0.0, 1.0), steer, 0.0)

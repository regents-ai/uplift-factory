#!/bin/bash
set -euo pipefail
cat > /app/driver.py <<'PYEOF'
"""Physics-optimal backward-pass grip-circle driver."""
import math


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def drive(obs: list[float]) -> tuple[float, float, float, float]:
    v, d_norm, head_err, slip, boost_charge, cur_k, cur_g = (
        obs[0] * 80.0, obs[1], obs[2], obs[3], obs[5], obs[8], obs[9]
    )
    mu_g = 13.05
    v_prof = [84.8] * 33
    if abs(cur_k) > 0.0003:
        v_prof[0] = min(v_prof[0], math.sqrt((mu_g * 0.975) / abs(cur_k)))
    for i in range(32):
        k_abs = abs(obs[10 + i])
        if k_abs > 0.0003:
            v_prof[i + 1] = min(v_prof[i + 1], math.sqrt((mu_g * 0.975) / k_abs))
    for j in range(32, 0, -1):
        k_prev = abs(cur_k) if j == 1 else abs(obs[10 + j - 2])
        g_prev = cur_g if j == 1 else obs[42 + j - 2]
        a_lat_est = v_prof[j] * v_prof[j] * k_prev
        rem_sq = mu_g * mu_g - a_lat_est * a_lat_est
        tire_decel = math.sqrt(rem_sq) if rem_sq > 1.0 else 1.0
        decel = _clamp(tire_decel + g_prev * 9.81, 6.0, 17.0)
        v_prof[j - 1] = min(v_prof[j - 1], math.sqrt(v_prof[j] * v_prof[j] + 2.0 * decel * 5.0))

    target_v = v_prof[0]
    target_d = _clamp(cur_k * 52.0 + obs[10] * 26.0 - obs[20] * 8.0, -0.79, 0.79)
    steer = _clamp(cur_k * 22.22 - head_err * 3.60 - (d_norm - target_d) * 0.95, -1.0, 1.0)
    a_lat_now = v * v * abs(cur_k)
    rem_now_sq = mu_g * mu_g - a_lat_now * a_lat_now
    a_long_avail = math.sqrt(rem_now_sq) if rem_now_sq > 0.0 else 0.5
    if v > target_v + 0.15:
        t, b = 0.0, _clamp((v - target_v) * 0.50, 0.0, _clamp(a_long_avail / 25.0 + 0.18, 0.18, 1.0))
    else:
        t_cap = _clamp(a_long_avail / 15.2, 0.15, 1.0)
        t, b = _clamp((target_v - v) * 0.65 + 0.45, 0.0, t_cap), 0.0
    low_curve_ahead = abs(obs[10]) < 0.012 and abs(obs[12]) < 0.013
    need_power = (v < target_v - 0.4) or (cur_g > 0.008 and v < target_v - 0.05)
    boost = 1.0 if (b == 0.0 and t > 0.62 and abs(slip) < 0.04 and boost_charge > 0.05 and low_curve_ahead and need_power) else 0.0
    return (t, b, steer, boost)
PYEOF

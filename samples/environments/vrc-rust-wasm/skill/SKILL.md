# Vercel Racing 60 Hz Physics-Optimal Driver Skill

Use this guide when optimizing a deterministic 60 Hz racing controller (`dt = 1/60 s`) consuming a 2,048-float observation vector and returning `(throttle, brake, steering, boost)`.

## Observation Layout (`obs[0..2047]`)
- `obs[0]`: normalized forward speed (`v / 80.0` m/s)
- `obs[1]`: normalized lateral offset (`d / half_width`, `-1` left edge .. `+1` right edge)
- `obs[2]`: heading error relative to centerline tangent (rad)
- `obs[3]`: tire slip angle (rad)
- `obs[5]`: nitro boost charge (`[0, 1]`)
- `obs[8]`: local track curvature `k` (1/m)
- `obs[9]`: local elevation grade (rad; negative = downhill, positive = uphill)
- `obs[10..41]`: 32-point forward curvature lookahead (`+5m .. +160m`)
- `obs[42..73]`: 32-point forward elevation grade lookahead (`+5m .. +160m`)

## Core Physics Rules
1. **Backward-Pass Braking Envelope:** Compute corner-speed limits `v_c[i] = sqrt(mu_g / |k[i]|)` across all 32 lookahead stations, then sweep backwards `j = 31 -> 0` using grade-compensated deceleration (`decel = clamp(tire_decel + grade * 9.81)`). Downhill corners require earlier braking; uphill corners tolerate later braking.
2. **Grip-Circle Coupling:** Tire friction bounds `hypot(a_long, a_lat) <= mu * g`. Never command full throttle or full brake simultaneously with peak lateral load; modulate throttle by remaining longitudinal grip and damp active slip angle (`-k_slip * slip`).
3. **Outside-Inside-Outside Apex Line:** Shift lateral target `target_d` toward the inside of upcoming near curves while opening slightly toward the outside ahead of far entries.
4. **Straight & Uphill Nitro Scheduling:** Save nitro boost for aligned low-curvature straights and uphill exits (`|k_near| < 0.009`, `|slip| < 0.06`, `brake == 0`), avoiding wasted boost into braking zones.
5. **Anti-Wall Discipline:** Wall hits cost 45% velocity and penalize reward; staying inside `|d| < 0.85 * half_width` avoids gravel drag and preserves tire grip.

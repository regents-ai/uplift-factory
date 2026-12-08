Optimize `/app/driver.py` so `drive(obs)` completes one full 60 Hz deterministic lap on `oval_speedway` (`1400 m`) in `<= 32.5` seconds with `0` wall hits and all 16 sequential checkpoints cleared.

You receive a 2,048-float observation vector `obs` each tick (`dt = 1/60 s`) and must return a 4-tuple of finite floats `(throttle, brake, steering, boost)`:
- `obs[0]`: speed / 80.0
- `obs[1]`: lateral offset / half_width
- `obs[2]`: heading error (rad)
- `obs[3]`: slip angle (rad)
- `obs[5]`: nitro boost charge `[0, 1]`
- `obs[8]`: local curvature (1/m)
- `obs[9]`: local elevation grade (rad)
- `obs[10..41]`: 32-point curvature lookahead (`+5m .. +160m`)
- `obs[42..73]`: 32-point grade lookahead (`+5m .. +160m`)

Do not modify verifier files; only edit `/app/driver.py`.

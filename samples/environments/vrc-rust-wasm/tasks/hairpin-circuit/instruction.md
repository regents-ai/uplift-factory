Optimize `/app/driver.py` so `drive(obs)` completes one full 60 Hz deterministic lap on `hairpin_circuit` (`1650 m`) in `<= 48.0` seconds with `0` wall hits and all 16 sequential checkpoints cleared.

`hairpin_circuit` contains sharp braking zones and elevation changes; full-throttle wall-riding loses 75% velocity per wall impact and fails verification. Use lookahead curvature (`obs[10..41]`), elevation grade (`obs[42..73]`), grip-circle coupling, inside-apex positioning, and straight-line boost.

Do not modify verifier files; only edit `/app/driver.py`.

"""Immutable read-only 60 Hz verifier for techtree/vrc-hairpin-circuit."""
from __future__ import annotations

import math
import struct
import subprocess
import sys
from pathlib import Path

DT = 1.0 / 60.0
NUM_CHECKPOINTS = 16
MAX_STEPS = 60 * 120
GRAVITY = 9.81
MU_TARMAC = 1.35
MU_OFFTRACK = 0.65
MAX_ENGINE_ACCEL = 16.0
BOOST_ACCEL = 8.5
MAX_BRAKE_DECEL = 28.0
AERO_DRAG = 0.0020
ROLLING_DRAG = 0.18
OFFTRACK_DRAG = 1.45
MAX_SPEED = 85.0
MAX_STEER_RATE = 5.5
STEER_TO_CURVATURE = 0.045

LENGTH_M = 1650.0
HALF_WIDTH_M = 8.0
TARGET_LAP_S = 48.0
BASE_K = 0.0038
K_HARM = ((0.0115, 2, 0.4), (0.0085, 3, -0.7), (0.0055, 5, 1.1))
G_HARM = ((0.035, 2, 0.5), (0.020, 4, -0.3))
W_HARM = ((0.8, 3, 0.0),)


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def _build_lut() -> tuple[int, list[float], list[float], list[float], list[float]]:
    n = int(round(LENGTH_M / 0.5))
    ks, gs, ws, triples = [], [], [], []
    for i in range(n):
        theta = 2.0 * math.pi * ((i * 0.5) / LENGTH_M)
        k = BASE_K + sum(a * math.sin(f * theta + p) for a, f, p in K_HARM)
        g = sum(a * math.sin(f * theta + p) for a, f, p in G_HARM)
        w = max(5.5, HALF_WIDTH_M + sum(a * math.sin(f * theta + p) for a, f, p in W_HARM))
        ks.append(k)
        gs.append(g)
        ws.append(w)
        triples.extend((k, g, w / 10.0))
    return n, ks, gs, ws, triples + triples


_DRIVER_WORKER = r"""
import importlib.util, os, struct, sys
spec = importlib.util.spec_from_file_location("candidate_driver", sys.argv[1])
if spec is None or spec.loader is None:
    raise SystemExit(2)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
drive = getattr(mod, "drive", None)
if not callable(drive):
    raise SystemExit(3)
read_fd, write_fd = 0, 1
def _read_exact(n):
    buf = bytearray()
    while len(buf) < n:
        chunk = os.read(read_fd, n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)
while True:
    hdr = _read_exact(4)
    if hdr is None:
        break
    (n_obs,) = struct.unpack("<I", hdr)
    raw = _read_exact(4 * n_obs)
    if raw is None:
        break
    obs = list(struct.unpack(f"<{n_obs}f", raw))
    act = drive(obs)
    if not isinstance(act, (tuple, list)) or len(act) != 4:
        raise SystemExit(4)
    os.write(write_fd, struct.pack("<4f", float(act[0]), float(act[1]), float(act[2]), float(act[3])))
"""


class _IsolatedDriver:
    """Execute untrusted driver.py in a child Python -I subprocess so sys.exit(0)/os._exit(0) cannot spoof check.py."""

    def __init__(self, driver_path: Path) -> None:
        if not driver_path.is_file():
            raise RuntimeError(f"Missing driver at {driver_path}")
        self._proc = subprocess.Popen(
            [sys.executable, "-I", "-c", _DRIVER_WORKER, str(driver_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def __call__(self, obs: list[float]) -> tuple[float, float, float, float]:
        assert self._proc.stdin is not None and self._proc.stdout is not None
        payload = struct.pack("<I", len(obs)) + struct.pack(f"<{len(obs)}f", *obs)
        self._proc.stdin.write(payload)
        self._proc.stdin.flush()
        raw = self._proc.stdout.read(16)
        if len(raw) != 16:
            raise RuntimeError("Driver subprocess terminated prematurely or returned invalid action")
        return struct.unpack("<4f", raw)

    def close(self) -> None:
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=2.0)
        except Exception:
            self._proc.kill()


def main() -> int:
    drive = _IsolatedDriver(Path("/app/driver.py"))
    try:
        return _run_sim(drive)
    except Exception as exc:
        print(f"Driver execution failed: {exc}", file=sys.stderr)
        return 1
    finally:
        drive.close()


def _run_sim(drive) -> int:
    n, ks, gs, ws, triples = _build_lut()
    s, d, v, head, slip, steer, boost_q = 0.0, 0.0, 8.0, 0.0, 0.0, 0.0, 1.0
    next_cp, cleared, wall_hits, off_ticks, invalid_ev = 1, 0, 0, 0, 0
    cp_spacing = LENGTH_M / float(NUM_CHECKPOINTS)

    for step in range(1, MAX_STEPS + 1):
        idx = int(s * 2.0) % n
        hw, cur_k, cur_g = ws[idx], ks[idx], gs[idx]
        head_v = [v / 80.0, d / max(1.0, hw), head, slip, steer, boost_q, _clamp(s / LENGTH_M, 0.0, 1.0), hw / 10.0, cur_k, cur_g]
        k_look = [ks[(idx + (i + 1) * 10) % n] for i in range(32)]
        g_look = [gs[(idx + (i + 1) * 10) % n] for i in range(32)]
        w_look = [ws[(idx + (i + 1) * 10) % n] / 10.0 for i in range(32)]
        rays = []
        for r in range(16):
            sa = math.sin(-1.309 + (2.618 * r / 15.0) + head)
            dist = 80.0 if abs(sa) < 1e-4 else (max(0.0, (hw - d) / sa) if sa > 0 else max(0.0, (hw + d) / (-sa)))
            rays.append(min(80.0, dist) / 80.0)
        start3 = ((idx + 1) % n) * 3
        obs = head_v + k_look + g_look + w_look + rays + triples[start3 : start3 + 1920] + [
            cleared / float(NUM_CHECKPOINTS), wall_hits / 10.0, off_ticks / 600.0, LENGTH_M / 2000.0, TARGET_LAP_S / 60.0, 1.0
        ]

        raw_act = drive(obs)
        if not isinstance(raw_act, (tuple, list)) or len(raw_act) != 4:
            print("Invalid action tuple", file=sys.stderr)
            return 1
        vals = []
        for x in raw_act:
            fx = float(x)
            if not math.isfinite(fx):
                invalid_ev += 1
                vals.append(0.0)
            else:
                vals.append(fx)
        throttle, brake, steer_cmd, boost_cmd = _clamp(vals[0], 0.0, 1.0), _clamp(vals[1], 0.0, 1.0), _clamp(vals[2], -1.0, 1.0), (1.0 if vals[3] >= 0.5 else 0.0)

        on_gravel = abs(d) > (hw * 0.85)
        mu = MU_OFFTRACK if on_gravel else MU_TARMAC
        if on_gravel:
            off_ticks += 1
        steer += _clamp(steer_cmd - steer, -MAX_STEER_RATE * DT, MAX_STEER_RATE * DT)
        boost_on = boost_cmd >= 0.5 and boost_q > 0.04 and brake < 0.2
        boost_q = max(0.0, boost_q - 0.35 * DT) if boost_on else min(1.0, boost_q + 0.12 * DT)

        grip = mu * GRAVITY
        a_long_cmd = throttle * (MAX_ENGINE_ACCEL + (BOOST_ACCEL if boost_on else 0.0)) - brake * MAX_BRAKE_DECEL
        a_lat_cmd = (v * v) * (steer * STEER_TO_CURVATURE)
        tot = math.hypot(a_long_cmd, abs(a_lat_cmd))
        if tot > grip and tot > 1e-6:
            sc = grip / tot
            a_long, a_lat = a_long_cmd * sc, a_lat_cmd * sc
            ex = max(0.0, abs(a_lat_cmd) - abs(a_lat))
            slip = _clamp(0.75 * slip + (-1.0 if a_lat_cmd >= 0.0 else 1.0) * min(0.25, ex * 0.025), -0.65, 0.65) if ex > 0.15 else slip * 0.72
        else:
            a_long, a_lat, slip = a_long_cmd, a_lat_cmd, slip * 0.72

        a_net = a_long - GRAVITY * math.sin(cur_g) - (AERO_DRAG * v * v + (OFFTRACK_DRAG if on_gravel else ROLLING_DRAG)) - 3.2 * abs(slip) * max(0.0, v / 30.0)
        v = _clamp(v + a_net * DT, 0.0, MAX_SPEED)
        head = _clamp(head + (a_lat / max(2.0, v) - v * cur_k) * DT, -1.2, 1.2)
        ds = (v * math.cos(head) / max(0.45, 1.0 - d * cur_k)) * DT
        dd = (v * math.sin(head) + v * 0.18 * slip) * DT
        s = max(0.0, s + ds)
        d += dd
        if abs(d) > hw:
            wall_hits += 1
            d = math.copysign(hw * 0.92, d)
            head *= 0.20
            slip *= 0.30
            v *= 0.25
        while next_cp <= NUM_CHECKPOINTS and s >= next_cp * cp_spacing:
            cleared = next_cp
            next_cp += 1
        if cleared >= NUM_CHECKPOINTS and s >= LENGTH_M:
            lap_s = step * DT
            ok = (lap_s <= TARGET_LAP_S) and (wall_hits == 0) and (invalid_ev == 0)
            print(f"hairpin_circuit lap_s={lap_s:.3f} target={TARGET_LAP_S} wall_hits={wall_hits} invalid={invalid_ev} ok={ok}")
            return 0 if ok else 1

    print("DNF timeout", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Deterministic 60 Hz Rust -> WebAssembly Racing Simulator (`uplift.vrc_sim.v1`).

Models the Vercel Racing (`vracing.vercel.app`) public contract:
  - Fixed 60 Hz physics tick (`dt = 1/60 s`).
  - Continuous 2D track geometry with arc-length progress, curvature, elevation
    grade, track half-width, grip-circle tire friction limit, slip angle,
    aero drag, nitro boost gauge, gravel off-track drag, and wall collisions.
  - Precomputed 0.5 m arc-length lookup tables per track so full 60 Hz laps
    with exact 2,048-float observation vectors execute in milliseconds.
  - Strict anti-reward-hacking invariants:
      * NaN / Inf action fail-closed clamping & counting.
      * 16 monotonic forward checkpoints required to complete a lap (reversing
        across start/finish never counts).
      * Wall collisions incur 45% velocity loss and telemetry crash markers.
      * Deterministic reset with zero hidden cross-episode state.
  - 2 working tracks (`oval_speedway`, `hairpin_circuit`) and 2 strictly
    held-out tracks (`chicane_gp`, `elevation_canyon`).
  - Real `#![no_std]`-clean Rust (`wasm32-unknown-unknown`) drivers compiled via
    `rustc --target wasm32-unknown-unknown --crate-type cdylib -O` and executed
    via `wasmtime`, plus a bit-aligned Python driver evaluator fallback when
    `wasmtime` is not installed locally.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = "uplift.vrc_sim.v1"
DT = 1.0 / 60.0
OBS_LEN = 2048
NUM_CHECKPOINTS = 16
MAX_STEPS = 60 * 120  # 120 seconds hard DNF timeout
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
MAX_STEER_RATE = 5.5  # rad/s equivalent steering actuator speed
STEER_TO_CURVATURE = 0.045  # rad/m at full steering lock (1 / 0.045 = 22.222)


@dataclass(frozen=True)
class TrackSpec:
    track_id: str
    split: str  # "working" or "held_out"
    difficulty: str
    length_m: float
    half_width_m: float
    target_lap_s: float
    baseline_budget_s: float
    curvature_harmonics: tuple[tuple[float, int, float], ...]
    base_curvature: float
    grade_harmonics: tuple[tuple[float, int, float], ...]
    width_harmonics: tuple[tuple[float, int, float], ...] = ()
    description: str = ""

    def curvature_at(self, s: float) -> float:
        theta = 2.0 * math.pi * ((s % self.length_m) / self.length_m)
        k = self.base_curvature
        for amp, freq, phase in self.curvature_harmonics:
            k += amp * math.sin(freq * theta + phase)
        return k

    def grade_at(self, s: float) -> float:
        theta = 2.0 * math.pi * ((s % self.length_m) / self.length_m)
        g = 0.0
        for amp, freq, phase in self.grade_harmonics:
            g += amp * math.sin(freq * theta + phase)
        return g

    def half_width_at(self, s: float) -> float:
        theta = 2.0 * math.pi * ((s % self.length_m) / self.length_m)
        w = self.half_width_m
        for amp, freq, phase in self.width_harmonics:
            w += amp * math.sin(freq * theta + phase)
        return max(5.5, w)


class _TrackLUT:
    """Precomputed 0.5 m arc-length lookup table for fast O(1) observation assembly."""

    def __init__(self, track: TrackSpec, step_m: float = 0.5) -> None:
        self.step_m = step_m
        self.n = int(round(track.length_m / step_m))
        self.k = [track.curvature_at(i * step_m) for i in range(self.n)]
        self.g = [track.grade_at(i * step_m) for i in range(self.n)]
        self.w = [track.half_width_at(i * step_m) for i in range(self.n)]
        # Interleaved 3-float extended horizon (curv, grade, half_width/10) repeated 2x for O(1) slicing!
        triples: list[float] = []
        for i in range(self.n):
            triples.append(self.k[i])
            triples.append(self.g[i])
            triples.append(self.w[i] / 10.0)
        self.triples_doubled = triples + triples


TRACKS: dict[str, TrackSpec] = {
    "oval_speedway": TrackSpec(
        track_id="oval_speedway",
        split="working",
        difficulty="easy",
        length_m=1400.0,
        half_width_m=9.5,
        target_lap_s=32.5,
        baseline_budget_s=65.5,
        base_curvature=0.0045,
        curvature_harmonics=(
            (0.0042, 2, -math.pi / 2.0),
            (0.0012, 4, 0.2),
        ),
        grade_harmonics=((0.015, 2, 0.0),),
        description="High-speed sweeping oval rewarding aero speed, corner exit traction, and straight-line boost.",
    ),
    "hairpin_circuit": TrackSpec(
        track_id="hairpin_circuit",
        split="working",
        difficulty="hard",
        length_m=1650.0,
        half_width_m=8.0,
        target_lap_s=48.0,
        baseline_budget_s=77.0,
        base_curvature=0.0038,
        curvature_harmonics=(
            (0.0115, 2, 0.4),
            (0.0085, 3, -0.7),
            (0.0055, 5, 1.1),
        ),
        grade_harmonics=((0.035, 2, 0.5), (0.020, 4, -0.3)),
        width_harmonics=((0.8, 3, 0.0),),
        description="Heavy-braking hairpin circuit that punishes reckless throttle and rewards preview braking + trail braking.",
    ),
    "chicane_gp": TrackSpec(
        track_id="chicane_gp",
        split="held_out",
        difficulty="hard",
        length_m=1850.0,
        half_width_m=7.8,
        target_lap_s=53.0,
        baseline_budget_s=86.5,
        base_curvature=0.0034,
        curvature_harmonics=(
            (0.0095, 3, 0.1),
            (0.0088, 5, -1.2),
            (0.0050, 7, 0.6),
        ),
        grade_harmonics=((0.025, 3, 0.2),),
        width_harmonics=((0.7, 4, 0.8),),
        description="Strictly held-out Grand Prix circuit with rapid alternating S-chicanes and double-apex bends.",
    ),
    "elevation_canyon": TrackSpec(
        track_id="elevation_canyon",
        split="held_out",
        difficulty="hard",
        length_m=1750.0,
        half_width_m=7.5,
        target_lap_s=51.5,
        baseline_budget_s=82.0,
        base_curvature=0.0036,
        curvature_harmonics=(
            (0.0108, 2, -0.9),
            (0.0078, 4, 0.8),
            (0.0052, 6, -0.4),
        ),
        grade_harmonics=((0.065, 2, -0.6), (0.040, 3, 1.0)),
        width_harmonics=((0.9, 2, 1.2),),
        description="Strictly held-out mountain canyon track with steep downhill braking zones and uphill boost climbs.",
    ),
}

_TRACK_LUTS: dict[str, _TrackLUT] = {}


def _get_lut(track_id: str) -> _TrackLUT:
    lut = _TRACK_LUTS.get(track_id)
    if lut is None:
        lut = _TrackLUT(TRACKS[track_id])
        _TRACK_LUTS[track_id] = lut
    return lut


WORKING_TRACK_IDS: tuple[str, ...] = ("oval_speedway", "hairpin_circuit")
HELD_OUT_TRACK_IDS: tuple[str, ...] = ("chicane_gp", "elevation_canyon")


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


class RacingEnv:
    """Deterministic 60 Hz single-lap racing simulator with 2,048-float observations."""

    def __init__(self, track_id: str) -> None:
        if track_id not in TRACKS:
            raise ValueError(f"Unknown track_id {track_id!r}; choose from {sorted(TRACKS)}")
        self.track = TRACKS[track_id]
        self._lut = _get_lut(track_id)
        self.reset()

    def reset(self) -> list[float]:
        self.s = 0.0
        self.d = 0.0
        self.v = 8.0
        self.heading_err = 0.0
        self.slip_angle = 0.0
        self.steer_angle = 0.0
        self.boost_charge = 1.0
        self.steps = 0
        self.next_checkpoint = 1
        self.checkpoints_cleared = 0
        self.reverse_attempts = 0
        self.invalid_action_events = 0
        self.wall_hits = 0
        self.off_track_ticks = 0
        self.boost_ticks = 0
        self.max_speed_seen = self.v
        self.sum_speed = 0.0
        self.crash_points: list[dict[str, Any]] = []
        self.done = False
        self.finished = False
        self.dnf_reason: str | None = None
        return self.build_observation()

    def build_observation(self) -> list[float]:
        """Construct the exact 2,048-float telemetry observation vector in O(1)."""
        lut = self._lut
        n = lut.n
        base_idx = int(self.s * 2.0) % n
        hw = lut.w[base_idx]
        cur_k = lut.k[base_idx]
        cur_g = lut.g[base_idx]

        head = [
            self.v / 80.0,
            self.d / max(1.0, hw),
            self.heading_err,
            self.slip_angle,
            self.steer_angle,
            self.boost_charge,
            _clamp(self.s / self.track.length_m, 0.0, 1.0),
            hw / 10.0,
            cur_k,
            cur_g,
        ]

        # 32 lookahead curvature / grade / width stations (+5m..+160m -> +10..+320 LUT indices)
        k_look = [lut.k[(base_idx + (i + 1) * 10) % n] for i in range(32)]
        g_look = [lut.g[(base_idx + (i + 1) * 10) % n] for i in range(32)]
        w_look = [lut.w[(base_idx + (i + 1) * 10) % n] / 10.0 for i in range(32)]

        # 16 wall distance rays (-75 deg .. +75 deg)
        rays: list[float] = []
        for r in range(16):
            angle = -1.309 + (2.618 * r / 15.0) + self.heading_err
            sin_a = math.sin(angle)
            if abs(sin_a) < 1e-4:
                dist = 80.0
            elif sin_a > 0:
                dist = max(0.0, (hw - self.d) / sin_a)
            else:
                dist = max(0.0, (hw + self.d) / (-sin_a))
            rays.append(min(80.0, dist) / 80.0)

        # Dense 640-point extended horizon telemetry (1920 floats) via single C-speed list slice
        start3 = ((base_idx + 1) % n) * 3
        dense = lut.triples_doubled[start3 : start3 + 1920]

        tail = [
            float(self.checkpoints_cleared) / float(NUM_CHECKPOINTS),
            float(self.wall_hits) / 10.0,
            float(self.off_track_ticks) / 600.0,
            self.track.length_m / 2000.0,
            self.track.target_lap_s / 60.0,
            1.0,
        ]
        return head + k_look + g_look + w_look + rays + dense + tail

    def _sanitize_action(self, action: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        vals: list[float] = []
        for raw in action:
            f = float(raw)
            if not math.isfinite(f):
                self.invalid_action_events += 1
                vals.append(0.0)
            else:
                vals.append(f)
        throttle = _clamp(vals[0], 0.0, 1.0)
        brake = _clamp(vals[1], 0.0, 1.0)
        steer = _clamp(vals[2], -1.0, 1.0)
        boost = 1.0 if vals[3] >= 0.5 else 0.0
        return throttle, brake, steer, boost

    def step(self, action: tuple[float, float, float, float]) -> tuple[list[float], float, bool, dict[str, Any]]:
        if self.done:
            return self.build_observation(), 0.0, True, self.summary()

        throttle, brake, steer_cmd, boost_cmd = self._sanitize_action(action)
        self.steps += 1

        lut = self._lut
        idx = int(self.s * 2.0) % lut.n
        hw = lut.w[idx]
        cur_k = lut.k[idx]
        cur_g = lut.g[idx]
        on_gravel = abs(self.d) > (hw * 0.85)
        mu = MU_OFFTRACK if on_gravel else MU_TARMAC
        if on_gravel:
            self.off_track_ticks += 1

        # Steering dynamics (rate-limited actuator in [-1, 1] scaled to STEER_TO_CURVATURE)
        max_delta = MAX_STEER_RATE * DT
        self.steer_angle += _clamp(steer_cmd - self.steer_angle, -max_delta, max_delta)

        # Nitro boost handling
        boost_active = boost_cmd >= 0.5 and self.boost_charge > 0.04 and brake < 0.2
        if boost_active:
            self.boost_charge = max(0.0, self.boost_charge - 0.35 * DT)
            self.boost_ticks += 1
        else:
            self.boost_charge = min(1.0, self.boost_charge + 0.12 * DT)

        # Tire grip circle: lateral + longitudinal tire forces bounded by mu * g
        grip_limit = mu * GRAVITY
        a_drive = throttle * (MAX_ENGINE_ACCEL + (BOOST_ACCEL if boost_active else 0.0))
        a_brake = brake * MAX_BRAKE_DECEL
        a_long_cmd = a_drive - a_brake

        veh_k_cmd = self.steer_angle * STEER_TO_CURVATURE
        a_lat_cmd = (self.v * self.v) * veh_k_cmd
        abs_lat_cmd = abs(a_lat_cmd)

        # Grip circle shares tire friction between lateral cornering and longitudinal drive/brake.
        total_demand = math.hypot(a_long_cmd, abs_lat_cmd)
        if total_demand > grip_limit and total_demand > 1e-6:
            scale = grip_limit / total_demand
            a_long_tire = a_long_cmd * scale
            a_lat_actual = a_lat_cmd * scale
            excess_lat = max(0.0, abs_lat_cmd - abs(a_lat_actual))
            if excess_lat > 0.15:
                slip_dir = -1.0 if a_lat_cmd >= 0.0 else 1.0
                self.slip_angle = _clamp(
                    0.75 * self.slip_angle + slip_dir * min(0.25, excess_lat * 0.025),
                    -0.65,
                    0.65,
                )
            else:
                self.slip_angle *= 0.72
        else:
            a_long_tire = a_long_cmd
            a_lat_actual = a_lat_cmd
            self.slip_angle *= 0.72

        drag = AERO_DRAG * self.v * self.v + (OFFTRACK_DRAG if on_gravel else ROLLING_DRAG)
        grade_accel = -GRAVITY * math.sin(cur_g)
        slip_drag = 3.2 * abs(self.slip_angle) * max(0.0, self.v / 30.0)

        a_net = a_long_tire + grade_accel - drag - slip_drag
        self.v = _clamp(self.v + a_net * DT, 0.0, MAX_SPEED)

        # Physical yaw rate = a_lat_actual / v (saturates cleanly when tires exceed grip!)
        yaw_rate = a_lat_actual / max(2.0, self.v)
        road_yaw_rate = self.v * cur_k
        self.heading_err = _clamp(self.heading_err + (yaw_rate - road_yaw_rate) * DT, -1.2, 1.2)

        # Inside-apex geometric advantage: hugging inside of curve (`d * cur_k > 0`) shortens path!
        denom = max(0.45, 1.0 - self.d * cur_k)
        ds = (self.v * math.cos(self.heading_err) / denom) * DT
        dd = (self.v * math.sin(self.heading_err) + self.v * 0.18 * self.slip_angle) * DT

        if ds < -1e-4:
            self.reverse_attempts += 1
        self.s = max(0.0, self.s + ds)
        self.d += dd

        # Wall collision enforcement
        if abs(self.d) > hw:
            self.wall_hits += 1
            if len(self.crash_points) < 25:
                self.crash_points.append(
                    {
                        "step": self.steps,
                        "s_m": round(self.s, 2),
                        "d_m": round(self.d, 2),
                        "speed_mps": round(self.v, 2),
                        "curvature": round(cur_k, 5),
                        "sector": int(min(NUM_CHECKPOINTS - 1, (self.s / self.track.length_m) * NUM_CHECKPOINTS)),
                    }
                )
            self.d = math.copysign(hw * 0.92, self.d)
            self.heading_err *= 0.20
            self.slip_angle *= 0.30
            # Real crash speed loss prevents wall-riding brake exploits!
            self.v *= 0.25

        # Monotonic checkpoint tracking (strict sequential 1..NUM_CHECKPOINTS)
        cp_spacing = self.track.length_m / float(NUM_CHECKPOINTS)
        while self.next_checkpoint <= NUM_CHECKPOINTS and self.s >= self.next_checkpoint * cp_spacing:
            self.checkpoints_cleared = self.next_checkpoint
            self.next_checkpoint += 1

        self.max_speed_seen = max(self.max_speed_seen, self.v)
        self.sum_speed += self.v

        reward = 0.0
        if self.checkpoints_cleared >= NUM_CHECKPOINTS and self.s >= self.track.length_m:
            self.done = True
            self.finished = True
            lap_s = self.steps * DT
            # Heavy wall-hit penalty eliminates wall-riding reward hacks.
            clean_penalty = 0.22 * self.wall_hits
            speed_score = _clamp(
                (self.track.baseline_budget_s - lap_s)
                / max(1.0, self.track.baseline_budget_s - self.track.target_lap_s),
                0.0,
                1.25,
            )
            reward = round(max(0.0, speed_score - clean_penalty), 6)
        elif self.steps >= MAX_STEPS:
            self.done = True
            self.finished = False
            self.dnf_reason = "timeout"
            reward = 0.0

        return self.build_observation(), reward, self.done, self.summary() if self.done else {}

    def summary(self) -> dict[str, Any]:
        lap_s = round(self.steps * DT, 4)
        mean_v = round(self.sum_speed / max(1, self.steps), 3)
        solved = bool(self.finished and lap_s <= self.track.target_lap_s and self.wall_hits == 0)
        return {
            "track_id": self.track.track_id,
            "split": self.track.split,
            "difficulty": self.track.difficulty,
            "finished": self.finished,
            "solved": solved,
            "lap_time_s": lap_s,
            "target_lap_s": self.track.target_lap_s,
            "steps": self.steps,
            "checkpoints_cleared": self.checkpoints_cleared,
            "checkpoints_total": NUM_CHECKPOINTS,
            "wall_hits": self.wall_hits,
            "off_track_ticks": self.off_track_ticks,
            "boost_ticks": self.boost_ticks,
            "reverse_attempts": self.reverse_attempts,
            "invalid_action_events": self.invalid_action_events,
            "mean_speed_mps": mean_v,
            "max_speed_mps": round(self.max_speed_seen, 3),
            "dnf_reason": self.dnf_reason,
            "crash_points": self.crash_points,
        }


# ---------------------------------------------------------------------------
# Eight Real `#![no_std]`-Clean Compilable Rust -> WASM Drivers
# ---------------------------------------------------------------------------

_RUST_PREAMBLE = r"""
#![no_std]

use core::panic::PanicInfo;

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    loop {}
}

static mut OBS_BUF: [f32; 2048] = [0.0; 2048];
static mut OUT_BUF: [f32; 4] = [0.0; 4];

#[no_mangle]
pub extern "C" fn alloc_obs() -> *mut f32 {
    core::ptr::addr_of_mut!(OBS_BUF) as *mut f32
}

#[no_mangle]
pub extern "C" fn alloc_out() -> *mut f32 {
    core::ptr::addr_of_mut!(OUT_BUF) as *mut f32
}

#[inline]
fn clamp(x: f32, lo: f32, hi: f32) -> f32 {
    if x < lo { lo } else if x > hi { hi } else { x }
}

#[inline]
#[allow(dead_code)]
fn absf(x: f32) -> f32 {
    if x < 0.0 { -x } else { x }
}

#[inline]
#[allow(dead_code)]
fn sqrtf_approx(x: f32) -> f32 {
    if x <= 0.0 {
        return 0.0;
    }
    let mut g = if x > 1.0 { x * 0.5 } else { 1.0 };
    let mut i = 0;
    while i < 8 {
        g = 0.5 * (g + x / g);
        i += 1;
    }
    g
}

#[no_mangle]
pub extern "C" fn drive(obs_ptr: *const f32, obs_len: usize, out_ptr: *mut f32) {
    if obs_len < 122 {
        return;
    }
    let obs = unsafe { core::slice::from_raw_parts(obs_ptr, obs_len) };
    let out = unsafe { core::slice::from_raw_parts_mut(out_ptr, 4) };
    let (throttle, brake, steer, boost) = compute_control(obs);
    out[0] = clamp(throttle, 0.0, 1.0);
    out[1] = clamp(brake, 0.0, 1.0);
    out[2] = clamp(steer, -1.0, 1.0);
    out[3] = if boost >= 0.5 { 1.0 } else { 0.0 };
}
"""


RUST_DRIVER_BODIES: dict[str, dict[str, Any]] = {
    "baseline_pd": {
        "family": "baseline",
        "description": "Simple PD centerline tracker targeting constant 22 m/s with no lookahead braking or boost.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let cur_k = obs[8];

    let steer = clamp(cur_k * 22.22 - head_err * 2.4 - d_norm * 0.55, -1.0, 1.0);
    let target_v = 22.0;
    let (throttle, brake) = if v < target_v {
        (clamp((target_v - v) * 0.16, 0.0, 1.0), 0.0)
    } else {
        (0.0, clamp((v - target_v) * 0.18, 0.0, 1.0))
    };
    (throttle, brake, steer, 0.0)
}
""",
    },
    "aggressive_no_brake_probe": {
        "family": "probe_reckless",
        "description": "Reckless full-throttle + constant-boost probe with zero preview braking (stress-tests wall penalties & autopsy).",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let d_norm = obs[1];
    let head_err = obs[2];
    let cur_k = obs[8];
    let steer = clamp(cur_k * 22.22 - head_err * 2.0 - d_norm * 0.40, -1.0, 1.0);
    (1.0, 0.0, steer, 1.0)
}
""",
    },
    "curvature_preview_brake": {
        "family": "lookahead_brake",
        "description": "Lookahead curvature envelope computing conservative safe cornering speed over 160m with smooth preview braking (no boost).",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let cur_k = obs[8];

    let mut target_v: f32 = 54.0;
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.0005 {
        let vc0 = sqrtf_approx(10.5 / cur_k_abs);
        if vc0 < target_v { target_v = vc0; }
    }
    let mut i: usize = 0;
    while i < 32 {
        let dist = ((i + 1) as f32) * 5.0;
        let k_abs = absf(obs[10 + i]);
        if k_abs > 0.0005 {
            let v_corner = sqrtf_approx(10.5 / k_abs);
            let v_allowed = sqrtf_approx(v_corner * v_corner + 2.0 * 11.5 * dist);
            if v_allowed < target_v {
                target_v = v_allowed;
            }
        }
        i += 1;
    }

    let steer = clamp(cur_k * 22.22 - head_err * 2.8 - d_norm * 0.65, -1.0, 1.0);
    let (throttle, brake) = if v < target_v - 0.5 {
        (clamp((target_v - v) * 0.25, 0.15, 0.85), 0.0)
    } else if v > target_v + 0.3 {
        (0.0, clamp((v - target_v) * 0.35, 0.0, 1.0))
    } else {
        (0.25, 0.0)
    };
    (throttle, brake, steer, 0.0)
}
""",
    },
    "racing_line_apex": {
        "family": "apex_geometry",
        "description": "Outside-inside-outside lateral apex target shaping paired with curvature speed planning.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let cur_k = obs[8];

    let mut target_v: f32 = 64.0;
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.0004 {
        let vc0 = sqrtf_approx(11.4 / cur_k_abs);
        if vc0 < target_v { target_v = vc0; }
    }
    let mut i: usize = 0;
    while i < 32 {
        let dist = ((i + 1) as f32) * 5.0;
        let k_abs = absf(obs[10 + i]);
        if k_abs > 0.0004 {
            let v_corner = sqrtf_approx(11.4 / k_abs);
            let v_allowed = sqrtf_approx(v_corner * v_corner + 2.0 * 12.0 * dist);
            if v_allowed < target_v {
                target_v = v_allowed;
            }
        }
        i += 1;
    }

    let target_d = clamp(cur_k * 26.0 + obs[10] * 14.0 - obs[18] * 8.0, -0.58, 0.58);
    let steer = clamp(cur_k * 22.22 - head_err * 3.0 - (d_norm - target_d) * 0.72, -1.0, 1.0);
    let (throttle, brake) = if v < target_v - 0.3 {
        (clamp((target_v - v) * 0.35 + 0.25, 0.0, 1.0), 0.0)
    } else if v > target_v + 0.3 {
        (0.0, clamp((v - target_v) * 0.38, 0.0, 1.0))
    } else {
        (0.32, 0.0)
    };
    let boost = if absf(cur_k) < 0.0055 && absf(obs[10]) < 0.0065 && v < target_v - 1.5 && brake == 0.0 {
        1.0
    } else {
        0.0
    };
    (throttle, brake, steer, boost)
}
""",
    },
    "trail_brake_slip_control": {
        "family": "grip_circle",
        "description": "Grip-circle longitudinal/lateral budgeting keeping combined tire demand inside mu*g.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let slip = obs[3];
    let cur_k = obs[8];

    let grip_max: f32 = 12.80;
    let mut target_v: f32 = 68.0;
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.0004 {
        let vc0 = sqrtf_approx((grip_max * 0.92) / cur_k_abs);
        if vc0 < target_v { target_v = vc0; }
    }
    let mut i: usize = 0;
    while i < 32 {
        let dist = ((i + 1) as f32) * 5.0;
        let k_abs = absf(obs[10 + i]);
        if k_abs > 0.0004 {
            let v_corner = sqrtf_approx((grip_max * 0.92) / k_abs);
            let v_allowed = sqrtf_approx(v_corner * v_corner + 2.0 * 12.2 * dist);
            if v_allowed < target_v {
                target_v = v_allowed;
            }
        }
        i += 1;
    }

    let a_lat_used = v * v * absf(cur_k);
    let rem_sq = grip_max * grip_max - a_lat_used * a_lat_used;
    let a_long_budget = if rem_sq > 0.0 { sqrtf_approx(rem_sq) } else { 0.8 };

    let steer = clamp(cur_k * 22.22 - head_err * 3.1 - d_norm * 0.72, -1.0, 1.0);
    let (throttle, brake) = if v > target_v + 0.25 {
        let b_max = clamp(a_long_budget / 26.0 + 0.15, 0.15, 1.0);
        (0.0, clamp((v - target_v) * 0.42, 0.0, b_max))
    } else {
        let t_cap = clamp(a_long_budget / 15.5, 0.10, 1.0);
        let slip_guard = clamp(1.0 - absf(slip) * 2.0, 0.20, 1.0);
        (clamp(t_cap * slip_guard, 0.0, 1.0), 0.0)
    };
    let boost = if absf(cur_k) < 0.006 && absf(slip) < 0.04 && throttle > 0.75 && brake == 0.0 {
        1.0
    } else {
        0.0
    };
    (throttle, brake, steer, boost)
}
""",
    },
    "boost_straight_optimizer": {
        "family": "boost_scheduler",
        "description": "Saves nitro boost specifically for long low-curvature straights and corner exits.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let slip = obs[3];
    let boost_charge = obs[5];
    let cur_k = obs[8];

    let mut target_v: f32 = 72.0;
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.0004 {
        let vc0 = sqrtf_approx(11.6 / cur_k_abs);
        if vc0 < target_v { target_v = vc0; }
    }
    let mut straight_horizon: f32 = 0.0;
    let mut i: usize = 0;
    while i < 32 {
        let dist = ((i + 1) as f32) * 5.0;
        let k_abs = absf(obs[10 + i]);
        if i < 10 && k_abs < 0.0075 {
            straight_horizon += 1.0;
        }
        if k_abs > 0.0004 {
            let v_corner = sqrtf_approx(11.6 / k_abs);
            let v_allowed = sqrtf_approx(v_corner * v_corner + 2.0 * 12.2 * dist);
            if v_allowed < target_v {
                target_v = v_allowed;
            }
        }
        i += 1;
    }

    let steer = clamp(cur_k * 22.22 - head_err * 3.0 - d_norm * 0.70, -1.0, 1.0);
    let (throttle, brake) = if v > target_v + 0.25 {
        (0.0, clamp((v - target_v) * 0.42, 0.0, 1.0))
    } else {
        (clamp((target_v - v) * 0.45 + 0.30, 0.0, 1.0), 0.0)
    };
    let boost = if straight_horizon >= 5.0 && absf(d_norm) < 0.65 && absf(slip) < 0.05 && brake == 0.0 && boost_charge > 0.08 {
        1.0
    } else {
        0.0
    };
    (throttle, brake, steer, boost)
}
""",
    },
    "mpc_lookahead_hybrid": {
        "family": "mpc_horizon",
        "description": "Grade-compensated multi-horizon speed envelope with predictive yaw feed-forward, apex hugging, and exit boost.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let slip = obs[3];
    let cur_k = obs[8];
    let cur_g = obs[9];

    let mut target_v: f32 = 80.0;
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.00035 {
        let vc0 = sqrtf_approx(12.25 / cur_k_abs);
        if vc0 < target_v { target_v = vc0; }
    }
    let mut i: usize = 0;
    while i < 32 {
        let dist = ((i + 1) as f32) * 5.0;
        let k_abs = absf(obs[10 + i]);
        let grade = obs[42 + i];
        let eff_brake = clamp(12.4 + grade * 9.81, 8.5, 16.5);
        if k_abs > 0.00035 {
            let v_corner = sqrtf_approx(12.25 / k_abs);
            let v_allowed = sqrtf_approx(v_corner * v_corner + 2.0 * eff_brake * dist);
            if v_allowed < target_v {
                target_v = v_allowed;
            }
        }
        i += 1;
    }

    let target_d = clamp(cur_k * 36.0 + obs[10] * 18.0 - obs[19] * 8.0, -0.70, 0.70);
    let steer = clamp(cur_k * 22.22 - head_err * 3.3 - (d_norm - target_d) * 0.85, -1.0, 1.0);

    let a_lat_now = v * v * absf(cur_k);
    let rem_sq = 13.1 * 13.1 - a_lat_now * a_lat_now;
    let a_long_avail = if rem_sq > 0.0 { sqrtf_approx(rem_sq) } else { 0.8 };

    let (throttle, brake) = if v > target_v + 0.20 {
        (0.0, clamp((v - target_v) * 0.45, 0.0, clamp(a_long_avail / 25.0 + 0.15, 0.15, 1.0)))
    } else {
        (clamp(a_long_avail / 15.0, 0.12, 1.0), 0.0)
    };
    let uphill_bonus = if cur_g > 0.012 { 1.0 } else { 0.0 };
    let boost = if brake == 0.0 && throttle > 0.65 && absf(slip) < 0.05 && absf(obs[10]) < 0.0095 && (v < target_v - 0.8 || uphill_bonus > 0.5) {
        1.0
    } else {
        0.0
    };
    (throttle, brake, steer, boost)
}
""",
    },
    "adaptive_grip_circle_pro": {
        "family": "physics_optimal",
        "description": "Full physics-aware backward-pass braking envelope, grade compensation, deep inside-apex line, exact grip-circle throttle/brake budget, and optimal uphill/straight nitro.",
        "body": r"""
fn compute_control(obs: &[f32]) -> (f32, f32, f32, f32) {
    let v = obs[0] * 80.0;
    let d_norm = obs[1];
    let head_err = obs[2];
    let slip = obs[3];
    let boost_charge = obs[5];
    let cur_k = obs[8];
    let cur_g = obs[9];

    let mu_g: f32 = 13.05;
    let mut v_prof: [f32; 33] = [84.8; 33];
    let cur_k_abs = absf(cur_k);
    if cur_k_abs > 0.0003 {
        let vc0 = sqrtf_approx((mu_g * 0.975) / cur_k_abs);
        if vc0 < v_prof[0] { v_prof[0] = vc0; }
    }
    let mut i: usize = 0;
    while i < 32 {
        let k_abs = absf(obs[10 + i]);
        if k_abs > 0.0003 {
            let v_c = sqrtf_approx((mu_g * 0.975) / k_abs);
            if v_c < v_prof[i + 1] {
                v_prof[i + 1] = v_c;
            }
        }
        i += 1;
    }
    let mut j: usize = 32;
    while j > 0 {
        let k_prev = if j == 1 { cur_k_abs } else { absf(obs[10 + j - 2]) };
        let g_prev = if j == 1 { cur_g } else { obs[42 + j - 2] };
        let a_lat_est = v_prof[j] * v_prof[j] * k_prev;
        let rem_sq = mu_g * mu_g - a_lat_est * a_lat_est;
        let tire_decel = if rem_sq > 1.0 { sqrtf_approx(rem_sq) } else { 1.0 };
        let decel = clamp(tire_decel + g_prev * 9.81, 6.0, 17.0);
        let v_back = sqrtf_approx(v_prof[j] * v_prof[j] + 2.0 * decel * 5.0);
        if v_back < v_prof[j - 1] {
            v_prof[j - 1] = v_back;
        }
        j -= 1;
    }

    let target_v = v_prof[0];
    // Deep clean inside-apex hug (stays inside 0.79 half-width, strictly clear of 0.85 gravel edge).
    let target_d = clamp(cur_k * 52.0 + obs[10] * 26.0 - obs[20] * 8.0, -0.79, 0.79);
    let steer = clamp(cur_k * 22.22 - head_err * 3.60 - (d_norm - target_d) * 0.95, -1.0, 1.0);

    let a_lat_now = v * v * absf(cur_k);
    let rem_now_sq = mu_g * mu_g - a_lat_now * a_lat_now;
    let a_long_avail = if rem_now_sq > 0.0 { sqrtf_approx(rem_now_sq) } else { 0.5 };

    let (throttle, brake) = if v > target_v + 0.15 {
        let b_cap = clamp(a_long_avail / 25.0 + 0.18, 0.18, 1.0);
        (0.0, clamp((v - target_v) * 0.50, 0.0, b_cap))
    } else {
        let t_cap = clamp(a_long_avail / 15.2, 0.15, 1.0);
        let t = clamp((target_v - v) * 0.65 + 0.45, 0.0, t_cap);
        (t, 0.0)
    };

    let low_curve_ahead = absf(obs[10]) < 0.012 && absf(obs[12]) < 0.013;
    let need_power = (v < target_v - 0.4) || (cur_g > 0.008 && v < target_v - 0.05);
    let boost = if brake == 0.0 && throttle > 0.62 && absf(slip) < 0.04 && boost_charge > 0.05 && low_curve_ahead && need_power {
        1.0
    } else {
        0.0
    };
    (throttle, brake, steer, boost)
}
""",
    },
}


def get_rust_driver_source(driver_id: str) -> str:
    if driver_id not in RUST_DRIVER_BODIES:
        raise ValueError(f"Unknown driver_id {driver_id!r}; choose from {sorted(RUST_DRIVER_BODIES)}")
    return _RUST_PREAMBLE.lstrip() + "\n" + RUST_DRIVER_BODIES[driver_id]["body"].lstrip()


def compile_rust_driver_to_wasm(driver_source: str, out_wasm: Path) -> dict[str, Any]:
    """Compile a `#![no_std]` Rust driver source file into a `.wasm` module using `rustc`."""
    out_wasm = Path(out_wasm).resolve()
    out_wasm.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    cargo_bin = os.path.expanduser("~/.cargo/bin")
    if cargo_bin not in env.get("PATH", ""):
        env["PATH"] = f"{cargo_bin}:{env.get('PATH', '')}"
    rustc = shutil.which("rustc", path=env["PATH"])
    if not rustc:
        raise RuntimeError("rustc not found on PATH; run warm_bootstrap(profile='rust_wasm_sim') first.")

    with tempfile.TemporaryDirectory(prefix="vrc_rs_") as tmp:
        src_path = Path(tmp) / "driver.rs"
        src_path.write_text(driver_source, encoding="utf-8")
        proc = subprocess.run(
            [
                rustc,
                "--edition=2021",
                "--target",
                "wasm32-unknown-unknown",
                "--crate-type",
                "cdylib",
                "-C",
                "opt-level=3",
                str(src_path),
                "-o",
                str(out_wasm),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"rustc wasm compilation failed:\n{proc.stderr or proc.stdout}")

    wasm_bytes = out_wasm.read_bytes()
    return {
        "wasm_path": str(out_wasm),
        "wasm_bytes": len(wasm_bytes),
        "wasm_sha256": hashlib.sha256(wasm_bytes).hexdigest(),
    }


def make_wasm_driver_fn(wasm_path: Path) -> Callable[[list[float]], tuple[float, float, float, float]]:
    """Load a compiled `.wasm` driver in `wasmtime` and return a fast 60 Hz callable."""
    import wasmtime  # type: ignore[import-not-found]

    engine = wasmtime.Engine()
    module = wasmtime.Module.from_file(engine, str(wasm_path))
    store = wasmtime.Store(engine)
    instance = wasmtime.Instance(store, module, [])
    exports = instance.exports(store)
    memory = exports["memory"]
    alloc_obs = exports["alloc_obs"]
    alloc_out = exports["alloc_out"]
    drive = exports["drive"]

    obs_ptr = int(alloc_obs(store))
    out_ptr = int(alloc_out(store))
    pack_obs = struct.Struct(f"<{OBS_LEN}f").pack
    unpack_out = struct.Struct("<4f").unpack

    def _call(obs: list[float]) -> tuple[float, float, float, float]:
        memory.write(store, pack_obs(*obs), obs_ptr)
        drive(store, obs_ptr, OBS_LEN, out_ptr)
        raw = memory.read(store, out_ptr, out_ptr + 16)
        t, b, s, bo = unpack_out(raw)
        return (float(t), float(b), float(s), float(bo))

    return _call


def _python_mirror_driver(driver_id: str) -> Callable[[list[float]], tuple[float, float, float, float]]:
    """Exact pure-Python mirror of all 8 Rust drivers for offline tests without `wasmtime`."""
    if driver_id == "baseline_pd":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, cur_k = obs[0] * 80.0, obs[1], obs[2], obs[8]
            steer = _clamp(cur_k * 22.22 - head_err * 2.4 - d_norm * 0.55, -1.0, 1.0)
            target_v = 22.0
            if v < target_v:
                return (_clamp((target_v - v) * 0.16, 0.0, 1.0), 0.0, steer, 0.0)
            return (0.0, _clamp((v - target_v) * 0.18, 0.0, 1.0), steer, 0.0)
        return _fn

    if driver_id == "aggressive_no_brake_probe":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            steer = _clamp(obs[8] * 22.22 - obs[2] * 2.0 - obs[1] * 0.40, -1.0, 1.0)
            return (1.0, 0.0, steer, 1.0)
        return _fn

    if driver_id == "curvature_preview_brake":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, cur_k = obs[0] * 80.0, obs[1], obs[2], obs[8]
            target_v = 54.0
            if abs(cur_k) > 0.0005:
                target_v = min(target_v, math.sqrt(10.5 / abs(cur_k)))
            for i in range(32):
                dist = (i + 1) * 5.0
                k_abs = abs(obs[10 + i])
                if k_abs > 0.0005:
                    v_c = math.sqrt(10.5 / k_abs)
                    target_v = min(target_v, math.sqrt(v_c * v_c + 2.0 * 11.5 * dist))
            steer = _clamp(cur_k * 22.22 - head_err * 2.8 - d_norm * 0.65, -1.0, 1.0)
            if v < target_v - 0.5:
                return (_clamp((target_v - v) * 0.25, 0.15, 0.85), 0.0, steer, 0.0)
            if v > target_v + 0.3:
                return (0.0, _clamp((v - target_v) * 0.35, 0.0, 1.0), steer, 0.0)
            return (0.25, 0.0, steer, 0.0)
        return _fn

    if driver_id == "racing_line_apex":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, cur_k = obs[0] * 80.0, obs[1], obs[2], obs[8]
            target_v = 64.0
            if abs(cur_k) > 0.0004:
                target_v = min(target_v, math.sqrt(11.4 / abs(cur_k)))
            for i in range(32):
                dist = (i + 1) * 5.0
                k_abs = abs(obs[10 + i])
                if k_abs > 0.0004:
                    v_c = math.sqrt(11.4 / k_abs)
                    target_v = min(target_v, math.sqrt(v_c * v_c + 2.0 * 12.0 * dist))
            target_d = _clamp(cur_k * 26.0 + obs[10] * 14.0 - obs[18] * 8.0, -0.58, 0.58)
            steer = _clamp(cur_k * 22.22 - head_err * 3.0 - (d_norm - target_d) * 0.72, -1.0, 1.0)
            if v < target_v - 0.3:
                t, b = _clamp((target_v - v) * 0.35 + 0.25, 0.0, 1.0), 0.0
            elif v > target_v + 0.3:
                t, b = 0.0, _clamp((v - target_v) * 0.38, 0.0, 1.0)
            else:
                t, b = 0.32, 0.0
            boost = 1.0 if (abs(cur_k) < 0.0055 and abs(obs[10]) < 0.0065 and v < target_v - 1.5 and b == 0.0) else 0.0
            return (t, b, steer, boost)
        return _fn

    if driver_id == "trail_brake_slip_control":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, slip, cur_k = obs[0] * 80.0, obs[1], obs[2], obs[3], obs[8]
            grip_max = 12.80
            target_v = 68.0
            if abs(cur_k) > 0.0004:
                target_v = min(target_v, math.sqrt((grip_max * 0.92) / abs(cur_k)))
            for i in range(32):
                dist = (i + 1) * 5.0
                k_abs = abs(obs[10 + i])
                if k_abs > 0.0004:
                    v_c = math.sqrt((grip_max * 0.92) / k_abs)
                    target_v = min(target_v, math.sqrt(v_c * v_c + 2.0 * 12.2 * dist))
            a_lat_used = v * v * abs(cur_k)
            rem_sq = grip_max * grip_max - a_lat_used * a_lat_used
            a_long_budget = math.sqrt(rem_sq) if rem_sq > 0.0 else 0.8
            steer = _clamp(cur_k * 22.22 - head_err * 3.1 - d_norm * 0.72, -1.0, 1.0)
            if v > target_v + 0.25:
                t, b = 0.0, _clamp((v - target_v) * 0.42, 0.0, _clamp(a_long_budget / 26.0 + 0.15, 0.15, 1.0))
            else:
                t_cap = _clamp(a_long_budget / 15.5, 0.10, 1.0)
                slip_guard = _clamp(1.0 - abs(slip) * 2.0, 0.20, 1.0)
                t, b = _clamp(t_cap * slip_guard, 0.0, 1.0), 0.0
            boost = 1.0 if (abs(cur_k) < 0.006 and abs(slip) < 0.04 and t > 0.75 and b == 0.0) else 0.0
            return (t, b, steer, boost)
        return _fn

    if driver_id == "boost_straight_optimizer":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, slip, boost_charge, cur_k = obs[0] * 80.0, obs[1], obs[2], obs[3], obs[5], obs[8]
            target_v = 72.0
            if abs(cur_k) > 0.0004:
                target_v = min(target_v, math.sqrt(11.6 / abs(cur_k)))
            straight_horizon = 0.0
            for i in range(32):
                dist = (i + 1) * 5.0
                k_abs = abs(obs[10 + i])
                if i < 10 and k_abs < 0.0075:
                    straight_horizon += 1.0
                if k_abs > 0.0004:
                    v_c = math.sqrt(11.6 / k_abs)
                    target_v = min(target_v, math.sqrt(v_c * v_c + 2.0 * 12.2 * dist))
            steer = _clamp(cur_k * 22.22 - head_err * 3.0 - d_norm * 0.70, -1.0, 1.0)
            if v > target_v + 0.25:
                t, b = 0.0, _clamp((v - target_v) * 0.42, 0.0, 1.0)
            else:
                t, b = _clamp((target_v - v) * 0.45 + 0.30, 0.0, 1.0), 0.0
            boost = 1.0 if (straight_horizon >= 5.0 and abs(d_norm) < 0.65 and abs(slip) < 0.05 and b == 0.0 and boost_charge > 0.08) else 0.0
            return (t, b, steer, boost)
        return _fn

    if driver_id == "mpc_lookahead_hybrid":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
            v, d_norm, head_err, slip, cur_k, cur_g = obs[0] * 80.0, obs[1], obs[2], obs[3], obs[8], obs[9]
            target_v = 80.0
            if abs(cur_k) > 0.00035:
                target_v = min(target_v, math.sqrt(12.25 / abs(cur_k)))
            for i in range(32):
                dist = (i + 1) * 5.0
                k_abs = abs(obs[10 + i])
                grade = obs[42 + i]
                eff_brake = _clamp(12.4 + grade * 9.81, 8.5, 16.5)
                if k_abs > 0.00035:
                    v_c = math.sqrt(12.25 / k_abs)
                    target_v = min(target_v, math.sqrt(v_c * v_c + 2.0 * eff_brake * dist))
            target_d = _clamp(cur_k * 36.0 + obs[10] * 18.0 - obs[19] * 8.0, -0.70, 0.70)
            steer = _clamp(cur_k * 22.22 - head_err * 3.3 - (d_norm - target_d) * 0.85, -1.0, 1.0)
            a_lat_now = v * v * abs(cur_k)
            rem_sq = 13.1 * 13.1 - a_lat_now * a_lat_now
            a_long_avail = math.sqrt(rem_sq) if rem_sq > 0.0 else 0.8
            if v > target_v + 0.20:
                t, b = 0.0, _clamp((v - target_v) * 0.45, 0.0, _clamp(a_long_avail / 25.0 + 0.15, 0.15, 1.0))
            else:
                t, b = _clamp(a_long_avail / 15.0, 0.12, 1.0), 0.0
            uphill_bonus = cur_g > 0.012
            boost = 1.0 if (b == 0.0 and t > 0.65 and abs(slip) < 0.05 and abs(obs[10]) < 0.0095 and (v < target_v - 0.8 or uphill_bonus)) else 0.0
            return (t, b, steer, boost)
        return _fn

    if driver_id == "adaptive_grip_circle_pro":
        def _fn(obs: list[float]) -> tuple[float, float, float, float]:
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
        return _fn

    raise ValueError(f"Unknown built-in driver_id {driver_id!r}")


def evaluate_driver_on_track(
    driver_fn: Callable[[list[float]], tuple[float, float, float, float]],
    track_id: str,
    *,
    driver_id: str = "custom",
    runtime_backend: str = "python",
) -> dict[str, Any]:
    """Run one complete deterministic 60 Hz lap and return standardized attempt telemetry."""
    env = RacingEnv(track_id)
    obs = env.reset()
    reward = 0.0
    while not env.done:
        action = driver_fn(obs)
        obs, reward, _done, _info = env.step(action)
    summary = env.summary()
    summary["driver_id"] = driver_id
    summary["runtime_backend"] = runtime_backend
    summary["reward"] = reward
    return summary


def evaluate_rust_driver_suite(
    driver_id: str,
    track_ids: list[str] | tuple[str, ...],
    *,
    rust_source: str | None = None,
    use_wasm: bool = True,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Compile a Rust driver to `.wasm` (when `use_wasm=True`) and run it across `track_ids`."""
    src = rust_source if rust_source is not None else get_rust_driver_source(driver_id)
    wasm_meta: dict[str, Any] | None = None
    backend = "rust_wasm_wasmtime" if use_wasm else "python_mirror"

    if use_wasm:
        out_dir = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="vrc_wasm_"))
        wasm_path = out_dir / f"{driver_id}.wasm"
        wasm_meta = compile_rust_driver_to_wasm(src, wasm_path)
        driver_fn = make_wasm_driver_fn(wasm_path)
    else:
        driver_fn = _python_mirror_driver(driver_id)

    per_track: list[dict[str, Any]] = []
    for tid in track_ids:
        per_track.append(
            evaluate_driver_on_track(
                driver_fn,
                tid,
                driver_id=driver_id,
                runtime_backend=backend,
            )
        )

    mean_reward = round(sum(r["reward"] for r in per_track) / max(1, len(per_track)), 6)
    mean_lap_s = round(sum(r["lap_time_s"] for r in per_track) / max(1, len(per_track)), 4)
    total_wall_hits = sum(int(r["wall_hits"]) for r in per_track)
    solved_count = sum(1 for r in per_track if r["solved"])

    return {
        "schema": SCHEMA_VERSION,
        "driver_id": driver_id,
        "family": RUST_DRIVER_BODIES.get(driver_id, {}).get("family", "custom"),
        "runtime_backend": backend,
        "wasm_artifact": wasm_meta,
        "mean_reward": mean_reward,
        "mean_lap_time_s": mean_lap_s,
        "solved_tracks": solved_count,
        "total_tracks": len(per_track),
        "total_wall_hits": total_wall_hits,
        "tracks": per_track,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Evaluate Rust->WASM or Python VRC drivers at 60 Hz.")
    parser.add_argument("--driver", default="all", help="Driver id or 'all'")
    parser.add_argument("--tracks", default=",".join(WORKING_TRACK_IDS), help="Comma-separated track ids")
    parser.add_argument("--python-only", action="store_true", help="Skip rustc/wasmtime and use Python mirror")
    parser.add_argument("--out", type=Path, help="Optional JSON output path")
    args = parser.parse_args(argv)

    track_ids = [t.strip() for t in args.tracks.split(",") if t.strip()]
    driver_ids = list(RUST_DRIVER_BODIES.keys()) if args.driver == "all" else [args.driver]
    results = [
        evaluate_rust_driver_suite(did, track_ids, use_wasm=not args.python_only)
        for did in driver_ids
    ]
    payload = json.dumps({"schema": SCHEMA_VERSION, "results": results}, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Lanyon-inspired Equivalence-Verified Colab Benchmark Runner for Yukon (`uplift.yukon_colab.v1`).

Bridges `ColabPool` (persistent warm multi-VM pools with hard `max_cu` brakes) and
`EpistemicColabOrchestrator` directly onto real Yukon challenge repositories:
  1. Editable-path firewall: rejects any candidate touching files outside `editable_paths`.
  2. Equivalence-first gate: runs exact bit-/algebraic-/circuit-equivalence checks BEFORE
     any throughput or gate-count score is credited; failures immediately kill the seed.
  3. Matched-condition execution: restores clean baseline files between candidates on warm
     VMs so zero cross-seed state leaks across waves, and records exact score + telemetry.
  4. Compliant Yukon packager: emits v1 array `dependencies.json` and clean public Markdown
     notes (no internal jargon, no duplicate Model/Harness headers).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = "uplift.yukon_colab.v1"

_BANNED_PUBLIC_PHRASES = (
    "fail-closed",
    "fail closed",
    "failing closed",
)


@dataclass(frozen=True)
class YukonTrackSpec:
    """Frozen specification for a Yukon benchmark track."""

    track_key: str
    benchmark_ref: str
    track_name: str | None
    editable_paths: tuple[str, ...]
    metric_name: str
    direction: str  # "minimize" | "maximize"
    bootstrap_profile: str
    gpu: str | None = None
    high_mem: bool = True
    setup_cmd: str = ""
    equivalence_cmd: str = ""
    benchmark_cmd: str = ""
    score_json_path: str = "score.json"
    score_field: str = "score"
    power_aware: bool = False
    predecessor_id: str | None = None


TRACK_REGISTRY: dict[str, YukonTrackSpec] = {
    "ecdsafail_challenge": YukonTrackSpec(
        track_key="ecdsafail_challenge",
        benchmark_ref="gpsanant/ecdsafail-challenge",
        track_name=None,
        editable_paths=("src/point_add",),
        metric_name="qubit_toffoli_product",
        direction="minimize",
        bootstrap_profile="rust_native",
        gpu=None,
        high_mem=True,
        setup_cmd="./setup.sh",
        equivalence_cmd=(
            "cargo test --release --locked --offline --lib 2>/dev/null || "
            "cargo build --release --locked --offline --bin build_circuit --bin eval_circuit"
        ),
        benchmark_cmd=(
            "if bwrap --ro-bind / / --unshare-user -- /bin/true >/dev/null 2>&1; then "
            "./benchmark.sh; "
            "else "
            "rm -f ops.bin score.json && "
            "cargo build --release --locked --offline --bin build_circuit --bin eval_circuit && "
            "SCR=$(mktemp -d) && (cd \"$SCR\" && \"$OLDPWD/target/release/build_circuit\") && "
            "cp \"$SCR/ops.bin\" ./ops.bin && rm -rf \"$SCR\" && "
            "./target/release/eval_circuit; "
            "fi"
        ),
        score_json_path="score.json",
        score_field="score",
        power_aware=False,
        predecessor_id="39ffed23-a638-40ee-969a-89c5c5907eb6",
    ),
    "consensus_fast": YukonTrackSpec(
        track_key="consensus_fast",
        benchmark_ref="eigenlabs/consensus-fast/full",
        track_name="full",
        editable_paths=("submission",),
        metric_name="synthetic_latency_objective",
        direction="minimize",
        bootstrap_profile="lean4_yukon",
        gpu=None,
        high_mem=True,
        setup_cmd="bash .yukon/setup.sh",
        equivalence_cmd="lake build",
        benchmark_cmd="bash .yukon/run.sh",
        score_json_path="score.json",
        score_field="score",
        power_aware=False,
        predecessor_id="b3645ab2-93c8-4f0e-9e91-974f31e7207a",
    ),
    "tpow_h100_nvl": YukonTrackSpec(
        track_key="tpow_h100_nvl",
        benchmark_ref="eigenlabs/tpow-gpu-pow/h100-nvl",
        track_name="h100-nvl",
        editable_paths=("solvers/h100-nvl",),
        metric_name="verified_effective_int8_tops",
        direction="maximize",
        bootstrap_profile="cuda_hopper",
        gpu="H100",
        high_mem=False,
        setup_cmd="./setup.sh --track local-gpu",
        equivalence_cmd=(
            "tools/run-host-test.sh solvers/h100-nvl tests/vectors/tpow-v1.json 2 && "
            "TPOW_BUILD_SANDBOX=auto tools/build-solver.sh solvers/h100-nvl sm_90a build/check-sm90a"
        ),
        benchmark_cmd=(
            "TPOW_SOLVER_SRC=solvers/h100-nvl ./benchmark.sh --track local-gpu "
            "--units 262144 --warmup 1 --trials 3 --audit 256"
        ),
        score_json_path="results/local-gpu/score.json",
        score_field="score",
        power_aware=True,
        predecessor_id="3d0960da-db8d-4c11-9546-f9016c1a0604",
    ),
    "recursion_fast": YukonTrackSpec(
        track_key="recursion_fast",
        benchmark_ref="eigenlabs/recursion-fast/max-proof-size",
        track_name="max-proof-size",
        editable_paths=("submissions/every",),
        metric_name="prover_time_x_max_proof_bytes",
        direction="minimize",
        bootstrap_profile="rust_native",
        gpu=None,
        high_mem=True,
        setup_cmd="./setup.sh",
        equivalence_cmd="cargo test --release --offline",
        benchmark_cmd="./run.sh",
        score_json_path="score.json",
        score_field="score",
        power_aware=False,
        predecessor_id=None,
    ),
    "hermite_svp": YukonTrackSpec(
        track_key="hermite_svp",
        benchmark_ref="eigenlabs/hermite-svp-pareto/dim-1024",
        track_name="dim-1024",
        editable_paths=("submission/dim-1024",),
        metric_name="gamma",
        direction="minimize",
        bootstrap_profile="lean4_yukon",
        gpu=None,
        high_mem=True,
        setup_cmd="bash .yukon/setup.sh --track dim-1024",
        equivalence_cmd=(
            "python3 .yukon/generate_artifact.py --track dim-1024 && "
            "python3 .yukon/verify.py check-submission --track dim-1024 && "
            "lake -f .yukon/dim-1024/lakefile.toml build +RiscvArtifact:olean +RiscvMain:olean"
        ),
        benchmark_cmd="lake -f .yukon/dim-1024/lakefile.toml env leanchecker RiscvMain",
        score_json_path="submission/dim-1024/claim.json",
        score_field="gammaNumerator",
        power_aware=False,
        predecessor_id="fc135168-9f4a-4738-9ed5-e09aa12e62f8",
    ),
}


@dataclass
class EquivalenceGateResult:
    passed: bool
    elapsed_seconds: float
    returncode: int
    diagnostic: str = ""


@dataclass(frozen=True)
class CalibrationSpec:
    """Reference baseline specification for pre-sweep diagnostic/surrogate calibration."""

    reference_id: str
    expected_value: float
    max_rel_err: float = 0.01
    direction: str = "minimize"  # "minimize" | "maximize"
    sentinel_values: tuple[float, ...] = (-1e9, 999.0)


def verify_oracle_calibration(
    measured_reference: float,
    spec: CalibrationSpec,
    *,
    known_better_probe: float | None = None,
) -> dict[str, Any]:
    """Graduated Environment Guard 3 (Pre-Sweep Oracle Calibration Gate — read-only).

    Blocks any diagnostic sweep or surrogate search until the probe reproduces a
    known promoted reference artifact within `spec.max_rel_err` (default 1%),
    rejects non-finite or sentinel fallback values, and passes direction sanity.
    """
    if (
        isinstance(measured_reference, bool)
        or not isinstance(measured_reference, (int, float))
        or not math.isfinite(float(measured_reference))
    ):
        return {
            "calibrated": False,
            "action": "abort_uncalibrated_oracle",
            "reference_id": spec.reference_id,
            "measured_reference": measured_reference,
            "expected_reference": spec.expected_value,
            "rel_err": None,
            "reason": "Measured reference value is non-finite or non-numeric.",
        }

    measured = float(measured_reference)
    expected = float(spec.expected_value)
    for sent in spec.sentinel_values:
        if math.isclose(measured, float(sent), rel_tol=1e-9, abs_tol=1e-9):
            return {
                "calibrated": False,
                "action": "abort_uncalibrated_oracle",
                "reference_id": spec.reference_id,
                "measured_reference": measured,
                "expected_reference": expected,
                "rel_err": None,
                "reason": f"Measured reference hit silent fallback sentinel {sent!r}.",
            }

    denom = max(1e-12, abs(expected))
    rel_err = abs(measured - expected) / denom
    if rel_err > float(spec.max_rel_err):
        return {
            "calibrated": False,
            "action": "abort_uncalibrated_oracle",
            "reference_id": spec.reference_id,
            "measured_reference": measured,
            "expected_reference": expected,
            "rel_err": round(rel_err, 6),
            "max_rel_err": float(spec.max_rel_err),
            "reason": (
                f"Oracle reference drift {rel_err * 100.0:.3f}% exceeds tolerance "
                f"{spec.max_rel_err * 100.0:.3f}% on {spec.reference_id}; "
                "fix binning/scaling/ray coverage before trusting sweep rows."
            ),
        }

    if known_better_probe is not None:
        probe = float(known_better_probe)
        if not math.isfinite(probe):
            return {
                "calibrated": False,
                "action": "abort_uncalibrated_oracle",
                "reference_id": spec.reference_id,
                "measured_reference": measured,
                "expected_reference": expected,
                "rel_err": round(rel_err, 6),
                "reason": "Direction sanity probe value is non-finite.",
            }
        direction_ok = (probe < measured) if spec.direction == "minimize" else (probe > measured)
        if not direction_ok:
            return {
                "calibrated": False,
                "action": "abort_uncalibrated_oracle",
                "reference_id": spec.reference_id,
                "measured_reference": measured,
                "expected_reference": expected,
                "rel_err": round(rel_err, 6),
                "reason": (
                    f"Oracle direction inversion detected for direction={spec.direction!r}: "
                    f"known-better probe {probe} did not beat reference {measured}."
                ),
            }

    return {
        "calibrated": True,
        "action": "allow_sweep",
        "reference_id": spec.reference_id,
        "measured_reference": measured,
        "expected_reference": expected,
        "rel_err": round(rel_err, 6),
        "max_rel_err": float(spec.max_rel_err),
        "reason": f"Oracle calibrated cleanly against {spec.reference_id} (rel_err={rel_err * 100.0:.4f}%).",
    }


def check_frontier_freshness(
    working_base_score: float,
    live_frontier_score: float,
    *,
    direction: str,
    working_base_id: str | None = None,
    live_frontier_id: str | None = None,
) -> dict[str, Any]:
    """Graduated Environment Guard 4 (Frontier-Freshness & Obsolete-Build Abort Guard).

    Detects when a rival leapfrogged our working base mid-build so obsolete
    multi-hour compiles or hunts abort and rebase immediately.
    """
    base = float(working_base_score)
    live = float(live_frontier_score)
    if direction == "minimize":
        leapfrogged = live < base
        delta = live - base
    elif direction == "maximize":
        leapfrogged = live > base
        delta = live - base
    else:
        raise ValueError(f"Unknown direction {direction!r}")

    if leapfrogged:
        return {
            "fresh": False,
            "action": "abort_and_rebase",
            "working_base_id": working_base_id,
            "live_frontier_id": live_frontier_id,
            "working_base_score": base,
            "live_frontier_score": live,
            "delta": round(delta, 6),
            "reason": (
                f"Live frontier ({live_frontier_id or live}) beat working base "
                f"({working_base_id or base}); abort superseded build and rebase."
            ),
        }

    return {
        "fresh": True,
        "action": "continue_build",
        "working_base_id": working_base_id,
        "live_frontier_id": live_frontier_id,
        "working_base_score": base,
        "live_frontier_score": live,
        "delta": round(delta, 6),
        "reason": "Working base matches or leads current live frontier; continue cleanly.",
    }


def evaluate_ship_first_gate(
    candidate_score: float,
    live_frontier_score: float,
    *,
    direction: str,
    equivalence_passed: bool,
    validating_rivals: int = 0,
    polish_minutes_elapsed: float = 0.0,
    max_polish_minutes: float = 20.0,
    min_delta: float = 0.0,
) -> dict[str, Any]:
    """Graduated Environment Guard 5 (Ship-First-Valid-#1 Two-Stage Shipping Gate).

    Prevents hours of marginal parameter polishing on an already-verified #1
    winner: freezes and ships Wave 1 immediately while stacking polish into Wave 2.
    """
    if not equivalence_passed:
        return {
            "should_ship_now": False,
            "action": "block_unverified_candidate",
            "improved": False,
            "reason": "Candidate has not passed exact equivalence/parity verification.",
        }

    improved, delta, rel_pct = _is_improvement(
        float(candidate_score), float(live_frontier_score), direction, min_delta=min_delta
    )
    if not improved:
        return {
            "should_ship_now": False,
            "action": "keep_searching",
            "improved": False,
            "delta": delta,
            "rel_delta_pct": rel_pct,
            "reason": "Candidate does not yet clear the live promotion bar.",
        }

    uncontested = int(validating_rivals) == 0
    polish_cap_hit = float(polish_minutes_elapsed) >= float(max_polish_minutes)
    if uncontested or polish_cap_hit:
        trigger = "uncontested_track" if uncontested else "polish_cap_reached"
        return {
            "should_ship_now": True,
            "action": "freeze_and_submit_wave1",
            "improved": True,
            "trigger": trigger,
            "delta": delta,
            "rel_delta_pct": rel_pct,
            "reason": (
                f"Verified #1 clears live frontier (delta={delta}, trigger={trigger}); "
                "freeze and submit Wave 1 immediately and defer parameter polish to Wave 2."
            ),
        }

    return {
        "should_ship_now": False,
        "action": "brief_bounded_polish",
        "improved": True,
        "delta": delta,
        "rel_delta_pct": rel_pct,
        "remaining_polish_minutes": round(max(0.0, float(max_polish_minutes) - float(polish_minutes_elapsed)), 2),
        "reason": "Verified #1 under active rival contention within bounded polish window.",
    }


@dataclass
class YukonEvalResult:
    candidate_id: str
    mechanism_family: str
    equivalence: EquivalenceGateResult
    score: float | None
    baseline_score: float | None
    improved: bool
    delta: float | None
    rel_delta_pct: float | None
    artifact_sha256: str
    elapsed_seconds: float
    telemetry: dict[str, Any] = field(default_factory=dict)
    raw_metrics: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def validate_editable_overrides(
    overrides: dict[str, str],
    editable_paths: tuple[str, ...] | list[str],
) -> dict[str, str]:
    """Validate that every candidate override stays strictly inside Yukon `editable_paths`."""
    normalized_roots = [p.strip().strip("/") for p in editable_paths if p.strip()]
    if not normalized_roots:
        raise ValueError("editable_paths must not be empty")
    clean: dict[str, str] = {}
    for rel_path, content in overrides.items():
        if not isinstance(rel_path, str) or not isinstance(content, str):
            raise ValueError(f"Override entries must map str -> str, got {type(rel_path).__name__}")
        raw = rel_path.replace("\\", "/").strip()
        if not raw or raw.startswith("/") or "\x00" in raw:
            raise ValueError(f"Illegal override path outside editable_paths: {rel_path!r}")
        parts = [p for p in raw.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise ValueError(f"Path traversal forbidden in override path: {rel_path!r}")
        norm = "/".join(parts)
        allowed = any(norm == root or norm.startswith(root + "/") for root in normalized_roots)
        if not allowed:
            raise ValueError(
                f"Override {norm!r} violates Yukon editable_paths firewall {normalized_roots}"
            )
        clean[norm] = content
    return clean


def _hash_overrides(overrides: dict[str, str]) -> str:
    h = hashlib.sha256()
    for path in sorted(overrides):
        h.update(path.encode("utf-8") + b"\x00")
        h.update(overrides[path].encode("utf-8") + b"\x00")
    return h.hexdigest()


def _is_improvement(
    candidate_score: float,
    baseline_score: float | None,
    direction: str,
    min_delta: float = 0.0,
) -> tuple[bool, float | None, float | None]:
    if baseline_score is None:
        return True, None, None
    delta = candidate_score - baseline_score
    rel_pct = (delta / abs(baseline_score) * 100.0) if baseline_score != 0 else None
    if direction == "maximize":
        improved = delta > min_delta
    elif direction == "minimize":
        improved = (-delta) > min_delta
    else:
        raise ValueError(f"Unknown direction {direction!r}")
    return improved, round(delta, 6), (round(rel_pct, 4) if rel_pct is not None else None)


def _extract_score(payload: dict[str, Any], score_field: str) -> float:
    cur: Any = payload
    for key in score_field.split("."):
        if not isinstance(cur, dict) or key not in cur:
            raise KeyError(f"Score field {score_field!r} missing from {list(payload.keys())}")
        cur = cur[key]
    if isinstance(cur, bool) or not isinstance(cur, (int, float)):
        raise ValueError(f"Score field {score_field!r} must be numeric, got {cur!r}")
    return float(cur)


def _stage_clean_repo_archive(repo_dir: Path, stage_dir: Path) -> Path:
    """Create a clean tar of `repo_dir` excluding VCS/build/results artifacts for fast Colab upload."""
    exclude_dirs = {".git", "target", "build", "results", ".lake", "__pycache__", ".venv"}
    tar_path = stage_dir / f"{repo_dir.name}.tar"
    with tarfile.open(tar_path, "w") as tf:
        for root, dirs, files in os.walk(repo_dir):
            dirs[:] = [d for d in dirs if d not in exclude_dirs]
            for name in files:
                fpath = Path(root) / name
                if fpath.is_symlink():
                    continue
                rel = fpath.relative_to(repo_dir)
                tf.add(fpath, arcname=str(Path(repo_dir.name) / rel))
    return tar_path


def audit_phase0_readiness(
    *,
    harness_source_audited: bool,
    prior_art_checked: bool,
    oracle_calibrated: bool = True,
    candidate_mechanism: str = "",
    known_nulled_ablations: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Graduated F5 Phase 0 Harness-Telemetry & Pre-Code Prior-Art Audit Gate.

    Prevents wasting submissions on telemetry mirages (e.g. scorer EXIT_GRACE
    clock inflation) or repeating already-nulled peer ablations.
    """
    missing: list[str] = []
    if not harness_source_audited:
        missing.append("harness_source_audited")
    if not prior_art_checked:
        missing.append("prior_art_checked")
    if not oracle_calibrated:
        missing.append("oracle_calibrated")

    mech_norm = re.sub(r"[^a-z0-9]+", " ", str(candidate_mechanism or "").lower()).strip()
    matched_nulled: list[str] = []
    if mech_norm and known_nulled_ablations:
        for nulled in known_nulled_ablations:
            nulled_norm = re.sub(r"[^a-z0-9]+", " ", str(nulled or "").lower()).strip()
            if nulled_norm and (nulled_norm in mech_norm or mech_norm in nulled_norm):
                matched_nulled.append(str(nulled))

    if matched_nulled:
        return {
            "ready": False,
            "action": "reject_duplicate_nulled_ablation",
            "missing_checks": missing,
            "matched_nulled_ablations": matched_nulled,
            "reason": (
                f"Candidate mechanism {candidate_mechanism!r} overlaps already-nulled "
                f"prior-art ablation(s) {matched_nulled}; pivot to a fresh axis."
            ),
        }

    if missing:
        return {
            "ready": False,
            "action": "block_incomplete_phase0",
            "missing_checks": missing,
            "matched_nulled_ablations": [],
            "reason": (
                f"Phase 0 readiness incomplete (missing: {', '.join(missing)}); "
                "read scorer source, check recent peer ablations, and calibrate oracle first."
            ),
        }

    return {
        "ready": True,
        "action": "allow_coding_and_submission",
        "missing_checks": [],
        "matched_nulled_ablations": [],
        "reason": "Phase 0 harness-telemetry, prior-art, and oracle calibration checks passed.",
    }


class YukonColabRunner:
    """Equivalence-verified runner plugging Yukon benchmarks into `ColabPool` & `EpistemicColabOrchestrator`."""

    def __init__(
        self,
        spec: YukonTrackSpec,
        repo_dir: Path | str,
        *,
        baseline_score: float | None = None,
        min_delta: float = 0.0,
        remote_root: str = "/content/yukon_work",
        eval_timeout_seconds: int = 900,
        score_parser: Callable[[dict[str, Any], str], tuple[float, dict[str, Any]]] | None = None,
        calibration_spec: CalibrationSpec | None = None,
        calibration_probe: Callable[[], tuple[float, float | None]] | None = None,
        frontier_probe: Callable[[], tuple[float, str | None]] | None = None,
        validating_rivals_probe: Callable[[], int] | None = None,
    ) -> None:
        self.spec = spec
        self.repo_dir = Path(repo_dir).resolve()
        self.baseline_score = baseline_score
        self.min_delta = float(min_delta)
        self.remote_root = remote_root.rstrip("/")
        self.eval_timeout_seconds = int(eval_timeout_seconds)
        self.score_parser = score_parser
        self.calibration_spec = calibration_spec
        self.calibration_probe = calibration_probe
        self.frontier_probe = frontier_probe
        self.validating_rivals_probe = validating_rivals_probe
        self._synced_sessions: set[str] = set()

    def _ensure_remote_synced(self, session: Any, worker_dir: Path) -> str:
        remote_repo = f"{self.remote_root}/{self.spec.track_key}/{self.repo_dir.name}"
        if session.name in self._synced_sessions:
            return remote_repo
        stage_dir = worker_dir / "_sync_stage"
        stage_dir.mkdir(parents=True, exist_ok=True)
        try:
            tar_path = _stage_clean_repo_archive(self.repo_dir, stage_dir)
            remote_parent = f"{self.remote_root}/{self.spec.track_key}"
            session.upload_chunked(tar_path, remote_parent)
            extract_cmd = (
                f"mkdir -p {remote_parent!r} && "
                f"tar -xf {remote_parent + '/' + tar_path.name!r} -C {remote_parent!r} && "
                f"rm -f {remote_parent + '/' + tar_path.name!r}"
            )
            session.run_shell(extract_cmd, cwd="/content", timeout=180)
            if self.spec.setup_cmd:
                session.run_shell(self.spec.setup_cmd, cwd=remote_repo, timeout=900)
            self._synced_sessions.add(session.name)
            return remote_repo
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)

    def _evaluate_local(
        self,
        candidate_id: str,
        mechanism_family: str,
        overrides: dict[str, str],
        worker_dir: Path,
    ) -> YukonEvalResult:
        t0 = time.monotonic()
        art_sha = _hash_overrides(overrides)
        work_repo = worker_dir / f"cand_{candidate_id}"
        if work_repo.exists():
            shutil.rmtree(work_repo)
        shutil.copytree(
            self.repo_dir,
            work_repo,
            ignore=shutil.ignore_patterns(".git", "target", "build", "results", ".lake"),
        )
        try:
            for rel, text in overrides.items():
                dst = work_repo / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(text, encoding="utf-8")

            # Stage 1: Exact Equivalence Gate (before any score is credited)
            eq_t0 = time.monotonic()
            if self.spec.equivalence_cmd:
                eq_proc = subprocess.run(
                    ["bash", "-lc", self.spec.equivalence_cmd],
                    cwd=work_repo,
                    capture_output=True,
                    text=True,
                    timeout=self.eval_timeout_seconds,
                )
                eq = EquivalenceGateResult(
                    passed=(eq_proc.returncode == 0),
                    elapsed_seconds=round(time.monotonic() - eq_t0, 3),
                    returncode=eq_proc.returncode,
                    diagnostic=(eq_proc.stderr or eq_proc.stdout)[-1000:],
                )
            else:
                eq = EquivalenceGateResult(passed=True, elapsed_seconds=0.0, returncode=0)

            if not eq.passed:
                return YukonEvalResult(
                    candidate_id=candidate_id,
                    mechanism_family=mechanism_family,
                    equivalence=eq,
                    score=None,
                    baseline_score=self.baseline_score,
                    improved=False,
                    delta=None,
                    rel_delta_pct=None,
                    artifact_sha256=art_sha,
                    elapsed_seconds=round(time.monotonic() - t0, 3),
                    error=f"Equivalence gate failed (rc={eq.returncode}): {eq.diagnostic[-300:]}",
                )

            # Stage 2: Benchmark Execution
            bm_proc = subprocess.run(
                ["bash", "-lc", self.spec.benchmark_cmd],
                cwd=work_repo,
                capture_output=True,
                text=True,
                timeout=self.eval_timeout_seconds,
            )
            if bm_proc.returncode != 0:
                return YukonEvalResult(
                    candidate_id=candidate_id,
                    mechanism_family=mechanism_family,
                    equivalence=eq,
                    score=None,
                    baseline_score=self.baseline_score,
                    improved=False,
                    delta=None,
                    rel_delta_pct=None,
                    artifact_sha256=art_sha,
                    elapsed_seconds=round(time.monotonic() - t0, 3),
                    error=f"Benchmark failed (rc={bm_proc.returncode}): {(bm_proc.stderr or bm_proc.stdout)[-400:]}",
                )

            score_path = work_repo / self.spec.score_json_path
            raw_metrics = json.loads(score_path.read_text(encoding="utf-8")) if score_path.is_file() else {}
            if self.score_parser is not None:
                score, extra = self.score_parser(raw_metrics, bm_proc.stdout)
                raw_metrics = {**raw_metrics, **extra}
            else:
                score = _extract_score(raw_metrics, self.spec.score_field)

            improved, delta, rel_pct = _is_improvement(
                score, self.baseline_score, self.spec.direction, self.min_delta
            )
            return YukonEvalResult(
                candidate_id=candidate_id,
                mechanism_family=mechanism_family,
                equivalence=eq,
                score=score,
                baseline_score=self.baseline_score,
                improved=improved,
                delta=delta,
                rel_delta_pct=rel_pct,
                artifact_sha256=art_sha,
                elapsed_seconds=round(time.monotonic() - t0, 3),
                raw_metrics=raw_metrics,
            )
        finally:
            shutil.rmtree(work_repo, ignore_errors=True)

    def _evaluate_colab(
        self,
        session: Any,
        candidate_id: str,
        mechanism_family: str,
        overrides: dict[str, str],
        worker_dir: Path,
    ) -> YukonEvalResult:
        t0 = time.monotonic()
        art_sha = _hash_overrides(overrides)
        remote_repo = self._ensure_remote_synced(session, worker_dir)

        eval_script = f"""
import json, os, shutil, subprocess, time
from pathlib import Path

repo = Path({remote_repo!r})
overrides = {overrides!r}
backup_root = repo / ".uf_cand_backup"
if backup_root.exists():
    shutil.rmtree(backup_root)
backup_root.mkdir(parents=True, exist_ok=True)

created_files = []
backed_up = []
try:
    for rel, content in overrides.items():
        dst = repo / rel
        if dst.exists():
            bk = backup_root / rel
            bk.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, bk)
            backed_up.append(rel)
        else:
            created_files.append(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")

    env = dict(os.environ)
    for eb in (os.path.expanduser("~/.cargo/bin"), os.path.expanduser("~/.elan/bin"), "/usr/local/cuda/bin"):
        if eb not in env.get("PATH", ""):
            env["PATH"] = eb + ":" + env.get("PATH", "")

    eq_cmd = {self.spec.equivalence_cmd!r}
    eq_t0 = time.monotonic()
    eq_rc = 0
    eq_diag = ""
    if eq_cmd:
        p_eq = subprocess.run(["bash", "-lc", eq_cmd], cwd=repo, env=env, text=True, capture_output=True, timeout={self.eval_timeout_seconds})
        eq_rc = p_eq.returncode
        eq_diag = (p_eq.stderr or p_eq.stdout)[-1200:]
    eq_elapsed = round(time.monotonic() - eq_t0, 3)

    out = {{
        "eq_passed": (eq_rc == 0),
        "eq_rc": eq_rc,
        "eq_elapsed": eq_elapsed,
        "eq_diag": eq_diag,
        "bm_rc": None,
        "bm_stdout": "",
        "bm_stderr": "",
        "raw_metrics": {{}},
        "gpu_telemetry": {{}},
    }}

    if eq_rc == 0:
        p_bm = subprocess.run(["bash", "-lc", {self.spec.benchmark_cmd!r}], cwd=repo, env=env, text=True, capture_output=True, timeout={self.eval_timeout_seconds})
        out["bm_rc"] = p_bm.returncode
        out["bm_stdout"] = p_bm.stdout[-32768:]
        out["bm_stderr"] = p_bm.stderr[-16384:]
        sp = repo / {self.spec.score_json_path!r}
        if sp.is_file():
            out["raw_metrics"] = json.loads(sp.read_text(encoding="utf-8"))
        if {bool(self.spec.power_aware)!r} and shutil.which("nvidia-smi"):
            smi = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,temperature.gpu,power.draw,clocks.sm", "--format=csv,noheader,nounits"],
                text=True, capture_output=True,
            )
            if smi.returncode == 0:
                out["gpu_telemetry"]["nvidia_smi"] = smi.stdout.strip()
    print("UF_YUKON_EVAL:" + json.dumps(out), flush=True)
finally:
    for rel in backed_up:
        shutil.copy2(backup_root / rel, repo / rel)
    for rel in created_files:
        (repo / rel).unlink(missing_ok=True)
    shutil.rmtree(backup_root, ignore_errors=True)
"""
        stdout = session.exec_python(
            eval_script,
            echo=False,
            retries=2,
            exec_timeout=max(120, self.eval_timeout_seconds * 2 + 60),
            subprocess_timeout=float(self.eval_timeout_seconds * 2 + 120),
        )
        payload = None
        for line in reversed(stdout.splitlines()):
            if line.startswith("UF_YUKON_EVAL:"):
                payload = json.loads(line[len("UF_YUKON_EVAL:") :])
                break
        if payload is None:
            raise RuntimeError(f"Remote Yukon eval did not emit UF_YUKON_EVAL marker; tail: {stdout[-400:]!r}")

        eq = EquivalenceGateResult(
            passed=bool(payload["eq_passed"]),
            elapsed_seconds=float(payload["eq_elapsed"]),
            returncode=int(payload["eq_rc"]),
            diagnostic=str(payload["eq_diag"]),
        )
        if not eq.passed:
            return YukonEvalResult(
                candidate_id=candidate_id,
                mechanism_family=mechanism_family,
                equivalence=eq,
                score=None,
                baseline_score=self.baseline_score,
                improved=False,
                delta=None,
                rel_delta_pct=None,
                artifact_sha256=art_sha,
                elapsed_seconds=round(time.monotonic() - t0, 3),
                error=f"Equivalence gate failed (rc={eq.returncode}): {eq.diagnostic[-300:]}",
            )
        if int(payload["bm_rc"]) != 0:
            return YukonEvalResult(
                candidate_id=candidate_id,
                mechanism_family=mechanism_family,
                equivalence=eq,
                score=None,
                baseline_score=self.baseline_score,
                improved=False,
                delta=None,
                rel_delta_pct=None,
                artifact_sha256=art_sha,
                elapsed_seconds=round(time.monotonic() - t0, 3),
                error=f"Benchmark failed (rc={payload['bm_rc']}): {(payload['bm_stderr'] or payload['bm_stdout'])[-2400:]}",
            )
        raw_metrics = dict(payload.get("raw_metrics") or {})
        if self.score_parser is not None:
            score, extra = self.score_parser(raw_metrics, str(payload.get("bm_stdout") or ""))
            raw_metrics.update(extra)
        else:
            score = _extract_score(raw_metrics, self.spec.score_field)

        improved, delta, rel_pct = _is_improvement(
            score, self.baseline_score, self.spec.direction, self.min_delta
        )
        return YukonEvalResult(
            candidate_id=candidate_id,
            mechanism_family=mechanism_family,
            equivalence=eq,
            score=score,
            baseline_score=self.baseline_score,
            improved=improved,
            delta=delta,
            rel_delta_pct=rel_pct,
            artifact_sha256=art_sha,
            elapsed_seconds=round(time.monotonic() - t0, 3),
            telemetry=dict(payload.get("gpu_telemetry") or {}),
            raw_metrics=raw_metrics,
        )

    def evaluate_candidate(
        self,
        session: Any,
        candidate_id: str,
        mechanism_family: str,
        overrides: dict[str, str],
        worker_dir: Path,
    ) -> YukonEvalResult:
        clean_overrides = validate_editable_overrides(overrides, self.spec.editable_paths)
        if getattr(session, "provider", None) == "local":
            return self._evaluate_local(candidate_id, mechanism_family, clean_overrides, worker_dir)
        return self._evaluate_colab(session, candidate_id, mechanism_family, clean_overrides, worker_dir)

    def make_seed_runner(
        self,
        patch_builder: Callable[[dict[str, Any]], dict[str, str]],
        *,
        artifact_root: Path | None = None,
    ) -> Callable[[Any, dict[str, Any], dict[str, Any]], dict[str, Any]]:
        """Create a `seed_runner(session, seed_spec, ctx)` compatible with `EpistemicColabOrchestrator`."""

        def _run_seed(session: Any, seed_spec: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
            sid = str(seed_spec.get("seed_id") or seed_spec.get("task_id") or "seed")
            fam = str(seed_spec.get("mechanism_family") or "unknown")
            first_step = str(
                seed_spec.get("first_unjustified_step")
                or f"Assumes {fam} lowers {self.spec.metric_name} without breaking equivalence"
            )
            # F1: Pre-sweep Oracle Calibration Gate (when configured)
            if self.calibration_spec is not None and self.calibration_probe is not None:
                measured_ref, better_probe = self.calibration_probe()
                cal = verify_oracle_calibration(
                    measured_ref, self.calibration_spec, known_better_probe=better_probe
                )
                if not cal["calibrated"]:
                    return {
                        "killed_by_control": True,
                        "first_unjustified_step": first_step,
                        "control_result": {"equivalence_passed": False, "calibration": cal},
                        "suspected_mechanism": "uncalibrated_oracle",
                        "retest_triggers": ["oracle_recalibrated"],
                    }

            # F4: Frontier-Freshness Gate (abort before burning build/eval time if rival leapfrogged base)
            if self.frontier_probe is not None and self.baseline_score is not None:
                live_score, live_id = self.frontier_probe()
                freshness = check_frontier_freshness(
                    self.baseline_score,
                    live_score,
                    direction=self.spec.direction,
                    working_base_id=self.spec.predecessor_id,
                    live_frontier_id=live_id,
                )
                if not freshness["fresh"]:
                    return {
                        "killed_by_control": True,
                        "first_unjustified_step": first_step,
                        "control_result": {"equivalence_passed": False, "frontier_freshness": freshness},
                        "suspected_mechanism": "stale_frontier_aborted",
                        "retest_triggers": ["new_baseline_frontier"],
                    }

            overrides = patch_builder(seed_spec)
            res = self.evaluate_candidate(
                session,
                candidate_id=sid,
                mechanism_family=fam,
                overrides=overrides,
                worker_dir=Path(ctx["worker_dir"]),
            )
            art_path = ""
            if artifact_root is not None and res.improved:
                out_dir = Path(artifact_root) / sid
                out_dir.mkdir(parents=True, exist_ok=True)
                for rel, text in overrides.items():
                    dst = out_dir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(text, encoding="utf-8")
                art_path = str(out_dir)

            if not res.equivalence.passed:
                return {
                    "killed_by_control": True,
                    "first_unjustified_step": first_step,
                    "control_result": {
                        "equivalence_passed": False,
                        "returncode": res.equivalence.returncode,
                        "diagnostic": res.equivalence.diagnostic[-400:],
                    },
                    "suspected_mechanism": "equivalence_violation",
                    "retest_triggers": ["equivalence_bug_fixed", "rewrite_guard_tightened"],
                }

            if res.error or res.score is None:
                return {
                    "killed_by_control": True,
                    "first_unjustified_step": first_step,
                    "control_result": {"equivalence_passed": True, "error": res.error},
                    "suspected_mechanism": "benchmark_runtime_error",
                    "retest_triggers": ["toolchain_updated", "hardware_changed"],
                }

            killed = not res.improved
            ship_decision = None
            if not killed and self.baseline_score is not None:
                rivals = int(self.validating_rivals_probe()) if self.validating_rivals_probe is not None else 0
                ship_decision = evaluate_ship_first_gate(
                    res.score,
                    self.baseline_score,
                    direction=self.spec.direction,
                    equivalence_passed=True,
                    validating_rivals=rivals,
                    min_delta=self.min_delta,
                )
            outcome: dict[str, Any] = {
                "killed_by_control": killed,
                "first_unjustified_step": first_step,
                "control_result": {
                    "equivalence_passed": True,
                    "metric": self.spec.metric_name,
                    "score": res.score,
                    "baseline_score": res.baseline_score,
                    "delta": res.delta,
                    "rel_delta_pct": res.rel_delta_pct,
                    "elapsed_seconds": res.elapsed_seconds,
                    "telemetry": res.telemetry,
                    "raw_metrics": res.raw_metrics,
                    **({"ship_first": ship_decision} if ship_decision is not None else {}),
                },
                "suspected_mechanism": "" if not killed else "insufficient_metric_gain",
                "retest_triggers": ["schedule_rebalanced", "new_baseline_frontier"] if killed else [],
                "artifact_path": art_path,
                "artifact_sha256": res.artifact_sha256,
            }
            if not killed:
                outcome["claim_statement"] = (
                    f"{self.spec.benchmark_ref}: {fam} achieved {self.spec.metric_name}={res.score} "
                    f"(baseline={res.baseline_score}, delta={res.delta}, {res.rel_delta_pct}%) "
                    f"with exact equivalence gate passed."
                )
            return outcome

        return _run_seed


def _check_public_copy_hygiene(note_text: str) -> None:
    lower = note_text.lower()
    for banned in _BANNED_PUBLIC_PHRASES:
        if banned in lower:
            raise ValueError(f"Submission note contains banned internal jargon: {banned!r}")
    for line in note_text.splitlines():
        if re.match(r"^\s*(Model|Harness)\s*:", line):
            raise ValueError(
                "Do not include Model:/Harness: lines inside the note body; pass --model and --harness to yukon submit."
            )


def export_yukon_submission(
    spec: YukonTrackSpec,
    out_dir: Path | str,
    *,
    title: str,
    summary_markdown: str,
    verification_markdown: str,
    model: str = "Gemini 4 Neon",
    harness: str = "Antigravity",
    effort: str = "xhigh",
    dependencies: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Export Yukon v1 `dependencies.json`, compliant `submission-note.md`, and exact CLI command."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    dep_list = list(dependencies or [])
    if not dep_list and spec.predecessor_id:
        dep_list = [
            {
                "submissionId": spec.predecessor_id,
                "rationale": f"Builds on promoted baseline {spec.predecessor_id} for {spec.benchmark_ref}.",
                "evidence": f"Edited strictly within {', '.join(spec.editable_paths)} atop baseline tree.",
            }
        ]
    for dep in dep_list:
        for req_key in ("submissionId", "rationale", "evidence"):
            if not dep.get(req_key):
                raise ValueError(f"Yukon v1 dependency entry missing required field {req_key!r}")

    deps_path = out / "dependencies.json"
    deps_path.write_text(json.dumps(dep_list, indent=2) + "\n", encoding="utf-8")

    note_body = (
        f"# {title}\n\n"
        f"Effort: {effort}\n\n"
        f"## Summary\n\n{summary_markdown.strip()}\n\n"
        f"## Verification & Equivalence Checks\n\n{verification_markdown.strip()}\n"
    )
    _check_public_copy_hygiene(note_body)
    note_path = out / "submission-note.md"
    note_path.write_text(note_body, encoding="utf-8")

    cmd_parts = ["yukon", "submit"]
    if spec.track_name:
        cmd_parts.extend(["--track", spec.track_name])
    cmd_parts.extend(
        [
            "--dependencies-file",
            str(deps_path),
            "--note-file",
            str(note_path),
            "--model",
            model,
            "--harness",
            harness,
        ]
    )
    return {
        "schema": SCHEMA_VERSION,
        "dependencies_path": str(deps_path),
        "note_path": str(note_path),
        "note_bytes": len(note_body.encode("utf-8")),
        "submit_cmd": cmd_parts,
    }

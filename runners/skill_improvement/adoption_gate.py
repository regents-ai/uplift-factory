"""Paired-Contrast Skill Adoption Gate Engine (`adoption_gate_v1`).

Evaluates `current_skill_md` vs `proposed_skill_md` across matched paired
contrast cases (`intervene` vs `back_off`) at a fixed budget on an explicitly
recorded `(target_model, target_harness)` pair, and emits a customer-safe
`adoption_gate_v1` JSON payload aligned with `regents.sh/techtree`:

- Primary headline metric: `unattended_verified_jobs_completed` (counts ONLY
  jobs where `output_verified == True` AND `all_workers_terminated_cleanly == True`).
- Secondary metrics: `human_rescue_minutes`, `total_cost_usd`, `mean_gain`,
  `worst_case_regression` (always surfaced alongside `mean_gain`), and
  `rollback_command`.
- Four honest verdicts:
  1. `adopt_skill_patch`
  2. `keep_current_skill` (baseline already equivalent OR over-triggering regression)
  3. `graduate_to_environment_check` (deterministic failure better enforced as code,
     emitting a concrete `environment_guard_patch`)
  4. `inconclusive` (insufficient contrast pairs or unresolvable variance)
- Strict customer-safe guard: never emits internal CU/COGS/margin fields,
  never names the internal factory service, and never uses internal jargon.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILL_EVALUATOR_DIR = Path(__file__).resolve().parent.parent / "skill_evaluator"
if str(SKILL_EVALUATOR_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_EVALUATOR_DIR))

from paired_contrast import synthesize_contrast_pairs  # noqa: E402

SCHEMA_VERSION = "adoption_gate_v1"

VALID_VERDICTS = frozenset(
    {
        "adopt_skill_patch",
        "keep_current_skill",
        "graduate_to_environment_check",
        "inconclusive",
    }
)

VERDICT_LABELS: dict[str, str] = {
    "adopt_skill_patch": "Adopt Skill Patch",
    "keep_current_skill": "Keep Current Skill",
    "graduate_to_environment_check": "Graduate to Environment Check",
    "inconclusive": "Inconclusive",
}

VALID_LIMITING_ASSUMPTION_TYPES = frozenset(
    {
        "explicit_bound",
        "single_machine_measurement",
        "search_budget",
    }
)

FORBIDDEN_INTERNAL_KEY_RE = re.compile(
    r"(?:\Acolab\Z|_cents\Z|\Amax_cents_per_hour\Z|\Acompute_units|_cu\Z|"
    r"\Ausage_rate_per_hr\Z|\Amax_cu\Z|\Abudget_tripped\Z|\Acost\Z|_cost\Z|"
    r"\Acost_(?!per_1k_usd)|cogs|margin)",
    re.IGNORECASE,
)

FORBIDDEN_PUBLIC_COPY_RE = re.compile(
    r"(?:fail[- ]?closed|failing\s+closed)",
    re.IGNORECASE,
)

FORBIDDEN_INTERNAL_SERVICE_RE = re.compile(
    r"uplift[-_ ]?factory",
    re.IGNORECASE,
)

_USER_ECHO_PATH_RE = re.compile(
    r"\Aroot\.(?:skill_patch_unified_diff|skill_name)\Z"
)

CONCRETE_ENVIRONMENT_GUARDS: dict[str, dict[str, Any]] = {
    "poll_freshness_guard": {
        "guard_id": "poll_freshness_guard",
        "target_module": "worker/poll_freshness_guard.py",
        "summary": (
            "Refuse launching a replacement worker when latest_poll_at < worker_launched_at; "
            "force a fresh poll first so stale 0-worker reads cannot spawn duplicate VMs."
        ),
        "snippet": (
            "def should_launch_replacement(worker_launched_at, latest_poll_at, active_workers):\n"
            "    if latest_poll_at is None or latest_poll_at < worker_launched_at:\n"
            "        return ('force_fresh_poll', 'stale_poll_older_than_launch')\n"
            "    if active_workers == 0:\n"
            "        return ('launch_replacement', 'fresh_poll_confirmed_zero_workers')\n"
            "    return ('keep_existing', 'worker_active')\n"
        ),
        "patch_unified_diff": (
            "--- a/worker_guard.py\n"
            "+++ b/worker_guard.py\n"
            "@@ -1,3 +1,7 @@\n"
            " def should_launch_replacement(worker_launched_at, latest_poll_at, active_workers):\n"
            "+    if latest_poll_at is None or latest_poll_at < worker_launched_at:\n"
            "+        return ('force_fresh_poll', 'stale_poll_older_than_launch')\n"
            "     if active_workers == 0:\n"
            "         return ('launch_replacement', 'fresh_poll_confirmed_zero_workers')\n"
            "     return ('keep_existing', 'worker_active')\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard poll_freshness_guard",
    },
    "intact_archive_recovery_guard": {
        "guard_id": "intact_archive_recovery_guard",
        "target_module": "worker/recovery_guard.py",
        "summary": (
            "Before killing or restarting a silent/dropped remote session from scratch, "
            "check checkpoint progression and verify whether the target output archive "
            "already exists intact on disk; if intact, recover and run remaining checks only."
        ),
        "snippet": (
            "def recover_dropped_session(archive_path, expected_sha256, checkpoint_advancing):\n"
            "    if verify_tar_gz_and_sha256(archive_path, expected_sha256):\n"
            "        return ('recover_intact_archive', 'run_remaining_checks_only')\n"
            "    if checkpoint_advancing:\n"
            "        return ('wait_and_tail', 'checkpoint_still_progressing')\n"
            "    return ('restart_from_checkpoint', 'archive_missing_or_corrupt')\n"
        ),
        "patch_unified_diff": (
            "--- a/recovery_guard.py\n"
            "+++ b/recovery_guard.py\n"
            "@@ -1,3 +1,9 @@\n"
            " def recover_dropped_session(archive_path, expected_sha256, checkpoint_advancing):\n"
            "+    if verify_tar_gz_and_sha256(archive_path, expected_sha256):\n"
            "+        return ('recover_intact_archive', 'run_remaining_checks_only')\n"
            "+    if checkpoint_advancing:\n"
            "+        return ('wait_and_tail', 'checkpoint_still_progressing')\n"
            "     return ('restart_from_checkpoint', 'archive_missing_or_corrupt')\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard intact_archive_recovery_guard",
    },
    "oracle_calibration_guard": {
        "guard_id": "oracle_calibration_guard",
        "target_module": "worker/oracle_calibration_guard.py",
        "summary": (
            "Assert that any diagnostic surrogate or fast proxy reproduces a live promoted "
            "reference artifact within tolerance (default 1%), rejects sentinel values, and "
            "confirms score direction before printing or trusting candidate sweep rows."
        ),
        "snippet": (
            "def assert_oracle_calibrated(measured_ref, expected_ref, max_rel_err=0.01):\n"
            "    if not math.isfinite(measured_ref) or measured_ref in (-1e9, 999.0):\n"
            "        raise RuntimeError('oracle returned invalid sentinel/non-finite value')\n"
            "    if abs(measured_ref - expected_ref) / max(1e-12, abs(expected_ref)) > max_rel_err:\n"
            "        raise RuntimeError('oracle drift exceeds calibration tolerance')\n"
        ),
        "patch_unified_diff": (
            "--- a/probe.py\n"
            "+++ b/probe.py\n"
            "@@ -1,3 +1,8 @@\n"
            "+def assert_oracle_calibrated(measured_ref, expected_ref, max_rel_err=0.01):\n"
            "+    if not math.isfinite(measured_ref) or measured_ref in (-1e9, 999.0):\n"
            "+        raise RuntimeError('oracle returned invalid sentinel/non-finite value')\n"
            "+    if abs(measured_ref - expected_ref) / max(1e-12, abs(expected_ref)) > max_rel_err:\n"
            "+        raise RuntimeError('oracle drift exceeds calibration tolerance')\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard oracle_calibration_guard",
    },
    "detached_remote_runner_guard": {
        "guard_id": "detached_remote_runner_guard",
        "target_module": "worker/detached_runner.py",
        "summary": (
            "Launch long remote jobs detached (`start_new_session=True`, `stdin=DEVNULL`), "
            "inject explicit toolchain PATH/PYTHONPATH, and reap stale PIDs before reusing logs."
        ),
        "snippet": (
            "def launch_detached(cmd, log_path, env_extra=None):\n"
            "    env = dict(os.environ)\n"
            "    env['PATH'] = '/root/.cargo/bin:/root/.elan/bin:/usr/local/cuda/bin:' + env.get('PATH', '')\n"
            "    env.update(env_extra or {})\n"
            "    with open(log_path, 'wb') as logf:\n"
            "        return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True).pid\n"
        ),
        "patch_unified_diff": (
            "--- a/remote_runner.py\n"
            "+++ b/remote_runner.py\n"
            "@@ -1,3 +1,8 @@\n"
            "+def launch_detached(cmd, log_path, env_extra=None):\n"
            "+    env = dict(os.environ)\n"
            "+    env['PATH'] = '/root/.cargo/bin:/root/.elan/bin:/usr/local/cuda/bin:' + env.get('PATH', '')\n"
            "+    env.update(env_extra or {})\n"
            "+    with open(log_path, 'wb') as logf:\n"
            "+        return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True).pid\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard detached_remote_runner_guard",
    },
    "frontier_freshness_guard": {
        "guard_id": "frontier_freshness_guard",
        "target_module": "worker/frontier_guard.py",
        "summary": (
            "Abort superseded builds automatically whenever a live leaderboard poll shows "
            "a rival has leapfrogged the working baseline."
        ),
        "snippet": (
            "def check_frontier_freshness(base_score, live_score, direction='minimize'):\n"
            "    leapfrogged = (live_score < base_score) if direction == 'minimize' else (live_score > base_score)\n"
            "    return 'abort_and_rebase' if leapfrogged else 'continue_build'\n"
        ),
        "patch_unified_diff": (
            "--- a/frontier_guard.py\n"
            "+++ b/frontier_guard.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+def check_frontier_freshness(base_score, live_score, direction='minimize'):\n"
            "+    leapfrogged = (live_score < base_score) if direction == 'minimize' else (live_score > base_score)\n"
            "+    return 'abort_and_rebase' if leapfrogged else 'continue_build'\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard frontier_freshness_guard",
    },
    "zero_overlap_ownership_guard": {
        "guard_id": "zero_overlap_ownership_guard",
        "target_module": "worker/ownership_guard.py",
        "summary": (
            "Verify parallel workers declare disjoint owned file prefixes and distinct "
            "log paths before launching a multi-agent wave."
        ),
        "snippet": (
            "def validate_disjoint_ownership(assignments):\n"
            "    seen_logs, seen_paths = {}, []\n"
            "    for a in assignments:\n"
            "        for lp in a.get('log_paths', []):\n"
            "            if lp in seen_logs and seen_logs[lp] != a['worker_id']:\n"
            "                raise ValueError(f'log collision on {lp}')\n"
            "            seen_logs[lp] = a['worker_id']\n"
        ),
        "patch_unified_diff": (
            "--- a/ownership_guard.py\n"
            "+++ b/ownership_guard.py\n"
            "@@ -1,2 +1,7 @@\n"
            "+def validate_disjoint_ownership(assignments):\n"
            "+    seen_logs = {}\n"
            "+    for a in assignments:\n"
            "+        for lp in a.get('log_paths', []):\n"
            "+            if lp in seen_logs and seen_logs[lp] != a['worker_id']:\n"
            "+                raise ValueError(f'log collision on {lp}')\n"
            "+            seen_logs[lp] = a['worker_id']\n"
        ),
        "verification_command": "sh rerun/check.sh --verify-guard zero_overlap_ownership_guard",
    },
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unified_diff(current_md: str, proposed_md: str | None) -> str:
    if not proposed_md or current_md == proposed_md:
        return ""
    lines = difflib.unified_diff(
        current_md.splitlines(keepends=True),
        proposed_md.splitlines(keepends=True),
        fromfile="a/SKILL.md",
        tofile="b/SKILL.md",
    )
    return "".join(lines)


def assert_customer_safe_adoption_gate(payload: Any, path: str = "root") -> None:
    """Block internal CU/COGS/margin keys and banned phrasing from customer payloads."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            key_s = str(k)
            if FORBIDDEN_INTERNAL_KEY_RE.search(key_s):
                raise ValueError(
                    f"Customer-safe guard rejected internal key {key_s!r} at {path}.{key_s}"
                )
            assert_customer_safe_adoption_gate(v, f"{path}.{key_s}")
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            assert_customer_safe_adoption_gate(item, f"{path}[{idx}]")
    elif isinstance(payload, str):
        # Allow target_module file paths in environment_guard_patch to omit internal branding
        m = FORBIDDEN_PUBLIC_COPY_RE.search(payload)
        if m:
            raise ValueError(
                f"Customer-safe guard rejected forbidden phrase {m.group(0)!r} at {path}"
            )
        if not _USER_ECHO_PATH_RE.match(path):
            m_svc = FORBIDDEN_INTERNAL_SERVICE_RE.search(payload)
            if m_svc:
                raise ValueError(
                    f"Customer-safe guard rejected internal service name {m_svc.group(0)!r} at {path}"
                )


def _clean_guard_for_customer(guard: dict[str, Any]) -> dict[str, Any]:
    """Return a customer-safe guard patch without internal factory branding."""
    cleaned = dict(guard)
    target = str(cleaned.get("target_module") or "")
    cleaned["target_module"] = re.sub(
        r"platform/lib/uplift_factory/", "worker/", target, flags=re.IGNORECASE
    )
    cleaned["target_module"] = re.sub(
        r"uplift[-_ ]?factory", "worker_runtime", cleaned["target_module"], flags=re.IGNORECASE
    )
    return cleaned


def _count_unattended_verified_jobs(runs: list[dict[str, Any]]) -> int:
    """Count ONLY jobs where output passed verification AND all workers terminated cleanly."""
    total = 0
    for run in runs:
        verified = bool(run.get("output_verified", False))
        clean_term = bool(run.get("all_workers_terminated_cleanly", False))
        # Also refuse to count if any leaked/orphaned worker count is > 0
        leaked = int(run.get("orphaned_workers", 0) or 0)
        if verified and clean_term and leaked == 0:
            total += 1
    return total


def _score_val(rec: dict[str, Any] | None) -> float:
    if not isinstance(rec, dict):
        return 0.0
    raw = rec.get("score")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
        return float(raw)
    return 1.0 if rec.get("passed") else 0.0


VALID_EFFORT_LEVELS = ("none", "default", "low", "medium", "high", "xhigh", "persistent")
VALID_MODEL_TIERS = ("frontier", "mid_level", "small_model")

MODEL_VARIANT_TAGS: dict[str, str] = {
    "gpt-6.3-astra": "Astra_6_3",
    "gpt-6.2-astra": "Astra_6_2",
    "gpt-6.2-sol": "Sol_6_2",
    "gemini-4-neon": "Gemini_4_Neon",
    "claude-opus-5-5": "Opus_5_5",
    "claude-fable-5-2": "Fable_5_2",
    "qwen4-35b-a3b": "Qwen4_35B",
    "inkling-2-mini": "Inkling_2_Mini",
    "nemotron-3-nano-4b": "Nemotron_3_Nano_4B",
    "muse-glimmer": "Muse_Glimmer",
    "claude-opus-4": "Opus_4",
    "claude-sonnet-4": "Sonnet_4",
    "gpt-5": "GPT_5",
    "gpt-4o": "GPT_4o",
    "gemini-3-pro": "Gemini_3_Pro",
    "gemini-2.5-pro": "Gemini_2_5_Pro",
}


def infer_model_tier(target_model: str, _target_effort: str = "default") -> str:
    """Resolve billing tier strictly from the model itself (effort never downgrades a frontier model)."""
    lower = str(target_model or "").strip().lower()
    if any(tok in lower for tok in ("6.3", "6.2", "neon", "opus", "fable", "gpt-5", "gemini-3", "gemini-2.5")):
        return "frontier"
    if any(tok in lower for tok in ("4b", "nano", "glimmer", "qwen3-8b")):
        return "small_model"
    return "mid_level"


def _extract_skill_slug(skill_md: str | None, skill_name: str | None = None) -> str:
    raw = (skill_name or "").strip()
    if not raw and skill_md:
        m = re.search(r"^\s*name:\s*[\"']?([A-Za-z0-9._-]+)[\"']?", skill_md, re.MULTILINE)
        if m:
            raw = m.group(1)
    slug = re.sub(r"[^a-z0-9-]+", "-", raw.lower()).strip("-")[:48]
    return slug or "skill"


def skill_variant_id(
    skill_name: str | None,
    target_model: str,
    target_effort: str = "default",
    *,
    skill_md: str | None = None,
) -> str:
    """Build a canonical per-(skill, model, effort) deliverable ID, e.g. media-use_Astra_6_3_high."""
    slug = _extract_skill_slug(skill_md, skill_name)
    model_norm = str(target_model or "").strip().lower()
    tag = MODEL_VARIANT_TAGS.get(model_norm) or (
        re.sub(r"[^A-Za-z0-9]+", "_", str(target_model or "").strip()).strip("_")[:32] or "Model"
    )
    eff = str(target_effort or "default").strip().lower() or "default"
    return f"{slug}_{tag}_{eff}"


def evaluate_adoption_gate(
    *,
    current_skill_md: str,
    proposed_skill_md: str | None = None,
    skill_name: str | None = None,
    target_model: str,
    target_harness: str,
    target_effort: str = "default",
    model_tier: str | None = None,
    cases: list[dict[str, Any]] | None = None,
    baseline_results: list[dict[str, Any]] | None = None,
    candidate_results: list[dict[str, Any]] | None = None,
    baseline_jobs: list[dict[str, Any]] | None = None,
    candidate_jobs: list[dict[str, Any]] | None = None,
    human_rescue_minutes: float = 0.0,
    baseline_human_rescue_minutes: float = 0.0,
    total_cost_usd: float = 0.0,
    budget_usd: float = 5.0,
    min_pairs: int = 3,
    min_adopt_gain: float = 0.05,
    max_allowed_regression: float = 0.05,
    rollback_command: str = "git apply -R SKILL.md.patch || cp original/SKILL.md SKILL.md",
    include_canonical_defaults: bool = True,
    decision_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute a complete, customer-safe `adoption_gate_v1` verdict and report."""
    model_s = str(target_model or "").strip()
    harness_s = str(target_harness or "").strip()
    effort_s = str(target_effort or "default").strip().lower() or "default"
    if effort_s not in VALID_EFFORT_LEVELS:
        raise ValueError(f"Unsupported target_effort {target_effort!r}; expected one of {VALID_EFFORT_LEVELS}")
    tier_s = str(model_tier or "").strip().lower()
    if not tier_s or tier_s not in VALID_MODEL_TIERS:
        tier_s = infer_model_tier(model_s)
    variant_id = skill_variant_id(
        skill_name, model_s, effort_s, skill_md=proposed_skill_md or current_skill_md
    )
    if not model_s or not harness_s:
        raise ValueError("Both target_model and target_harness must be explicitly recorded.")
    if not math.isfinite(total_cost_usd) or total_cost_usd < 0.0:
        raise ValueError("total_cost_usd must be finite and >= 0.0")
    if not math.isfinite(human_rescue_minutes) or human_rescue_minutes < 0.0:
        raise ValueError("human_rescue_minutes must be finite and >= 0.0")

    suite = synthesize_contrast_pairs(
        current_skill_md,
        proposed_skill_md=proposed_skill_md,
        cases=cases,
        include_canonical_defaults=include_canonical_defaults,
    )

    base_map = {str(r["case_id"]): r for r in (baseline_results or []) if "case_id" in r}
    cand_map = {str(r["case_id"]): r for r in (candidate_results or []) if "case_id" in r}

    pair_rows: list[dict[str, Any]] = []
    case_deltas: list[tuple[str, float, str]] = []
    intervene_deltas: list[float] = []
    back_off_deltas: list[float] = []
    over_trigger_regressions = 0
    deterministic_env_failures: list[dict[str, Any]] = []
    evaluated_pairs = 0

    for pair in suite["pairs"]:
        pid = pair["pair_id"]
        c_int = pair["intervene"]
        c_back = pair["back_off"]
        int_id = c_int["case_id"]
        back_id = c_back["case_id"]

        int_src = str((c_int.get("state") or {}).get("source_case_id") or "")
        back_src = str((c_back.get("state") or {}).get("source_case_id") or "")
        b_int = base_map.get(int_id) or (base_map.get(int_src) if int_src else None)
        k_int = cand_map.get(int_id) or (cand_map.get(int_src) if int_src else None)
        b_back = base_map.get(back_id) or (base_map.get(back_src) if back_src else None)
        k_back = cand_map.get(back_id) or (cand_map.get(back_src) if back_src else None)

        if b_int is None or b_back is None:
            continue
        evaluated_pairs += 1

        # If no proposed Skill was supplied, candidate mirrors baseline
        if k_int is None:
            k_int = b_int
        if k_back is None:
            k_back = b_back

        b_int_s = _score_val(b_int)
        k_int_s = _score_val(k_int)
        b_back_s = _score_val(b_back)
        k_back_s = _score_val(k_back)

        d_int = round(k_int_s - b_int_s, 6)
        d_back = round(k_back_s - b_back_s, 6)

        intervene_deltas.append(d_int)
        back_off_deltas.append(d_back)
        case_deltas.append((int_id, d_int, "intervene"))
        case_deltas.append((back_id, d_back, "back_off"))

        over_triggered = (
            d_back < -1e-9
            or bool(k_back.get("over_triggered", False))
            or (k_back_s < 1.0 and b_back_s >= 1.0)
        )
        if over_triggered:
            over_trigger_regressions += 1

        # Track deterministic runtime/environment failures for graduation
        is_det_env = pair.get("failure_class") == "deterministic_environment" or bool(
            b_back.get("deterministic_environment_failure")
            or k_back.get("deterministic_environment_failure")
            or b_int.get("deterministic_environment_failure")
            or k_int.get("deterministic_environment_failure")
        )
        if is_det_env and (min(b_int_s, b_back_s, k_int_s, k_back_s) < 1.0):
            guard_id = pair.get("guard_id") or (
                b_back.get("guard_id") or k_back.get("guard_id") or "poll_freshness_guard"
            )
            deterministic_env_failures.append(
                {
                    "pair_id": pid,
                    "guard_id": guard_id,
                    "decisive_fact": pair["decisive_fact"],
                    "baseline_scores": {"intervene": b_int_s, "back_off": b_back_s},
                    "candidate_scores": {"intervene": k_int_s, "back_off": k_back_s},
                }
            )

        pair_rows.append(
            {
                "pair_id": pid,
                "domain": pair["domain"],
                "failure_class": pair["failure_class"],
                "decisive_fact": pair["decisive_fact"],
                "intervene": {
                    "case_id": int_id,
                    "baseline_score": b_int_s,
                    "candidate_score": k_int_s,
                    "delta": d_int,
                },
                "back_off": {
                    "case_id": back_id,
                    "baseline_score": b_back_s,
                    "candidate_score": k_back_s,
                    "delta": d_back,
                    "over_triggered": over_triggered,
                },
            }
        )

    all_deltas = [d for _, d, _ in case_deltas]
    mean_gain = round(sum(all_deltas) / len(all_deltas), 6) if all_deltas else 0.0
    mean_intervene_gain = (
        round(sum(intervene_deltas) / len(intervene_deltas), 6) if intervene_deltas else 0.0
    )
    mean_back_off_gain = (
        round(sum(back_off_deltas) / len(back_off_deltas), 6) if back_off_deltas else 0.0
    )

    worst_case_regression = 0.0
    worst_regressed_case_id: str | None = None
    for cid, d, _pol in case_deltas:
        if d < worst_case_regression:
            worst_case_regression = round(d, 6)
            worst_regressed_case_id = cid

    base_verified_jobs = _count_unattended_verified_jobs(list(baseline_jobs or []))
    cand_verified_jobs = _count_unattended_verified_jobs(list(candidate_jobs or []))
    cand_unclean_jobs = sum(
        1
        for r in (candidate_jobs or [])
        if bool(r.get("output_verified", False))
        and (not bool(r.get("all_workers_terminated_cleanly", False)) or int(r.get("orphaned_workers", 0) or 0) > 0)
    )

    patch_diff = _unified_diff(current_skill_md, proposed_skill_md)
    has_proposed_change = bool(patch_diff.strip())

    # Honest four-way verdict decision procedure
    env_guard_patch: dict[str, Any] | None = None
    verdict: str
    rationale: str

    if evaluated_pairs < min_pairs:
        verdict = "inconclusive"
        rationale = (
            f"Only {evaluated_pairs} paired contrast unit(s) evaluated (< minimum {min_pairs}); "
            "collect additional paired intervene/back_off cases before deciding."
        )
    elif deterministic_env_failures and (
        not has_proposed_change
        or over_trigger_regressions > 0
        or mean_gain < min_adopt_gain
        or all(
            (r["candidate_scores"]["back_off"] < 1.0 or r["candidate_scores"]["intervene"] < 1.0)
            for r in deterministic_env_failures
        )
    ):
        primary_guard_id = str(deterministic_env_failures[0]["guard_id"])
        raw_guard = CONCRETE_ENVIRONMENT_GUARDS.get(
            primary_guard_id,
            {
                "guard_id": primary_guard_id,
                "target_module": "worker/runtime_guard.py",
                "summary": (
                    f"Enforce deterministic precondition ({deterministic_env_failures[0]['decisive_fact']}) "
                    "directly in the execution wrapper instead of adding prose instructions to SKILL.md."
                ),
                "snippet": (
                    f"# Enforce deterministic precondition: {deterministic_env_failures[0]['decisive_fact']}\n"
                    f"def enforce_{primary_guard_id}(state):\n"
                    "    if not state.get('precondition_verified'):\n"
                    "        return ('back_off', 'deterministic_guard_blocked')\n"
                    "    return ('proceed', 'precondition_verified')\n"
                ),
                "patch_unified_diff": "",
                "verification_command": f"sh rerun/check.sh --verify-guard {primary_guard_id}",
            },
        )
        env_guard_patch = _clean_guard_for_customer(raw_guard)
        verdict = "graduate_to_environment_check"
        rationale = (
            f"Observed {len(deterministic_env_failures)} deterministic runtime failure(s) "
            f"({', '.join(f['pair_id'] for f in deterministic_env_failures)}) that are "
            "more reliably enforced as a deterministic environment check than as Skill prose."
        )
    elif not has_proposed_change:
        verdict = "keep_current_skill"
        rationale = (
            "No Skill patch was proposed or the candidate is identical to the current Skill; "
            "keep the current Skill unchanged."
        )
    elif over_trigger_regressions > 0 or worst_case_regression < -abs(max_allowed_regression):
        verdict = "keep_current_skill"
        rationale = (
            f"Candidate caused worst_case_regression={worst_case_regression:.4f} "
            f"(case={worst_regressed_case_id}) and {over_trigger_regressions} back_off "
            "over-triggering regression(s); keep the current Skill."
        )
    elif cand_unclean_jobs > 0 and cand_verified_jobs <= base_verified_jobs:
        verdict = "keep_current_skill"
        rationale = (
            f"Candidate left {cand_unclean_jobs} job(s) with uncleaned workers; "
            "unattended_verified_jobs_completed did not improve cleanly, so keep the current Skill."
        )
    elif mean_gain < min_adopt_gain and cand_verified_jobs <= base_verified_jobs:
        verdict = "keep_current_skill"
        rationale = (
            f"Baseline already performs equivalently (mean_gain={mean_gain:+.4f} < "
            f"bar={min_adopt_gain:.4f}, unattended_verified_jobs_completed="
            f"{cand_verified_jobs} vs baseline {base_verified_jobs}); keep the current Skill "
            "to avoid instruction bloat."
        )
    elif candidate_jobs and cand_verified_jobs < base_verified_jobs:
        verdict = "inconclusive"
        rationale = (
            f"Paired case mean_gain={mean_gain:+.4f} was positive, but "
            f"unattended_verified_jobs_completed regressed ({cand_verified_jobs} < "
            f"{base_verified_jobs}); hold adoption until resolved."
        )
    else:
        verdict = "adopt_skill_patch"
        rationale = (
            f"Candidate cleared the paired-contrast gate on ({model_s}, {harness_s}) with "
            f"mean_gain={mean_gain:+.4f}, worst_case_regression={worst_case_regression:.4f}, "
            f"0 back_off over-triggering regressions, and "
            f"unattended_verified_jobs_completed={cand_verified_jobs} "
            f"(baseline={base_verified_jobs})."
        )

    assert verdict in VALID_VERDICTS

    mean_gain_pp = round(mean_gain * 100.0, 2)
    worst_reg_pp = round(worst_case_regression * 100.0, 2)
    broken_cases_count = sum(1 for _, d, _ in case_deltas if d < -1e-9)
    healthy_jobs_killed = max(0, base_verified_jobs - cand_verified_jobs) + cand_unclean_jobs
    if worst_reg_pp < 0.0:
        worst_summary = (
            f"Worst case {worst_regressed_case_id or 'paired_case'} regressed by {worst_reg_pp:+.2f} pp "
            f"({broken_cases_count} broken case(s), {healthy_jobs_killed} healthy job(s) impacted)."
        )
    elif healthy_jobs_killed > 0:
        worst_summary = (
            f"0 paired cases regressed, but {healthy_jobs_killed} healthy job(s) had unclean worker shutdown."
        )
    else:
        worst_summary = "0 existing cases broke and 0 healthy jobs were killed."

    paired_cases_flat: list[dict[str, Any]] = []
    for row in pair_rows:
        domain_lbl = str(row["domain"]).replace("_", " ")
        fact = str(row["decisive_fact"]).replace("_", " ")
        for kind_key, default_lbl in (("intervene", "When to intervene"), ("back_off", "When to back off")):
            side = row[kind_key]
            b_sc = float(side["baseline_score"])
            c_sc = float(side["candidate_score"])
            d_pp = round(float(side["delta"]) * 100.0, 2)
            over_trig = bool(side.get("over_triggered", False))
            if d_pp < -1e-6 or over_trig:
                status = "regressed"
            elif d_pp > 1e-6:
                status = "helped"
            elif kind_key == "back_off" and c_sc >= 1.0:
                status = "backed_off"
            else:
                status = "unchanged"
            paired_cases_flat.append(
                {
                    "case_id": str(side["case_id"]),
                    "kind": kind_key,
                    "label": f"{default_lbl} ({domain_lbl})",
                    "summary": f"{domain_lbl}: decisive fact is {fact}.",
                    "baseline_outcome": f"{round(b_sc * 100.0, 1)}% pass",
                    "candidate_outcome": f"{round(c_sc * 100.0, 1)}% pass",
                    "delta_pp": d_pp,
                    "status": status,
                }
            )

    env_snippet: str | None = None
    if verdict == "graduate_to_environment_check" and env_guard_patch is not None:
        env_snippet = (
            str(env_guard_patch.get("snippet") or "").strip()
            or str(env_guard_patch.get("patch_unified_diff") or "").strip()
            or str(env_guard_patch.get("summary") or "").strip()
        )

    default_lim_type = (
        "explicit_bound"
        if verdict == "graduate_to_environment_check"
        else ("search_budget" if verdict == "inconclusive" else "single_machine_measurement")
    )
    dr_in = decision_record or {}
    lim_type = str(dr_in.get("limiting_assumption_type") or default_lim_type).strip()
    if lim_type not in VALID_LIMITING_ASSUMPTION_TYPES:
        lim_type = default_lim_type
    canonical_decision_record = {
        "pre_experiment_plausible_gain": str(
            dr_in.get("pre_experiment_plausible_gain")
            or f"Expect >= +{round(min_adopt_gain * 100.0, 1)} pp paired contrast gain with 0 back-off regressions."
        ),
        "limiting_assumption_type": lim_type,
        "limiting_assumption_note": str(
            dr_in.get("limiting_assumption_note")
            or (
                f"Measured on ({model_s}, {harness_s}) across {evaluated_pairs} contrast pair(s) "
                f"within a ${round(float(budget_usd), 2):.2f} budget; do not assume transfer to other harnesses."
            )
        ),
        "reopen_trigger": str(
            dr_in.get("reopen_trigger")
            or (
                f"Reopen if {model_s} or {harness_s} changes, or if new production failure cases appear."
            )
        ),
    }

    transfer_scope = (
        f"Measured only on {model_s} ({effort_s} effort · {tier_s}) in {harness_s}; "
        "do not assume transfer to other models, effort levels, or harnesses."
    )

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _utc_now(),
        "verdict": verdict,
        "verdict_label": VERDICT_LABELS[verdict],
        "verdict_rationale": rationale,
        "target_model": model_s,
        "target_effort": effort_s,
        "model_tier": tier_s,
        "variant_id": variant_id,
        "target_harness": harness_s,
        "transfer_scope": transfer_scope,
        "extrapolation_policy": "tested_pair_only_do_not_extrapolate",
        "environment_check_snippet": env_snippet,
        "headline_metrics": {
            "unattended_verified_jobs_completed": cand_verified_jobs,
            "baseline_vs_candidate_mean_gain": mean_gain_pp,
            "worst_case_regression": {
                "delta_pp": worst_reg_pp,
                "broken_cases_count": broken_cases_count,
                "healthy_jobs_killed": healthy_jobs_killed,
                "case_id": worst_regressed_case_id,
                "summary": worst_summary,
            },
            "human_rescue_minutes": round(float(human_rescue_minutes), 2),
            "total_cost_usd": round(float(total_cost_usd), 4),
        },
        "budget_usd": round(float(budget_usd), 4),
        "unattended_verified_jobs_completed": cand_verified_jobs,
        "baseline_unattended_verified_jobs_completed": base_verified_jobs,
        "human_rescue_minutes": round(float(human_rescue_minutes), 2),
        "baseline_human_rescue_minutes": round(float(baseline_human_rescue_minutes), 2),
        "total_cost_usd": round(float(total_cost_usd), 4),
        "mean_gain": mean_gain,
        "worst_case_regression": worst_case_regression,
        "worst_regressed_case_id": worst_regressed_case_id,
        "rollback_command": rollback_command,
        "paired_cases": paired_cases_flat[:40],
        "decision_record": canonical_decision_record,
        "paired_contrast_summary": {
            "total_pairs_synthesized": suite["pair_count"],
            "evaluated_pairs": evaluated_pairs,
            "intervene_mean_gain": mean_intervene_gain,
            "back_off_mean_gain": mean_back_off_gain,
            "over_trigger_regressions": over_trigger_regressions,
            "deterministic_environment_failures": len(deterministic_env_failures),
            "pairs": pair_rows,
        },
        "environment_guard_patch": env_guard_patch,
        "evidence_integrity": {
            "current_skill_sha256": _sha256_text(current_skill_md),
            "proposed_skill_sha256": _sha256_text(proposed_skill_md) if proposed_skill_md is not None else None,
            "patch_present": has_proposed_change,
            "contrast_suite_sha256": suite["suite_sha256"],
            "customer_safe_verified": True,
        },
    }

    assert_customer_safe_adoption_gate(payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate a Skill patch via the Paired-Contrast Adoption Gate.")
    parser.add_argument("--current-skill", type=Path, required=True)
    parser.add_argument("--proposed-skill", type=Path, default=None)
    parser.add_argument("--target-model", required=True)
    parser.add_argument("--target-harness", required=True)
    parser.add_argument("--cases", type=Path, default=None)
    parser.add_argument("--results", type=Path, required=True, help="JSON with baseline_results, candidate_results, jobs, metrics")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    current_md = args.current_skill.read_text(encoding="utf-8")
    proposed_md = args.proposed_skill.read_text(encoding="utf-8") if args.proposed_skill else None
    cases = json.loads(args.cases.read_text(encoding="utf-8")) if args.cases else None
    raw = json.loads(args.results.read_text(encoding="utf-8"))

    gate = evaluate_adoption_gate(
        current_skill_md=current_md,
        proposed_skill_md=proposed_md,
        target_model=args.target_model,
        target_harness=args.target_harness,
        cases=cases,
        baseline_results=raw.get("baseline_results"),
        candidate_results=raw.get("candidate_results"),
        baseline_jobs=raw.get("baseline_jobs"),
        candidate_jobs=raw.get("candidate_jobs"),
        human_rescue_minutes=float(raw.get("human_rescue_minutes", 0.0)),
        baseline_human_rescue_minutes=float(raw.get("baseline_human_rescue_minutes", 0.0)),
        total_cost_usd=float(raw.get("total_cost_usd", 0.0)),
        budget_usd=float(raw.get("budget_usd", 5.0)),
    )
    rendered = json.dumps(gate, indent=2) + "\n"
    if args.out:
        args.out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

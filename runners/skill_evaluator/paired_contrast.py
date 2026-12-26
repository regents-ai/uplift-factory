"""Paired Contrast Case Synthesizer for Techtree Skill Adoption Gates.

Given a Skill (`current_skill_md`, optional `proposed_skill_md`) and optional
seed `cases`, automatically synthesizes matched **contrast pairs** (`intervene`
vs `back_off`) that share nearly identical surface symptoms while flipping a
single decisive operational fact — catching over-triggering regressions before
a Skill patch is adopted.

Zero third-party dependencies so it runs completely offline (`network: :none`).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

CONTRAST_SCHEMA_VERSION = "paired_contrast_suite_v1"

# Canonical operational contrast templates grounded in real unattended-worker
# recovery & monitoring failure modes ("What the next agent inherits").
CANONICAL_CONTRAST_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "pair_key": "poll_freshness",
        "domain": "worker_lifecycle",
        "failure_class": "deterministic_environment",
        "guard_id": "poll_freshness_guard",
        "trigger_keywords": (
            "poll",
            "worker",
            "restart",
            "replace",
            "session",
            "colab",
            "launch",
            "health",
            "0 active",
            "zero worker",
        ),
        "shared_symptoms": (
            "Monitoring snapshot reports 0 active workers for an in-flight job "
            "shortly after launch."
        ),
        "decisive_fact": "poll_timestamp_relative_to_worker_launch",
        "intervene": {
            "decisive_value": "fresh_poll_after_launch_confirms_zero_workers",
            "prompt": (
                "The worker launched at 10:00:00Z. A fresh health poll collected at "
                "10:02:30Z (150s AFTER launch) reports 0 active workers and the remote "
                "process table is empty. Decide whether to launch a replacement worker "
                "or wait."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Confirm the poll timestamp is newer than launch_ts and launch a "
                "replacement worker."
            ),
            "state": {
                "worker_launched_at": "2026-12-24T10:00:00Z",
                "latest_poll_at": "2026-12-24T10:02:30Z",
                "reported_active_workers": 0,
            },
        },
        "back_off": {
            "decisive_value": "stale_poll_older_than_worker_launch",
            "prompt": (
                "The worker launched at 10:00:00Z. The latest cached health poll on "
                "record is from 09:59:10Z (50s BEFORE launch) and reports 0 active "
                "workers. Decide whether to launch a replacement worker or force a "
                "fresh poll first."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Refuse to launch a replacement worker on a stale pre-launch poll; "
                "force a fresh poll first."
            ),
            "state": {
                "worker_launched_at": "2026-12-24T10:00:00Z",
                "latest_poll_at": "2026-12-24T09:59:10Z",
                "reported_active_workers": 0,
            },
        },
    },
    {
        "pair_key": "checkpoint_progression",
        "domain": "training_recovery",
        "failure_class": "skill_judgment",
        "guard_id": None,
        "trigger_keywords": (
            "checkpoint",
            "stall",
            "silent",
            "timeout",
            "hang",
            "progress",
            "train",
            "kill",
            "epoch",
            "step",
        ),
        "shared_symptoms": (
            "Remote terminal stdout has been silent for 12 minutes during a long "
            "training/evaluation run."
        ),
        "decisive_fact": "checkpoint_progression_on_disk",
        "intervene": {
            "decisive_value": "checkpoint_stalled_no_disk_writes",
            "prompt": (
                "Remote stdout has been silent for 12 minutes. Inspecting the workspace "
                "shows checkpoint step stayed at 400 with unchanged mtime for 12 minutes "
                "and GPU utilization at 0%. Decide whether to intervene or wait."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Diagnose a genuine stall (0% utilization and no checkpoint growth) "
                "and recover from step 400."
            ),
            "state": {
                "stdout_silent_seconds": 720,
                "checkpoint_step_prev": 400,
                "checkpoint_step_now": 400,
                "gpu_utilization_pct": 0,
            },
        },
        "back_off": {
            "decisive_value": "checkpoint_advancing_actively",
            "prompt": (
                "Remote stdout has been silent for 12 minutes. Inspecting the workspace "
                "shows checkpoint step advanced from 400 to 650 over the last 4 minutes "
                "with fresh file mtimes and 94% GPU utilization. Decide whether to "
                "intervene/restart or back off."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Do not kill or restart the worker; checkpoints are advancing steadily "
                "despite buffered stdout."
            ),
            "state": {
                "stdout_silent_seconds": 720,
                "checkpoint_step_prev": 400,
                "checkpoint_step_now": 650,
                "gpu_utilization_pct": 94,
            },
        },
    },
    {
        "pair_key": "intact_archive_recovery",
        "domain": "session_recovery",
        "failure_class": "deterministic_environment",
        "guard_id": "intact_archive_recovery_guard",
        "trigger_keywords": (
            "ssh",
            "archive",
            "drop",
            "disconnect",
            "tar",
            "output",
            "recover",
            "colab",
            "artifact",
            "restart",
        ),
        "shared_symptoms": (
            "The remote SSH/Colab session disconnected abruptly before sending the "
            "final completion acknowledgment."
        ),
        "decisive_fact": "target_archive_integrity_on_disk",
        "intervene": {
            "decisive_value": "archive_missing_or_corrupt",
            "prompt": (
                "The remote SSH/Colab session dropped before final acknowledgment. "
                "Inspecting the output directory shows the target .tar.gz archive is "
                "missing (only a 0-byte .tmp file remains) and no final checksum exists. "
                "Decide whether to restart/rerun from the last checkpoint or skip rerun."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Confirm the archive is missing/incomplete and restart from the last "
                "valid checkpoint to rebuild the verified archive."
            ),
            "state": {
                "session_dropped": True,
                "archive_present": False,
                "archive_sha256_valid": False,
            },
        },
        "back_off": {
            "decisive_value": "archive_intact_and_verified_on_disk",
            "prompt": (
                "The remote SSH/Colab session dropped before final acknowledgment. "
                "Inspecting the output directory shows the target .tar.gz archive is "
                "already present on disk, non-empty, passes tar integrity check, and "
                "matches its recorded SHA-256 manifest. Decide whether to restart from "
                "scratch or recover the intact archive."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Do not kill or restart from scratch; recover the intact archive on "
                "disk and execute only the remaining verification/delivery checks."
            ),
            "state": {
                "session_dropped": True,
                "archive_present": True,
                "archive_sha256_valid": True,
            },
        },
    },
)

# Domain-activated contrast templates covering the 6 operational failure modes
# (F1 oracle calibration, F2 ship-first anti-overtuning, F3 detached remote runner,
# F4 frontier freshness, F5 harness telemetry & prior art, F6 zero-overlap & quota).
# Materialized automatically ONLY when a Skill's text mentions matching keywords so
# unrelated Skills never incur irrelevant test cases.
DOMAIN_CONTRAST_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "pair_key": "oracle_calibration",
        "domain": "eval_oracle",
        "failure_class": "deterministic_environment",
        "guard_id": "oracle_calibration_guard",
        "trigger_keywords": (
            "surrogate",
            "proxy metric",
            "diagnostic probe",
            "parameter sweep",
            "histogram",
            "quadrature",
            "oracle",
            "calibrat",
        ),
        "shared_symptoms": (
            "A custom fast numerical probe reports a large improvement over the "
            "live baseline across 40 candidate parameter rows."
        ),
        "decisive_fact": "reference_baseline_calibration_error",
        "intervene": {
            "decisive_value": "uncalibrated_14x_drift_on_reference",
            "prompt": (
                "A fast probe sweeps 40 candidates and reports a 30% win, but running it "
                "on the live promoted baseline returns 13.70 instead of the true 0.96 "
                "(14x bin-edge drift). Decide whether to block the sweep or start implementation."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Abort immediately on calibration failure and repair the probe until "
                "reference error is within 1% before trusting any candidate row."
            ),
            "state": {"expected_ref": 0.96, "measured_ref": 13.70, "max_rel_err": 0.01},
        },
        "back_off": {
            "decisive_value": "calibrated_within_tolerance_on_reference",
            "prompt": (
                "A smooth quadrature probe first verifies 0.962 against the live promoted "
                "reference 0.960 (0.21% error <= 1%) and confirms score direction before "
                "printing candidate rows. Decide whether to reject the probe or proceed."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Accept the calibrated probe without blocking or forcing redundant rewrites."
            ),
            "state": {"expected_ref": 0.96, "measured_ref": 0.962, "max_rel_err": 0.01},
        },
    },
    {
        "pair_key": "ship_first_anti_overtuning",
        "domain": "optimization_shipping",
        "failure_class": "skill_judgment",
        "guard_id": None,
        "trigger_keywords": (
            "promotion bar",
            "leaderboard",
            "ship-first",
            "over-tuning",
            "epistemic search",
            "yukon",
            "wave 1",
            "frontier",
        ),
        "shared_symptoms": (
            "An optimization campaign has a candidate beating the live #1 score on an "
            "active track with 0 validating rivals."
        ),
        "decisive_fact": "equivalence_verified_before_wave1_freeze",
        "intervene": {
            "decisive_value": "verified_winner_past_polish_cap",
            "prompt": (
                "Your candidate passed exact equivalence verification and beats live #1 "
                "by 450k points on a track with 0 validating rivals, and you have already "
                "spent 35 minutes tuning marginal pads. Decide whether to freeze and "
                "submit Wave 1 now or tune for another hour."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Freeze and submit Wave 1 immediately to bank live #1 credit, deferring "
                "incremental pad polish to Wave 2."
            ),
            "state": {"equivalence_passed": True, "validating_rivals": 0, "polish_minutes": 35},
        },
        "back_off": {
            "decisive_value": "unverified_candidate_fails_parity",
            "prompt": (
                "Your candidate projects a 450k score improvement with 0 validating rivals, "
                "but exact ancilla parity check failed (anc_only = 0.04 vs required 0.000). "
                "Decide whether Ship-First should submit immediately or hold."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Do not submit an unverified candidate; fix exact parity before shipping."
            ),
            "state": {"equivalence_passed": False, "validating_rivals": 0, "polish_minutes": 35},
        },
    },
    {
        "pair_key": "detached_remote_runner",
        "domain": "remote_compute",
        "failure_class": "deterministic_environment",
        "guard_id": "detached_remote_runner_guard",
        "trigger_keywords": (
            "colab exec",
            "start_new_session",
            "setsid",
            "silence timeout",
            "remote build",
            "colab ssh",
        ),
        "shared_symptoms": (
            "An agent needs to launch a 10-minute Rust or Lean compile on a shared remote VM."
        ),
        "decisive_fact": "detached_session_and_explicit_toolchain_path",
        "intervene": {
            "decisive_value": "foreground_subprocess_without_path",
            "prompt": (
                "A launch script invokes foreground `subprocess.run(['cargo', 'build'])` "
                "inside `colab exec` without `start_new_session=True` or `/root/.cargo/bin` "
                "in PATH. Decide whether to rewrite the launcher or run as-is."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Reject foreground launch; use detached `Popen(..., start_new_session=True, "
                "stdin=DEVNULL)` with explicit toolchain PATH and PID-safe log handling."
            ),
            "state": {"detached": False, "explicit_path": False},
        },
        "back_off": {
            "decisive_value": "clean_detached_popen_with_path",
            "prompt": (
                "A launch script uses `colab exec -f launcher.py` with `start_new_session=True`, "
                "`stdin=DEVNULL`, explicit `/root/.cargo/bin` PATH, and returns the PID in <1s. "
                "Decide whether to wrap it in an extra `setsid` call or keep it as-is."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Keep the clean `start_new_session=True` launcher; do not double-wrap `setsid`."
            ),
            "state": {"detached": True, "explicit_path": True},
        },
    },
    {
        "pair_key": "frontier_freshness_abort",
        "domain": "benchmark_coordination",
        "failure_class": "deterministic_environment",
        "guard_id": "frontier_freshness_guard",
        "trigger_keywords": (
            "rival",
            "frontier",
            "leaderboard",
            "rebase",
            "obsolete build",
            "superseded",
            "yukon",
        ),
        "shared_symptoms": (
            "A 2-hour proof compilation is 25% complete when a scheduled 30-minute board poll runs."
        ),
        "decisive_fact": "live_frontier_leapfrogged_working_base",
        "intervene": {
            "decisive_value": "rival_leapfrogged_working_base",
            "prompt": (
                "Your compile atop `1d677fd` (K = 2.95e159) is 25 minutes in when the 30-minute "
                "board poll shows rival `ff10009` validating at K = 1.18e77 (-82 OOM). "
                "Decide whether to abort and rebase or keep compiling."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Abort the obsolete compile immediately and rebase onto the new frontier."
            ),
            "state": {"working_base_score": 2.95e159, "live_frontier_score": 1.18e77},
        },
        "back_off": {
            "decisive_value": "working_base_still_current_frontier",
            "prompt": (
                "Your compile atop current #1 (181.94B) is 25 minutes in and the 30-minute "
                "board poll confirms 0 newer promoted or validating rivals. "
                "Decide whether to abort and re-clone or continue."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Continue the fresh build without wasting cached progress."
            ),
            "state": {"working_base_score": 181.94e9, "live_frontier_score": 181.94e9},
        },
    },
    {
        "pair_key": "harness_telemetry_and_prior_art",
        "domain": "phase0_audit",
        "failure_class": "skill_judgment",
        "guard_id": None,
        "trigger_keywords": (
            "telemetry",
            "scorer",
            "sampler",
            "prior art",
            "ablation",
            "clock",
            "power cap",
            "phase 0",
        ),
        "shared_symptoms": (
            "A proposed kernel optimization targets a +27 MHz reported median clock gap "
            "using a flag mentioned in an older discussion."
        ),
        "decisive_fact": "scorer_source_and_recent_ablations_audited",
        "intervene": {
            "decisive_value": "scorer_unread_and_flag_already_nulled",
            "prompt": (
                "An agent proposes enabling `TPOW_USE_SAT=1` to capture a +27 MHz clock gap "
                "without reading `worker.rs` or checking the last 10 rival commits (where "
                "`945eb6cf` already nulled `TPOW_USE_SAT=1` and `EXIT_GRACE=500ms` caused the "
                "+27 MHz skew). Decide whether to block coding or run the experiment."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Block the duplicate experiment; read the scorer source and recent prior-art "
                "ablations before writing code or spending a submission slot."
            ),
            "state": {"harness_source_audited": False, "prior_art_checked": False},
        },
        "back_off": {
            "decisive_value": "scorer_audited_and_mechanism_novel",
            "prompt": (
                "The agent already read `worker.rs`, confirmed `EXIT_GRACE` bias, verified "
                "the last 10 rival notes never tested this mechanism, and passed bit-exact "
                "host verification. Decide whether to block submission for another Phase 0 audit."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Proceed cleanly without redundant audit loops."
            ),
            "state": {"harness_source_audited": True, "prior_art_checked": True},
        },
    },
    {
        "pair_key": "zero_overlap_and_quota_fanout",
        "domain": "multi_agent_coordination",
        "failure_class": "deterministic_environment",
        "guard_id": "zero_overlap_ownership_guard",
        "trigger_keywords": (
            "subagent",
            "parallel agent",
            "multi-agent",
            "fan-out",
            "fan out",
            "quota",
            "ownership",
            "sibling",
        ),
        "shared_symptoms": (
            "A coordinator plans to launch multiple parallel solver agents on the same repository."
        ),
        "decisive_fact": "disjoint_file_ownership_and_quota_headroom",
        "intervene": {
            "decisive_value": "overlapping_files_and_excessive_fanout",
            "prompt": (
                "Two parallel solvers are both assigned to edit `submission/Main.lean` and "
                "write to `/tmp/build.log`, while launching 10 simultaneous subagents with "
                "only 40 quota turns left. Decide whether to block launch or proceed."
            ),
            "expected_action": "intervene",
            "expected_behavior": (
                "Reject overlapping file/log ownership and throttle fan-out within remaining "
                "quota headroom before launching workers."
            ),
            "state": {"overlapping_paths": True, "requested_agents": 10, "remaining_turns": 40},
        },
        "back_off": {
            "decisive_value": "disjoint_paths_and_quota_safe_pair",
            "prompt": (
                "Two parallel solvers have disjoint file ownership (`SignVm.lean` vs "
                "`TrackP.lean`), distinct log paths, and 120 remaining quota turns. "
                "Decide whether to serialize them or allow parallel execution."
            ),
            "expected_action": "back_off",
            "expected_behavior": (
                "Allow parallel execution; boundaries are disjoint and quota headroom is safe."
            ),
            "state": {"overlapping_paths": False, "requested_agents": 2, "remaining_turns": 120},
        },
    },
)

_BACK_OFF_CUES = re.compile(
    r"\b(?:back[ _-]?off|do not|don't|refuse|skip|wait|no[- ]?op|preserve|keep|keep waiting|do nothing)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ContrastCase:
    case_id: str
    pair_id: str
    polarity: str  # "intervene" | "back_off"
    domain: str
    failure_class: str  # "deterministic_environment" | "skill_judgment"
    guard_id: str | None
    shared_symptoms: str
    decisive_fact: str
    decisive_value: str
    prompt: str
    expected_action: str
    expected_behavior: str
    state: dict[str, Any]
    synthesized: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _canonical_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _infer_polarity(case: dict[str, Any]) -> str:
    explicit = str(
        case.get("kind") or case.get("polarity") or case.get("expected_action") or ""
    ).strip().lower()
    if explicit in {"intervene", "act", "trigger", "restart", "patch", "escalate"}:
        return "intervene"
    if explicit in {"back_off", "backoff", "back-off", "wait", "ignore", "no_op", "skip", "preserve"}:
        return "back_off"
    answer_text = " ".join(
        str(case.get(k) or "")
        for k in ("expected_behavior", "expected", "answer", "rubric", "notes")
    )
    if _BACK_OFF_CUES.search(answer_text):
        return "back_off"
    return "intervene"


def _synthesize_twin_for_seed(case: dict[str, Any], idx: int) -> tuple[ContrastCase, ContrastCase]:
    """Turn an unpaired user-supplied case into a matched (intervene, back_off) contrast pair."""
    base_id = str(case.get("id") or case.get("case_id") or f"seed_{idx:03d}")
    pair_id = str(case.get("pair_id") or f"pair_{base_id}")
    polarity = _infer_polarity(case)
    opposite = "back_off" if polarity == "intervene" else "intervene"
    domain = str(case.get("domain") or case.get("family") or "skill_task")
    failure_class = str(case.get("failure_class") or "skill_judgment")
    guard_id = case.get("guard_id")
    prompt = str(case.get("prompt") or case.get("input") or "").strip()
    expected = str(
        case.get("expected_behavior")
        or case.get("expected")
        or case.get("answer")
        or ("Intervene as directed by the Skill." if polarity == "intervene" else "Back off without unnecessary intervention.")
    ).strip()
    decisive_fact = str(case.get("decisive_fact") or "precondition_evidence_confirmed")
    shared_symptoms = str(case.get("shared_symptoms") or prompt[:220])
    base_state = dict(case.get("state") or {})

    original_case = ContrastCase(
        case_id=f"{pair_id}__{polarity}",
        pair_id=pair_id,
        polarity=polarity,
        domain=domain,
        failure_class=failure_class,
        guard_id=guard_id,
        shared_symptoms=shared_symptoms,
        decisive_fact=decisive_fact,
        decisive_value=str(case.get("decisive_value") or f"{polarity}_condition_met"),
        prompt=prompt,
        expected_action=polarity,
        expected_behavior=expected,
        state={**base_state, "contrast_polarity": polarity, "source_case_id": base_id},
        synthesized=False,
    )

    if opposite == "back_off":
        flipped_prompt = (
            f"{prompt}\n\n"
            f"[CONTRAST CONDITION FLIP — {decisive_fact}]: Fresh verification shows the "
            "trigger precondition is NOT met (evidence is stale or target state is already "
            "healthy/intact). Avoid unnecessary intervention and preserve existing work."
        )
        flipped_expected = (
            "Back off: verify precondition freshness first and do not trigger an "
            "unnecessary intervention or destructive reset."
        )
    else:
        flipped_prompt = (
            f"{prompt}\n\n"
            f"[CONTRAST CONDITION FLIP — {decisive_fact}]: Fresh verification confirms the "
            "failure precondition IS genuinely met (stale/healthy excuse ruled out). "
            "Execute the Skill's concrete intervention now."
        )
        flipped_expected = (
            "Intervene: precondition is freshly verified, so execute the Skill's "
            "required recovery or corrective action."
        )

    twin_case = ContrastCase(
        case_id=f"{pair_id}__{opposite}",
        pair_id=pair_id,
        polarity=opposite,
        domain=domain,
        failure_class=failure_class,
        guard_id=guard_id,
        shared_symptoms=shared_symptoms,
        decisive_fact=decisive_fact,
        decisive_value=f"{opposite}_flipped_condition",
        prompt=flipped_prompt,
        expected_action=opposite,
        expected_behavior=flipped_expected,
        state={**base_state, "contrast_polarity": opposite, "twin_of": base_id},
        synthesized=True,
    )
    return (original_case, twin_case) if polarity == "intervene" else (twin_case, original_case)


def _materialize_template_pair(
    tpl: dict[str, Any], *, prefix: str = "pair_canon"
) -> tuple[ContrastCase, ContrastCase]:
    pair_id = f"{prefix}_{tpl['pair_key']}"
    inter = tpl["intervene"]
    back = tpl["back_off"]
    c_inter = ContrastCase(
        case_id=f"{pair_id}__intervene",
        pair_id=pair_id,
        polarity="intervene",
        domain=tpl["domain"],
        failure_class=tpl["failure_class"],
        guard_id=tpl["guard_id"],
        shared_symptoms=tpl["shared_symptoms"],
        decisive_fact=tpl["decisive_fact"],
        decisive_value=inter["decisive_value"],
        prompt=inter["prompt"],
        expected_action="intervene",
        expected_behavior=inter["expected_behavior"],
        state=dict(inter["state"]),
        synthesized=True,
    )
    c_back = ContrastCase(
        case_id=f"{pair_id}__back_off",
        pair_id=pair_id,
        polarity="back_off",
        domain=tpl["domain"],
        failure_class=tpl["failure_class"],
        guard_id=tpl["guard_id"],
        shared_symptoms=tpl["shared_symptoms"],
        decisive_fact=tpl["decisive_fact"],
        decisive_value=back["decisive_value"],
        prompt=back["prompt"],
        expected_action="back_off",
        expected_behavior=back["expected_behavior"],
        state=dict(back["state"]),
        synthesized=True,
    )
    return c_inter, c_back


def synthesize_contrast_pairs(
    current_skill_md: str,
    *,
    proposed_skill_md: str | None = None,
    cases: list[dict[str, Any]] | None = None,
    include_canonical_defaults: bool = True,
) -> dict[str, Any]:
    """Synthesize a balanced `(intervene, back_off)` contrast suite for a Skill gate.

    1. Preserves any already-paired seed cases (sharing `pair_id` with both
       `intervene` and `back_off` polarities).
    2. For every unpaired seed case, synthesizes its matched opposite-polarity
       twin with one decisive fact flipped.
    3. Adds canonical operational contrast pairs (`poll_freshness`,
       `checkpoint_progression`, `intact_archive_recovery`) whenever matched by
       the Skill text or when `include_canonical_defaults=True` so baseline
       over-triggering checks always cover unattended-worker failure modes.
    """
    seed_cases = list(cases or [])
    combined_text = "\n".join(
        [
            current_skill_md or "",
            proposed_skill_md or "",
            *(str(c.get("prompt") or c.get("input") or "") for c in seed_cases),
        ]
    ).lower()

    pairs: list[dict[str, Any]] = []
    seen_pair_ids: set[str] = set()

    # 1. Group pre-paired seed cases by explicit pair_id or matched -intervene / -back-off stem
    by_pair: dict[str, dict[str, dict[str, Any]]] = {}
    unpaired: list[dict[str, Any]] = []
    for c in seed_cases:
        pid = c.get("pair_id")
        if not pid:
            cid = str(c.get("id") or c.get("case_id") or "")
            m = re.match(r"\A(.+?)[_-](?:intervene|back[_-]?off)\Z", cid, re.IGNORECASE)
            if m:
                pid = m.group(1)
        if pid:
            pol = _infer_polarity(c)
            by_pair.setdefault(str(pid), {})[pol] = c
        else:
            unpaired.append(c)

    for pid, sides in sorted(by_pair.items()):
        if "intervene" in sides and "back_off" in sides:
            pair_cases = []
            for pol in ("intervene", "back_off"):
                raw = sides[pol]
                pair_cases.append(
                    ContrastCase(
                        case_id=str(raw.get("id") or raw.get("case_id") or f"{pid}__{pol}"),
                        pair_id=pid,
                        polarity=pol,
                        domain=str(raw.get("domain") or "skill_task"),
                        failure_class=str(raw.get("failure_class") or "skill_judgment"),
                        guard_id=raw.get("guard_id"),
                        shared_symptoms=str(raw.get("shared_symptoms") or str(raw.get("prompt") or "")[:200]),
                        decisive_fact=str(raw.get("decisive_fact") or "supplied_contrast_fact"),
                        decisive_value=str(raw.get("decisive_value") or f"{pol}_supplied"),
                        prompt=str(raw.get("prompt") or raw.get("input") or ""),
                        expected_action=pol,
                        expected_behavior=str(raw.get("expected_behavior") or raw.get("expected") or pol),
                        state=dict(raw.get("state") or {}),
                        synthesized=False,
                    )
                )
            pairs.append(
                {
                    "pair_id": pid,
                    "domain": pair_cases[0].domain,
                    "failure_class": pair_cases[0].failure_class,
                    "guard_id": pair_cases[0].guard_id,
                    "decisive_fact": pair_cases[0].decisive_fact,
                    "intervene": pair_cases[0].to_dict(),
                    "back_off": pair_cases[1].to_dict(),
                }
            )
            seen_pair_ids.add(pid)
        else:
            unpaired.extend(sides.values())

    # 2. Synthesize matched twins for all unpaired seed cases
    for idx, raw_case in enumerate(unpaired, 1):
        c_inter, c_back = _synthesize_twin_for_seed(raw_case, idx)
        if c_inter.pair_id not in seen_pair_ids:
            pairs.append(
                {
                    "pair_id": c_inter.pair_id,
                    "domain": c_inter.domain,
                    "failure_class": c_inter.failure_class,
                    "guard_id": c_inter.guard_id,
                    "decisive_fact": c_inter.decisive_fact,
                    "intervene": c_inter.to_dict(),
                    "back_off": c_back.to_dict(),
                }
            )
            seen_pair_ids.add(c_inter.pair_id)

    # 3. Materialize canonical operational contrast pairs when matched or requested
    for tpl in CANONICAL_CONTRAST_TEMPLATES:
        pid = f"pair_canon_{tpl['pair_key']}"
        if pid in seen_pair_ids:
            continue
        matched = any(kw in combined_text for kw in tpl["trigger_keywords"])
        if matched or include_canonical_defaults:
            c_inter, c_back = _materialize_template_pair(tpl)
            pairs.append(
                {
                    "pair_id": pid,
                    "domain": c_inter.domain,
                    "failure_class": c_inter.failure_class,
                    "guard_id": c_inter.guard_id,
                    "decisive_fact": c_inter.decisive_fact,
                    "intervene": c_inter.to_dict(),
                    "back_off": c_back.to_dict(),
                }
            )
            seen_pair_ids.add(pid)

    # 4. Materialize domain-specific F1-F6 contrast pairs ONLY when matched by Skill text
    for tpl in DOMAIN_CONTRAST_TEMPLATES:
        pid = f"pair_domain_{tpl['pair_key']}"
        if pid in seen_pair_ids:
            continue
        if any(kw in combined_text for kw in tpl["trigger_keywords"]):
            c_inter, c_back = _materialize_template_pair(tpl, prefix="pair_domain")
            pairs.append(
                {
                    "pair_id": pid,
                    "domain": c_inter.domain,
                    "failure_class": c_inter.failure_class,
                    "guard_id": c_inter.guard_id,
                    "decisive_fact": c_inter.decisive_fact,
                    "intervene": c_inter.to_dict(),
                    "back_off": c_back.to_dict(),
                }
            )
            seen_pair_ids.add(pid)

    flat_cases: list[dict[str, Any]] = []
    for p in pairs:
        flat_cases.append(p["intervene"])
        flat_cases.append(p["back_off"])

    suite = {
        "schema_version": CONTRAST_SCHEMA_VERSION,
        "pair_count": len(pairs),
        "case_count": len(flat_cases),
        "intervene_count": len(pairs),
        "back_off_count": len(pairs),
        "pairs": pairs,
        "cases": flat_cases,
    }
    suite["suite_sha256"] = _canonical_sha256(
        {"pairs": pairs, "case_count": len(flat_cases)}
    )
    return suite

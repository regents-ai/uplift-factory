"""Python/Colab client bridging all runners directly to UpliftFactory.Epistemic.

Supports two durable backing stores:
1. Primary Elixir/Ash Postgres backend via `mix uplift_factory.epistemic` (when
   `elixir_platform_dir` is available and `use_elixir=True`), recording every
   contract, split access, seed wave, claim, blind review, reproduction, sideways
   lead, dead end, basin exit, and CU lease in `uplift_factory_app.*` tables and
   broadcasting live Phoenix PubSub events.
2. Deterministic local JSON + append-only JSONL WAL state store (and replay queue
   for syncing into Postgres when running inside remote/offline Colab VMs).

Enforces the exact B.6 Epistemic Search invariants at every boundary:
- Frozen EpistemicContract before compute starts (with honest `:nothing_survived`
  and `:inconclusive` terminal statuses).
- Split SHA-256 firewall with automatic confirmatory-split retirement on any
  diagnostic/autopsy access (anti-adaptive-overfitting).
- Mandatory non-empty `first_unjustified_step` before any claim submission.
- Route-around-the-claimant blind review: physically strips claimant identity,
  narrative, and sibling verdicts; blocks self-review and duplicate reviewers;
  requires >= 2 distinct failure modes cleared before fresh independent
  reproduction.
- Sideways/dual breakthrough triage: sideways leads must clear initial blind
  review before pivoting the search frontier.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


class EpistemicError(ValueError):
    """Raised when an epistemic invariant or contract boundary is violated."""


_ALLOWED_EXECUTABLES = frozenset(
    {
        "python",
        "python3",
        "pytest",
        "mix",
        "elixir",
        "bash",
        "sh",
        "zsh",
        "cargo",
        "node",
        "npm",
        "npx",
        "uv",
        "ruby",
        "go",
        "make",
        "env",
        "git",
        "diff",
        "sha256sum",
        "shasum",
        "tar",
        "jq",
        "rg",
        "grep",
        "awk",
        "sed",
        "test",
        "true",
        "false",
    }
)
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\S+$")
_EXEC_PATH_RE = re.compile(r"^(?:\./|/)\S+$")
VALID_LIMITING_ASSUMPTION_KINDS = {
    "explicit_bound",
    "single_machine_measurement",
    "search_budget",
}
VALID_DECISION_ACTIONS = {"pivot", "retire_family", "continue"}
VALID_INCIDENT_BUCKETS = {"skill_edit", "environment_guard", "regression_case", "no_op"}
_ENV_GUARD_INCIDENT_KINDS = {
    "stale_poll_replacement",
    "intact_archive_restart",
    "orphaned_worker_leak",
    "ssh_drop_archive_loss",
    "timeout_race",
    "parser_crash",
    "schema_mismatch",
}


def check_digest(check: dict[str, Any]) -> str:
    """Canonical SHA-256 digest binding Session A and Session B to the exact same check."""
    canonical = json.dumps(
        {
            "command": str(check.get("command", "")).strip(),
            "expected_assertion": str(check.get("expected_assertion", "")).strip(),
            "expected_exit_code": check.get("expected_exit_code"),
            "script": str(check.get("script", "")).strip(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_verification_check(check: Any) -> dict[str, Any]:
    """Validate that a blind reviewer supplied a runnable verification check, not prose."""
    if not isinstance(check, dict):
        raise EpistemicError(
            "verification_check dict is required (prose-only blind reviewer objections are rejected)"
        )
    command = str(check.get("command", "")).strip()
    assertion = str(check.get("expected_assertion", "")).strip()
    exit_code = check.get("expected_exit_code")
    script = str(check.get("script", "")).strip()

    if not command:
        raise EpistemicError(
            "verification_check.command is required (prose-only objections are rejected)"
        )
    tokens = command.split()
    first = next((tok for tok in tokens if not _ENV_ASSIGN_RE.match(tok)), None)
    is_runnable = bool(
        first is not None and (first in _ALLOWED_EXECUTABLES or _EXEC_PATH_RE.match(first))
    )
    if not is_runnable:
        raise EpistemicError(
            "verification_check.command must be an independently runnable command/script, not prose"
        )
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        raise EpistemicError("verification_check.expected_exit_code must be an integer")
    if not assertion:
        raise EpistemicError("verification_check.expected_assertion is required")

    normalized: dict[str, Any] = {
        "command": command,
        "expected_exit_code": exit_code,
        "expected_assertion": assertion,
    }
    if script:
        normalized["script"] = script
    normalized["check_sha256"] = check_digest(normalized)
    return normalized


def run_verification_check(
    check: dict[str, Any],
    *,
    cwd: str | Path | None = None,
    timeout: float = 30.0,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute a validated reviewer verification check and return structured pass/fail evidence."""
    normalized = validate_verification_check(check)
    cmd_str = normalized["command"]
    uses_shell_ops = any(tok in cmd_str for tok in ("&&", "||", "|", ";", "$(", "`", ">", "<"))
    args: list[str] = ["bash", "-lc", cmd_str] if uses_shell_ops else shlex.split(cmd_str)

    proc = subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    combined = f"{proc.stdout}\n{proc.stderr}".strip()
    assertion = normalized["expected_assertion"]
    exit_matches = proc.returncode == normalized["expected_exit_code"]
    assertion_matches = (assertion == "exit_code_match") or (assertion in combined)
    return {
        "check_sha256": normalized["check_sha256"],
        "command": cmd_str,
        "expected_exit_code": normalized["expected_exit_code"],
        "actual_exit_code": proc.returncode,
        "expected_assertion": assertion,
        "assertion_matched": assertion_matches,
        "passed": bool(exit_matches and assertion_matches),
        "stdout_tail": proc.stdout[-1000:],
        "stderr_tail": proc.stderr[-1000:],
    }


VALID_TRACKS = {
    "halo",
    "writing_9b",
    "vrc",
    "yukon_mlxfast",
    "yukon_tpow",
    "yukon_ecdsafail",
    "yukon_consensus",
    "yukon_recursion",
    "yukon_lean",
    "yukon_commit_golf",
    "yukon_hashsmash",
    "yukon_curvesmash",
    "techtree_meta",
    "verifier_arena",
    "custom",
}

VALID_DIRECTIONS = {"maximize", "minimize"}

VALID_TERMINAL_STATUSES = {
    "active",
    "saturated_handover",
    "completed_improved",
    "completed_nothing_survived",
    "completed_inconclusive",
    "budget_exhausted",
}

DEFAULT_FAILURE_MODES = [
    "evaluator_exploit_or_leakage",
    "statistical_unit_mirage",
    "target_hw_or_parity",
]


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_autofa_reviewer_a_gate(source: Path | list[dict[str, Any]]) -> dict[str, Any]:
    """Run AutoFA cheating preflight + trace-only rubrics as automated Blind Reviewer A evidence."""
    autofa_dir = Path(__file__).resolve().parent.parent / "autofa"
    if str(autofa_dir) not in sys.path:
        sys.path.insert(0, str(autofa_dir))
    from techtree_autofa.hooks import screen_rollouts_for_promotion  # type: ignore[import-not-found]

    return screen_rollouts_for_promotion(source)


@dataclass
class EpistemicContract:
    slug: str
    track: str
    goal: str
    primary_metric: str
    direction: str
    promotion_bar: float
    shared_controls: dict[str, Any]
    cu_budget: float
    absolute_quality_floor: float | None = None
    saturation_waves_limit: int = 2
    deadline_utc: str | None = None
    honesty_clause: str = (
        "Genuine attempts only. Adversarial review stays ON. Reporting "
        "'nothing survived' or 'inconclusive' is a complete, respected outcome. "
        "Encouragement licenses breadth, never substitutes for verification."
    )
    splits: dict[str, dict[str, Any]] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.slug or not self.slug.replace("-", "").replace("_", "").isalnum():
            raise EpistemicError(f"Invalid campaign slug: {self.slug!r}")
        if self.track not in VALID_TRACKS:
            raise EpistemicError(f"Invalid track {self.track!r}; expected one of {sorted(VALID_TRACKS)}")
        if self.direction not in VALID_DIRECTIONS:
            raise EpistemicError(f"Invalid direction {self.direction!r}; expected maximize|minimize")
        if self.cu_budget < 0:
            raise EpistemicError("cu_budget must be non-negative")
        if self.saturation_waves_limit < 1:
            raise EpistemicError("saturation_waves_limit must be >= 1")
        if not isinstance(self.shared_controls, dict) or not self.shared_controls.get("evaluator"):
            raise EpistemicError("shared_controls must specify a frozen 'evaluator' command or contract")


class EpistemicBackend:
    """Durable state + event backend for Epistemic Search campaigns."""

    def __init__(
        self,
        store_dir: str | Path,
        *,
        elixir_platform_dir: str | Path | None = None,
        sync_elixir: bool = False,
    ) -> None:
        self.store_dir = Path(store_dir).resolve()
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.campaigns_dir = self.store_dir / "campaigns"
        self.campaigns_dir.mkdir(parents=True, exist_ok=True)
        self.events_wal = self.store_dir / "epistemic_events.jsonl"
        if elixir_platform_dir:
            self.elixir_platform_dir = Path(elixir_platform_dir).resolve()
        elif sync_elixir:
            candidate = Path(__file__).resolve().parents[2] / "platform"
            if (candidate / "mix.exs").is_file():
                self.elixir_platform_dir = candidate
            else:
                raise EpistemicError(
                    "sync_elixir=True requested, but no elixir_platform_dir was provided and "
                    f"default {candidate} has no mix.exs"
                )
        else:
            self.elixir_platform_dir = None
        self.sync_elixir = bool(sync_elixir and self.elixir_platform_dir)

    # ------------------------------------------------------------------
    # Persistence & Elixir Ash Postgres bridge
    # ------------------------------------------------------------------
    def _campaign_path(self, slug: str) -> Path:
        return self.campaigns_dir / f"{slug}.json"

    def _load(self, slug: str) -> dict[str, Any]:
        p = self._campaign_path(slug)
        if not p.exists():
            raise EpistemicError(f"Unknown epistemic campaign: {slug}")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save(self, state: dict[str, Any]) -> None:
        p = self._campaign_path(state["slug"])
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, p)

    def _emit_event(
        self,
        state: dict[str, Any],
        event_type: str,
        *,
        actor_role: str = "system",
        wave: int | None = None,
        seed_id: str | None = None,
        mechanism_family: str | None = None,
        cu_delta: float = 0.0,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        seq = len(state["events"]) + 1
        ev = {
            "id": str(uuid.uuid4()),
            "seq": seq,
            "campaign_slug": state["slug"],
            "event_type": event_type,
            "actor_role": actor_role,
            "wave": state["current_wave"] if wave is None else wave,
            "seed_id": seed_id,
            "mechanism_family": mechanism_family,
            "cu_delta": round(float(cu_delta), 6),
            "payload": payload or {},
            "timestamp": _utc_now(),
        }
        state["events"].append(ev)
        with open(self.events_wal, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, sort_keys=True) + "\n")
        return ev

    def _mirror_to_elixir(self, command: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if not self.sync_elixir or not self.elixir_platform_dir:
            return None
        env = dict(os.environ)
        env["PATH"] = f"{Path.home()}/.local/share/mise/shims:{Path.home()}/.local/bin:" + env.get("PATH", "")
        proc = subprocess.run(
            ["mix", "uplift_factory.epistemic", command],
            input=json.dumps(body),
            cwd=str(self.elixir_platform_dir),
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise EpistemicError(f"Elixir backend sync failed ({command}): {proc.stderr.strip() or proc.stdout.strip()}")
        for line in reversed(proc.stdout.splitlines()):
            s = line.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    return json.loads(s)
                except json.JSONDecodeError:
                    continue
        return None

    # ------------------------------------------------------------------
    # Phase 1: Epistemic Contract & Split Firewall
    # ------------------------------------------------------------------
    def freeze_contract(self, contract: EpistemicContract) -> dict[str, Any]:
        contract.validate()
        p = self._campaign_path(contract.slug)
        if p.exists():
            raise EpistemicError(f"Contract already frozen for slug={contract.slug}; create a new slug to revise.")
        state: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "slug": contract.slug,
            "contract": asdict(contract),
            "status": "active",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "cu_spent": 0.0,
            "current_wave": 0,
            "zero_ig_waves": 0,
            "splits": dict(contract.splits),
            "split_access_log": [],
            "retired_splits": [],
            "waves": [],
            "seeds": {},
            "claims": {},
            "sideways_leads": {},
            "dead_ends": [],
            "basin_exits": [],
            "decision_records": [],
            "incident_log": [],
            "reviewer_calibrations": {},
            "curiosity_probes": [],
            "control_versions": [
                {
                    "version": 1,
                    "created_at": _utc_now(),
                    "controls": dict(contract.shared_controls),
                    "reason": "initial_frozen_contract",
                }
            ],
            "handover_packet": None,
            "events": [],
        }
        self._emit_event(
            state,
            "contract_frozen",
            actor_role="coordinator",
            wave=0,
            payload={
                "track": contract.track,
                "primary_metric": contract.primary_metric,
                "cu_budget": contract.cu_budget,
                "split_names": sorted(contract.splits.keys()),
            },
        )
        self._save(state)
        self._mirror_to_elixir("freeze", {"contract": asdict(contract)})
        return state

    def list_campaigns(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in sorted(self.campaigns_dir.glob("*.json")):
            out.append(json.loads(p.read_text(encoding="utf-8")))
        return out

    def get_campaign(self, slug: str) -> dict[str, Any]:
        return self._load(slug)

    def _retired_digests_path(self) -> Path:
        return self.store_dir / "retired_split_digests.json"

    def _load_retired_digests(self) -> set[str]:
        p = self._retired_digests_path()
        if not p.is_file():
            return set()
        return set(json.loads(p.read_text(encoding="utf-8")))

    def _record_retired_digest(self, digest: str) -> None:
        if not digest:
            return
        cur = self._load_retired_digests()
        cur.add(digest)
        self._retired_digests_path().write_text(
            json.dumps(sorted(cur), indent=2) + "\n", encoding="utf-8"
        )

    def register_split(
        self,
        slug: str,
        split_name: str,
        *,
        role: str,
        sha256: str,
        item_count: int,
        independent_units: int,
        leakage_checked: bool = True,
    ) -> dict[str, Any]:
        if role not in {"working", "selection", "confirmatory"}:
            raise EpistemicError(f"Invalid split role: {role!r}")
        state = self._load(slug)
        if split_name in state["splits"]:
            raise EpistemicError(f"Split {split_name!r} is immutable once registered")
        if role == "confirmatory" and sha256 in self._load_retired_digests():
            raise EpistemicError(
                f"Confirmatory split digest {sha256!r} was previously retired after diagnostic/adaptive "
                "exposure in this or another campaign; renamed copies cannot be reused (R09)."
            )
        entry = {
            "role": role,
            "sha256": sha256,
            "item_count": int(item_count),
            "independent_units": int(independent_units),
            "leakage_checked": bool(leakage_checked),
            "registered_at": _utc_now(),
        }
        # Mirror to remote Elixir authority FIRST when sync_elixir=True so unacknowledged
        # local writes cannot diverge from the managed Postgres authority (R10).
        if self.sync_elixir:
            ack = self._mirror_to_elixir(
                "event",
                {
                    "slug": slug,
                    "event_type": "split_registered",
                    "actor_role": "firewall",
                    "wave": state["current_wave"],
                    "payload": {"split": split_name, **entry},
                },
            )
            if not isinstance(ack, dict) or ack.get("acknowledged") is not True:
                raise EpistemicError(
                    f"Managed mirror did not acknowledge register_split({split_name!r}); holding without promotion (R10)."
                )
            entry["managed_mirror_acknowledged"] = True
        state["splits"][split_name] = entry
        state["updated_at"] = _utc_now()
        self._emit_event(state, "split_registered", payload={"split": split_name, **entry})
        self._save(state)
        return entry

    def require_authorized_split_read(
        self,
        slug: str,
        split_name: str,
        *,
        accessor_id: str,
        allowed_roles: set[str],
        purpose: str,
    ) -> dict[str, Any]:
        """Deny unauthorized split reads (e.g. working tool reading final), log attempt, and retire on leak (R08)."""
        state = self._load(slug)
        if split_name not in state["splits"]:
            raise EpistemicError(f"Unknown split {split_name!r} in campaign {slug}")
        role = state["splits"][split_name]["role"]
        if role not in allowed_roles:
            self.record_split_access(
                slug,
                split_name,
                accessor_id=accessor_id,
                purpose=purpose,
                item_level_feedback_exposed=(role == "confirmatory"),
            )
            raise EpistemicError(
                f"Unauthorized split access denied: accessor={accessor_id!r} attempted {purpose!r} on "
                f"role={role!r} split={split_name!r} (allowed={sorted(allowed_roles)})."
            )
        return self.record_split_access(
            slug,
            split_name,
            accessor_id=accessor_id,
            purpose=purpose,
            item_level_feedback_exposed=False,
        )

    def record_split_access(
        self,
        slug: str,
        split_name: str,
        *,
        accessor_id: str,
        purpose: str,
        item_level_feedback_exposed: bool = False,
    ) -> dict[str, Any]:
        """Log split access and auto-retire confirmatory splits across campaigns on adaptive exposure."""
        if purpose not in {"search", "selection", "diagnostic", "autopsy", "confirmatory_eval"}:
            raise EpistemicError(f"Invalid split access purpose: {purpose!r}")
        state = self._load(slug)
        if split_name not in state["splits"]:
            raise EpistemicError(f"Unknown split {split_name!r} in campaign {slug}")
        split = state["splits"][split_name]
        retired_digests = self._load_retired_digests()
        if purpose == "confirmatory_eval" and (
            split_name in state["retired_splits"] or split.get("sha256") in retired_digests
        ):
            raise EpistemicError(
                f"Split {split_name!r} was retired due to prior adaptive/diagnostic access; "
                "register a fresh confirmatory split instead."
            )
        rec = {
            "split": split_name,
            "accessor_id": accessor_id,
            "purpose": purpose,
            "item_level_feedback_exposed": bool(item_level_feedback_exposed),
            "timestamp": _utc_now(),
        }
        state["split_access_log"].append(rec)
        retired_now = False
        if split["role"] == "confirmatory" and (
            purpose in {"search", "selection", "diagnostic", "autopsy"} or item_level_feedback_exposed
        ):
            self._record_retired_digest(str(split.get("sha256") or ""))
            if split_name not in state["retired_splits"]:
                state["retired_splits"].append(split_name)
                retired_now = True
                self._emit_event(
                    state,
                    "split_retired",
                    actor_role="firewall",
                    payload={
                        "split": split_name,
                        "sha256": split.get("sha256"),
                        "reason": f"adaptive_exposure:{purpose}",
                        "accessor_id": accessor_id,
                    },
                )
        self._emit_event(state, "split_accessed", actor_role="firewall", payload=rec)
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir(
            "event",
            {
                "slug": slug,
                "event_type": "split_accessed",
                "actor_role": "firewall",
                "wave": state["current_wave"],
                "payload": rec,
            },
        )
        return {"access": rec, "retired_now": retired_now}

    # ------------------------------------------------------------------
    # Phase 2: Distant-Seed Waves & CU Spend Tracking
    # ------------------------------------------------------------------
    def spawn_distant_wave(
        self,
        slug: str,
        seeds: list[dict[str, Any]],
        *,
        min_distinct_families: int = 4,
        wave_reason: str = "distant_seed_exploration",
    ) -> dict[str, Any]:
        """Register a parallel wave of deliberately distant mechanism families."""
        state = self._load(slug)
        if state["status"] != "active":
            raise EpistemicError(f"Cannot spawn wave: campaign {slug} status is {state['status']}")
        if len(seeds) < min_distinct_families:
            raise EpistemicError(
                f"Distant-seed wave requires >= {min_distinct_families} seeds; got {len(seeds)}"
            )
        families = [str(s.get("mechanism_family", "")).strip() for s in seeds]
        if any(not fam for fam in families):
            raise EpistemicError("Every seed must declare a non-empty mechanism_family")
        if len(set(families)) < min_distinct_families:
            raise EpistemicError(
                f"Local-basin clone rejected: {len(set(families))} distinct families < {min_distinct_families} ({families})"
            )

        wave_num = state["current_wave"] + 1
        state["current_wave"] = wave_num
        created_seeds: list[dict[str, Any]] = []
        for idx, s in enumerate(seeds, 1):
            sid = s.get("seed_id") or f"w{wave_num}-s{idx}-{s['mechanism_family']}"
            seed_rec = {
                "seed_id": sid,
                "wave": wave_num,
                "mechanism_family": s["mechanism_family"],
                "hypothesis": s["hypothesis"],
                "orthogonality_note": s.get("orthogonality_note", ""),
                "gpu_tier": s.get("gpu_tier", "CPU"),
                "status": "running",
                "first_unjustified_step": None,
                "control_result": None,
                "cu_spent": 0.0,
                "created_at": _utc_now(),
            }
            state["seeds"][sid] = seed_rec
            created_seeds.append(seed_rec)
            self._emit_event(
                state,
                "seed_spawned",
                actor_role="explorer",
                wave=wave_num,
                seed_id=sid,
                mechanism_family=s["mechanism_family"],
                payload={"hypothesis": s["hypothesis"], "gpu_tier": seed_rec["gpu_tier"]},
            )

        wave_entry = {
            "wave": wave_num,
            "reason": wave_reason,
            "seed_ids": [c["seed_id"] for c in created_seeds],
            "families": families,
            "started_at": _utc_now(),
            "ig_summary": None,
        }
        state["waves"].append(wave_entry)
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir("event", {"slug": slug, "event_type": "wave_spawned", "wave": wave_num, "payload": wave_entry})
        return wave_entry

    def record_cu_spend(self, slug: str, cu_delta: float, *, seed_id: str | None = None, gpu_tier: str = "L4", note: str = "") -> dict[str, Any]:
        if cu_delta < 0:
            raise EpistemicError("cu_delta cannot be negative")
        state = self._load(slug)
        new_total = round(state["cu_spent"] + float(cu_delta), 6)
        state["cu_spent"] = new_total
        if seed_id and seed_id in state["seeds"]:
            state["seeds"][seed_id]["cu_spent"] = round(state["seeds"][seed_id]["cu_spent"] + float(cu_delta), 6)
        budget = float(state["contract"]["cu_budget"])
        if budget > 0 and new_total >= budget:
            state["status"] = "budget_exhausted"
        self._emit_event(
            state,
            "colab_lease_reconciled",
            actor_role="allocator",
            seed_id=seed_id,
            cu_delta=cu_delta,
            payload={"gpu_tier": gpu_tier, "total_cu_spent": new_total, "cu_budget": budget, "note": note},
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        return {"cu_spent": new_total, "cu_remaining": max(0.0, round(budget - new_total, 6)), "status": state["status"]}

    def record_seed_outcome(
        self,
        slug: str,
        seed_id: str,
        *,
        first_unjustified_step: str,
        control_result: dict[str, Any],
        killed_by_control: bool,
        suspected_mechanism: str = "",
        retest_triggers: list[str] | None = None,
        confidence: str = "medium",
        sideways_observation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not first_unjustified_step or not first_unjustified_step.strip():
            raise EpistemicError("Mandatory B.6 discipline: every seed must name its first_unjustified_step")
        state = self._load(slug)
        if seed_id not in state["seeds"]:
            raise EpistemicError(f"Unknown seed_id {seed_id!r} in campaign {slug}")
        seed = state["seeds"][seed_id]
        seed["first_unjustified_step"] = first_unjustified_step.strip()
        seed["control_result"] = control_result
        seed["status"] = "killed" if killed_by_control else "candidate_for_blind_review"
        self._emit_event(
            state,
            "control_eval_finished",
            actor_role="explorer",
            wave=seed["wave"],
            seed_id=seed_id,
            mechanism_family=seed["mechanism_family"],
            payload={
                "killed_by_control": killed_by_control,
                "first_unjustified_step": seed["first_unjustified_step"],
                "control_result": control_result,
            },
        )
        if killed_by_control:
            dead_end = {
                "id": str(uuid.uuid4()),
                "seed_id": seed_id,
                "wave": seed["wave"],
                "mechanism_family": seed["mechanism_family"],
                "hypothesis": seed["hypothesis"],
                "evidence": control_result,
                "suspected_mechanism": suspected_mechanism or "refuted_by_shared_control",
                "confidence": confidence,
                "retest_triggers": list(retest_triggers or ["hardware_changed", "base_model_changed", "upstream_head_changed"]),
                "recorded_at": _utc_now(),
            }
            state["dead_ends"].append(dead_end)
            self._emit_event(
                state,
                "dead_end_recorded",
                actor_role="explorer",
                wave=seed["wave"],
                seed_id=seed_id,
                mechanism_family=seed["mechanism_family"],
                payload=dead_end,
            )
        sideways_rec = None
        if sideways_observation:
            sideways_rec = self._register_sideways_in_state(state, seed, sideways_observation)
        state["updated_at"] = _utc_now()
        self._save(state)
        return {"seed": seed, "sideways_lead": sideways_rec}

    def _register_sideways_in_state(
        self,
        state: dict[str, Any],
        seed: dict[str, Any],
        obs: dict[str, Any],
    ) -> dict[str, Any]:
        lead_id = f"sw-{len(state['sideways_leads']) + 1:03d}"
        lead = {
            "lead_id": lead_id,
            "origin_seed_id": seed["seed_id"],
            "origin_family": seed["mechanism_family"],
            "primal_failure": obs["primal_failure"],
            "dual_claim_statement": obs["dual_claim_statement"],
            "proposed_control": obs.get("proposed_control", state["contract"]["shared_controls"].get("evaluator")),
            "artifact_path": obs.get("artifact_path", ""),
            "artifact_sha256": obs.get("artifact_sha256", ""),
            "status": "awaiting_blind_triage",
            "triage_claim_id": None,
            "created_at": _utc_now(),
        }
        state["sideways_leads"][lead_id] = lead
        self._emit_event(
            state,
            "sideways_observed",
            actor_role="explorer",
            wave=seed["wave"],
            seed_id=seed["seed_id"],
            mechanism_family=seed["mechanism_family"],
            payload=lead,
        )
        return lead

    # ------------------------------------------------------------------
    # Phase 3: Route Around the Claimant (Blind Review + Fresh Repro)
    # ------------------------------------------------------------------
    def submit_claim(
        self,
        slug: str,
        *,
        seed_id: str,
        claimant_id: str,
        claim_statement: str,
        first_unjustified_step: str,
        artifact_path: str,
        artifact_sha256: str,
        control_metrics: dict[str, Any],
        kind: str = "primary",
        required_failure_modes: list[str] | None = None,
        sideways_lead_id: str | None = None,
    ) -> dict[str, Any]:
        if kind not in {"primary", "sideways_dual"}:
            raise EpistemicError(f"Invalid claim kind: {kind!r}")
        if not first_unjustified_step or not first_unjustified_step.strip():
            raise EpistemicError("Claim rejected: must explicitly name first_unjustified_step")
        modes = list(required_failure_modes or DEFAULT_FAILURE_MODES[:2])
        if len(set(modes)) < 2:
            raise EpistemicError("Route-around-the-claimant requires >= 2 distinct failure modes")

        state = self._load(slug)
        if seed_id not in state["seeds"]:
            raise EpistemicError(f"Unknown seed_id {seed_id!r}")
        seed = state["seeds"][seed_id]
        claim_id = f"clm-{len(state['claims']) + 1:03d}"
        claim = {
            "claim_id": claim_id,
            "kind": kind,
            "seed_id": seed_id,
            "wave": seed["wave"],
            "mechanism_family": seed["mechanism_family"],
            "claimant_id": claimant_id,
            "claim_statement": claim_statement.strip(),
            "first_unjustified_step": first_unjustified_step.strip(),
            "artifact_path": artifact_path,
            "artifact_sha256": artifact_sha256,
            "control_metrics": control_metrics,
            "sideways_lead_id": sideways_lead_id,
            "required_failure_modes": modes,
            "reviews": [],
            "reproduction": None,
            "state": "pending_blind_review",
            "created_at": _utc_now(),
        }
        state["claims"][claim_id] = claim
        if sideways_lead_id and sideways_lead_id in state["sideways_leads"]:
            state["sideways_leads"][sideways_lead_id]["triage_claim_id"] = claim_id
            state["sideways_leads"][sideways_lead_id]["status"] = "in_blind_review"
        self._emit_event(
            state,
            "claim_submitted",
            actor_role="claimant",
            wave=seed["wave"],
            seed_id=seed_id,
            mechanism_family=seed["mechanism_family"],
            payload={
                "claim_id": claim_id,
                "kind": kind,
                "artifact_sha256": artifact_sha256,
                "first_unjustified_step": claim["first_unjustified_step"],
                "required_failure_modes": modes,
            },
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        mirrored = self._mirror_to_elixir("claim", {"slug": slug, "claim": claim})
        if isinstance(mirrored, dict) and mirrored.get("id"):
            claim["elixir_id"] = mirrored["id"]
            self._save(state)
        return claim

    def get_blind_review_packet(self, slug: str, claim_id: str, failure_mode: str) -> dict[str, Any]:
        """Physically strip claimant_id, reasoning, first_unjustified_step, and sibling reviews."""
        state = self._load(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
        claim = state["claims"][claim_id]
        if failure_mode not in claim["required_failure_modes"]:
            raise EpistemicError(f"Failure mode {failure_mode!r} not assigned to claim {claim_id}")
        return {
            "campaign_slug": slug,
            "claim_id": claim_id,
            "kind": claim["kind"],
            "assigned_failure_mode": failure_mode,
            "claim_statement": claim["claim_statement"],
            "artifact_path": claim["artifact_path"],
            "artifact_sha256": claim["artifact_sha256"],
            "control_metrics": claim["control_metrics"],
            "shared_controls": state["contract"]["shared_controls"],
        }

    def record_blind_review(
        self,
        slug: str,
        claim_id: str,
        *,
        reviewer_id: str,
        failure_mode: str,
        joint_status: str,
        concrete_probe_run: str,
        failure_found: str,
        residual_uncertainty: str,
        verification_check: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if joint_status not in {"cleared", "broken", "uncertain"}:
            raise EpistemicError(f"Invalid joint_status: {joint_status!r}")
        validated_check = validate_verification_check(verification_check)
        state = self._load(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
        calibrations = state.setdefault("reviewer_calibrations", {})
        if calibrations.get(reviewer_id, {}).get("status") == "retired":
            raise EpistemicError(
                f"Reviewer {reviewer_id!r} is retired due to noisy over-objection calibration"
            )
        claim = state["claims"][claim_id]
        if claim["state"] not in {"pending_blind_review", "blind_review_failed"}:
            raise EpistemicError(
                f"Claim {claim_id} is in state {claim['state']}, not pending_blind_review or blind_review_failed"
            )
        if reviewer_id == claim["claimant_id"]:
            raise EpistemicError("Route around the claimant: claimant cannot review their own claim")
        existing_reviewers = {r["reviewer_id"] for r in claim["reviews"]}
        if reviewer_id in existing_reviewers:
            raise EpistemicError(f"Blind reviewers must be independent agents; {reviewer_id!r} already reviewed {claim_id}")
        existing_modes = {r["failure_mode"] for r in claim["reviews"]}
        if failure_mode in existing_modes:
            raise EpistemicError(f"Failure mode {failure_mode!r} already reviewed on {claim_id}")
        if failure_mode not in claim["required_failure_modes"]:
            raise EpistemicError(f"Failure mode {failure_mode!r} is not in required_failure_modes")

        review = {
            "reviewer_id": reviewer_id,
            "failure_mode": failure_mode,
            "joint_status": joint_status,
            "concrete_probe_run": concrete_probe_run,
            "failure_found": failure_found,
            "residual_uncertainty": residual_uncertainty,
            "verification_check": validated_check,
            "timestamp": _utc_now(),
        }
        claim["reviews"].append(review)

        if joint_status == "broken" or any(r["joint_status"] == "broken" for r in claim["reviews"]):
            claim["state"] = "blind_review_failed"
            if claim.get("sideways_lead_id") in state["sideways_leads"]:
                state["sideways_leads"][claim["sideways_lead_id"]]["status"] = "rejected_by_blind_review"
        else:
            cleared_modes = {r["failure_mode"] for r in claim["reviews"] if r["joint_status"] == "cleared"}
            if set(claim["required_failure_modes"]).issubset(cleared_modes):
                if claim["kind"] == "sideways_dual":
                    claim["state"] = "sideways_cleared"
                    if claim.get("sideways_lead_id") in state["sideways_leads"]:
                        state["sideways_leads"][claim["sideways_lead_id"]]["status"] = "cleared_for_frontier_pivot"
                else:
                    claim["state"] = "pending_reproduction"

        self._emit_event(
            state,
            "blind_review_verdict",
            actor_role="blind_reviewer",
            wave=claim["wave"],
            seed_id=claim["seed_id"],
            mechanism_family=claim["mechanism_family"],
            payload={"claim_id": claim_id, "new_state": claim["state"], **review},
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir(
            "review",
            {"slug": slug, "claim_id": claim.get("elixir_id") or claim_id, "review": review},
        )
        return claim

    def get_reproducer_packet(self, slug: str, claim_id: str) -> dict[str, Any]:
        """Fresh reproducer gets ONLY artifact + claim statement + shared controls."""
        state = self._load(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
        claim = state["claims"][claim_id]
        if claim["state"] not in {"pending_reproduction", "sideways_cleared"}:
            raise EpistemicError(
                f"Cannot dispatch independent reproducer: claim {claim_id} is {claim['state']} "
                "(must clear all blind failure-mode reviewers first)"
            )
        return {
            "campaign_slug": slug,
            "claim_id": claim_id,
            "claim_statement": claim["claim_statement"],
            "artifact_path": claim["artifact_path"],
            "artifact_sha256": claim["artifact_sha256"],
            "shared_controls": state["contract"]["shared_controls"],
        }

    def record_reproduction(
        self,
        slug: str,
        claim_id: str,
        *,
        reproducer_id: str,
        reproduced: bool,
        measured_baseline: dict[str, Any],
        measured_candidate: dict[str, Any],
        discrepancy: str,
        verdict: str,
    ) -> dict[str, Any]:
        if verdict not in {"promote", "reject", "inconclusive"}:
            raise EpistemicError(f"Invalid reproduction verdict: {verdict!r}")
        state = self._load(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
        claim = state["claims"][claim_id]
        if claim["state"] not in {"pending_reproduction", "sideways_cleared"}:
            raise EpistemicError(f"Claim {claim_id} cannot be reproduced from state {claim['state']}")
        prior_agents = {claim["claimant_id"]} | {r["reviewer_id"] for r in claim["reviews"]}
        if reproducer_id in prior_agents:
            raise EpistemicError("Independent reproducer must be a fresh agent disjoint from claimant and reviewers")

        repro = {
            "reproducer_id": reproducer_id,
            "reproduced": bool(reproduced),
            "measured_baseline": measured_baseline,
            "measured_candidate": measured_candidate,
            "discrepancy": discrepancy,
            "verdict": verdict,
            "timestamp": _utc_now(),
        }
        claim["reproduction"] = repro
        claim["state"] = "verified_promoted" if (reproduced and verdict == "promote") else "reproduction_failed"
        if claim["state"] == "verified_promoted" and claim.get("sideways_lead_id") in state["sideways_leads"]:
            state["sideways_leads"][claim["sideways_lead_id"]]["status"] = "promoted_sideways_breakthrough"
        self._emit_event(
            state,
            "reproduction_finished",
            actor_role="independent_reproducer",
            wave=claim["wave"],
            seed_id=claim["seed_id"],
            mechanism_family=claim["mechanism_family"],
            payload={"claim_id": claim_id, "new_state": claim["state"], **repro},
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir(
            "reproduce",
            {"slug": slug, "claim_id": claim.get("elixir_id") or claim_id, "reproduction": repro},
        )
        return claim

    def finalize_campaign(self, slug: str, status: str, *, handover_packet: dict[str, Any] | None = None) -> dict[str, Any]:
        if status not in VALID_TERMINAL_STATUSES:
            raise EpistemicError(f"Invalid terminal status: {status!r}")
        state = self._load(slug)
        state["status"] = status
        if handover_packet is not None:
            state["handover_packet"] = handover_packet
        ev_type = "handover_sealed" if status == "saturated_handover" else "campaign_finalized"
        ev_payload = (
            (handover_packet or {"status": status})
            if status == "saturated_handover"
            else {"status": status, "handover_packet": handover_packet}
        )
        self._emit_event(
            state,
            ev_type,
            actor_role="coordinator",
            payload=ev_payload,
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir(
            "event",
            {
                "slug": slug,
                "event_type": ev_type,
                "actor_role": "coordinator",
                "wave": state["current_wave"],
                "payload": ev_payload,
            },
        )
        return state

    # ------------------------------------------------------------------
    # Phase 4: Two-Session Reviewer Calibration, Decision Records & Incidents
    # ------------------------------------------------------------------
    def record_reviewer_calibration(
        self,
        slug: str,
        *,
        reviewer_id: str,
        session_a: dict[str, Any],
        session_b: dict[str, Any],
        failure_mode: str = "general",
        max_false_positive_rate: float = 0.25,
        min_true_positive_rate: float = 0.70,
        min_trials_for_retirement: int = 2,
    ) -> dict[str, Any]:
        """Score a two-session blind calibration trial (defective A vs repaired B) and retire noisy reviewers."""
        if not reviewer_id or not reviewer_id.strip():
            raise EpistemicError("reviewer_id must be non-empty")
        sid_a = str(session_a.get("session_id", "")).strip()
        sid_b = str(session_b.get("session_id", "")).strip()
        if not sid_a or not sid_b:
            raise EpistemicError("both session_a.session_id and session_b.session_id are required")
        if sid_a == sid_b:
            raise EpistemicError(
                "two-session calibration requires separate blind sessions (session_a != session_b)"
            )

        check_a = validate_verification_check(session_a.get("verification_check"))
        if session_b.get("verification_check") is not None:
            check_b = validate_verification_check(session_b.get("verification_check"))
            if check_a["check_sha256"] != check_b["check_sha256"]:
                raise EpistemicError(
                    "session_b must execute the exact same verification_check emitted in session_a"
                )

        a_caught = (
            session_a.get("joint_status") == "broken"
            and bool(session_a.get("check_reproduced_defect")) is True
        )
        b_check_passed = bool(session_b.get("check_passed_on_repair")) is True
        b_cleared = session_b.get("joint_status") == "cleared"

        tp, fn_c = (1, 0) if a_caught else (0, 1)
        tn, fp = (1, 0) if (b_check_passed and b_cleared) else (0, 1)
        over_objected = bool(b_check_passed and not b_cleared)

        state = self._load(slug)
        calibrations = state.setdefault("reviewer_calibrations", {})
        prev = calibrations.get(reviewer_id, {})
        trials = int(prev.get("trials", 0)) + 1
        tot_tp = int(prev.get("tp", 0)) + tp
        tot_fn = int(prev.get("fn", 0)) + fn_c
        tot_tn = int(prev.get("tn", 0)) + tn
        tot_fp = int(prev.get("fp", 0)) + fp
        over_obj = int(prev.get("over_objections", 0)) + (1 if over_objected else 0)
        tpr = round(tot_tp / max(1, tot_tp + tot_fn), 4)
        fpr = round(tot_fp / max(1, tot_fp + tot_tn), 4)

        if trials >= min_trials_for_retirement and fpr > max_false_positive_rate:
            status = "retired"
            reason = f"retired_high_false_positive_rate (fpr={fpr} > {max_false_positive_rate}, over_objections={over_obj})"
        elif trials >= min_trials_for_retirement and tpr < min_true_positive_rate:
            status = "retired"
            reason = f"retired_low_true_positive_rate (tpr={tpr} < {min_true_positive_rate})"
        elif tot_fp > 0:
            status = "flagged"
            reason = f"flagged_over_objection (fp={tot_fp}, fpr={fpr})"
        else:
            status = "active"
            reason = None

        trial_rec = {
            "trial_id": str(uuid.uuid4()),
            "reviewer_id": reviewer_id,
            "failure_mode": failure_mode,
            "session_a_id": sid_a,
            "session_b_id": sid_b,
            "check_sha256": check_a["check_sha256"],
            "session_a_reproduced_defect": a_caught,
            "session_b_check_passed": b_check_passed,
            "session_b_cleared_repair": b_cleared,
            "over_objected": over_objected,
            "tp": tp,
            "fn": fn_c,
            "tn": tn,
            "fp": fp,
            "recorded_at": _utc_now(),
        }
        history = (list(prev.get("recent_trials", [])) + [trial_rec])[-20:]
        stats = {
            "reviewer_id": reviewer_id,
            "trials": trials,
            "tp": tot_tp,
            "fn": tot_fn,
            "tn": tot_tn,
            "fp": tot_fp,
            "over_objections": over_obj,
            "true_positive_rate": tpr,
            "false_positive_rate": fpr,
            "status": status,
            "retired_reason": reason,
            "recent_trials": history,
            "updated_at": trial_rec["recorded_at"],
        }
        calibrations[reviewer_id] = stats
        ev_type = "reviewer_retired" if status == "retired" else "reviewer_calibrated"
        self._emit_event(
            state,
            ev_type,
            actor_role="calibrator",
            payload={"trial": trial_rec, "reviewer_stats": stats},
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir(
            "calibrate-reviewer",
            {
                "slug": slug,
                "trial": {
                    "reviewer_id": reviewer_id,
                    "failure_mode": failure_mode,
                    "session_a": {**session_a, "verification_check": check_a},
                    "session_b": {**session_b, "verification_check": check_a},
                },
                "max_false_positive_rate": max_false_positive_rate,
                "min_true_positive_rate": min_true_positive_rate,
                "min_trials_for_retirement": min_trials_for_retirement,
            },
        )
        return {**trial_rec, "reviewer_stats": stats}

    def record_decision_record(
        self,
        slug: str,
        *,
        mechanism_family: str,
        action: str,
        best_plausible_gain: float,
        limiting_assumption_kind: str,
        reopen_trigger: str,
        limiting_assumption_detail: str = "",
        rules_out_family: bool | None = None,
    ) -> dict[str, Any]:
        """Persist a pre-experiment Decision Record; only explicit_bound justifies retiring a family."""
        fam = mechanism_family.strip()
        act = action.strip()
        kind = limiting_assumption_kind.strip()
        trig = reopen_trigger.strip()
        rules_out = (act == "retire_family") if rules_out_family is None else bool(rules_out_family)

        if not fam:
            raise EpistemicError("decision_record.mechanism_family is required")
        if act not in VALID_DECISION_ACTIONS:
            raise EpistemicError(f"decision_record.action must be one of {sorted(VALID_DECISION_ACTIONS)}")
        if kind not in VALID_LIMITING_ASSUMPTION_KINDS:
            raise EpistemicError(
                f"decision_record.limiting_assumption_kind must be one of {sorted(VALID_LIMITING_ASSUMPTION_KINDS)}"
            )
        if not trig:
            raise EpistemicError("decision_record.reopen_trigger is required")
        if (act == "retire_family" or rules_out) and kind != "explicit_bound":
            raise EpistemicError(
                f"Only limiting_assumption_kind='explicit_bound' justifies ruling out search family {fam!r}; "
                f"got {kind!r} — use action='pivot' with a reopen_trigger instead."
            )

        state = self._load(slug)
        rec = {
            "decision_id": str(uuid.uuid4()),
            "mechanism_family": fam,
            "action": act,
            "best_plausible_gain": float(best_plausible_gain),
            "limiting_assumption_kind": kind,
            "limiting_assumption_detail": limiting_assumption_detail.strip(),
            "reopen_trigger": trig,
            "rules_out_family": rules_out,
            "recorded_at": _utc_now(),
        }
        state.setdefault("decision_records", []).append(rec)
        self._emit_event(
            state,
            "decision_record_logged",
            actor_role="coordinator",
            mechanism_family=fam,
            payload=rec,
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir("decision", {"slug": slug, "decision_record": rec})
        return rec

    def classify_incident(
        self,
        slug: str,
        *,
        summary: str,
        kind: str = "unspecified",
        deterministic: bool = False,
        recovered_cleanly: bool = False,
        rule_already_in_skill: bool = False,
        repeatable: bool = True,
        bucket: str | None = None,
    ) -> dict[str, Any]:
        """Classify a run incident into {skill_edit, environment_guard, regression_case, no_op}."""
        clean_summary = summary.strip()
        if not clean_summary:
            raise EpistemicError("incident.summary is required")
        low = clean_summary.lower()
        guard_signal = any(
            tok in low
            for tok in (
                "stale poll",
                "poll older than launch",
                "intact archive",
                "ssh drop",
                "orphaned worker",
                "zombie worker",
            )
        )

        def _infer_guard() -> str:
            if kind == "stale_poll_replacement" or "poll" in low:
                return "poll_freshness_guard"
            if kind in {"intact_archive_restart", "ssh_drop_archive_loss"} or "archive" in low or "ssh" in low:
                return "intact_archive_recovery_guard"
            return "runtime_invariant_guard"

        if bucket is not None:
            if bucket not in VALID_INCIDENT_BUCKETS:
                raise EpistemicError(f"Invalid incident bucket {bucket!r}")
            chosen = bucket
            guard_id = _infer_guard() if chosen == "environment_guard" else None
            shrink = chosen == "environment_guard"
            rationale = f"Explicitly classified as {chosen}."
        elif kind in _ENV_GUARD_INCIDENT_KINDS or deterministic or guard_signal:
            chosen = "environment_guard"
            guard_id = _infer_guard()
            shrink = True
            rationale = (
                f"Deterministic runtime invariant ({guard_id}); graduate to code guard and remove redundant Skill prose."
            )
        elif recovered_cleanly and not repeatable:
            chosen = "no_op"
            guard_id = None
            shrink = False
            rationale = "Transient blip recovered cleanly with zero downstream impact; do not bloat Skill or tests."
        elif rule_already_in_skill:
            chosen = "regression_case"
            guard_id = None
            shrink = False
            rationale = "Rule is already stated in SKILL.md; lock this incident in as a paired-contrast regression case."
        else:
            chosen = "skill_edit"
            guard_id = None
            shrink = False
            rationale = "Repeatable judgment failure not covered by a deterministic wrapper invariant; propose a targeted Skill edit."

        state = self._load(slug)
        rec = {
            "incident_id": str(uuid.uuid4()),
            "bucket": chosen,
            "summary": clean_summary,
            "kind": kind,
            "deterministic": bool(deterministic),
            "recommended_guard_id": guard_id,
            "shrink_skill_prose": shrink,
            "rationale": rationale,
            "recorded_at": _utc_now(),
        }
        state.setdefault("incident_log", []).append(rec)
        self._emit_event(
            state,
            "incident_classified",
            actor_role="incident_classifier",
            payload=rec,
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        self._mirror_to_elixir("classify-incident", {"slug": slug, "incident": rec})
        return rec

    def record_curiosity_probe(self, slug: str, probe_outcome: dict[str, Any]) -> dict[str, Any]:
        """Persist a dead-end curiosity probe outcome and emit telemetry."""
        state = self._load(slug)
        entry = dict(probe_outcome)
        entry.setdefault("recorded_at", _utc_now())
        state.setdefault("curiosity_probes", []).append(entry)
        self._emit_event(
            state,
            "curiosity_probe_triggered",
            actor_role="basin_exit_engine",
            mechanism_family=entry.get("mechanism_family"),
            payload=entry,
        )
        state["updated_at"] = _utc_now()
        self._save(state)
        return entry

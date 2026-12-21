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
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


class EpistemicError(ValueError):
    """Raised when an epistemic invariant or contract boundary is violated."""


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
        entry = {
            "role": role,
            "sha256": sha256,
            "item_count": int(item_count),
            "independent_units": int(independent_units),
            "leakage_checked": bool(leakage_checked),
            "registered_at": _utc_now(),
        }
        state["splits"][split_name] = entry
        state["updated_at"] = _utc_now()
        self._emit_event(state, "split_registered", payload={"split": split_name, **entry})
        self._save(state)
        return entry

    def record_split_access(
        self,
        slug: str,
        split_name: str,
        *,
        accessor_id: str,
        purpose: str,
        item_level_feedback_exposed: bool = False,
    ) -> dict[str, Any]:
        """Log split access and auto-retire confirmatory splits on adaptive exposure."""
        if purpose not in {"search", "selection", "diagnostic", "autopsy", "confirmatory_eval"}:
            raise EpistemicError(f"Invalid split access purpose: {purpose!r}")
        state = self._load(slug)
        if split_name not in state["splits"]:
            raise EpistemicError(f"Unknown split {split_name!r} in campaign {slug}")
        split = state["splits"][split_name]
        if purpose == "confirmatory_eval" and split_name in state["retired_splits"]:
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
            if split_name not in state["retired_splits"]:
                state["retired_splits"].append(split_name)
                retired_now = True
                self._emit_event(
                    state,
                    "split_retired",
                    actor_role="firewall",
                    payload={"split": split_name, "reason": f"adaptive_exposure:{purpose}", "accessor_id": accessor_id},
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
    ) -> dict[str, Any]:
        if joint_status not in {"cleared", "broken", "uncertain"}:
            raise EpistemicError(f"Invalid joint_status: {joint_status!r}")
        state = self._load(slug)
        if claim_id not in state["claims"]:
            raise EpistemicError(f"Unknown claim_id {claim_id!r}")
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

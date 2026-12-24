"""Continuous Micro-RSI Autopilot Engine (`techtree.micro_rsi.v1`).

Watches a deployed agent harness for three bounded triggers:
  1. `cloak_failure_cluster`: >= `min_failure_cluster_size` production traces from
     Regents Cloak (`nemo-relay/1`).
  2. `frontier_model_release`: a new frontier model drops and opens uplift headroom.
  3. `scheduled_self_play_refresh`: existing environment pack saturated >= 85%.

Executes a single budget-capped closed loop chaining:
  Engine 2 (Privacy-Preserving Trace Refinery)
    -> Engine 3 (4-Layer Harness Co-Optimizer + P2 eval_rigor + Protected-Rule Lock)
    -> Engine 1 (4-Stage Adversarial Red-Team Fortress + Epistemic SplitFirewall)
    -> Anomaly-Jump Forensics & Digest-Verified PR/Adoption Proposal Package (NEVER silently
       mutates live production without passing every safety & statistical gate!).
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from epistemic.backend import EpistemicBackend, EpistemicContract  # type: ignore[import-not-found]
from harness_uplift import (  # type: ignore[import-not-found]
    HarnessBundle,
    HarnessCase,
    HarnessUpliftEngine,
    sample_harness_problem,
)
from harness_uplift.spec import assert_no_forbidden_keys  # type: ignore[import-not-found]
from refinery import (  # type: ignore[import-not-found]
    ProductionTrace,
    refine_traces_to_bundle,
    sample_production_traces,
)

SCHEMA_VERSION = "techtree.micro_rsi.v1"
VALID_TRIGGERS = frozenset(
    {"cloak_failure_cluster", "frontier_model_release", "scheduled_self_play_refresh"}
)


class MicroRSIError(ValueError):
    """Raised when a Micro-RSI safety, budget, or contract invariant is violated."""


@dataclass(frozen=True)
class MicroRSIContract:
    """Frozen safety and spend constitution governing autonomous Micro-RSI cycles."""

    deployment_id: str
    domain: str
    max_cycles: int = 3
    max_usd_per_cycle: float = 5.0
    total_usd_cap: float = 15.0
    min_failure_cluster_size: int = 2
    require_zero_regressions: bool = True
    require_protected_rules: bool = True
    anomaly_jump_threshold: float = 0.99  # Flag suspicious instant 0->1 jumps unless red-team re-verified
    auto_deploy: bool = False  # Always emit digest-verified proposal package; never mutate prod silently
    study_mode: bool = False  # When True, refuses sample_harness_problem fallback and enforces strict split freeze
    allow_sample_fallback: bool = False  # Explicit opt-in only for offline demos; forbidden in study_mode

    def validate(self) -> None:
        if not self.deployment_id or not self.deployment_id.replace("-", "").replace("_", "").isalnum():
            raise MicroRSIError(f"Invalid deployment_id: {self.deployment_id!r}")
        if self.max_cycles < 1:
            raise MicroRSIError("max_cycles must be >= 1")
        if self.max_usd_per_cycle < 0 or self.total_usd_cap < 0:
            raise MicroRSIError("USD caps must be non-negative")
        if self.auto_deploy:
            raise MicroRSIError("Safety invariant: auto_deploy must remain False; emit digest-verified PR proposal.")
        if self.study_mode and self.allow_sample_fallback:
            raise MicroRSIError("Managed study_mode forbids allow_sample_fallback=True (R19).")
        assert_no_forbidden_keys(asdict(self), "micro_rsi_contract")


@dataclass(frozen=True)
class DriftSignal:
    """Trigger event delivered to the Continuous Micro-RSI Autopilot."""

    trigger_kind: str
    cycle_index: int
    summary: str
    new_model_id: str | None = None
    saturation_rate: float | None = None
    traces: tuple[ProductionTrace, ...] = ()
    org_terms: tuple[str, ...] = ()
    estimated_cycle_usd: float = 0.0

    def validate(self) -> None:
        if self.trigger_kind not in VALID_TRIGGERS:
            raise MicroRSIError(f"Invalid trigger_kind {self.trigger_kind!r}; expected {sorted(VALID_TRIGGERS)}")
        if self.cycle_index < 1:
            raise MicroRSIError("cycle_index must be >= 1")
        if self.estimated_cycle_usd < 0:
            raise MicroRSIError("estimated_cycle_usd must be non-negative")


def _sha256_tree(root: Path) -> str:
    h = hashlib.sha256()
    if not root.is_dir():
        return h.hexdigest()
    for p in sorted(x for x in root.rglob("*") if x.is_file()):
        rel = p.relative_to(root).as_posix().encode("utf-8")
        data = p.read_bytes()
        h.update(rel + b"\0" + str(len(data)).encode("ascii") + b"\0" + data + b"\n")
    return h.hexdigest()


class MicroRSIAutopilot:
    """Bounded continuous self-improvement orchestrator with private spend ledger & digest-verified proposals."""

    def __init__(self, contract: MicroRSIContract, work_dir: str | Path) -> None:
        contract.validate()
        self.contract = contract
        self.work_dir = Path(work_dir).resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._internal_spend_file = self.work_dir / "_internal_spend_ledger.json"
        self._lineage_file = self.work_dir / "_selected_parent_lineage.json"
        self.cumulative_usd = 0.0
        self.completed_cycles = 0
        self.current_parent_bundle: HarnessBundle | None = None
        self.selected_parent_digest: str | None = None

        # Restore durable spend & selected parent digest across process restarts
        if self._internal_spend_file.is_file():
            prior_ledger = json.loads(self._internal_spend_file.read_text(encoding="utf-8"))
            if isinstance(prior_ledger, list) and prior_ledger:
                self.cumulative_usd = float(prior_ledger[-1].get("cumulative_usd", 0.0))
                self.completed_cycles = len(prior_ledger)
        if self._lineage_file.is_file():
            lineage = json.loads(self._lineage_file.read_text(encoding="utf-8"))
            self.selected_parent_digest = lineage.get("selected_parent_digest")

        self.epistemic = EpistemicBackend(self.work_dir / "epistemic_store")
        slug = f"mrsi_{contract.deployment_id}"
        ep_contract = EpistemicContract(
            slug=slug,
            track="techtree_meta",
            goal=f"Continuous Micro-RSI for deployment {contract.deployment_id}",
            primary_metric="blind_final_pass_rate",
            direction="maximize",
            promotion_bar=0.05,
            shared_controls={"evaluator": "micro_rsi.refinery+harness_4layer+p2_stats"},
            cu_budget=0.0,
        )
        if not (self.work_dir / "epistemic_store" / "campaigns" / f"{slug}.json").is_file():
            self.epistemic.freeze_contract(ep_contract)

    def _record_internal_spend(self, cycle_index: int, usd: float, status: str) -> None:
        self.cumulative_usd += usd
        ledger = []
        if self._internal_spend_file.is_file():
            ledger = json.loads(self._internal_spend_file.read_text(encoding="utf-8"))
        ledger.append(
            {
                "cycle_index": cycle_index,
                "usd": round(usd, 6),
                "cumulative_usd": round(self.cumulative_usd, 6),
                "status": status,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        self._internal_spend_file.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

    def should_trigger(self, signal: DriftSignal) -> tuple[bool, str]:
        signal.validate()
        if self.completed_cycles >= self.contract.max_cycles:
            return False, "max_cycles_reached"
        if signal.estimated_cycle_usd > self.contract.max_usd_per_cycle:
            return False, "cycle_budget_cap_exceeded"
        if self.cumulative_usd + signal.estimated_cycle_usd > self.contract.total_usd_cap:
            return False, "total_budget_cap_exceeded"
        if signal.trigger_kind == "cloak_failure_cluster":
            if len(signal.traces) < self.contract.min_failure_cluster_size:
                return False, "below_min_failure_cluster_size"
            return True, "cloak_cluster_threshold_met"
        if signal.trigger_kind == "frontier_model_release":
            if not signal.new_model_id:
                return False, "missing_new_model_id"
            return True, f"new_model_recalibration:{signal.new_model_id}"
        if signal.trigger_kind == "scheduled_self_play_refresh":
            if (signal.saturation_rate or 0.0) < 0.85:
                return False, "environment_not_yet_saturated"
            return True, "saturation_refresh_triggered"
        return False, "no_trigger"

    def run_cycle(
        self,
        signal: DriftSignal,
        *,
        harness_problem: tuple[HarnessBundle, list[HarnessCase], list[HarnessCase], list[HarnessCase], Any] | None = None,
        allow_sample_fallback: bool | None = None,
        skill_only: bool = False,
    ) -> dict[str, Any]:
        """Run one bounded Micro-RSI cycle and emit a COGS-free digest-verified proposal receipt."""
        go, reason = self.should_trigger(signal)
        cycle_dir = self.work_dir / f"cycle_{signal.cycle_index:03d}"
        cycle_dir.mkdir(parents=True, exist_ok=True)

        if not go:
            status = (
                "budget_cap_reached"
                if "budget" in reason or "max_cycles" in reason
                else "no_trigger"
            )
            receipt = {
                "schema": SCHEMA_VERSION,
                "deployment_id": self.contract.deployment_id,
                "cycle_index": signal.cycle_index,
                "trigger_kind": signal.trigger_kind,
                "status": status,
                "reason": reason,
                "proposal_ready": False,
                "auto_deployed": False,
            }
            assert_no_forbidden_keys(receipt, "micro_rsi_noop_receipt")
            (cycle_dir / "proposal_receipt.json").write_text(
                json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            return receipt

        # Validate problem presence BEFORE any Refinery disk work or scoring (R19)
        if harness_problem is None and (self.contract.study_mode or allow_sample_fallback is False):
            raise MicroRSIError(
                "Managed study requires an explicit harness_problem; sample_harness_problem fallback is forbidden (R19)."
            )

        # Step 1: Engine 2 Privacy-Preserving Trace Refinery (when traces are present)
        refinery_summary: dict[str, Any] | None = None
        if signal.traces:
            ref_manifest = refine_traces_to_bundle(
                list(signal.traces),
                cycle_dir / "refinery_private",
                mode="private_diffusion",
                org_terms=signal.org_terms,
            )
            refinery_summary = {
                "tasks_certified": ref_manifest["tasks_certified"],
                "tasks_quarantined": ref_manifest["tasks_quarantined"],
                "zero_leak_verified": ref_manifest["privacy_audit"]["zero_leak_verified"],
                "red_team_hacks_found": ref_manifest["red_team_hacks_found"],
                "harbor_tree_sha256": ref_manifest["harbor_tree_sha256"],
            }

        # Step 2: Resolve explicit problem or explicit demo fallback
        used_sample_fallback = False
        if harness_problem is None:
            original, working, selection, final, evaluator = sample_harness_problem()
            used_sample_fallback = True
        else:
            original, working, selection, final, evaluator = harness_problem

        parent = self.current_parent_bundle if self.current_parent_bundle is not None else original
        if self.selected_parent_digest is not None and parent.digest() != self.selected_parent_digest:
            raise MicroRSIError(
                f"Stale parent bundle rejected: expected selected parent digest {self.selected_parent_digest}, "
                f"got {parent.digest()}."
            )

        # Freeze working, selection, and confirmatory splits BEFORE proposal/selection/scoring!
        slug = f"mrsi_{self.contract.deployment_id}"
        split_prefix = f"cycle_{signal.cycle_index:03d}"
        work_sha = hashlib.sha256(
            json.dumps([c.to_dict() for c in working], sort_keys=True).encode("utf-8")
        ).hexdigest()
        sel_sha = hashlib.sha256(
            json.dumps([c.to_dict() for c in selection], sort_keys=True).encode("utf-8")
        ).hexdigest()
        final_sha = hashlib.sha256(
            json.dumps([c.to_dict() for c in final], sort_keys=True).encode("utf-8")
        ).hexdigest()
        self.epistemic.register_split(
            slug, f"{split_prefix}_working", role="working", sha256=work_sha,
            item_count=len(working), independent_units=len(working),
        )
        self.epistemic.register_split(
            slug, f"{split_prefix}_selection", role="selection", sha256=sel_sha,
            item_count=len(selection), independent_units=len(selection),
        )
        self.epistemic.register_split(
            slug, f"{split_prefix}_final", role="confirmatory", sha256=final_sha,
            item_count=len(final), independent_units=len(final),
        )

        # Step 3a: Proposal and selection NEVER receive `final` cases
        engine = HarnessUpliftEngine(evaluator)
        selection_res = engine.propose_and_select(
            parent,
            working,
            selection,
            policy={"skill_only": skill_only},
        )
        selected_bundle = selection_res["selected_bundle"]

        # Step 3b: Record confirmatory access BEFORE evaluating `final` (blocks retired splits, R20)
        self.epistemic.record_split_access(
            slug,
            f"{split_prefix}_final",
            accessor_id=f"proving_evaluator:{split_prefix}",
            purpose="confirmatory_eval",
            item_level_feedback_exposed=False,
        )
        harness_report = engine.evaluate_frozen_panel(
            parent,
            selected_bundle,
            final,
            cycle_dir / "harness_run",
            selection_result=selection_res,
            enforce_skill_only=skill_only,
        )

        # Carry forward actual selected parent release
        self.current_parent_bundle = selected_bundle
        self.selected_parent_digest = selected_bundle.digest()
        self._lineage_file.write_text(
            json.dumps(
                {
                    "selected_parent_digest": self.selected_parent_digest,
                    "selected_version": selected_bundle.version_tag,
                    "cycle_index": signal.cycle_index,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

        # Step 4: Gate decision (never auto-deploy; hold if regressions or insufficient evidence)
        fe = harness_report["final_evaluation"]
        delta = float(fe["candidate_pass_rate"]) - float(fe["original_pass_rate"])
        regressions = int(fe["regressed_cases"])
        verdict = harness_report["verdict"]
        anomaly_flagged = delta > self.contract.anomaly_jump_threshold and refinery_summary is None

        if verdict == "certified_uplift" and regressions == 0 and not anomaly_flagged:
            status = "proposal_ready_for_pr"
            proposal_ready = True
        elif anomaly_flagged:
            status = "held_anomaly_forensics"
            proposal_ready = False
        else:
            status = "held_insufficient_evidence"
            proposal_ready = False

        pkg_dir = cycle_dir / "harness_run" / "adoption_package"
        pkg_sha = _sha256_tree(pkg_dir)

        self.completed_cycles += 1
        self._record_internal_spend(signal.cycle_index, signal.estimated_cycle_usd, status)

        proposal_receipt = {
            "schema": SCHEMA_VERSION,
            "deployment_id": self.contract.deployment_id,
            "domain": self.contract.domain,
            "cycle_index": signal.cycle_index,
            "trigger_kind": signal.trigger_kind,
            "trigger_reason": reason,
            "status": status,
            "proposal_ready": proposal_ready,
            "auto_deployed": False,
            "used_sample_fallback": used_sample_fallback,
            "cryptographically_signed": False,
            "parent_digest": parent.digest(),
            "selected_harness_version": harness_report["selected_version"],
            "selected_digest": selected_bundle.digest(),
            "harness_verdict": verdict,
            "original_pass_rate": fe["original_pass_rate"],
            "candidate_pass_rate": fe["candidate_pass_rate"],
            "exact_mcnemar_p": fe["exact_mcnemar"]["p_value"],
            "regressed_cases": regressions,
            "frozen_final_sha256": harness_report["frozen_final_sha256"],
            "adoption_package_sha256": pkg_sha,
            "refinery": refinery_summary,
            "layers_delivered": harness_report["layers_delivered"],
        }
        # Deterministic integrity digest over customer-safe proposal receipt (not a cryptographic signature)
        proposal_receipt["proposal_sha256"] = hashlib.sha256(
            json.dumps(proposal_receipt, sort_keys=True).encode("utf-8")
        ).hexdigest()

        assert_no_forbidden_keys(proposal_receipt, "micro_rsi_proposal_receipt")
        (cycle_dir / "proposal_receipt.json").write_text(
            json.dumps(proposal_receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return proposal_receipt

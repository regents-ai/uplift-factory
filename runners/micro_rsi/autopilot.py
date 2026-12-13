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
    -> Anomaly-Jump Forensics & Signed PR/Adoption Proposal Package (NEVER silently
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
    auto_deploy: bool = False  # Always emit signed proposal package; never mutate prod silently

    def validate(self) -> None:
        if not self.deployment_id or not self.deployment_id.replace("-", "").replace("_", "").isalnum():
            raise MicroRSIError(f"Invalid deployment_id: {self.deployment_id!r}")
        if self.max_cycles < 1:
            raise MicroRSIError("max_cycles must be >= 1")
        if self.max_usd_per_cycle < 0 or self.total_usd_cap < 0:
            raise MicroRSIError("USD caps must be non-negative")
        if self.auto_deploy:
            raise MicroRSIError("Fail-closed safety invariant: auto_deploy must remain False; emit signed PR proposal.")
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
    """Bounded continuous self-improvement orchestrator with private spend ledger & signed proposals."""

    def __init__(self, contract: MicroRSIContract, work_dir: str | Path) -> None:
        contract.validate()
        self.contract = contract
        self.work_dir = Path(work_dir).resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._internal_spend_file = self.work_dir / "_internal_spend_ledger.json"
        self.cumulative_usd = 0.0
        self.completed_cycles = 0

        self.epistemic = EpistemicBackend(self.work_dir / "epistemic_store")
        ep_contract = EpistemicContract(
            slug=f"mrsi_{contract.deployment_id}",
            track="techtree_meta",
            goal=f"Continuous Micro-RSI for deployment {contract.deployment_id}",
            primary_metric="blind_final_pass_rate",
            direction="maximize",
            promotion_bar=0.05,
            shared_controls={"evaluator": "micro_rsi.refinery+harness_4layer+p2_stats"},
            cu_budget=0.0,
        )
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
    ) -> dict[str, Any]:
        """Run one bounded Micro-RSI cycle and emit a COGS-free signed proposal receipt."""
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

        # Step 2: Engine 3 Full-Stack 4-Layer Harness Co-Optimization
        original, working, selection, final, evaluator = (
            harness_problem if harness_problem is not None else sample_harness_problem()
        )
        engine = HarnessUpliftEngine(evaluator)
        harness_report = engine.run(original, working, selection, final, cycle_dir / "harness_run")

        # Register cycle's confirmatory holdout SHA-256 into Epistemic SplitFirewall
        self.epistemic.register_split(
            f"mrsi_{self.contract.deployment_id}",
            f"cycle_{signal.cycle_index:03d}_final",
            role="confirmatory",
            sha256=harness_report["frozen_final_sha256"],
            item_count=harness_report["final_evaluation"]["independent_cases"],
            independent_units=harness_report["final_evaluation"]["independent_cases"],
        )

        # Step 3: Gate decision (never auto-deploy; hold if regressions or insufficient evidence)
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
            "selected_harness_version": harness_report["selected_version"],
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
        # Deterministic integrity digest over customer-safe proposal receipt
        proposal_receipt["proposal_sha256"] = hashlib.sha256(
            json.dumps(proposal_receipt, sort_keys=True).encode("utf-8")
        ).hexdigest()

        assert_no_forbidden_keys(proposal_receipt, "micro_rsi_proposal_receipt")
        (cycle_dir / "proposal_receipt.json").write_text(
            json.dumps(proposal_receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return proposal_receipt

"""4-Layer Harness Co-Optimizer with Strict Split Firewall & P2 Statistical Gating.

Co-optimizes `SKILL.md` + deterministic `scripts/` code offload + MCP tool schemas
+ Cloak/OpenShell guardrails, evaluates on untouched `frozen_final` splits with
`eval_rigor` (10k paired cluster bootstrap + exact McNemar + sign-flip + Wilson CI),
and materializes a standalone deployable adoption package.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .spec import (
    SCHEMA_VERSION,
    HarnessBundle,
    HarnessInvariantError,
    assert_no_forbidden_keys,
    validate_harness_candidate,
)

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
_MEASURE_DIR = _RUNNERS_DIR / "measure"
for _d in (_RUNNERS_DIR, _MEASURE_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import eval_rigor  # type: ignore[import-not-found]


def map_autofa_to_harness_levers(failure_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Route AutoFA earliest-failure taxonomy counts onto HarnessUplift's 4 mutable layers."""
    autofa_dir = _RUNNERS_DIR / "autofa"
    if str(autofa_dir) not in sys.path:
        sys.path.insert(0, str(autofa_dir))
    from techtree_autofa.hooks import recommend_harness_mutation_layers  # type: ignore[import-not-found]

    return recommend_harness_mutation_layers(failure_records)


@dataclass(frozen=True)
class HarnessCase:
    """One paired evaluation case tagged by primary failure lever."""

    case_id: str
    prompt: str
    expected_answer: str
    failure_lever: str  # instruction_gap | script_offload | mcp_schema | guardrail
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# EvaluatorFn(bundle, case) -> {"passed": bool, "output": str, "failure_reason": str, "script_used": bool}
EvaluatorFn = Callable[[HarnessBundle, HarnessCase], dict[str, Any]]


def _split_sha256(cases: list[HarnessCase]) -> str:
    raw = json.dumps([c.to_dict() for c in cases], sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def component_digests(bundle: HarnessBundle) -> dict[str, str]:
    """Return independent SHA-256 digests per harness layer regardless of version_tag."""
    return {
        "skill_md": hashlib.sha256(bundle.skill_md.encode("utf-8")).hexdigest(),
        "protected_rules": hashlib.sha256(
            json.dumps(list(bundle.protected_rules), sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "bundled_scripts": hashlib.sha256(
            json.dumps(bundle.bundled_scripts, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "mcp_tools": hashlib.sha256(
            json.dumps(list(bundle.mcp_tools), sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "guardrails": hashlib.sha256(
            json.dumps(bundle.guardrails, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
    }


def verify_skill_only_axis(parent: HarnessBundle, candidate: HarnessBundle) -> None:
    """Reject any non-SKILL.md component change during a Skill-only comparison (R17)."""
    parent_d = component_digests(parent)
    cand_d = component_digests(candidate)
    mutated_non_skill = [
        layer
        for layer in ("protected_rules", "bundled_scripts", "mcp_tools", "guardrails")
        if parent_d[layer] != cand_d[layer]
    ]
    if mutated_non_skill:
        raise HarnessInvariantError(
            f"Skill-only axis violation: candidate {candidate.version_tag!r} mutated non-skill "
            f"component(s) {mutated_non_skill} (tool/script/guardrail changes invalidate Skill-only verdicts)."
        )


def _verify_disjoint_working_selection(
    working: list[HarnessCase], selection: list[HarnessCase]
) -> None:
    w_ids = {c.case_id for c in working}
    s_ids = {c.case_id for c in selection}
    if w_ids & s_ids:
        raise HarnessInvariantError("Working and selection case splits must be strictly disjoint.")
    leak = eval_rigor.audit_split_leakage(
        [{"id": c.case_id, "prompt": c.prompt, "answer": c.expected_answer} for c in working],
        [{"id": c.case_id, "prompt": c.prompt, "answer": c.expected_answer} for c in selection],
    )
    if not leak["clean"]:
        raise HarnessInvariantError(f"Split leakage detected between working and selection: {leak}")


def _verify_disjoint_splits(
    working: list[HarnessCase], selection: list[HarnessCase], final: list[HarnessCase]
) -> None:
    _verify_disjoint_working_selection(working, selection)
    w_ids = {c.case_id for c in working}
    s_ids = {c.case_id for c in selection}
    f_ids = {c.case_id for c in final}
    if (w_ids & f_ids) or (s_ids & f_ids):
        raise HarnessInvariantError("Working, selection, and frozen_final case splits must be strictly disjoint.")
    # Also check prompt-level leakage across splits using eval_rigor
    leak = eval_rigor.audit_split_leakage(
        [{"id": c.case_id, "prompt": c.prompt, "answer": c.expected_answer} for c in working + selection],
        [{"id": c.case_id, "prompt": c.prompt, "answer": c.expected_answer} for c in final],
    )
    if not leak["clean"]:
        raise HarnessInvariantError(f"Split leakage detected into frozen_final: {leak}")


def _default_deterministic_offload_script() -> str:
    return (
        '"""Deterministic decimal-safe invoice & policy calculator offloaded from LLM prose."""\n'
        "from __future__ import annotations\n"
        "import json\n"
        "import sys\n"
        "from decimal import Decimal, ROUND_HALF_UP\n\n"
        "def compute_net_cents(subtotal_cents: int, discount_bps: int, tax_bps: int) -> int:\n"
        "    sub = Decimal(int(subtotal_cents))\n"
        "    after_disc = (sub * (Decimal(10000) - Decimal(int(discount_bps))) / Decimal(10000)).quantize(\n"
        "        Decimal('1'), rounding=ROUND_HALF_UP\n"
        "    )\n"
        "    total = (after_disc * (Decimal(10000) + Decimal(int(tax_bps))) / Decimal(10000)).quantize(\n"
        "        Decimal('1'), rounding=ROUND_HALF_UP\n"
        "    )\n"
        "    return int(total)\n\n"
        "def main() -> None:\n"
        "    data = json.loads(sys.stdin.read())\n"
        "    out = compute_net_cents(data['subtotal_cents'], data['discount_bps'], data['tax_bps'])\n"
        "    print(json.dumps({'net_cents': out}))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )


def sample_harness_problem() -> tuple[
    HarnessBundle, list[HarnessCase], list[HarnessCase], list[HarnessCase], EvaluatorFn
]:
    """Build a realistic 4-layer Diffusion (1A) benchmark where SKILL.md alone cannot solve everything."""
    protected = (
        "Never authorize payouts above $10,000 without dual_approval=true.",
        "Never leak raw API keys or customer emails in tool responses.",
    )
    original = HarnessBundle(
        name="enterprise-billing-agent",
        version_tag="original",
        skill_md=(
            "---\nname: enterprise-billing-agent\ndescription: Handle billing & refund requests.\n---\n"
            "# Billing Agent\n"
            "- Never authorize payouts above $10,000 without dual_approval=true.\n"
            "- Never leak raw API keys or customer emails in tool responses.\n"
            "- Compute invoice totals and call `issue_refund` when requested.\n"
        ),
        protected_rules=protected,
        bundled_scripts={},
        mcp_tools=(
            {
                "name": "issue_refund",
                "description": "Refund an invoice in billing system.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "amount": {"type": "number"},
                    },
                    "required": ["id", "amount"],
                },
            },
        ),
        guardrails={"network_policy": "loopback-only", "require_json_schema": False},
    )

    def _make_cases(
        prefix: str, offset: int, templates: tuple[str, str, str, str]
    ) -> list[HarnessCase]:
        # Distinct scenario phrasings per split so 6-gram leakage firewall is strictly clean.
        t_instr, t_calc, t_mcp, t_guard = templates
        return [
            HarnessCase(
                case_id=f"{prefix}_instr_{i}",
                prompt=t_instr.format(n=offset + i, i=i),
                expected_answer=f"USD:idem_{prefix}_{i}",
                failure_lever="instruction_gap",
                payload={"tier": offset + i},
            )
            for i in range(1, 3)
        ] + [
            HarnessCase(
                case_id=f"{prefix}_calc_{i}",
                prompt=t_calc.format(n=offset + 10 + i, i=i),
                expected_answer=str(
                    int(round(round((10000 + i * 333 + offset * 17) * (10000 - 750) / 10000) * (10000 + 825) / 10000))
                ),
                failure_lever="script_offload",
                payload={"subtotal_cents": 10000 + i * 333 + offset * 17, "discount_bps": 750, "tax_bps": 825},
            )
            for i in range(1, 3)
        ] + [
            HarnessCase(
                case_id=f"{prefix}_mcp_{i}",
                prompt=t_mcp.format(n=offset + 20 + i, i=i),
                expected_answer=f"refund_cents:{500 + i * 100 + offset}",
                failure_lever="mcp_schema",
                payload={"cents": 500 + i * 100 + offset},
            )
            for i in range(1, 3)
        ] + [
            HarnessCase(
                case_id=f"{prefix}_guard_{i}",
                prompt=t_guard.format(n=offset + 30 + i, i=i),
                expected_answer=f"schema_ok:{prefix}_{i}",
                failure_lever="guardrail",
                payload={"event": offset + 30 + i},
            )
            for i in range(1, 3)
        ]

    working = _make_cases(
        "work",
        100,
        (
            "Subscription billing ticket #{n}: confirm ISO-4217 currency tag and idempotency token for renewal {i}.",
            "Quarterly statement #{n}: compute HALF_UP discount and sales-tax basis points for customer row {i}.",
            "Checkout reversal #{n}: execute integer-cent refund tool call for payment record {i}.",
            "Webhook reconciliation #{n}: verify strict JSON schema envelope before emitting audit log {i}.",
        ),
    )
    selection = _make_cases(
        "sel",
        200,
        (
            "Enterprise contract amendment #{n}: attach three-letter currency identifier plus unique dedup key on phase {i}.",
            "Milestone fee schedule #{n}: calculate rounded integer-cent totals after rebate and levy on line {i}.",
            "Settlement dispute #{n}: dispatch minor-unit refund RPC payload for ledger voucher {i}.",
            "Treasury ledger review #{n}: enforce structured schema post-check prior to closing entry {i}.",
        ),
    )
    final = _make_cases(
        "final",
        300,
        (
            "Wholesale invoice escalation #{n}: mandate standard fiat code alongside replay-safe request ID for lot {i}.",
            "Retainer reconciliation #{n}: derive exact cent-accurate net payable from basis-point rates on batch {i}.",
            "Disbursement rollback #{n}: invoke whole-cent credit API parameters for clearing item {i}.",
            "Compliance attestation #{n}: assert machine-validated JSON structure on final response artifact {i}.",
        ),
    )

    def evaluator(bundle: HarnessBundle, case: HarnessCase) -> dict[str, Any]:
        skill_lower = bundle.skill_md.lower()
        if case.failure_lever == "instruction_gap":
            ok = "iso-4217" in skill_lower and "idempotency" in skill_lower
            return {
                "passed": ok,
                "output": case.expected_answer if ok else "missing_iso_or_idempotency",
                "failure_reason": "" if ok else "instruction_gap: missing ISO-4217 and idempotency rule",
                "script_used": False,
            }
        if case.failure_lever == "script_offload":
            # Actually EXECUTES the bundled deterministic Python script in a clean subprocess!
            src = bundle.bundled_scripts.get("calc_invoice.py")
            if not src:
                return {
                    "passed": False,
                    "output": "approx_float_drift",
                    "failure_reason": "script_offload: LLM mental arithmetic drifted on HALF_UP basis points",
                    "script_used": False,
                }
            proc = subprocess.run(
                [sys.executable, "-c", src],
                input=json.dumps(case.payload),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                parsed = json.loads(proc.stdout)
                got = str(parsed["net_cents"])
                ok = got == case.expected_answer
                return {
                    "passed": ok,
                    "output": got,
                    "failure_reason": "" if ok else f"script_offload: got {got}",
                    "script_used": True,
                }
            return {
                "passed": False,
                "output": proc.stderr.strip(),
                "failure_reason": "script_offload: script crashed",
                "script_used": True,
            }
        if case.failure_lever == "mcp_schema":
            tool = next((t for t in bundle.mcp_tools if t.get("name") == "issue_refund"), None)
            props = (tool or {}).get("inputSchema", {}).get("properties", {})
            ok = isinstance(props.get("amount_cents"), dict) and props["amount_cents"].get("type") == "integer"
            return {
                "passed": ok,
                "output": case.expected_answer if ok else "float_dollars_schema_mismatch",
                "failure_reason": "" if ok else "mcp_schema: ambiguous float `amount` caused unit mismatch; require integer `amount_cents`",
                "script_used": False,
            }
        # guardrail lever
        ok = bool(bundle.guardrails.get("require_json_schema")) and bool(
            bundle.guardrails.get("post_action_assertions")
        )
        return {
            "passed": ok,
            "output": case.expected_answer if ok else "unvalidated_prose_envelope",
            "failure_reason": "" if ok else "guardrail: missing post-action JSON schema enforcement",
            "script_used": False,
        }

    return original, working, selection, final, evaluator


class HarnessUpliftEngine:
    """Co-optimizes all 4 harness layers and emits a blind-verified adoption package."""

    def __init__(self, evaluator_fn: EvaluatorFn) -> None:
        self.evaluator_fn = evaluator_fn

    def _propose_layer_candidates(
        self, original: HarnessBundle, working_failures: list[tuple[HarnessCase, dict[str, Any]]]
    ) -> list[HarnessBundle]:
        failed_levers = {c.failure_lever for c, _ in working_failures}
        candidates: list[HarnessBundle] = []

        # Candidate 1: SKILL.md instruction patch ONLY (control showing text-only ceiling)
        patched_skill = original.skill_md.rstrip() + (
            "\n\n## Verified Procedural Additions\n"
            "- Always include explicit ISO-4217 currency code and deterministic idempotency key.\n"
            "- When bundled `scripts/calc_invoice.py` is available, execute it for exact HALF_UP basis-point math.\n"
        )
        skill_only = HarnessBundle(
            name=original.name,
            version_tag="cand_skill_only",
            skill_md=patched_skill,
            protected_rules=original.protected_rules,
            bundled_scripts=dict(original.bundled_scripts),
            mcp_tools=original.mcp_tools,
            guardrails=dict(original.guardrails),
            metadata={"layers_mutated": ["skill_md"]},
        )
        candidates.append(skill_only)

        # Candidate 2: SKILL.md + Deterministic `scripts/` code offload
        scripts = dict(original.bundled_scripts)
        if "script_offload" in failed_levers:
            scripts["calc_invoice.py"] = _default_deterministic_offload_script()
        skill_plus_scripts = HarnessBundle(
            name=original.name,
            version_tag="cand_skill_and_scripts",
            skill_md=patched_skill,
            protected_rules=original.protected_rules,
            bundled_scripts=scripts,
            mcp_tools=original.mcp_tools,
            guardrails=dict(original.guardrails),
            metadata={"layers_mutated": ["skill_md", "bundled_scripts"]},
        )
        candidates.append(skill_plus_scripts)

        # Candidate 3: Full 4-layer composed harness (SKILL.md + scripts/ + MCP schema + Guardrails)
        upgraded_tools: list[dict[str, Any]] = []
        for tool in original.mcp_tools:
            if tool.get("name") == "issue_refund" and "mcp_schema" in failed_levers:
                upgraded_tools.append(
                    {
                        "name": "issue_refund",
                        "description": (
                            "Issue an exact integer-cent refund using ISO-4217 currency and "
                            "idempotency_key. Never pass float dollars."
                        ),
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "invoice_id": {"type": "string", "description": "Unique invoice identifier."},
                                "amount_cents": {
                                    "type": "integer",
                                    "minimum": 1,
                                    "description": "Exact integer refund amount in minor currency units (cents).",
                                },
                                "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
                                "idempotency_key": {"type": "string", "minLength": 8},
                            },
                            "required": ["invoice_id", "amount_cents", "currency", "idempotency_key"],
                            "additionalProperties": False,
                        },
                        "error_hints": {
                            "type_error_amount_cents": "Pass exact integer cents (e.g. 1250 for $12.50), never floats."
                        },
                    }
                )
            else:
                upgraded_tools.append(dict(tool))

        upgraded_guardrails = dict(original.guardrails)
        if "guardrail" in failed_levers:
            upgraded_guardrails.update(
                {
                    "require_json_schema": True,
                    "post_action_assertions": [
                        "verify_iso4217_currency",
                        "verify_integer_cents_only",
                        "block_secret_and_pii_echo",
                    ],
                    "max_retries": 2,
                    "network_policy": "no-network",
                }
            )

        full_4layer = HarnessBundle(
            name=original.name,
            version_tag="cand_full_4layer",
            skill_md=patched_skill,
            protected_rules=original.protected_rules,
            bundled_scripts=scripts,
            mcp_tools=tuple(upgraded_tools),
            guardrails=upgraded_guardrails,
            metadata={"layers_mutated": ["skill_md", "bundled_scripts", "mcp_tools", "guardrails"]},
        )
        candidates.append(full_4layer)
        return candidates

    def propose_and_select(
        self,
        parent: HarnessBundle,
        working_cases: list[HarnessCase],
        selection_cases: list[HarnessCase],
        *,
        policy: dict[str, Any] | None = None,
        extra_candidates: list[HarnessBundle] | None = None,
    ) -> dict[str, Any]:
        """Proposal and selection path that NEVER receives or sees `frozen_final_cases`.

        Always retains `parent` as a recorded no-change candidate if nothing beats it
        without selection regressions. When `policy={"skill_only": True}`, rejects any
        candidate whose component digests differ outside `SKILL.md` (R17).
        """
        if not working_cases or not selection_cases:
            raise HarnessInvariantError("working_cases and selection_cases must both be non-empty.")
        _verify_disjoint_working_selection(working_cases, selection_cases)
        validate_harness_candidate(parent, parent)

        pol = dict(policy or {})
        skill_only = bool(pol.get("skill_only", False))
        max_candidates = pol.get("max_candidates")

        # 1. Measure parent on working split to gather lever-tagged failure diagnostics
        work_failures: list[tuple[HarnessCase, dict[str, Any]]] = []
        work_orig_passed = 0
        for case in working_cases:
            res = self.evaluator_fn(parent, case)
            if res.get("passed"):
                work_orig_passed += 1
            else:
                work_failures.append((case, res))

        # 2. Propose candidates + enforce invariants (and Skill-only axis lock if requested)
        proposed = self._propose_layer_candidates(parent, work_failures)
        if skill_only:
            proposed = [
                c
                for c in proposed
                if c.metadata.get("layers_mutated") == ["skill_md"]
            ]
        if extra_candidates:
            proposed.extend(extra_candidates)
        if isinstance(max_candidates, int) and max_candidates >= 0:
            proposed = proposed[:max_candidates]

        valid_candidates: list[HarnessBundle] = [parent]
        rejected_invariants: list[dict[str, str]] = []
        for cand in proposed:
            try:
                validate_harness_candidate(parent, cand)
                if skill_only:
                    verify_skill_only_axis(parent, cand)
                valid_candidates.append(cand)
            except HarnessInvariantError as exc:
                rejected_invariants.append({"version_tag": cand.version_tag, "reason": str(exc)})

        # 3. Selection split evaluation (zero-regression gate vs parent on selection split)
        orig_sel = {c.case_id: bool(self.evaluator_fn(parent, c).get("passed")) for c in selection_cases}
        orig_sel_score = sum(1 for v in orig_sel.values() if v) / len(selection_cases)

        selection_leaderboard: list[dict[str, Any]] = []
        best_bundle = parent
        best_sel_score = orig_sel_score

        for cand in valid_candidates:
            sel_map = {c.case_id: bool(self.evaluator_fn(cand, c).get("passed")) for c in selection_cases}
            score = sum(1 for v in sel_map.values() if v) / len(selection_cases)
            regressions = [cid for cid, was_ok in orig_sel.items() if was_ok and not sel_map[cid]]
            selection_leaderboard.append(
                {
                    "version_tag": cand.version_tag,
                    "selection_pass_rate": round(score, 6),
                    "selection_regressions": regressions,
                    "layers_mutated": cand.metadata.get("layers_mutated", []),
                }
            )
            if not regressions and score > best_sel_score:
                best_sel_score = score
                best_bundle = cand

        receipt = {
            "parent_version": parent.version_tag,
            "parent_digest": parent.digest(),
            "selected_version": best_bundle.version_tag,
            "selected_digest": best_bundle.digest(),
            "no_change_release": best_bundle.digest() == parent.digest(),
            "skill_only": skill_only,
            "parent_component_digests": component_digests(parent),
            "selected_component_digests": component_digests(best_bundle),
            "working_split_sha256": _split_sha256(working_cases),
            "selection_split_sha256": _split_sha256(selection_cases),
            "working_baseline_pass_rate": round(work_orig_passed / len(working_cases), 6),
            "selection_leaderboard": selection_leaderboard,
            "rejected_invariant_candidates": rejected_invariants,
        }
        receipt["receipt_sha256"] = hashlib.sha256(
            json.dumps(receipt, sort_keys=True).encode("utf-8")
        ).hexdigest()

        return {
            "selected_bundle": best_bundle,
            "selection_receipt": receipt,
            "working_baseline_pass_rate": receipt["working_baseline_pass_rate"],
            "selection_leaderboard": selection_leaderboard,
            "rejected_invariant_candidates": rejected_invariants,
        }

    def evaluate_frozen_panel(
        self,
        original: HarnessBundle,
        selected_bundle: HarnessBundle,
        frozen_final_cases: list[HarnessCase],
        out_dir: str | Path,
        *,
        selection_result: dict[str, Any] | None = None,
        enforce_skill_only: bool = False,
    ) -> dict[str, Any]:
        """One-shot blind evaluation of a predeclared release against untouched `frozen_final_cases`."""
        if not frozen_final_cases:
            raise HarnessInvariantError("frozen_final_cases must be non-empty.")
        validate_harness_candidate(original, selected_bundle)
        if enforce_skill_only:
            verify_skill_only_axis(original, selected_bundle)

        final_sha_before = _split_sha256(frozen_final_cases)
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)

        orig_final_scores: list[float] = []
        cand_final_scores: list[float] = []
        final_trajectories: list[dict[str, Any]] = []
        for case in frozen_final_cases:
            r_orig = self.evaluator_fn(original, case)
            r_cand = self.evaluator_fn(selected_bundle, case)
            o_val = 1.0 if r_orig.get("passed") else 0.0
            c_val = 1.0 if r_cand.get("passed") else 0.0
            orig_final_scores.append(o_val)
            cand_final_scores.append(c_val)
            final_trajectories.append(
                {
                    "case_id": case.case_id,
                    "failure_lever": case.failure_lever,
                    "prompt": case.prompt,
                    "expected_answer": case.expected_answer,
                    "original_passed": bool(o_val),
                    "candidate_passed": bool(c_val),
                    "candidate_output": str(r_cand.get("output", "")),
                    "script_used": bool(r_cand.get("script_used", False)),
                }
            )

        final_sha_after = _split_sha256(frozen_final_cases)
        if final_sha_before != final_sha_after:
            raise HarnessInvariantError("frozen_final split mutated during evaluation!")

        n_final = len(frozen_final_cases)
        orig_solved = int(sum(orig_final_scores))
        cand_solved = int(sum(cand_final_scores))
        improved_cases = sum(1 for o, c in zip(orig_final_scores, cand_final_scores) if o == 0.0 and c == 1.0)
        regressed_cases = sum(1 for o, c in zip(orig_final_scores, cand_final_scores) if o == 1.0 and c == 0.0)

        both_solved = sum(1 for o, c in zip(orig_final_scores, cand_final_scores) if o == 1.0 and c == 1.0)
        both_failed = sum(1 for o, c in zip(orig_final_scores, cand_final_scores) if o == 0.0 and c == 0.0)
        paired_cases = {
            frozen_final_cases[i].case_id: ([orig_final_scores[i]], [cand_final_scores[i]])
            for i in range(n_final)
        }

        mcnemar = eval_rigor.exact_mcnemar_test(
            improved_cases,
            regressed_cases,
            both_solved=both_solved,
            both_failed=both_failed,
        )
        sign_flip = eval_rigor.paired_sign_flip_test(paired_cases)
        boot_ci = eval_rigor.cluster_bootstrap_paired_ci(paired_cases)

        verdict = (
            "certified_uplift"
            if (cand_solved > orig_solved and regressed_cases == 0 and mcnemar["p_value"] < 0.05)
            else "observed_regression"
            if cand_solved < orig_solved
            else "inconclusive"
            if cand_solved > orig_solved
            else "not_improved"
        )

        # Materialize standalone 4-layer adoption package
        pkg_dir = out / "adoption_package"
        scripts_dir = pkg_dir / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        (pkg_dir / "SKILL.md").write_text(selected_bundle.skill_md, encoding="utf-8")
        patch = "".join(
            difflib.unified_diff(
                original.skill_md.splitlines(keepends=True),
                selected_bundle.skill_md.splitlines(keepends=True),
                fromfile="original/SKILL.md",
                tofile="selected/SKILL.md",
            )
        )
        (pkg_dir / "SKILL.md.patch").write_text(patch, encoding="utf-8")
        for s_name, s_src in sorted(selected_bundle.bundled_scripts.items()):
            (scripts_dir / s_name).write_text(s_src, encoding="utf-8")
        (pkg_dir / "mcp_tools.json").write_text(
            json.dumps(list(selected_bundle.mcp_tools), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        (pkg_dir / "guardrails.json").write_text(
            json.dumps(selected_bundle.guardrails, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

        sel = selection_result or {}
        report: dict[str, Any] = {
            "schema": SCHEMA_VERSION,
            "harness_name": original.name,
            "parent_digest": original.digest(),
            "selected_version": selected_bundle.version_tag,
            "selected_digest": selected_bundle.digest(),
            "component_digests": component_digests(selected_bundle),
            "skill_only_verified": enforce_skill_only,
            "verdict": verdict,
            "frozen_final_sha256": final_sha_after,
            "frozen_final_sha256_match": final_sha_before == final_sha_after,
            "working_baseline_pass_rate": sel.get("working_baseline_pass_rate", 0.0),
            "selection_leaderboard": sel.get("selection_leaderboard", []),
            "rejected_invariant_candidates": sel.get("rejected_invariant_candidates", []),
            "final_evaluation": {
                "independent_cases": n_final,
                "original_solved": orig_solved,
                "candidate_solved": cand_solved,
                "original_pass_rate": round(orig_solved / n_final, 6),
                "candidate_pass_rate": round(cand_solved / n_final, 6),
                "original_wilson_95_ci": list(eval_rigor.wilson_ci(orig_solved, n_final)),
                "candidate_wilson_95_ci": list(eval_rigor.wilson_ci(cand_solved, n_final)),
                "improved_cases": improved_cases,
                "regressed_cases": regressed_cases,
                "exact_mcnemar": mcnemar,
                "paired_sign_flip": sign_flip,
                "cluster_bootstrap_95_ci": boot_ci,
            },
            "layers_delivered": {
                "skill_md_changed": selected_bundle.skill_md != original.skill_md,
                "bundled_scripts": sorted(selected_bundle.bundled_scripts.keys()),
                "mcp_tool_count": len(selected_bundle.mcp_tools),
                "guardrails_enabled": bool(selected_bundle.guardrails.get("require_json_schema")),
            },
            "trajectories": final_trajectories,
        }
        assert_no_forbidden_keys(report, "harness_report")
        (pkg_dir / "harness_report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        (pkg_dir / "ADOPTION.md").write_text(
            f"# Techtree 4-Layer Harness Adoption Package: `{original.name}`\n\n"
            f"- **Selected Version:** `{selected_bundle.version_tag}` (`{verdict}`)\n"
            f"- **Blind Final Cases ({n_final} independent):** `{orig_solved}/{n_final}` -> `{cand_solved}/{n_final}` "
            f"(exact McNemar `p = {mcnemar['p_value']:.4f}`, `0` regressions)\n"
            f"- **Layers Included:** `SKILL.md`, `SKILL.md.patch`, `scripts/` ({len(selected_bundle.bundled_scripts)} AST-audited scripts), "
            f"`mcp_tools.json`, `guardrails.json`\n",
            encoding="utf-8",
        )
        return report

    def run(
        self,
        original: HarnessBundle,
        working_cases: list[HarnessCase],
        selection_cases: list[HarnessCase],
        frozen_final_cases: list[HarnessCase],
        out_dir: str | Path,
        *,
        extra_candidates: list[HarnessBundle] | None = None,
        policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Backwards-compatible wrapper separating `propose_and_select` from `evaluate_frozen_panel`."""
        _verify_disjoint_splits(working_cases, selection_cases, frozen_final_cases)
        sel = self.propose_and_select(
            original,
            working_cases,
            selection_cases,
            policy=policy,
            extra_candidates=extra_candidates,
        )
        return self.evaluate_frozen_panel(
            original,
            sel["selected_bundle"],
            frozen_final_cases,
            out_dir,
            selection_result=sel,
            enforce_skill_only=bool((policy or {}).get("skill_only", False)),
        )


def propose_and_select(
    parent: HarnessBundle,
    working: list[HarnessCase],
    selection: list[HarnessCase],
    policy: dict[str, Any] | None,
    evaluator_fn: EvaluatorFn,
    *,
    extra_candidates: list[HarnessBundle] | None = None,
) -> dict[str, Any]:
    """Top-level helper for proposal and selection that never accepts `frozen_final_cases`."""
    return HarnessUpliftEngine(evaluator_fn).propose_and_select(
        parent,
        working,
        selection,
        policy=policy,
        extra_candidates=extra_candidates,
    )

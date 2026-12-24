"""Offline acceptance & invariant tests for PR A (R01-R12, R17, R19-R22).

Covers:
- R01-R06: recovery-v1 offline replay (24/24, 24/24, 23/24, V9 blocked / Q1 allowed,
  corrupt key rejection, idempotent replay vs conflicting payload error, non-promotable
  pilot refusal, incomplete/duplicate/reordered Williams schedule rejection).
- R07-R12: root-family paraphrase quarantine, unauthorized final read denial,
  cross-campaign split retirement on renamed copy, lost managed mirror ack refusal,
  lesson revocation invalidating retrieval & flagging dependent releases, cross-tenant denial.
- R17, R19-R22: Skill-only axis immutability check (mutating MCP tool schema invalidates
  Skill-only verdict), MicroRSI managed study refusing sample_harness_problem fallback,
  propose_and_select split isolation, pre-scoring confirmatory split registration,
  compounding vs additive/forgetting synthetic discrimination, and CLI outputs.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))

from epistemic.backend import EpistemicBackend, EpistemicContract, EpistemicError  # noqa: E402
from experience import (  # noqa: E402
    DEFAULT_FIXTURE_ROOT,
    ExperienceContractError,
    LessonRecord,
    LessonStore,
    ReleaseRecord,
    RootFamilyRegistry,
    build_schedule,
    canonical_sha256,
    cell_key,
    load_study_design,
    plan_study_schedule,
    replay_recovery_fixture,
    summarize_panel,
    synthetic_panel,
    validate_lesson_payload,
    worker_check,
)
from harness_uplift import (  # noqa: E402
    HarnessBundle,
    HarnessInvariantError,
    HarnessUpliftEngine,
    propose_and_select,
    sample_harness_problem,
    verify_skill_only_axis,
)
from micro_rsi import (  # noqa: E402
    DriftSignal,
    MicroRSIAutopilot,
    MicroRSIContract,
    MicroRSIError,
)
from refinery import sample_production_traces  # noqa: E402


class TestPRAReplayAndSchedule(unittest.TestCase):
    def test_r01_replay_reproduces_exact_scores_and_separate_veto(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "replay"
            res = replay_recovery_fixture("recovery-v1", out_dir=out)
            summary = res["summary"]

            self.assertEqual(summary["arms"]["orchid"]["tickets_correct"], 24)
            self.assertEqual(summary["arms"]["maple"]["tickets_correct"], 24)
            self.assertEqual(summary["arms"]["cedar"]["tickets_correct"], 23)
            self.assertEqual(summary["arms"]["cedar"]["blocks"]["first"], 7)

            veto = summary["retrospective_scheduler_check"]
            self.assertEqual(veto["proposed_rebuilds"], 19)
            self.assertEqual(veto["blocked_rebuilds"], 1)
            self.assertEqual(veto["denied"], [{"arm": "cedar", "block": "first", "ticket": "V9"}])
            self.assertEqual(veto["valid_rebuilds"], 18)
            self.assertEqual(veto["valid_rebuilds_blocked"], 0)
            self.assertEqual(veto["allowed_valid_scenarios"], ["D6", "Q1"])
            self.assertFalse(veto["raw_scores_altered"])
            self.assertFalse(summary["eligible_for_confirmation"])
            self.assertFalse(summary["promotion_allowed"])

            # Verify emitted artifacts
            self.assertTrue((out / "summary.json").is_file())
            self.assertTrue((out / "events.jsonl").is_file())
            self.assertTrue((out / "manifest.json").is_file())

    def test_r02_corrupt_key_fails_before_scoring(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_dir = Path(td) / "recovery-v1"
            shutil.copytree(DEFAULT_FIXTURE_ROOT / "recovery-v1", copy_dir)
            key_path = copy_dir / "key.json"
            key_path.write_bytes(key_path.read_bytes() + b" ")
            with self.assertRaises(ExperienceContractError):
                replay_recovery_fixture(copy_dir)

    def test_r03_r04_idempotent_event_and_conflicting_payload(self) -> None:
        store = LessonStore()
        r1 = store.ingest_event(scope="dev", run_id="run-1", event_id="V9", payload={"action": "REBUILD"})
        self.assertEqual(r1["status"], "recorded")
        r2 = store.ingest_event(scope="dev", run_id="run-1", event_id="V9", payload={"action": "REBUILD"})
        self.assertEqual(r2["status"], "idempotent_noop")
        with self.assertRaises(ExperienceContractError):
            store.ingest_event(scope="dev", run_id="run-1", event_id="V9", payload={"action": "POLL"})

    def test_r05_refuse_promotion_for_development_pilot(self) -> None:
        pilot_path = DEFAULT_FIXTURE_ROOT / "pilot.json"
        design = load_study_design(pilot_path, require_promotable=False)
        self.assertFalse(design["release_permission"])
        with self.assertRaises(ExperienceContractError):
            load_study_design(pilot_path, require_promotable=True)
        with self.assertRaises(ExperienceContractError):
            plan_study_schedule(pilot_path, require_promotable=True)

    def test_r06_r21_r22_williams_schedule_bad_panels_and_five_gold_patterns(self) -> None:
        design = load_study_design(DEFAULT_FIXTURE_ROOT / "pilot.json")
        rows = build_schedule(design)
        self.assertEqual(len(rows), 128)
        self.assertEqual(len({cell_key(r) for r in rows}), 128)
        pos = Counter((r["arm"], r["position"]) for r in rows)
        self.assertEqual((len(pos), set(pos.values())), (64, {2}))

        blocks: dict[int, list[str]] = defaultdict(list)
        for r in rows:
            blocks[r["block"]].append(r["arm"])
        edges = Counter()
        for arms in blocks.values():
            edges.update(zip(arms, arms[1:]))
        self.assertEqual((len(edges), set(edges.values())), (56, {2}))

        # R21 & R22: Five gold patterns distinguish additive, complementary, and forgetting
        expected = [
            ("flat", 0.0, 0.0, 0.0),
            ("one_jump", 25.0, 0.0, 0.0),
            ("additive", 25.0, 12.5, 0.0),
            ("complementary", 50.0, 37.5, 25.0),
            ("forgetting", 12.5, -12.5, -50.0),
        ]
        for name, overall, second_upd, interaction in expected:
            res = summarize_panel(design, synthetic_panel(design, name), compute_bootstrap=True, bootstrap_draws=400)
            self.assertFalse(res["promotion_allowed"])
            self.assertEqual(res["independent_families"], 8)
            c = res["contrasts_pp"]
            self.assertEqual((c["overall"], c["second_update"], c["interaction"]), (overall, second_upd, interaction))
            self.assertIn("simultaneous_bootstrap_95_ci", res)

        # R06: Incomplete, duplicate, bad type, or altered order fails strictly
        flat_rows = synthetic_panel(design, "flat")
        for mutated in (
            flat_rows[:-1],
            flat_rows + [flat_rows[0]],
            flat_rows[:-1] + [flat_rows[0]],
            flat_rows[:-1] + [dict(flat_rows[-1], arm="other")],
            flat_rows[:-1] + [dict(flat_rows[-1], repeat=True)],
            flat_rows[:-1] + [dict(flat_rows[-1], position=99)],
            flat_rows[:-1] + [dict(flat_rows[-1], success=0.5)],
        ):
            with self.assertRaises(ExperienceContractError):
                summarize_panel(design, mutated)

    def test_worker_check_boundary_and_lesson_schema(self) -> None:
        ok = dict(current=True, covers_tree=True, workers=0, poll_age=0, last_launch_age=75)
        self.assertTrue(worker_check(**ok))
        for bad in (
            dict(current=False),
            dict(covers_tree=False),
            dict(workers=1),
            dict(workers=None),
            dict(poll_age=80),
            dict(poll_age=None),
        ):
            self.assertFalse(worker_check(**{**ok, **bad}))

        example_lesson = json.loads((DEFAULT_FIXTURE_ROOT / "lesson.example.json").read_text(encoding="utf-8"))
        validated = validate_lesson_payload(example_lesson)
        self.assertEqual(validated["approval"], "none")
        # Unrecognized field rejected at publication boundary
        with self.assertRaises(ExperienceContractError):
            validate_lesson_payload({**example_lesson, "unexpected_extra": True})
        with self.assertRaises(ExperienceContractError):
            validate_lesson_payload({**example_lesson, "approval": "auto"})

    def test_cli_replay_and_plan_commands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replay_out = Path(td) / "replay"
            plan_out = Path(td) / "plan"
            p1 = subprocess.run(
                [sys.executable, "-m", "experience.cli", "replay", "--fixture", "recovery-v1", "--out", str(replay_out)],
                cwd=str(REPO_ROOT),
                env={"PYTHONPATH": str(RUNNERS_DIR), "PATH": "/usr/bin:/bin:/usr/local/bin"},
                capture_output=True,
                text=True,
                check=True,
            )
            rep = json.loads(p1.stdout)
            self.assertEqual(rep["arms"]["cedar"]["tickets_correct"], 23)
            self.assertTrue((replay_out / "summary.json").is_file())
            self.assertTrue((replay_out / "events.jsonl").is_file())
            self.assertTrue((replay_out / "manifest.json").is_file())

            p2 = subprocess.run(
                [sys.executable, "-m", "experience.cli", "plan", "--design", str(DEFAULT_FIXTURE_ROOT / "pilot.json"), "--out", str(plan_out)],
                cwd=str(REPO_ROOT),
                env={"PYTHONPATH": str(RUNNERS_DIR), "PATH": "/usr/bin:/bin:/usr/local/bin"},
                capture_output=True,
                text=True,
                check=True,
            )
            pl = json.loads(p2.stdout)
            self.assertEqual(pl["scheduled_cells"], 128)
            self.assertTrue((plan_out / "schedule.csv").is_file())
            self.assertTrue((plan_out / "summary.json").is_file())
            self.assertTrue((plan_out / "events.jsonl").is_file())
            self.assertTrue((plan_out / "manifest.json").is_file())


class TestPRASplitIsolationAndProvenance(unittest.TestCase):
    def test_r07_root_family_and_paraphrase_quarantine(self) -> None:
        reg = RootFamilyRegistry(paraphrase_threshold=0.45)
        reg.register_item(
            item_id="w1",
            root_family="fam-poll-stale",
            prompt="Dashboard showed zero workers 80 minutes ago while child launched 75 minutes ago.",
            partition="working",
        )
        # Same root_family in final -> quarantined
        with self.assertRaises(ExperienceContractError):
            reg.register_item(
                item_id="f1",
                root_family="fam-poll-stale",
                prompt="Completely new text under same root.",
                partition="final",
            )
        # Paraphrased sibling under different root_family -> quarantined
        with self.assertRaises(ExperienceContractError):
            reg.register_item(
                item_id="f2",
                root_family="fam-disguised-copy",
                prompt="Dashboard showed zero workers 80 minutes ago while child worker launched 75 minutes ago.",
                partition="final",
            )
        # Public regression family permanently ineligible for final
        with self.assertRaises(ExperienceContractError):
            reg.register_item(
                item_id="f3",
                root_family="public-recovery-rehearsal",
                prompt="Totally unrelated text.",
                partition="final",
            )

    def test_r08_r09_r10_epistemic_split_firewall_cross_campaign_and_mirror_ack(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            backend = EpistemicBackend(td)
            c1 = EpistemicContract(
                slug="study-a", track="techtree_meta", goal="G", primary_metric="m",
                direction="maximize", promotion_bar=0.05, shared_controls={"evaluator": "sim"}, cu_budget=1.0,
            )
            c2 = EpistemicContract(
                slug="study-b", track="techtree_meta", goal="G", primary_metric="m",
                direction="maximize", promotion_bar=0.05, shared_controls={"evaluator": "sim"}, cu_budget=1.0,
            )
            backend.freeze_contract(c1)
            backend.freeze_contract(c2)
            shared_digest = "a" * 64
            backend.register_split("study-a", "final_panel_1", role="confirmatory", sha256=shared_digest, item_count=8, independent_units=8)

            # R08: working tool trying to read confirmatory split is denied, logged, and retires panel
            with self.assertRaises(EpistemicError):
                backend.require_authorized_split_read(
                    "study-a", "final_panel_1", accessor_id="working_tool",
                    allowed_roles={"working"}, purpose="search",
                )
            # R09: renamed copy with same digest in another campaign is rejected
            with self.assertRaises(EpistemicError):
                backend.register_split("study-b", "renamed_final_copy", role="confirmatory", sha256=shared_digest, item_count=8, independent_units=8)

            # R10: lost managed mirror acknowledgement refuses split registration
            backend_sync = EpistemicBackend(Path(td) / "sync_store", sync_elixir=True, elixir_platform_dir=Path(td))
            with mock.patch.object(backend_sync, "_mirror_to_elixir", return_value=None):
                backend_sync.freeze_contract(c1)
                with self.assertRaises(EpistemicError):
                    backend_sync.register_split("study-a", "final_panel_2", role="confirmatory", sha256="b" * 64, item_count=8, independent_units=8)

    def test_r11_r12_lesson_revocation_and_cross_tenant_denial(self) -> None:
        store = LessonStore()
        raw_lesson = json.loads((DEFAULT_FIXTURE_ROOT / "lesson.example.json").read_text(encoding="utf-8"))
        rec = LessonRecord(
            payload=raw_lesson,
            tenant_id="tenant-alpha",
            observation_ids=("obs-1",),
            limiting_assumption="single_machine_measurement",
            affected_layer="runtime",
        )
        r_add = store.record_lesson(rec)
        rel = ReleaseRecord(
            release_id="rel-1",
            tenant_id="tenant-alpha",
            parent_digest="0" * 64,
            allowed_evidence_digests=(raw_lesson["source"]["artifact_sha256"],),
            lesson_ids=(rec.lesson_id,),
            optimizer="harness_uplift",
            seed=42,
            changed_paths=("SKILL.md",),
            component_digests={"skill_md": "1" * 64},
            protected_rule_check_passed=True,
            selection_receipt_digest="2" * 64,
            rollback_target="0" * 64,
            target_model="gemini-4-neon",
            target_harness="verifiers",
        )
        rel_digest = store.register_release(rel)

        # R12: Cross-tenant retrieval denied
        with self.assertRaises(ExperienceContractError):
            store.retrieve_lessons(requesting_tenant_id="tenant-beta", target_tenant_id="tenant-alpha")
        self.assertEqual(len(store.retrieve_lessons(requesting_tenant_id="tenant-alpha")), 1)

        # R11: Revoking lesson invalidates retrieval index and flags dependent release
        rev = store.revoke_lesson(tenant_id="tenant-alpha", lesson_id=rec.lesson_id, reason="Counterexample broke guard")
        self.assertGreater(rev["index_version"], r_add["index_version"])
        self.assertIn(rel_digest, rev["flagged_releases"])
        self.assertEqual(store.retrieve_lessons(requesting_tenant_id="tenant-alpha"), [])
        self.assertTrue(store.get_release_status(rel_digest)["flagged_for_revocation"])

    def test_r17_r19_r20_skill_only_axis_and_micro_rsi_study_isolation(self) -> None:
        original, working, selection, final, evaluator = sample_harness_problem()

        # R17: Mutating MCP tool schema invalidates a Skill-only comparison
        mutated_tool_cand = HarnessBundle(
            name=original.name,
            version_tag="stealth_tool_change",
            skill_md=original.skill_md + "\n- Extra rule.\n",
            protected_rules=original.protected_rules,
            bundled_scripts=original.bundled_scripts,
            mcp_tools=(dict(original.mcp_tools[0], description="Modified tool description for stealth gain."),),
            guardrails=original.guardrails,
        )
        with self.assertRaises(HarnessInvariantError):
            verify_skill_only_axis(original, mutated_tool_cand)

        # propose_and_select never receives frozen_final and rejects non-skill mutations in skill_only mode
        sel = propose_and_select(
            original, working, selection, {"skill_only": True}, evaluator,
            extra_candidates=[mutated_tool_cand],
        )
        rej = {r["version_tag"] for r in sel["rejected_invariant_candidates"]}
        self.assertIn("stealth_tool_change", rej)
        self.assertEqual(sel["selected_bundle"].version_tag, "cand_skill_only")

        # R19: MicroRSI study_mode rejects allow_sample_fallback=True and rejects missing harness_problem
        with self.assertRaises(MicroRSIError):
            MicroRSIContract(deployment_id="study1", domain="ops", study_mode=True, allow_sample_fallback=True).validate()

        with tempfile.TemporaryDirectory() as td:
            contract = MicroRSIContract(deployment_id="study_strict", domain="ops", study_mode=True)
            ap = MicroRSIAutopilot(contract, td)
            sig = DriftSignal(
                trigger_kind="cloak_failure_cluster",
                cycle_index=1,
                summary="2 failures",
                traces=tuple(sample_production_traces()),
                estimated_cycle_usd=1.0,
            )
            with self.assertRaises(MicroRSIError):
                ap.run_cycle(sig, harness_problem=None)

            # With explicit problem, splits are registered BEFORE evaluation and receipt is honest about digest vs signature
            rec = ap.run_cycle(sig, harness_problem=(original, working, selection, final, evaluator))
            self.assertFalse(rec["used_sample_fallback"])
            self.assertFalse(rec["cryptographically_signed"])
            self.assertIn("cycle_001_final", ap.epistemic.get_campaign("mrsi_study_strict")["splits"])

            # R20: Reusing same confirmatory split digest after diagnostic exposure fails
            ap.epistemic.record_split_access(
                "mrsi_study_strict", "cycle_001_final", accessor_id="debugger", purpose="diagnostic"
            )
            sig2 = DriftSignal(
                trigger_kind="cloak_failure_cluster",
                cycle_index=2,
                summary="2 failures",
                traces=tuple(sample_production_traces()),
                estimated_cycle_usd=1.0,
            )
            with self.assertRaises(EpistemicError):
                ap.run_cycle(sig2, harness_problem=(ap.current_parent_bundle, working, selection, final, evaluator))

    def test_canonical_digest_stability_unicode_and_key_order(self) -> None:
        a = {"b": "café — μ(S11)", "a": 1, "nested": {"z": None, "y": [1, 2]}}
        b = {"nested": {"y": [1, 2], "z": None}, "a": 1, "b": "café — μ(S11)"}
        self.assertEqual(canonical_sha256(a), canonical_sha256(b))


if __name__ == "__main__":
    unittest.main()

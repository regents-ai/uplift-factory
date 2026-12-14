"""Offline verification suite for Uplift Factory inference-time optimization,
Alexandria Watch-Your-Norms MoE routing, Rapid-MLX loop convergence, honest
footprint accounting, efficiency telemetry, 100-CU plan validation, and
The Placebo Improvement blind negative-control auditing (0 CU spent).
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODEL_CLIMB_DIR = Path(__file__).resolve().parent / "model_climb"
COLAB_GPU_DIR = Path(__file__).resolve().parent / "colab_gpu"
sys.path.insert(0, str(MODEL_CLIMB_DIR))

from emit_proof import assert_no_cost_fields  # noqa: E402
from hypothesis_registry import (  # noqa: E402
    EXPERIMENT_INVENTORY,
    PAPER_PRO_DAILY_INTEGRATIONS,
    PLAN_100_CU,
    build_alexandria_four_way_campaign,
    convert_research_item_to_study,
    validate_campaign_budget,
)
from inference_opt import (  # noqa: E402
    MoeRoutingSpec,
    adaptive_expert_count,
    compute_efficiency_metrics,
    generate_sglang_norm_topk_hook,
    harmonic_loop_delta,
    norm_topk_weights,
    should_continue_loop,
    validate_footprint_accounting,
)
from local_climb import run_local_climb  # noqa: E402
from placebo import CANONICAL_PLACEBO_KINDS, audit_placebo_promotions, blind_campaign  # noqa: E402
from preflight import check_study  # noqa: E402


def test_alexandria_four_way_and_lambda_math() -> None:
    # 256-expert Qwen4 router logits (deterministic synthetic distribution)
    logits = [math.sin(i * 0.37) * 2.1 + math.cos(i * 0.13) * 1.4 for i in range(256)]

    arm_a = norm_topk_weights(logits, MoeRoutingSpec(kind="stock", k_train=8, k_exec=8, k_norm=8))
    arm_b = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_gain_only", k_train=8, k_exec=8, k_norm=8, gain_only=True, gain_k=16))
    arm_c = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_norm_topk", k_train=8, k_exec=16, k_norm=16))
    arm_d = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_norm_topk", k_train=8, k_exec=16, k_norm=8))
    placebo_id = norm_topk_weights(logits, MoeRoutingSpec(kind="placebo_identity_router_hook", k_train=8, k_exec=8, k_norm=8))

    # Arm A: top-8 normalized to 1.0
    assert arm_a["k_exec"] == 8
    assert math.isclose(arm_a["weight_sum"], 1.0, rel_tol=1e-9)

    # Identity placebo matches Arm A bit-for-bit
    assert placebo_id["indices"] == arm_a["indices"]
    assert all(math.isclose(x, y, rel_tol=1e-12) for x, y in zip(placebo_id["weights"], arm_a["weights"]))

    # Arm D (Alexandria): preserves exact top-8 routing weights while adding experts 9-16!
    assert arm_d["k_exec"] == 16
    assert arm_d["indices"][:8] == arm_a["indices"]
    for i in range(8):
        assert math.isclose(arm_d["weights"][i], arm_a["weights"][i], rel_tol=1e-12)
    assert math.isclose(arm_d["weight_sum"], arm_d["alpha"], rel_tol=1e-9)
    assert arm_d["alpha"] > 1.0

    # Arm C (ordinary top-16) dilutes experts 1-8 relative to Stock A
    assert math.isclose(arm_c["weight_sum"], 1.0, rel_tol=1e-9)
    assert arm_c["weights"][0] < arm_a["weights"][0]

    # Arm B (Gain-Only): executes 8 experts, amplifies by S_16 / S_8 -> total sum == alpha(x)
    assert arm_b["k_exec"] == 8
    assert arm_b["indices"] == arm_a["indices"]
    assert math.isclose(arm_b["alpha"], arm_d["alpha"], rel_tol=1e-12)
    assert math.isclose(arm_b["weight_sum"], arm_d["alpha"], rel_tol=1e-9)
    for i in range(8):
        assert math.isclose(arm_b["weights"][i], arm_a["weights"][i] * arm_d["alpha"], rel_tol=1e-12)

    # Partial expansion lambda in {0.0, 0.5, 1.0}
    lam0 = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_partial_expansion", k_train=8, k_exec=16, k_norm=8, extra_lambda=0.0))
    lam_half = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_partial_expansion", k_train=8, k_exec=16, k_norm=8, extra_lambda=0.5))
    lam1 = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_partial_expansion", k_train=8, k_exec=16, k_norm=8, extra_lambda=1.0))
    assert all(math.isclose(w, 0.0, abs_tol=1e-12) for w in lam0["weights"][8:])
    assert all(math.isclose(x, y, rel_tol=1e-12) for x, y in zip(lam1["weights"], arm_d["weights"]))
    assert math.isclose(lam_half["weights"][8], 0.5 * arm_d["weights"][8], rel_tol=1e-12)

    # Contraction (Training-Free Halving): k_exec=4, k_norm=8
    contract4 = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_contraction", k_train=8, k_exec=4, k_norm=8))
    assert contract4["k_exec"] == 4
    assert contract4["indices"] == arm_a["indices"][:4]
    for i in range(4):
        assert math.isclose(contract4["weights"][i], arm_a["weights"][i], rel_tol=1e-12)
    assert contract4["weight_sum"] < 1.0

    # Adaptive routing & temperature
    hot = norm_topk_weights(logits, MoeRoutingSpec(kind="moe_router_temperature", k_train=8, k_exec=8, k_norm=8, router_temp=2.0))
    assert hot["router_entropy"] > arm_a["router_entropy"]
    k_adapt = adaptive_expert_count([0.05] * 20, k_min=8, k_max=16, mass_threshold=0.6)
    assert k_adapt == 12

    # Generated SGLang hook (including adaptive #8/#9 thresholds) compiles cleanly as valid Python syntax
    hook_src = generate_sglang_norm_topk_hook(
        MoeRoutingSpec(
            kind="moe_prob_mass_routing",
            k_train=8,
            k_exec=8,
            k_norm=8,
            k_max=16,
            mass_threshold=0.85,
            entropy_threshold=1.5,
        )
    )
    compile(hook_src, "<sglang_norm_topk_hook>", "exec")
    assert "mass_threshold" in hook_src and "entropy_threshold" in hook_src

    # Blinded identity placebo hook MUST scrub all "placebo" markers
    blinded_hook = generate_sglang_norm_topk_hook(
        MoeRoutingSpec(kind="placebo_identity_router_hook", k_train=8, k_exec=8, k_norm=8),
        blind_id="arm_deadbeef1234",
    )
    compile(blinded_hook, "<blinded_hook>", "exec")
    assert "placebo" not in blinded_hook.lower()
    assert "arm_deadbeef1234" in blinded_hook


def test_rapid_mlx_convergence_and_footprint_accounting() -> None:
    d_large = harmonic_loop_delta([1.0, 0.0, 0.0], [1.0, 0.5, 0.0])
    d_small = harmonic_loop_delta([1.0, 0.0, 0.0], [1.0, 0.01, 0.0])
    assert should_continue_loop(d_large, threshold=0.05, pass_index=3, max_passes=6) is True
    assert should_continue_loop(d_small, threshold=0.05, pass_index=3, max_passes=6) is False
    assert should_continue_loop(d_large, threshold=0.05, pass_index=6, max_passes=6) is False

    # MAPLE accounting bug: advertising 7.76 GB backbone without 11.52 GB PLE shard MUST fail closed
    dishonest_maple = validate_footprint_accounting({
        "total_storage_bytes": 7_760_000_000,
        "backbone_storage_bytes": 7_760_000_000,
        "embedding_table_bytes": 11_520_000_000,
        "gpu_vram_bytes": 8_500_000_000,
        "cpu_ram_bytes": 12_000_000_000,
        "active_params": 2_200_000_000,
        "total_params": 28_000_000_000,
    })
    assert not dishonest_maple["valid"]

    honest_maple = validate_footprint_accounting({
        "total_storage_bytes": 19_280_000_000,
        "backbone_storage_bytes": 7_760_000_000,
        "embedding_table_bytes": 11_520_000_000,
        "gpu_vram_bytes": 8_500_000_000,
        "cpu_ram_bytes": 12_000_000_000,
        "active_params": 2_200_000_000,
        "total_params": 28_000_000_000,
    })
    assert honest_maple["valid"]


def test_placebo_blind_injection_and_fail_closed_audit() -> None:
    campaign = build_alexandria_four_way_campaign(seed=42, include_lambda_sweep=True, include_placebos=True)
    blinded = campaign["blinded"]
    assert campaign["placebo_count"] == len(CANONICAL_PLACEBO_KINDS) == 4

    # Public schedule must expose ZERO placebo markers, flags, or execution_spec
    for pub in blinded["public_schedule"]:
        assert "is_placebo" not in pub
        assert "placebo_kind" not in pub
        assert "execution_spec" not in pub
        assert "placebo" not in json.dumps(pub).lower()

    # Clean evaluator: promotes real D arm, rejects all placebos as no_measurable_effect / tie
    clean_decisions = []
    for s in blinded["sealed_unblinding_key"]:
        if s["true_id"] == "D_expanded_k16_dynamic":
            clean_decisions.append({"blind_id": s["blind_id"], "outcome": "uplift", "release_gate": "pass", "p_value": 0.008})
        else:
            clean_decisions.append({"blind_id": s["blind_id"], "outcome": "tie", "release_gate": "insufficient_evidence", "p_value": 0.72})

    clean_audit = audit_placebo_promotions(blinded, clean_decisions)
    assert clean_audit["passed"] is True
    assert clean_audit["promoted_placebos"] == 0
    assert clean_audit["placebo_false_discovery_rate"] == 0.0

    # Faulty evaluator: promotes one placebo via verdict="improved" -> MUST fail closed!
    bad_decisions = [dict(d) for d in clean_decisions]
    first_placebo_bid = next(s["blind_id"] for s in blinded["sealed_unblinding_key"] if s["is_placebo"])
    for d in bad_decisions:
        if d["blind_id"] == first_placebo_bid:
            d["verdict"] = "improved"
            d["release_gate"] = "insufficient_evidence"
    bad_audit = audit_placebo_promotions(blinded, bad_decisions)
    assert bad_audit["passed"] is False
    assert bad_audit["promoted_placebos"] == 1
    assert bad_audit["placebo_false_discovery_rate"] == 0.25

    # Active blinding-leak detection: if public_schedule leaks execution_spec or "placebo", MUST fail closed
    leaked_campaign = json.loads(json.dumps(blinded))
    leaked_campaign["public_schedule"][0]["execution_spec"] = {"kind": "placebo_identity_router_hook"}
    leak_audit = audit_placebo_promotions(leaked_campaign, clean_decisions)
    assert leak_audit["passed"] is False
    assert any("blinding violation" in f for f in leak_audit["findings"])

    # Unexpected extra decision blind_id MUST fail closed
    extra_audit = audit_placebo_promotions(
        blinded, [*clean_decisions, {"blind_id": "arm_forged000000", "outcome": "tie", "release_gate": "insufficient_evidence"}]
    )
    assert extra_audit["passed"] is False
    assert any("unknown blind_ids" in f for f in extra_audit["findings"])


def test_inventory_budget_and_end_to_end_local_climb_and_dry_run() -> None:
    assert len(EXPERIMENT_INVENTORY) == 22
    assert len(PAPER_PRO_DAILY_INTEGRATIONS) == 9
    budget = validate_campaign_budget(PLAN_100_CU, max_cu=100.0)
    assert budget["valid"] is True
    assert budget["allocated_cu"] == 100.0

    study = convert_research_item_to_study({
        "slug": "qwen4-alexandria-k16-dynamic",
        "title": "Qwen4-35B-A3B Alexandria Dynamic Norm-TopK (k=16, k_norm=8)",
        "source_url": "https://github.com/automagik-si/alexandria",
        "github_repo": "automagik-si/alexandria",
    })

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        study_dir = root / "study"
        study_dir.mkdir()
        (study_dir / "description.md").write_text("Replicate Watch Your Norms dynamic expert scaling on Qwen4-35B-A3B.\n", encoding="utf-8")
        (study_dir / "study.json").write_text(json.dumps(study, indent=2) + "\n", encoding="utf-8")
        (study_dir / "dead_ends.json").write_text(json.dumps({"dead_ends": []}, indent=2) + "\n", encoding="utf-8")

        # Paired trials illustrating Alexandria speed qualification (slower raw tok/s, fewer tokens, faster time-per-solved!)
        trials = []
        domains = ["aime2025", "gsm8k", "polyglot", "pt_br", "tool_calling"]
        for i in range(40):
            dom = domains[i % len(domains)]
            b_ok = 1.0 if (i % 4 != 0) else 0.0
            c_ok = 1.0 if (b_ok == 1.0 or (i % 4 == 0 and i < 32)) else 0.0
            trials.append({
                "id": f"q_{i:03d}",
                "domain": dom,
                "baseline": b_ok,
                "candidate": c_ok,
                "baseline_output_tokens": 1030,
                "candidate_output_tokens": 845,
                "baseline_thinking_tokens": 780,
                "candidate_thinking_tokens": 610,
                "baseline_tok_per_s": 82.0,
                "candidate_tok_per_s": 77.8,
                "baseline_ttft_ms": 140.0,
                "candidate_ttft_ms": 146.0,
                "baseline_wall_seconds": 12.6,
                "candidate_wall_seconds": 10.9,
                "baseline_truncated": False,
                "candidate_truncated": False,
            })
        (study_dir / "paired_trials.jsonl").write_text(
            "\n".join(json.dumps(r) for r in trials) + "\n",
            encoding="utf-8",
        )

        # Clean placebo schedule + decisions
        blinded = blind_campaign([{"id": "D_expanded_k16_dynamic", "spec": study["inference_intervention"]}], seed=99)
        decisions = [
            {
                "blind_id": s["blind_id"],
                "outcome": "tie" if s["is_placebo"] else "uplift",
                "release_gate": "insufficient_evidence" if s["is_placebo"] else "pass",
            }
            for s in blinded["sealed_unblinding_key"]
        ]
        (study_dir / "placebo_schedule.json").write_text(json.dumps(blinded, indent=2) + "\n", encoding="utf-8")
        (study_dir / "placebo_decisions.json").write_text(json.dumps({"decisions": decisions}, indent=2) + "\n", encoding="utf-8")

        intake = check_study(study_dir)
        assert intake["usable"] is True, intake["findings"]

        out_dir = root / "out"
        summary = run_local_climb(
            study_dir=study_dir,
            statement="Dynamic norm-topk (k=16, k_norm=8) improves accuracy and cuts wall-time-per-solve with 0 placebo promotions.",
            improvement_bar=3.0,
            level=0.05,
            key_path=out_dir / "signer.pem",
            out_dir=out_dir,
            report_path=out_dir / "model_climb.json",
        )
        assert summary["evaluation"]["verdict"] == "improved"
        assert summary["evaluation"]["results"]["release_gate"] == "pass"
        assert summary["placebo_audit"]["passed"] is True
        assert summary["efficiency"]["deltas"]["raw_tok_per_s_pct"] < 0  # per-token slower
        assert summary["efficiency"]["deltas"]["wall_seconds_per_solved_pct"] < -15.0  # time-per-solve faster!
        assert (out_dir / "deliverable" / "sglang_norm_topk_hook.py").is_file()

        proof = json.loads((out_dir / "proof.model-climb.v1alpha1.json").read_text(encoding="utf-8"))
        assert_no_cost_fields(proof, context="proof")

        # Fail-closed check: promoting a placebo arm MUST fail release_gate even when real arm improved
        bad_decisions = [
            {
                "blind_id": s["blind_id"],
                "outcome": "uplift",
                "release_gate": "pass",
            }
            for s in blinded["sealed_unblinding_key"]
        ]
        (study_dir / "placebo_decisions.json").write_text(json.dumps({"decisions": bad_decisions}, indent=2) + "\n", encoding="utf-8")
        fail_dir = root / "out_placebo_fail"
        fail_summary = run_local_climb(
            study_dir=study_dir,
            statement="Must fail closed when a placebo arm is falsely promoted.",
            improvement_bar=3.0,
            level=0.05,
            key_path=fail_dir / "signer.pem",
            out_dir=fail_dir,
            report_path=fail_dir / "model_climb.json",
        )
        assert fail_summary["placebo_audit"]["passed"] is False
        assert fail_summary["evaluation"]["results"]["release_gate"] == "fail"
        assert fail_summary["evaluation"]["verdict"] == "not_improved"

        # Verify 0-CU Colab driver dry-run
        dry_dir = root / "dry"
        subprocess.run(
            [
                sys.executable,
                str(COLAB_GPU_DIR / "run_inference_opt.py"),
                "--study",
                str(study_dir),
                "--statement",
                "Dry run verification at 0 CU",
                "--gpu",
                "G4",
                "--max-cu",
                "100.0",
                "--out-dir",
                str(dry_dir),
                "--report",
                "dry_report.json",
                "--dry-run",
            ],
            check=True,
        )
        dry_report = json.loads((dry_dir / "dry_report.json").read_text(encoding="utf-8"))
        assert dry_report["cu_spent"] == 0.0
        assert dry_report["plan"]["hooks_emitted"] == 12  # 4 A/B/C/D + 3 lambda + 1 contraction + 4 placebos

        # Verify ZERO "placebo" markers leaked into dry-run public_schedule or any materialized hook file
        pub_sched_text = (dry_dir / "plan" / "public_schedule.json").read_text(encoding="utf-8")
        assert "placebo" not in pub_sched_text.lower()
        assert "execution_spec" not in pub_sched_text
        for hook_entry in dry_report["plan"]["hooks"]:
            hook_text = (dry_dir / "plan" / hook_entry["hook_path"]).read_text(encoding="utf-8")
            assert "placebo" not in hook_text.lower()
        sealed_key_path = dry_dir / "plan" / "auditor_private" / "sealed_unblinding_key.json"
        assert sealed_key_path.is_file()
        assert (sealed_key_path.stat().st_mode & 0o777) == 0o600


def test_audit_hardening_missing_placebo_errored_trials_leakage_and_clustering() -> None:
    study = convert_research_item_to_study({
        "slug": "qwen4-audit-hardening",
        "title": "Audit Hardening Suite",
    })

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sdir = root / "study"
        sdir.mkdir()
        (sdir / "description.md").write_text("Audit hardening test.\n", encoding="utf-8")

        # 1. Benchmark leakage guard: training_sources overlapping eval_suite.benchmarks MUST fail preflight
        leaky_study = dict(study, training_sources=["gsm8k_cot_mix"])
        (sdir / "study.json").write_text(json.dumps(leaky_study, indent=2) + "\n", encoding="utf-8")
        leaky_check = check_study(sdir)
        assert leaky_check["usable"] is False
        assert any(f["check"] == "leakage_guard" for f in leaky_check["findings"])

        # 2. NaN in paired_trials MUST fail preflight
        (sdir / "study.json").write_text(json.dumps(study, indent=2) + "\n", encoding="utf-8")
        (sdir / "paired_trials.jsonl").write_text(
            '{"id":"q1","domain":"math","baseline":NaN,"candidate":1.0}\n', encoding="utf-8"
        )
        nan_check = check_study(sdir)
        assert nan_check["usable"] is False

        # 3. Missing placebo files when placebo_controls.enabled=True MUST fail closed in run_local_climb
        clean_trials = [
            {"id": f"q_{i}", "domain": "math", "baseline": 0.0, "candidate": 1.0}
            for i in range(20)
        ]
        (sdir / "paired_trials.jsonl").write_text(
            "\n".join(json.dumps(r) for r in clean_trials) + "\n", encoding="utf-8"
        )
        miss_dir = root / "out_missing_placebo"
        miss_summary = run_local_climb(
            study_dir=sdir,
            statement="Missing placebo files must fail closed.",
            improvement_bar=3.0,
            level=0.05,
            key_path=miss_dir / "signer.pem",
            out_dir=miss_dir,
            report_path=miss_dir / "model_climb.json",
        )
        assert miss_summary["placebo_audit"]["passed"] is False
        assert miss_summary["evaluation"]["results"]["release_gate"] == "fail"
        assert miss_summary["evaluation"]["verdict"] == "not_improved"

        # 4. Candidate runtime error MUST be tracked in trial_accounting and MUST block promotion
        blinded = blind_campaign([{"id": "cand_1", "spec": study["inference_intervention"]}], seed=7)
        decisions = [
            {
                "blind_id": s["blind_id"],
                "outcome": "tie" if s["is_placebo"] else "uplift",
                "release_gate": "insufficient_evidence" if s["is_placebo"] else "pass",
            }
            for s in blinded["sealed_unblinding_key"]
        ]
        (sdir / "placebo_schedule.json").write_text(json.dumps(blinded, indent=2) + "\n", encoding="utf-8")
        (sdir / "placebo_decisions.json").write_text(json.dumps({"decisions": decisions}, indent=2) + "\n", encoding="utf-8")

        err_trials = [
            *clean_trials,
            {
                "id": "q_err",
                "domain": "math",
                "baseline": 1.0,
                "candidate": None,
                "candidate_status": "error",
                "candidate_error": "CUDA OOM",
                "candidate_output_tokens": True,  # bool must be ignored by efficiency telemetry
            },
        ]
        (sdir / "paired_trials.jsonl").write_text(
            "\n".join(json.dumps(r) for r in err_trials) + "\n", encoding="utf-8"
        )
        err_dir = root / "out_cand_error"
        err_summary = run_local_climb(
            study_dir=sdir,
            statement="Candidate errors must block release_gate.",
            improvement_bar=3.0,
            level=0.05,
            key_path=err_dir / "signer.pem",
            out_dir=err_dir,
            report_path=err_dir / "model_climb.json",
        )
        assert err_summary["evaluation"]["trial_accounting"]["candidate_errored"] == 1
        assert err_summary["evaluation"]["results"]["release_gate"] == "fail"
        assert err_summary["evaluation"]["verdict"] == "not_improved"
        assert err_summary["efficiency"]["candidate_errored"] == 1
        assert err_summary["efficiency"]["candidate"]["mean_output_tokens"] is None

        # 5. Repeat pseudoreplication firewall: 4 cases repeated 10x (40 rows) -> 4 clusters -> exact p=0.125 (>= 0.05)
        pseudo_trials = [
            {"id": f"c{c}_r{r}", "case_id": f"case_{c}", "domain": "math", "baseline": 0.0, "candidate": 1.0}
            for c in range(4)
            for r in range(10)
        ]
        (sdir / "paired_trials.jsonl").write_text(
            "\n".join(json.dumps(r) for r in pseudo_trials) + "\n", encoding="utf-8"
        )
        pseudo_dir = root / "out_pseudo"
        pseudo_summary = run_local_climb(
            study_dir=sdir,
            statement="Repeated draws of 4 items must not inflate cluster sample size.",
            improvement_bar=3.0,
            level=0.05,
            key_path=pseudo_dir / "signer.pem",
            out_dir=pseudo_dir,
            report_path=pseudo_dir / "model_climb.json",
        )
        assert pseudo_summary["evaluation"]["paired_outcomes"]["cases"] == 4
        assert pseudo_summary["evaluation"]["paired_outcomes"]["raw_rows"] == 40
        assert math.isclose(pseudo_summary["evaluation"]["p_value"], 0.125, rel_tol=1e-6)
        assert math.isclose(pseudo_summary["evaluation"]["mcnemar_p_value"], 0.125, rel_tol=1e-6)
        assert pseudo_summary["evaluation"]["results"]["release_gate"] == "insufficient_evidence"

        # 6. hypothesis_registry --export-plan MUST strip sealed_unblinding_key and executor_specs
        exported_plan = root / "exported_plan.json"
        subprocess.run(
            [sys.executable, str(MODEL_CLIMB_DIR / "hypothesis_registry.py"), "--export-plan", str(exported_plan)],
            check=True,
            capture_output=True,
        )
        exported_data = json.loads(exported_plan.read_text(encoding="utf-8"))
        assert "sealed_unblinding_key" not in exported_data["campaign"]
        assert "executor_specs" not in exported_data["campaign"]
        assert "placebo" not in json.dumps(exported_data["campaign"]["public_schedule"]).lower()

        # 7. run_inference_opt.py without --dry-run MUST fail BEFORE opening any ColabSession (0 CU spent)
        non_dry = subprocess.run(
            [
                sys.executable,
                str(COLAB_GPU_DIR / "run_inference_opt.py"),
                "--study",
                str(sdir),
                "--statement",
                "Fail before allocating Colab VM",
                "--out-dir",
                str(root / "non_dry"),
                "--report",
                "report.json",
            ],
            capture_output=True,
            text=True,
        )
        assert non_dry.returncode != 0
        assert "refusing to allocate a paid Colab VM" in non_dry.stderr


class InferenceOptAndPlaceboTest(unittest.TestCase):
    def test_alexandria_four_way_and_lambda_math(self) -> None:
        test_alexandria_four_way_and_lambda_math()

    def test_rapid_mlx_convergence_and_footprint_accounting(self) -> None:
        test_rapid_mlx_convergence_and_footprint_accounting()

    def test_placebo_blind_injection_and_fail_closed_audit(self) -> None:
        test_placebo_blind_injection_and_fail_closed_audit()

    def test_inventory_budget_and_end_to_end_local_climb_and_dry_run(self) -> None:
        test_inventory_budget_and_end_to_end_local_climb_and_dry_run()

    def test_audit_hardening_missing_placebo_errored_trials_leakage_and_clustering(self) -> None:
        test_audit_hardening_missing_placebo_errored_trials_leakage_and_clustering()


if __name__ == "__main__":
    unittest.main()

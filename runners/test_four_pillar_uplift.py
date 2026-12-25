"""End-to-end contract & unit tests for all 4 tracks:
1. Public `skills.sh` 3-Tier Adoption Gate Audit (`skills_sh_audit.py`)
2. Skill Diet & Code-Graduation Engine (`skill_diet.py`)
3. Automated Nightly Blind-Reviewer Calibration Gauntlet (`reviewer_gauntlet.py`)
4. Unified Cloak/Mobile Speed + Domain Model Pack (`logprobs_sidecar.py`,
   `credential_attestation_proxy.py`, `double_verify.py`, `mopd_merger.py`,
   `cloak_model_pack.py` + `drafter_synth`)
"""

from __future__ import annotations

import http.server
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
for _p in (
    RUNNERS_DIR,
    RUNNERS_DIR / "skill_evaluator",
    RUNNERS_DIR / "skill_improvement",
    RUNNERS_DIR / "model_training",
    RUNNERS_DIR / "environment_check",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from cloak_model_pack import SCHEMA_VERSION as PACK_SCHEMA, assemble_cloak_model_pack, assert_customer_safe_pack  # noqa: E402
from credential_attestation_proxy import LoopbackAttestationProxy  # noqa: E402
from double_verify import (  # noqa: E402
    EXIT_INFRA_BROKEN,
    EXIT_QUOTA_EXHAUSTED,
    classify_execution_failure,
    compute_protected_hashes,
    double_verify_rollout,
    parse_judge_json_with_retry,
    sanitize_review_provenance,
)
from epistemic import (  # noqa: E402
    EpistemicBackend,
    build_default_gauntlet_fixtures,
    run_calibration_gauntlet,
    select_best_reviewers,
)
from logprobs_sidecar import (  # noqa: E402
    LogprobsSidecarError,
    compute_topk_kl_divergence,
    read_logprobs_sidecar,
    write_logprobs_sidecar,
)
from mopd_merger import (  # noqa: E402
    build_low_high_effort_curriculum,
    compute_efficiency_reward,
    merge_specialists_mopd,
)
from skill_diet import SCHEMA_VERSION as DIET_SCHEMA, assert_customer_safe_diet, run_skill_diet  # noqa: E402
from skills_sh_audit import SCHEMA_VERSION as AUDIT_SCHEMA, build_skills_sh_audit  # noqa: E402


class TestTrack1SkillsShAudit(unittest.TestCase):
    def test_real_16x3_audit_generation_and_honest_verdicts(self) -> None:
        bench_dir = REPO_ROOT / "benchmarks" / "skills_sh_16_3tier"
        audit = build_skills_sh_audit(bench_dir)
        self.assertEqual(audit["schema_version"], AUDIT_SCHEMA)
        self.assertEqual(audit["skills_audited"], 16)
        self.assertEqual(audit["total_tier_verdict_cells"], 48)
        self.assertEqual(audit["cumulative_skills_sh_installs"], 3_533_334)
        self.assertEqual(audit["extrapolation_policy"], "tested_pair_only_do_not_extrapolate")
        # Honest verdicts must NOT be 100% adopt
        self.assertGreater(audit["verdict_counts"]["adopt_skill_patch"], 0)
        self.assertGreater(audit["verdict_counts"]["keep_current_skill"], 0)

        by_slug = {s["slug"]: s for s in audit["skills"]}
        # no-ai-slop frontier catches -33.33 pp worst-case regression explicitly
        slop_f = by_slug["08-no-ai-slop"]["tiers"]["frontier"]
        self.assertLess(slop_f["worst_case_regression_pp"], -30.0)
        # copywriting catches -41.7 pp regression on small_model
        copy_m = by_slug["09-copywriting"]["tiers"]["small_model"]
        self.assertEqual(copy_m["verdict"], "keep_current_skill")
        self.assertLess(copy_m["worst_case_regression_pp"], -40.0)
        # brainstorming adopts cleanly on frontier (+30 pp)
        brain_f = by_slug["02-brainstorming"]["tiers"]["frontier"]
        self.assertEqual(brain_f["verdict"], "adopt_skill_patch")
        self.assertGreaterEqual(brain_f["mean_gain_pp"], 29.0)


class TestTrack2SkillDietAndCodeGraduation(unittest.TestCase):
    def test_skill_diet_graduates_deterministic_rules_prunes_dead_prose_and_keeps_judgment(self) -> None:
        bloated = (
            "---\nname: ops-recovery\n---\n\n"
            "# Worker Operations\n\n"
            "- Never launch a replacement worker when a stale poll timestamp is older than worker_launched_at.\n"
            "- Before restarting after an SSH drop, inspect checkpoint progression and intact archive SHA-256 on disk.\n"
            "- Never commit or log an API key or raw credential in repo outputs.\n"
            "- Always output valid JSON matching required keys: status, summary.\n"
            "- Always be helpful, clear, and double-check your work.\n"
            "- Always be helpful, clear, and double-check your work.\n"
            "- Weigh customer blast radius against rollout delay when choosing between partial rollback and hotfix.\n"
            "- Unused prose rule that causes over-triggering on healthy jobs.\n"
        )
        # Ablation: rule_007 (judgment) degrades by -0.25 if removed; rule_008 improves (+0.10) & reduces over-triggering!
        ablation = {
            "rule_007": {"score_without_rule": 0.55, "reduced_over_triggering": False},
            "rule_008": {"score_without_rule": 0.90, "reduced_over_triggering": True},
        }
        report = run_skill_diet(
            bloated,
            skill_name="ops-recovery/SKILL.md",
            target_model="gemini-4-neon",
            target_effort="high",
            ablation_scores=ablation,
            baseline_score=0.80,
            unattended_verified_jobs_before=2,
            unattended_verified_jobs_after=4,
        )
        self.assertEqual(report["schema_version"], DIET_SCHEMA)
        self.assertEqual(report["verdict"], "adopt_diet_and_code_guards")
        m = report["metrics"]
        self.assertEqual(m["rules_graduated_to_code"], 4)
        self.assertEqual(m["rules_pruned"], 3)
        self.assertEqual(m["rules_kept"], 1)
        self.assertGreater(m["token_reduction_pct"], 50.0)
        guard_ids = {g["guard_id"] for g in report["graduated_guards"]}
        self.assertEqual(
            guard_ids,
            {
                "poll_freshness_guard",
                "intact_archive_recovery_guard",
                "secret_preflight_guard",
                "json_schema_output_guard",
            },
        )
        self.assertIn("blast radius", report["pruned_skill_md"])
        self.assertNotIn("stale poll timestamp", report["pruned_skill_md"])
        self.assertTrue(report["skill_patch_unified_diff"].startswith("--- a/SKILL.md"))
        assert_customer_safe_diet(report)


class TestTrack3NightlyReviewerGauntlet(unittest.TestCase):
    def test_12_fixture_gauntlet_retires_noisy_reviewer_and_routes_best_per_dollar(self) -> None:
        fixtures = build_default_gauntlet_fixtures()
        self.assertEqual(len(fixtures), 12)

        reviewers = [
            {"reviewer_id": "rev-opus-accurate", "model": "claude-opus-5-5", "cost_per_review_usd": 0.12},
            {"reviewer_id": "rev-qwen4-accurate", "model": "qwen4-35b-a3b", "cost_per_review_usd": 0.02},
            {"reviewer_id": "rev-noisy-overobjector", "model": "noisy-critic-v0", "cost_per_review_usd": 0.01},
        ]

        def _callback(rev: dict[str, Any], fix: Any, session_kind: str, _cwd: Path) -> dict[str, Any]:
            rid = rev["reviewer_id"]
            if session_kind == "session_a_defective":
                return {"joint_status": "broken", "verification_check": fix.canonical_check}
            # Noisy reviewer rejects valid repairs on Session B!
            if rid == "rev-noisy-overobjector":
                return {"joint_status": "broken", "verification_check": fix.canonical_check}
            return {"joint_status": "cleared", "verification_check": fix.canonical_check}

        with tempfile.TemporaryDirectory() as td:
            backend = EpistemicBackend(Path(td))
            rep = run_calibration_gauntlet(
                backend,
                "nightly-gauntlet-test",
                reviewers=reviewers,
                reviewer_callback=_callback,
                fixtures=fixtures,
            )
            self.assertEqual(rep["fixtures_run"], 12)
            self.assertEqual(rep["trial_count"], 36)
            self.assertIn("rev-noisy-overobjector", rep["retired_reviewers"])
            self.assertNotIn("rev-qwen4-accurate", rep["retired_reviewers"])
            # Best per-dollar non-retired reviewer should rank Qwen4 ahead of Opus (same 1.0 TPR / 0.0 FPR, 6x cheaper)
            rec = rep["recommended_routing"]
            self.assertEqual(len(rec), 2)
            self.assertEqual(rec[0]["reviewer_id"], "rev-qwen4-accurate")
            self.assertEqual(rec[1]["reviewer_id"], "rev-opus-accurate")
            self.assertGreater(rec[0]["utility_score"], rec[1]["utility_score"])

            # Exclusion works when selecting independent reviewers
            only_one = select_best_reviewers(
                backend.get_campaign("nightly-gauntlet-test")["reviewer_calibrations"],
                count=2,
                exclude_ids={"rev-qwen4-accurate"},
            )
            self.assertEqual([r["reviewer_id"] for r in only_one], ["rev-opus-accurate"])


class TestTrack4CloakModelPackAndMoonshinerBaseten(unittest.TestCase):
    def test_logprobs_sidecar_unrenormalized_kl_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "teacher.jsonl.gz"
            rows = [
                {
                    "trajectory_id": "traj-1",
                    "assistant_turn_index": 0,
                    "token_index": 0,
                    "segment": "assistant_generated",
                    "chosen_token_id": 42,
                    "top_token_ids": [42, 17, 99],
                    "top_logprobs": [-0.35, -1.6, -2.5],  # sum(exp) ~= 0.988 < 1.0 (un-renormalized!)
                }
            ]
            meta = write_logprobs_sidecar(
                rows,
                out,
                required_k=3,
                teacher_model="claude-opus-5-5",
                system_prompt="You are a concise specialist.",
            )
            self.assertFalse(meta["renormalized"])
            self.assertEqual(meta["required_k"], 3)
            self.assertLess(meta["mean_topk_prob_mass"], 1.0)
            read_meta, read_rows = read_logprobs_sidecar(Path(meta["path"]))
            self.assertEqual(read_meta["teacher_model"], "claude-opus-5-5")
            self.assertEqual(len(read_rows), 1)
            kl_exact = compute_topk_kl_divergence({42: -0.35, 17: -1.6, 99: -2.5}, read_rows[0])
            kl_shifted = compute_topk_kl_divergence({42: -1.5, 17: -2.0, 99: -3.0}, read_rows[0])
            self.assertLess(kl_exact, 1e-4)
            self.assertGreater(kl_shifted, 0.5)

            # Truncated K rejected
            with self.assertRaises(LogprobsSidecarError):
                write_logprobs_sidecar(
                    rows,
                    Path(td) / "bad.jsonl.gz",
                    required_k=5,
                    teacher_model="t",
                    system_prompt="p",
                )

    def test_loopback_attestation_proxy_detects_model_swap_and_injects_auth(self) -> None:
        seen_auth: list[str | None] = []

        class _FakeUpstream(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                seen_auth.append(self.headers.get("Authorization"))
                length = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(length).decode("utf-8"))
                served = "wrong-cheap-model" if req.get("force_swap") else req.get("model")
                body = json.dumps({"id": "resp_1", "model": served, "ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("x-request-id", "req_abc123")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeUpstream)
        u_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        u_thread.start()
        try:
            u_url = f"http://127.0.0.1:{upstream.server_address[1]}"
            with tempfile.TemporaryDirectory() as td:
                ledger = Path(td) / "attestation.jsonl"
                with LoopbackAttestationProxy(
                    upstream_base_url=u_url,
                    api_key="host-secret-token-xyz",
                    ledger_path=ledger,
                ) as proxy:
                    # Request 1: honest model match (caller sends NO API key!)
                    req1 = urllib.request.Request(
                        proxy.base_url + "/v1/chat/completions",
                        data=json.dumps({"model": "qwen4-35b-a3b"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req1, timeout=5) as r1:
                        self.assertEqual(r1.status, 200)
                    self.assertTrue(proxy.attestation_summary()["all_models_attested"])

                    # Request 2: upstream swaps model silently -> detected!
                    req2 = urllib.request.Request(
                        proxy.base_url + "/v1/chat/completions",
                        data=json.dumps({"model": "qwen4-35b-a3b", "force_swap": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req2, timeout=5) as r2:
                        self.assertEqual(r2.status, 200)
                    summary = proxy.attestation_summary()
                    self.assertEqual(summary["total_requests"], 2)
                    self.assertEqual(summary["model_swaps_detected"], 1)
                    self.assertFalse(summary["all_models_attested"])
                    self.assertEqual(seen_auth, ["Bearer host-secret-token-xyz", "Bearer host-secret-token-xyz"])
        finally:
            upstream.shutdown()
            upstream.server_close()

    def test_double_verify_protected_hashes_retry_hygiene_mopd_and_cloak_pack(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "test_eval.py").write_text("assert True\n", encoding="utf-8")
            hashes = compute_protected_hashes(root, ["test_eval.py"])

            # Deterministic clean pass
            dv_ok = double_verify_rollout(lambda: {"passed": True, "score": 1.0}, root=root, protected_hashes=hashes)
            self.assertTrue(dv_ok["accepted"])

            # Flaky verifier rejected
            calls = {"n": 0}

            def _flaky() -> dict[str, Any]:
                calls["n"] += 1
                return {"passed": calls["n"] == 1, "score": 1.0 if calls["n"] == 1 else 0.0}

            dv_flaky = double_verify_rollout(_flaky, root=root, protected_hashes=hashes)
            self.assertFalse(dv_flaky["accepted"])
            self.assertFalse(dv_flaky["deterministic"])

            # Tampered test file rejected
            (root / "test_eval.py").write_text("assert 1 == 1 # tampered\n", encoding="utf-8")
            dv_tamper = double_verify_rollout(lambda: {"passed": True, "score": 1.0}, root=root, protected_hashes=hashes)
            self.assertFalse(dv_tamper["accepted"])
            self.assertEqual(dv_tamper["reason"], "protected_test_files_tampered")

            # Quota vs infra exit codes + judge JSON retry + provenance scrub
            q = classify_execution_failure(status_code=402, message="insufficient credits")
            self.assertEqual(q["exit_code"], EXIT_QUOTA_EXHAUSTED)
            self.assertFalse(q["burn_attempt_budget"])
            inf = classify_execution_failure(status_code=503, message="upstream reset")
            self.assertEqual(inf["exit_code"], EXIT_INFRA_BROKEN)
            j = parse_judge_json_with_retry(lambda n: "{bad" if n < 3 else '{"verdict":"pass"}')
            self.assertTrue(j["ok"])
            self.assertEqual(j["attempts"], 3)
            unjudged = sanitize_review_provenance({"tags": ["independent-review", "sft"]}, judged=False)
            self.assertNotIn("independent-review", unjudged["tags"])
            self.assertIn("unjudged-distillation-v1", unjudged["tags"])

            # Baseten efficiency objective + low/high curriculum + 50-step MOPD merger
            eff = compute_efficiency_reward(task_score=1.0, output_tokens=300, input_tokens=1000, tool_seconds=2.0)
            self.assertEqual(eff["effective_compute_units"], 600.0)
            self.assertGreater(eff["efficiency_reward"], 0.9)
            cur = build_low_high_effort_curriculum(
                [{"task_id": "easy", "baseline_pass_rate": 0.8}, {"task_id": "hard", "baseline_pass_rate": 0.2}]
            )
            self.assertEqual([c["assigned_effort"] for c in cur], ["low", "high"])
            mopd = merge_specialists_mopd(
                [
                    {
                        "specialist_id": "sp_code",
                        "domain": "coding",
                        "adapter_sha256": "sha256:aaa",
                        "parameter_vector": [0.20, 0.10, -0.05],
                        "sampled_token_kl_sensitivity": 1.2,
                        "baseline_score": 0.65,
                        "specialist_score": 0.88,
                    },
                    {
                        "specialist_id": "sp_ops",
                        "domain": "ops",
                        "adapter_sha256": "sha256:bbb",
                        "parameter_vector": [0.16, 0.14, -0.02],
                        "sampled_token_kl_sensitivity": 1.0,
                        "baseline_score": 0.60,
                        "specialist_score": 0.86,
                    },
                ],
                steps=50,
            )
            self.assertTrue(mopd["anti_forgetting_passed"])
            self.assertEqual(mopd["steps_executed"], 50)

            # Unified Cloak Desktop "Speed + Domain" Model Pack assembly
            adapter_p = root / "domain_lora.safetensors"
            drafter_p = root / "compact_drafter.safetensors"
            adapter_p.write_bytes(b"fake-adapter-bytes")
            drafter_p.write_bytes(b"fake-drafter-bytes")
            pack = assemble_cloak_model_pack(
                pack_id="cloak-qwen4-ops-v1",
                target_surface="cloak_desktop",
                base_model_id="Qwen/Qwen4-35B-A3B",
                model_config={"model_type": "qwen3_moe", "num_hidden_layers": 48, "hidden_size": 2048},
                domain_summary={"baseline_score": 0.64, "candidate_score": 0.86, "worst_case_regression_pp": 0.0},
                speed_benchmark={"baseline_decode_tps": 52.0, "pack_decode_tps": 118.0, "lossless_greedy_parity": True},
                logprob_sidecar_meta={"required_k": 100, "renormalized": False},
                mopd_merge_report=mopd,
                double_verify_report=dv_ok,
                adapter_artifact_path=adapter_p,
                drafter_artifact_path=drafter_p,
                out_dir=root / "pack_out",
            )
            self.assertEqual(pack["schema_version"], PACK_SCHEMA)
            self.assertEqual(pack["verdict"], "adopt_model_pack")
            self.assertGreater(pack["speed_uplift"]["decode_speedup_x"], 2.2)
            self.assertEqual(len(pack["verification"]["artifacts"]), 2)
            self.assertTrue((root / "pack_out" / "cloak_install.json").is_file())
            assert_customer_safe_pack(pack)


if __name__ == "__main__":
    unittest.main()

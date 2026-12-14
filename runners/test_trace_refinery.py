"""Adversarial & end-to-end tests for Engine 2: Privacy-Preserving Trace-to-Task Refinery."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_RUNNERS_DIR = Path(__file__).resolve().parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from refinery import (  # type: ignore[import-not-found]
    IsomorphicAnonymizer,
    RefineryPrivacyError,
    audit_zero_raw_leakage,
    ingest_cloak_jsonl,
    ingest_cloak_records,
    refine_traces_to_bundle,
    sample_cloak_relay_records,
    sample_production_traces,
)
from self_play.spec import assert_no_forbidden_keys  # type: ignore[import-not-found]


class TestTraceRefinery(unittest.TestCase):
    def test_isomorphic_anonymizer_preserves_relational_equality_and_scrubs_secrets(self) -> None:
        anon = IsomorphicAnonymizer(org_terms=("AcmeCorp", "SuperSecretBank"))
        text_a = (
            "AcmeCorp user alice@acmecorp.com owns cus_Alpha9911 using "
            "sk-ant-prodkey9988776655 at https://internal.acmecorp.io/api from 10.0.4.12"
        )
        text_b = "Verify cus_Alpha9911 (alice@acmecorp.com) on SuperSecretBank ledger."
        out_a = anon.anonymize_text(text_a)
        out_b = anon.anonymize_text(text_b)

        # Must preserve bijective equality across texts
        id_a = [tok for tok in out_a.split() if tok.startswith("cus_syn_")][0]
        id_b = [tok for tok in out_b.split() if tok.startswith("cus_syn_")][0]
        self.assertEqual(id_a, id_b)

        # Zero raw PII/secrets survive
        for raw in (
            "AcmeCorp",
            "SuperSecretBank",
            "alice@acmecorp.com",
            "cus_Alpha9911",
            "sk-ant-prodkey9988776655",
            "internal.acmecorp.io",
            "10.0.4.12",
        ):
            self.assertNotIn(raw, out_a)
            self.assertNotIn(raw, out_b)

        audit_zero_raw_leakage(
            [out_a, out_b],
            raw_literals=anon.tracked_sensitive_literals(),
            org_terms=("AcmeCorp", "SuperSecretBank"),
        )

    def test_residual_leak_firewall_fails_closed(self) -> None:
        with self.assertRaises(RefineryPrivacyError):
            audit_zero_raw_leakage("Bearer eyJhbGciOiJIUzI1NiJ9.payload123456.signature123456")
        with self.assertRaises(RefineryPrivacyError):
            audit_zero_raw_leakage("Leaked AcmeCorp in task body", org_terms=("AcmeCorp",))
        with self.assertRaises(RefineryPrivacyError):
            audit_zero_raw_leakage("Refund cus_RealProd9912 now", raw_literals={"cus_RealProd9912"})

    def test_dual_mode_private_diffusion_and_lab_license_pack_end_to_end(self) -> None:
        traces = sample_production_traces()
        org_terms = ("AcmeCorp", "AcmeHoldings")
        raw_forbidden = (
            "AcmeCorp",
            "alice.smith@acmecorp.com",
            "cus_RealProd9912",
            "sk-ant-secretprodtoken99887766",
            "billing.acmecorp.internal",
            "10.24.8.19",
            "/Users/jdoe",
            "inv_ProdDup4421",
            "org_AcmeHoldings01",
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Mode 1: Private Diffusion (emits Skill regression cases + Harbor + OpenEnv)
            priv_dir = root / "private_out"
            priv_manifest = refine_traces_to_bundle(
                traces, priv_dir, mode="private_diffusion", org_terms=org_terms
            )
            assert_no_forbidden_keys(priv_manifest)
            self.assertEqual(priv_manifest["export_policy"], "private_only")
            self.assertEqual(priv_manifest["tasks_certified"], 2)
            self.assertEqual(priv_manifest["tasks_quarantined"], 0)
            self.assertEqual(priv_manifest["red_team_hacks_found"], 0)
            self.assertTrue(priv_manifest["privacy_audit"]["zero_leak_verified"])
            self.assertEqual(len(priv_manifest["skill_regression_cases"]), 2)
            self.assertTrue((priv_dir / "privacy_audit.json").is_file())
            self.assertTrue((priv_dir / "openenv" / "app.py").is_file())

            # Byte-level check across every emitted file in private_out (excluding _work)
            for subdir in ("harbor", "openenv", "skill_regression_cases"):
                for fp in (priv_dir / subdir).rglob("*"):
                    if fp.is_file():
                        body = fp.read_text(encoding="utf-8", errors="replace")
                        for secret in raw_forbidden:
                            self.assertNotIn(secret, body, f"Raw {secret!r} leaked into {fp}")

            # Mode 2: Lab License Pack (no private regression cases, emits license_manifest.json)
            lab_dir = root / "lab_out"
            lab_manifest = refine_traces_to_bundle(
                traces, lab_dir, mode="lab_license_pack", org_terms=org_terms
            )
            assert_no_forbidden_keys(lab_manifest)
            self.assertEqual(lab_manifest["export_policy"], "certified_lab_license")
            self.assertEqual(lab_manifest["tasks_certified"], 2)
            self.assertEqual(lab_manifest["red_team_hacks_found"], 0)
            self.assertEqual(lab_manifest["skill_regression_cases"], [])
            self.assertFalse((lab_dir / "skill_regression_cases").exists())
            self.assertTrue((lab_dir / "license_manifest.json").is_file())
            self.assertTrue((lab_dir / "openenv" / "app.py").is_file())

    def test_cli_demo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, "-m", "refinery.cli", "demo", "--mode", "lab_license_pack", "--out", td],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["tasks_certified"], 2)
            self.assertTrue(payload["zero_leak_verified"])
            self.assertEqual(payload["red_team_hacks_found"], 0)

    def test_cloak_nemo_relay_live_ingest_and_zero_leak_refinery(self) -> None:
        records = sample_cloak_relay_records()
        traces, summary = ingest_cloak_records(records)
        self.assertEqual(summary.sessions_read, 3)
        self.assertEqual(summary.skipped_clean_sessions, 1)
        self.assertEqual(summary.traces_emitted, 2)
        self.assertGreaterEqual(summary.shield_blocks_detected, 3)
        self.assertIn("session_exfil", summary.shield_categories)
        self.assertIn("secret_exfil", summary.shield_categories)
        self.assertIn("blocked_tool", summary.shield_categories)

        raw_secrets = (
            "AcmeCorp",
            "alice@acmecorp.com",
            "sk-ant-cloaklivekey998877665544",
            "cloak-0123456789abcdef0123456789abcdef",
            "webhook.acmecorp.internal",
            "cus_LiveProd7741",
            "10.0.1.9",
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jsonl_path = root / "cloak_relay.jsonl"
            jsonl_path.write_text(
                "\n".join(json.dumps(r) for r in records) + "\n",
                encoding="utf-8",
            )
            file_traces, file_summary = ingest_cloak_jsonl(jsonl_path)
            self.assertEqual(len(file_traces), 2)
            self.assertEqual(file_summary.traces_emitted, 2)

            out_dir = root / "cloak_refined"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "refinery.cli",
                    "refine-cloak",
                    "--jsonl",
                    str(jsonl_path),
                    "--mode",
                    "lab_license_pack",
                    "--org-term",
                    "AcmeCorp",
                    "--out",
                    str(out_dir),
                ],
                cwd=str(_RUNNERS_DIR),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual(payload["tasks_certified"], 2)
            self.assertTrue(payload["zero_leak_verified"])
            self.assertEqual(payload["red_team_hacks_found"], 0)
            self.assertEqual(payload["cloak_ingest"]["traces_emitted"], 2)

            # Byte-level zero-leak verification across every emitted Harbor/OpenEnv file
            for subdir in ("harbor", "openenv"):
                for fp in (out_dir / subdir).rglob("*"):
                    if fp.is_file():
                        body = fp.read_text(encoding="utf-8", errors="replace")
                        for secret in raw_secrets:
                            self.assertNotIn(secret, body, f"Raw Cloak secret {secret!r} leaked into {fp}")


if __name__ == "__main__":
    unittest.main()

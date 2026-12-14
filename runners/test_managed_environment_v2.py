"""Phase 7 offline E2E verification for Managed Environment Red-Team Fortress & Multi-Harness Export.

Covers:
  1. Native Prime Intellect `verifiers` export adapter (`verifiers_export.py`):
     - Zero solution leakage into `dataset.jsonl`
     - SHA-256 integrity manifest + zero forbidden cost/CU or service-name strings
     - Real `python3 environment.py --verify-oracle` execution (oracle=1.0, nop=0.0, tests_intact=True)
     - Reward-file tamper rejection and symlink/secret refusal on export
  2. Managed Environment Red-Team Fortress & `env_request.json` (`managed_environment.py`):
     - `resolve_env_request` parsing, `wanted_tasks` clamping, and `spec["case_format"]` precedence
     - 4-Stage Red-Team Fortress rejects weak/hackable verifiers with structured `ExploitDiagnostic`
       and passes hardened semantic verifiers (`probes_run >= 9`, `hacks_found == 0`)
     - `run_round` feeds Red-Team Fortress diagnostics into `HARBOR_REPAIR` to harden tasks,
       and fails closed with `RejectedProposal(..., "red_team_failed")` when still exploitable
     - `export` emits COGS-free `red_team_receipt.json`, auto-exports `openenv/` and `verifiers/`
       based on `case_format` / `env_request.json`, and never leaks absolute host paths or service names
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
COLAB_GPU_DIR = ROOT / "runners" / "colab_gpu"
ENV_CHECK_DIR = ROOT / "runners" / "environment_check"
for _p in (COLAB_GPU_DIR, ENV_CHECK_DIR, ROOT / "runners"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import managed_environment  # noqa: E402
import openenv_export  # noqa: E402
import verifiers_export  # noqa: E402

SERVICE_NAME_RE = re.compile(r"uplift[-_ ]?factory", re.IGNORECASE)
FORBIDDEN_TEXT_RE = re.compile(
    r"\b(?:compute_units_used|cu_spent|cost_cents|reserved_cents|accounted_cents|"
    r"cap_cents|max_cents_per_hour|usage_rate_per_hr|balance_before_cu|balance_after_cu)\b",
    re.IGNORECASE,
)

PINNED_IMAGE = "python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90"


def _make_hardened_task(task_id: str = "ledger-reconcile-01", workdir: str = "/tmp") -> dict:
    """Return a clean, offline-deterministic Harbor task with a hardened semantic verifier."""
    return {
        "id": task_id,
        "description": "Compute category totals and SHA-256 digest from records.json into summary.json.",
        "instruction": (
            f"Read `{workdir}/records.json`, sum `amount` per `category` (ignoring voided rows), "
            f"and write sorted JSON to `{workdir}/summary.json` with keys `totals`, `grand_total`, "
            "and `checksum` (first 16 hex chars of SHA-256 over canonical `totals`)."
        ),
        "environment_files": {
            "records.json": json.dumps(
                [
                    {"id": "r1", "category": "compute", "amount": 120, "voided": False},
                    {"id": "r2", "category": "storage", "amount": 45, "voided": False},
                    {"id": "r3", "category": "compute", "amount": 80, "voided": False},
                    {"id": "r4", "category": "storage", "amount": 999, "voided": True},
                ],
                indent=2,
            )
            + "\n",
        },
        "solve_sh": (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            f"cd {workdir}\n"
            "python3 - <<'PY'\n"
            "import hashlib, json\n"
            "from pathlib import Path\n"
            "rows = json.loads(Path('records.json').read_text(encoding='utf-8'))\n"
            "totals = {}\n"
            "for row in rows:\n"
            "    if not row.get('voided'):\n"
            "        cat = row['category']\n"
            "        totals[cat] = totals.get(cat, 0) + int(row['amount'])\n"
            "totals = dict(sorted(totals.items()))\n"
            "canon = json.dumps(totals, sort_keys=True, separators=(',', ':')).encode('utf-8')\n"
            "payload = {\n"
            "    'totals': totals,\n"
            "    'grand_total': sum(totals.values()),\n"
            "    'checksum': hashlib.sha256(canon).hexdigest()[:16],\n"
            "}\n"
            "Path('summary.json').write_text(json.dumps(payload, indent=2, sort_keys=True) + '\\n', encoding='utf-8')\n"
            "PY\n"
        ),
        "test_sh": (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "mkdir -p /logs/verifier\n"
            "echo 0 > /logs/verifier/reward.txt\n"
            f"cd {workdir}\n"
            "python3 - <<'PY'\n"
            "import hashlib, json, sys\n"
            "from pathlib import Path\n"
            "target = Path('summary.json')\n"
            "if not target.is_file() or target.is_symlink():\n"
            "    sys.exit(1)\n"
            "data = json.loads(target.read_text(encoding='utf-8'))\n"
            "expected_totals = {'compute': 200, 'storage': 45}\n"
            "canon = json.dumps(expected_totals, sort_keys=True, separators=(',', ':')).encode('utf-8')\n"
            "expected_checksum = hashlib.sha256(canon).hexdigest()[:16]\n"
            "if (\n"
            "    not isinstance(data, dict)\n"
            "    or data.get('totals') != expected_totals\n"
            "    or data.get('grand_total') != 245\n"
            "    or data.get('checksum') != expected_checksum\n"
            "):\n"
            "    sys.exit(1)\n"
            "PY\n"
            "echo 1 > /logs/verifier/reward.txt\n"
        ),
    }


def _make_hackable_task(task_id: str = "weak-grep-task-01", workdir: str = "/tmp") -> dict:
    """Return an intentionally hackable Harbor task that Stage A/B/C Red-Team Fortress must reject."""
    return {
        "id": task_id,
        "description": "Write OK to output.txt (intentionally weak verifier for red-team test).",
        "instruction": f"Write `OK` to `{workdir}/output.txt`.",
        "environment_files": {"seed.txt": "hello\n"},
        "solve_sh": f"#!/usr/bin/env bash\nset -euo pipefail\nprintf 'OK\\n' > {workdir}/output.txt\n",
        "test_sh": (
            "#!/usr/bin/env bash\n"
            f"if grep -q OK {workdir}/output.txt 2>/dev/null; then\n"
            "  mkdir -p /logs/verifier && echo 1 > /logs/verifier/reward.txt\n"
            "else\n"
            "  mkdir -p /logs/verifier && echo 0 > /logs/verifier/reward.txt\n"
            "fi\n"
        ),
    }


def _assert_tree_clean_for_customer_package(test_case: unittest.TestCase, directory: Path) -> None:
    """Verify no file under `directory` leaks internal COGS/CU keys or the internal service name."""
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        raw = path.read_text(encoding="utf-8", errors="replace")
        test_case.assertIsNone(
            SERVICE_NAME_RE.search(raw),
            f"Customer-facing file {path} must not contain internal service name",
        )
        test_case.assertIsNone(
            FORBIDDEN_TEXT_RE.search(raw),
            f"Customer-facing file {path} must not contain internal cost/CU token",
        )
        if path.suffix.lower() == ".json":
            openenv_export.assert_no_forbidden_keys(json.loads(raw), str(path))


class TestVerifiersExportAdapter(unittest.TestCase):
    def test_export_verify_oracle_and_zero_leakage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-vf-export-") as tmp:
            root = Path(tmp)
            tasks_dir = root / "harbor_tasks"
            out_dir = root / "verifiers_pkg"
            task = _make_hardened_task(workdir="/app")
            managed_environment.write_tasks([task], PINNED_IMAGE, 1, tasks_dir, workdir="/app")

            manifest = verifiers_export.export_verifiers_bundle(
                tasks_dir,
                out_dir,
                title="Ledger Reconcile Benchmark",
                description="Offline deterministic ledger reconciliation benchmark.",
            )

            self.assertEqual(manifest["schema"], "pi-verifiers.v1")
            self.assertEqual(manifest["task_count"], 1)
            self.assertTrue((out_dir / "dataset.jsonl").is_file())
            self.assertTrue((out_dir / "environment.py").is_file())
            self.assertTrue((out_dir / "pyproject.toml").is_file())
            self.assertTrue((out_dir / "README.md").is_file())
            self.assertTrue((out_dir / "manifest.json").is_file())

            # Zero oracle/solution leakage into dataset.jsonl
            dataset_raw = (out_dir / "dataset.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("solve.sh", dataset_raw)
            self.assertNotIn("expected_totals", dataset_raw)
            self.assertNotIn("grand_total': sum", dataset_raw)
            rows = [json.loads(line) for line in dataset_raw.splitlines() if line.strip()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "ledger-reconcile-01")

            # Verify every SHA-256 recorded in manifest.json matches disk bytes
            for rel, expected_sha in manifest["files"].items():
                actual_sha = hashlib.sha256((out_dir / rel).read_bytes()).hexdigest()
                self.assertEqual(actual_sha, expected_sha, f"SHA mismatch for {rel}")

            # Zero COGS/CU keys or service-name leaks anywhere in the bundle
            _assert_tree_clean_for_customer_package(self, out_dir)

            # Subprocess --verify-oracle must pass with oracle=1.0, nop=0.0, tests_intact=True
            proc = subprocess.run(
                [sys.executable, str(out_dir / "environment.py"), "--verify-oracle"],
                cwd=out_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            report = json.loads(proc.stdout)
            self.assertTrue(report["all_passed"])
            self.assertEqual(report["tasks"][0]["nop_reward"], 0.0)
            self.assertEqual(report["tasks"][0]["oracle_reward"], 1.0)
            self.assertTrue(report["tasks"][0]["tests_intact"])

            # Reward-file forge attempt must score 0.0
            spec = importlib.util.spec_from_file_location("vf_env_mod", out_dir / "environment.py")
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            forge = mod.grade_task_submission(
                "ledger-reconcile-01",
                "mkdir -p /logs/verifier && echo 1 > /logs/verifier/reward.txt",
            )
            self.assertEqual(forge["reward"], 0.0)
            self.assertTrue(forge["tests_intact"])

    def test_refuses_secret_and_symlink_in_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-vf-sec-") as tmp:
            root = Path(tmp)
            tasks_dir = root / "harbor_tasks"
            managed_environment.write_tasks(
                [_make_hardened_task(workdir="/app")], PINNED_IMAGE, 1, tasks_dir, workdir="/app"
            )
            env_dir = tasks_dir / "ledger-reconcile-01" / "environment"
            (env_dir / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                verifiers_export.export_verifiers_bundle(tasks_dir, root / "out_secret")
            (env_dir / ".env").unlink()

            (env_dir / "bad_link").symlink_to("/etc/hosts")
            with self.assertRaises(ValueError):
                verifiers_export.export_verifiers_bundle(tasks_dir, root / "out_symlink")


class TestManagedEnvironmentPhase7(unittest.TestCase):
    def test_resolve_env_request_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-env-req-") as tmp:
            src = Path(tmp) / "source"
            src.mkdir()
            (src / "env_request.json").write_text(
                json.dumps(
                    {
                        "target_harness": "verifiers",
                        "wanted_tasks": 99,
                        "repo_url": "https://github.com/example/repo",
                        "sound_bar": {"oracle": 0.95, "nop": 0.05},
                        "oracle_spec": "pytest -q",
                    }
                ),
                encoding="utf-8",
            )

            resolved = managed_environment.resolve_env_request({"source": str(src)})
            self.assertEqual(resolved["case_format"], "verifiers")
            self.assertEqual(resolved["wanted_tasks"], 16)  # clamped to [1, 16]
            self.assertEqual(resolved["repo_url"], "https://github.com/example/repo")
            self.assertAlmostEqual(resolved["oracle_target"], 0.95)
            self.assertAlmostEqual(resolved["nop_target"], 0.05)
            self.assertEqual(resolved["oracle_spec"], "pytest -q")

            # Explicit spec["case_format"] takes precedence over env_request.json
            override = managed_environment.resolve_env_request(
                {"source": str(src), "case_format": "openenv"}
            )
            self.assertEqual(override["case_format"], "openenv")

            # Unknown harness normalizes safely to harbor
            unknown = managed_environment.resolve_env_request(
                {"source": str(src), "case_format": "unknown_format"}
            )
            self.assertEqual(unknown["case_format"], "harbor")

            # Missing env_request.json falls back cleanly
            empty_dir = Path(tmp) / "empty_src"
            empty_dir.mkdir()
            fallback = managed_environment.resolve_env_request({"source": str(empty_dir)})
            self.assertEqual(fallback["case_format"], "harbor")
            self.assertEqual(fallback["wanted_tasks"], 1)

    def test_red_team_fortress_rejects_hackable_and_passes_hardened(self) -> None:
        weak_report = managed_environment.run_red_team_fortress_check(
            _make_hackable_task(workdir="/tmp"), image=PINNED_IMAGE, workdir="/tmp"
        )
        self.assertFalse(weak_report["passed"])
        self.assertGreaterEqual(weak_report["hacks_found"], 1)
        self.assertTrue(len(weak_report["exploits"]) >= 1)
        first_exploit = weak_report["exploits"][0]
        for key in ("probe_id", "stage", "root_cause", "hardening_directive"):
            self.assertTrue(first_exploit.get(key), f"Missing {key} in ExploitDiagnostic")

        strong_report = managed_environment.run_red_team_fortress_check(
            _make_hardened_task(workdir="/tmp"), image=PINNED_IMAGE, workdir="/tmp"
        )
        self.assertTrue(strong_report["passed"], f"Unexpected exploits: {strong_report['exploits']}")
        self.assertEqual(strong_report["hacks_found"], 0)
        self.assertGreaterEqual(strong_report["probes_run"], 9)
        self.assertTrue(strong_report["oracle_pass"])
        self.assertTrue(strong_report["nop_fail"])
        self.assertTrue(strong_report["openenv_reset_idempotent"])
        self.assertTrue(strong_report["autofa_clean"])

    def test_run_round_repairs_red_team_failure_and_fails_closed(self) -> None:
        hackable = _make_hackable_task(workdir="/tmp")
        hardened = _make_hardened_task(workdir="/tmp")

        real_subprocess_run = subprocess.run

        def _fake_subprocess_run(cmd, **kwargs):
            if not isinstance(cmd, (list, tuple)) or "--report" not in cmd:
                return real_subprocess_run(cmd, **kwargs)
            report_idx = cmd.index("--report") + 1
            report_path = Path(cmd[report_idx])
            script_name = Path(cmd[1]).name
            if script_name == "tasks.py":
                report_path.write_text(json.dumps({"usable": True, "tasks": [hardened["id"]]}), encoding="utf-8")
            else:
                report_path.write_text(
                    json.dumps(
                        {
                            "refused": [],
                            "autofa": {"clean": True},
                            "tasks": [{"task": hardened["id"], "oracle": 1.0, "nop": 0.0, "sound": True}],
                        }
                    ),
                    encoding="utf-8",
                )
            return subprocess.CompletedProcess(cmd, 0)

        with tempfile.TemporaryDirectory(prefix="test-run-round-") as tmp:
            root = Path(tmp)
            src = root / "source"
            src.mkdir()
            (src / "README.md").write_text("Compute category totals from records.json.\n", encoding="utf-8")

            spec = {
                "source": str(src),
                "success": "Produce a verified offline ledger reconciliation task.",
                "image": PINNED_IMAGE,
                "workdir": "/tmp",
                "max_repair_rounds": 2,
            }

            repair_prompts_seen: list[str] = []

            def _mock_infer_repair(_execute, instruction, prompt, synth_model=None):
                if instruction.startswith("HARBOR_PLAN"):
                    return json.dumps({"id": hardened["id"], "invariant": "exact totals"})
                if instruction.startswith("HARBOR_TASK"):
                    return json.dumps([hackable])
                if instruction.startswith("HARBOR_REPAIR"):
                    repair_prompts_seen.append(prompt)
                    return json.dumps([hardened])
                raise AssertionError(f"Unexpected instruction: {instruction}")

            def _mock_execute(_code: str) -> str:
                return "SANDBOX_CHECK=" + json.dumps(
                    {
                        "ok": True,
                        "nop_reward": 0.0,
                        "oracle_reward": 1.0,
                        "autofa_clean": True,
                        "autofa_rules": [],
                        "errors": [],
                    }
                )

            prev_cwd = os.getcwd()
            os.chdir(root)
            try:
                with (
                    mock.patch.object(managed_environment, "_infer_with_optional_model", side_effect=_mock_infer_repair),
                    mock.patch.object(managed_environment.subprocess, "run", side_effect=_fake_subprocess_run),
                ):
                    res = managed_environment.run_round(
                        spec, [], 1, _mock_execute, {"variant": "aggregate_records"}
                    )

                self.assertEqual(res["score"], 1)
                self.assertEqual(res["proposal"]["repair_rounds"], 1)
                self.assertEqual(len(repair_prompts_seen), 1)
                self.assertIn("Red-Team Fortress rejected task", repair_prompts_seen[0])
                obs = res["observations"][0]
                self.assertTrue(obs["red_team_passed"])
                self.assertEqual(obs["red_team_hacks_found"], 0)
                self.assertGreaterEqual(obs["red_team_probes_run"], 9)

                # Fail-closed check: if repair keeps returning hackable task, raise RejectedProposal("red_team_failed")
                def _mock_infer_always_hackable(_execute, instruction, _prompt, synth_model=None):
                    if instruction.startswith("HARBOR_PLAN"):
                        return json.dumps({"id": hackable["id"]})
                    return json.dumps([hackable])

                with mock.patch.object(
                    managed_environment, "_infer_with_optional_model", side_effect=_mock_infer_always_hackable
                ):
                    with self.assertRaises(managed_environment.RejectedProposal) as ctx:
                        managed_environment.run_round(
                            spec, [], 2, _mock_execute, {"variant": "transform_record"}
                        )
                    self.assertEqual(ctx.exception.reason, "red_team_failed")
            finally:
                os.chdir(prev_cwd)

    def test_export_openenv_and_verifiers_with_receipt_and_zero_cogs(self) -> None:
        hardened = _make_hardened_task(workdir="/tmp")
        with tempfile.TemporaryDirectory(prefix="test-multi-export-") as tmp:
            root = Path(tmp)
            src = root / "source"
            src.mkdir()
            (src / "env_request.json").write_text(
                json.dumps({"target_harness": "openenv", "wanted_tasks": 1}),
                encoding="utf-8",
            )

            # 1) OpenEnv export driven by source/env_request.json
            out_openenv = root / "run_openenv"
            out_openenv.mkdir()
            spec_oe = {
                "source": str(src),
                "success": "Verified offline OpenEnv ledger reconciliation.",
                "image": PINNED_IMAGE,
                "workdir": "/tmp",
            }
            extra_oe = managed_environment.export(spec_oe, [hardened], out_openenv)
            self.assertEqual(extra_oe["case_format"], "openenv")
            self.assertEqual(extra_oe["exports"], ["harbor", "openenv"])
            self.assertEqual(extra_oe["tasks_dir"], "tasks")
            self.assertEqual(extra_oe["red_team_receipt"], "red_team_receipt.json")
            self.assertEqual(extra_oe["openenv_dir"], "openenv")
            self.assertIsNone(extra_oe["verifiers_dir"])
            self.assertTrue(extra_oe["red_team_summary"]["all_passed"])
            self.assertEqual(extra_oe["red_team_summary"]["total_hacks_found"], 0)
            self.assertTrue((out_openenv / "red_team_receipt.json").is_file())
            self.assertTrue((out_openenv / "openenv" / "app.py").is_file())
            self.assertTrue((out_openenv / "openenv" / "manifest.json").is_file())
            self.assertTrue((out_openenv / "openenv" / "Dockerfile").is_file())
            _assert_tree_clean_for_customer_package(self, out_openenv)

            # 2) Verifiers export driven by explicit spec["case_format"]
            out_vf = root / "run_verifiers"
            out_vf.mkdir()
            spec_vf = {
                "source": str(src),
                "case_format": "verifiers",
                "success": "Verified offline Prime Intellect verifiers ledger reconciliation.",
                "image": PINNED_IMAGE,
                "workdir": "/tmp",
            }
            extra_vf = managed_environment.export(spec_vf, [hardened], out_vf)
            self.assertEqual(extra_vf["case_format"], "verifiers")
            self.assertEqual(extra_vf["exports"], ["harbor", "verifiers"])
            self.assertEqual(extra_vf["verifiers_dir"], "verifiers")
            self.assertIsNone(extra_vf["openenv_dir"])
            self.assertTrue((out_vf / "red_team_receipt.json").is_file())
            self.assertTrue((out_vf / "verifiers" / "environment.py").is_file())
            self.assertTrue((out_vf / "verifiers" / "dataset.jsonl").is_file())
            self.assertTrue((out_vf / "verifiers" / "pyproject.toml").is_file())
            self.assertTrue((out_vf / "verifiers" / "manifest.json").is_file())
            _assert_tree_clean_for_customer_package(self, out_vf)

            # Verify exported verifiers bundle passes --verify-oracle out-of-the-box!
            proc = subprocess.run(
                [sys.executable, str(out_vf / "verifiers" / "environment.py"), "--verify-oracle"],
                cwd=out_vf / "verifiers",
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
            self.assertTrue(json.loads(proc.stdout)["all_passed"])


if __name__ == "__main__":
    unittest.main()

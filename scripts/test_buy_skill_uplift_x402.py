#!/usr/bin/env python3
"""Unit tests for scripts/buy_skill_uplift_x402.py (EIP-3009, Tempo TIP-20 MPP, --wait, safety caps)."""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import buy_skill_uplift_x402 as cli  # noqa: E402

TEST_KEY = "0x" + "11" * 32
TREASURY = "0x0cb27e883e207905ad2a94f9b6ef0c7a99223c37"
BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
TEMPO_USDCE = "0x20c000000000000000000000b9537d11c60e8b50"


class TestBuySkillUpliftX402(unittest.TestCase):
    def test_tip20_transfer_with_memo_encoding(self):
        memo = "0x" + "ab" * 32
        data = cli.encode_tip20_transfer_with_memo(TREASURY, 1_000_000, memo)
        self.assertTrue(data.startswith("0x95777d59"))
        # 4-byte selector + 3 * 32-byte words = 100 bytes = 200 hex chars + "0x"
        self.assertEqual(len(data), 2 + 200)
        self.assertEqual(data[10:74], "0" * 24 + TREASURY.removeprefix("0x").lower())
        self.assertEqual(int(data[74:138], 16), 1_000_000)
        self.assertEqual(data[138:202], "ab" * 32)

    def test_x402_eip3009_signature_and_schema(self):
        Account, encode_typed_data = cli._try_import_eth_account()
        if Account is None:
            self.skipTest("eth-account not installed in current interpreter (run via `uv run`)")
        req = {
            "scheme": "exact",
            "network": "eip155:8453",
            "amount": "1000000",
            "asset": BASE_USDC,
            "payTo": TREASURY,
            "maxTimeoutSeconds": 300,
            "extra": {"name": "USD Coin", "version": "2"},
        }
        resource = {"url": "https://regents.sh/api/v1/techtree/skills/uplift/x402"}
        header_b64, payment_obj, payer = cli.sign_x402_eip3009(
            req, resource, TEST_KEY, now=1_765_000_000, nonce_hex="0x" + "33" * 32
        )
        decoded = json.loads(base64.b64decode(header_b64).decode("utf-8"))
        self.assertEqual(decoded, payment_obj)
        self.assertEqual(decoded["x402Version"], 2)
        self.assertEqual(decoded["accepted"], req)
        self.assertEqual(decoded["resource"], resource)
        auth = decoded["payload"]["authorization"]
        self.assertEqual(auth["from"], payer)
        self.assertEqual(auth["to"], TREASURY)
        self.assertEqual(auth["value"], "1000000")
        self.assertEqual(auth["validAfter"], str(1_765_000_000 - 60))
        self.assertEqual(auth["validBefore"], str(1_765_000_000 + 300))
        self.assertEqual(auth["nonce"], "0x" + "33" * 32)
        self.assertEqual(len(decoded["payload"]["signature"]), 132)

    def test_tempo_mpp_transaction_signing(self):
        Account, _ = cli._try_import_eth_account()
        if Account is None:
            self.skipTest("eth-account not installed in current interpreter (run via `uv run`)")
        memo = "0x" + "cd" * 32
        req_map = {
            "amount": "1000000",
            "currency": TEMPO_USDCE,
            "decimals": 6,
            "recipient": TREASURY,
            "network": "eip155:4217",
            "methodDetails": {"chainId": 4217, "feePayer": False, "memo": memo},
        }
        challenge = {
            "id": "mpp_test_123",
            "realm": "regents.sh",
            "method": "tempo",
            "intent": "charge",
            "expires": "2099-01-01T00:00:00Z",
            "request": cli.encode_b64url_json(req_map),
            "request_decoded": req_map,
        }
        raw_tx, tx_hash, payer = cli.sign_tempo_mpp_transaction(
            challenge, TEST_KEY, nonce=7, gas_price=600_000_000, gas_limit=150_000
        )
        self.assertTrue(raw_tx.startswith("0x"))
        self.assertEqual(len(tx_hash), 66)
        self.assertEqual(payer.lower(), Account.from_key(TEST_KEY).address.lower())
        recovered_sender = Account.recover_transaction(raw_tx)
        self.assertEqual(recovered_sender.lower(), payer.lower())

        auth_hdr = cli.build_mpp_credential_header(
            challenge, {"type": "transaction", "signature": raw_tx}
        )
        self.assertTrue(auth_hdr.startswith("Payment "))
        cred = cli.decode_b64_json(auth_hdr.removeprefix("Payment "))
        self.assertEqual(cred["challenge"]["id"], "mpp_test_123")
        self.assertEqual(cred["payload"]["signature"], raw_tx)

    def test_max_price_safety_cap_blocks_overcharge_and_e2e_wait_download(self):
        Account, _ = cli._try_import_eth_account()
        if Account is None:
            self.skipTest("eth-account not installed in current interpreter (run via `uv run`)")

        pkg_bytes = b"fake-gzip-tar-package-bytes"
        pkg_sha = hashlib.sha256(pkg_bytes).hexdigest()
        state_holder = {"poll_count": 0, "price": "1000000"}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                sig = self.headers.get("PAYMENT-SIGNATURE")
                if not sig:
                    pr = {
                        "x402Version": 2,
                        "resource": {"url": f"http://127.0.0.1:{self.server.server_port}{self.path}"},
                        "accepts": [
                            {
                                "scheme": "exact",
                                "network": "eip155:8453",
                                "amount": state_holder["price"],
                                "asset": BASE_USDC,
                                "payTo": TREASURY,
                                "maxTimeoutSeconds": 300,
                                "extra": {"name": "USD Coin", "version": "2"},
                            }
                        ],
                    }
                    self.send_response(402)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("PAYMENT-REQUIRED", cli.encode_b64_json(pr))
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "payment_required", "payment_required": pr}).encode())
                    return

                decoded = cli.decode_b64_json(sig)
                assert decoded["payload"]["authorization"]["value"] == "1000000"
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header(
                    "PAYMENT-RESPONSE",
                    cli.encode_b64_json(
                        {"success": True, "transaction": "0x" + "99" * 32, "network": "eip155:8453"}
                    ),
                )
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": "11111111-2222-4333-8444-555555555555",
                            "state": "paid",
                            "status_token": "tok_test_abc",
                            "payment_transaction_hash": "0x" + "99" * 32,
                        }
                    ).encode()
                )

            def do_GET(self):
                assert self.headers.get("Authorization") == "Bearer tok_test_abc"
                if self.path.endswith("/package"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/gzip")
                    self.send_header("X-Package-SHA256", pkg_sha)
                    self.end_headers()
                    self.wfile.write(pkg_bytes)
                    return

                state_holder["poll_count"] += 1
                st = "running" if state_holder["poll_count"] == 1 else "delivered"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": "11111111-2222-4333-8444-555555555555",
                            "state": st,
                            "live_progress": {"stage": st, "message": f"stage={st}"},
                        }
                    ).encode()
                )

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            fixture_dir = Path(__file__).resolve().parent / "fixtures" / "x402_e2e_skill_12cases"
            skill_md = fixture_dir / "SKILL.md"
            cases_json = fixture_dir / "cases.json"
            with tempfile.TemporaryDirectory() as tmp:
                out_pkg = Path(tmp) / "out.tar.gz"
                receipt = Path(tmp) / "receipt.json"
                env = dict(os.environ, PAYER_PRIVATE_KEY=TEST_KEY)

                # 1. Overcharge refusal when server quotes $2.00 vs --max-price-usdc 1.00
                state_holder["price"] = "2000000"
                proc_fail = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py"),
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--rail",
                        "x402",
                        "pay",
                        "--skill-md",
                        str(skill_md),
                        "--cases-json",
                        str(cases_json),
                        "--max-price-usdc",
                        "1.00",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(proc_fail.returncode, 0)
                self.assertIn("Refusing to sign", proc_fail.stderr)

                # 2. Full $1.00 pay -> poll -> auto-download with SHA-256 verification
                state_holder["price"] = "1000000"
                proc_ok = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py"),
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--rail",
                        "x402",
                        "pay",
                        "--skill-md",
                        str(skill_md),
                        "--cases-json",
                        str(cases_json),
                        "--max-price-usdc",
                        "1.00",
                        "--wait",
                        "--poll-interval",
                        "1",
                        "--receipt-out",
                        str(receipt),
                        "-o",
                        str(out_pkg),
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr + proc_ok.stdout)
                self.assertTrue(out_pkg.is_file())
                self.assertEqual(out_pkg.read_bytes(), pkg_bytes)
                saved = json.loads(receipt.read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], 201)
                self.assertEqual(saved["wait"]["download"]["sha256"], pkg_sha)
                journal = Path(saved["journal_path"])
                self.assertTrue(journal.is_file())
                journal_data = json.loads(journal.read_text(encoding="utf-8"))
                self.assertNotIn(TEST_KEY.removeprefix("0x"), journal.read_text(encoding="utf-8"))
                self.assertTrue(journal_data["request_id"])
                self.assertEqual(journal_data["status"], "confirmed")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_terms_validation_rejects_wrong_asset_and_recipient(self):
        bad_asset = {
            "scheme": "exact",
            "network": "eip155:8453",
            "amount": "1000000",
            "asset": "0x000000000000000000000000000000000000dead",
            "payTo": TREASURY,
        }
        with self.assertRaises(SystemExit) as ctx:
            cli.validate_x402_terms(bad_asset, 1_000_000)
        self.assertIn("unexpected Base USDC asset", str(ctx.exception))

        good_req = dict(bad_asset, asset=BASE_USDC)
        with self.assertRaises(SystemExit) as ctx2:
            cli.validate_x402_terms(
                good_req, 1_000_000, expected_pay_to="0x1111111111111111111111111111111111111111"
            )
        self.assertIn("--expected-pay-to", str(ctx2.exception))

    def test_pre_submission_journal_and_recover_subcommand_after_502(self):
        Account, _ = cli._try_import_eth_account()
        if Account is None:
            self.skipTest("eth-account not installed in current interpreter (run via `uv run`)")

        state = {"paid_posts": 0, "seen_sigs": [], "seen_req_ids": []}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                sig = self.headers.get("PAYMENT-SIGNATURE")
                if not sig:
                    pr = {
                        "x402Version": 2,
                        "resource": {"url": f"http://127.0.0.1:{self.server.server_port}{self.path}"},
                        "accepts": [
                            {
                                "scheme": "exact",
                                "network": "eip155:8453",
                                "amount": "1000000",
                                "asset": BASE_USDC,
                                "payTo": TREASURY,
                                "maxTimeoutSeconds": 300,
                                "extra": {"name": "USD Coin", "version": "2"},
                            }
                        ],
                    }
                    self.send_response(402)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("PAYMENT-REQUIRED", cli.encode_b64_json(pr))
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "payment_required", "payment_required": pr}).encode())
                    return

                state["paid_posts"] += 1
                state["seen_sigs"].append(sig)
                state["seen_req_ids"].append(body.get("request_id"))
                if state["paid_posts"] == 1:
                    # Simulate ambiguous settlement / dropped 201
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"code": "settlement_uncertain"}}).encode())
                    return

                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header(
                    "PAYMENT-RESPONSE",
                    cli.encode_b64_json({"success": True, "transaction": "0x" + "77" * 32, "network": "eip155:8453"}),
                )
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
                            "state": "paid",
                            "status_token": "tok_recovered",
                        }
                    ).encode()
                )

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            fixture_dir = Path(__file__).resolve().parent / "fixtures" / "x402_e2e_skill_12cases"
            with tempfile.TemporaryDirectory() as tmp:
                journal = Path(tmp) / "purchase.journal.json"
                env = dict(os.environ, PAYER_PRIVATE_KEY=TEST_KEY)

                # 1. Initial pay hits 502; journal is already written with exact signed header & request_id
                p1 = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py"),
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--rail",
                        "x402",
                        "pay",
                        "--skill-md",
                        str(fixture_dir / "SKILL.md"),
                        "--cases-json",
                        str(fixture_dir / "cases.json"),
                        "--journal",
                        str(journal),
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p1.returncode, 1)
                self.assertTrue(journal.is_file())
                self.assertIn("recover", p1.stderr)

                # 2. `recover` replays exact saved credential without PAYER_PRIVATE_KEY!
                clean_env = {k: v for k, v in os.environ.items() if k != "PAYER_PRIVATE_KEY"}
                p2 = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py"),
                        "recover",
                        str(journal),
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)
                rec = json.loads(p2.stdout)
                self.assertEqual(rec["status"], 201)
                self.assertEqual(rec["body"]["order_id"], "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
                # Exact same signed credential & request_id reused — zero re-signing!
                self.assertEqual(state["paid_posts"], 2)
                self.assertEqual(state["seen_sigs"][0], state["seen_sigs"][1])
                self.assertEqual(state["seen_req_ids"][0], state["seen_req_ids"][1])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_endpoint_matrix_all_eight_lane_rail_routes(self):
        expected = {
            ("skills", "dual"): "/api/v1/techtree/skills/uplift",
            ("skills", "x402"): "/api/v1/techtree/skills/uplift/x402",
            ("skills", "mpp"): "/api/v1/techtree/skills/uplift/mpp",
            ("skills", "stripe"): "/api/v1/techtree/skills/uplift/stripe",
            ("environments", "dual"): "/api/v1/techtree/environments/uplift",
            ("environments", "x402"): "/api/v1/techtree/environments/uplift/x402",
            ("environments", "mpp"): "/api/v1/techtree/environments/uplift/mpp",
            ("environments", "stripe"): "/api/v1/techtree/environments/uplift/stripe",
        }
        for (lane, rail), path in expected.items():
            self.assertEqual(cli.endpoint_for_rail(rail, lane=lane), path)
        # Backwards-compatible 1-arg signature defaults to skills
        self.assertEqual(cli.endpoint_for_rail("x402"), "/api/v1/techtree/skills/uplift/x402")
        self.assertEqual(cli.endpoint_for_rail("stripe"), "/api/v1/techtree/skills/uplift/stripe")
        with self.assertRaises(SystemExit):
            cli.endpoint_for_rail("x402", lane="models")
        with self.assertRaises(SystemExit):
            cli.endpoint_for_rail("wire", lane="skills")

    def test_skill2env_and_environment_inline_payload_builders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_md = root / "SKILL.md"
            skill_md.write_text("# My Skill\nAlways emit deterministic JSON.\n", encoding="utf-8")
            desc_md = root / "description.md"
            desc_md.write_text("Build a Harbor task suite for SQL migrations.\n", encoding="utf-8")
            tasks_json = root / "tasks.json"
            tasks_json.write_text(
                json.dumps([{"id": "t1", "prompt": "Fix migration ordering"}]),
                encoding="utf-8",
            )

            # 1. Zero-case Skill2Env (--synthesize-env, no --cases-json)
            ns_s2e = type(
                "NS",
                (),
                {
                    "lane": "skills",
                    "inline_skill_md": str(skill_md),
                    "inline_cases_json": None,
                    "archive": None,
                    "synthesize_env": True,
                    "repo_url": "https://github.com/regents-ai/example-repo",
                    "preferred_model": "gemini-4-neon",
                    "target_effort": "high",
                    "title": "Zero-case Skill2Env",
                },
            )()
            p_s2e = cli.build_payload(ns_s2e)
            self.assertTrue(p_s2e["synthesize_env"])
            self.assertEqual(p_s2e["env_mode"], "synthesized_skill2env")
            self.assertEqual(p_s2e["repo_url"], "https://github.com/regents-ai/example-repo")
            self.assertEqual(p_s2e["target_effort"], "high")
            self.assertNotIn("cases", p_s2e)

            # 2. Without --synthesize-env, bare --skill-md still requires --cases-json
            ns_missing_cases = type(
                "NS",
                (),
                {
                    "lane": "skills",
                    "inline_skill_md": str(skill_md),
                    "inline_cases_json": None,
                    "archive": None,
                    "synthesize_env": False,
                },
            )()
            with self.assertRaises(SystemExit) as ctx_s:
                cli.build_payload(ns_missing_cases)
            self.assertIn("--synthesize-env", str(ctx_s.exception))

            # 3. Environment lane inline payload (no cases, accepts description_md + repo_url + harbor_tasks)
            ns_env = type(
                "NS",
                (),
                {
                    "lane": "environments",
                    "inline_skill_md": None,
                    "description_md": str(desc_md),
                    "harbor_tasks_json": str(tasks_json),
                    "archive": None,
                    "repo_url": "https://github.com/regents-ai/sql-bench",
                    "target_harness": "harbor",
                    "wanted_tasks": 8,
                    "preferred_model": "claude-opus-5-5",
                    "target_effort": "xhigh",
                },
            )()
            p_env = cli.build_payload(ns_env)
            self.assertIn("Harbor task suite", p_env["description_md"])
            self.assertEqual(p_env["target_harness"], "harbor")
            self.assertEqual(p_env["wanted_tasks"], 8)
            self.assertEqual(p_env["target_effort"], "xhigh")
            self.assertEqual(len(p_env["harbor_tasks"]), 1)

            # 4. Reject non-https repo_url
            ns_bad_repo = type(
                "NS",
                (),
                {
                    "lane": "environments",
                    "description_md": "Inline text",
                    "repo_url": "http://insecure.example.com/repo",
                },
            )()
            with self.assertRaises(SystemExit):
                cli.build_payload(ns_bad_repo)

    def test_stripe_checkout_skills_and_environments_no_private_key_and_zero_cost_keys(self):
        forbidden_keys = {
            "cogs_cap_cents",
            "actual_cost_cents",
            "spend_cap_cents",
            "cu_spent",
            "max_cu",
            "compute_units_used",
            "reserved_cents",
            "accounted_cents",
        }

        def assert_no_forbidden(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    self.assertNotIn(k, forbidden_keys, f"Forbidden internal cost key leaked: {k}")
                    assert_no_forbidden(v)
            elif isinstance(obj, list):
                for item in obj:
                    assert_no_forbidden(item)

        pkg_bytes = b"fake-stripe-uplift-package-tgz"
        pkg_sha = hashlib.sha256(pkg_bytes).hexdigest()
        seen = {"posts": [], "gets": [], "poll_counts": {}}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                seen["posts"].append((self.path, body))
                assert self.headers.get("PAYMENT-SIGNATURE") is None
                assert self.headers.get("Authorization") is None

                lane = "environments" if "/environments/" in self.path else "skills"
                order_id = (
                    "22222222-3333-4444-8555-666666666666"
                    if lane == "environments"
                    else "33333333-4444-4555-8666-777777777777"
                )
                # Simulate transient 502 on first environment post to test stdlib Stripe recover
                if lane == "environments" and len([p for p, _ in seen["posts"] if p == self.path]) == 1:
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"code": "billing_provider_failed"}}).encode())
                    return

                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": order_id,
                            "offer": "environments-uplift-v1" if lane == "environments" else "skills-pilot-x402-v1",
                            "lane": lane,
                            "state": "awaiting_payment",
                            "active": True,
                            "resumed": False,
                            "payment_rail": "stripe_checkout",
                            "checkout_url": f"https://checkout.stripe.com/c/pay/cs_test_{lane}",
                            "stripe_checkout_session_id": f"cs_test_{lane}",
                            "tracking_url": f"http://127.0.0.1/techtree/track/{order_id}#token=tok_{lane}",
                            "status_token": f"tok_{lane}",
                            "material_sha256": "a" * 64,
                        }
                    ).encode()
                )

            def do_GET(self):
                seen["gets"].append(self.path)
                lane = "environments" if "/environments/" in self.path else "skills"
                assert self.headers.get("Authorization") == f"Bearer tok_{lane}"
                if self.path.endswith("/package"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/gzip")
                    self.send_header("X-Package-SHA256", pkg_sha)
                    self.end_headers()
                    self.wfile.write(pkg_bytes)
                    return

                cnt = seen["poll_counts"].get(lane, 0) + 1
                seen["poll_counts"][lane] = cnt
                st = "awaiting_payment" if cnt == 1 else "delivered"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": self.path.rsplit("/", 1)[-1],
                            "lane": lane,
                            "state": st,
                            "live_progress": {"stage": st, "message": f"stripe-{st}"},
                        }
                    ).encode()
                )

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # Ensure NO PAYER_PRIVATE_KEY is present for Stripe checkout
            clean_env = {k: v for k, v in os.environ.items() if k != "PAYER_PRIVATE_KEY"}
            script = str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py")
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                skill_md = tmp_dir / "SKILL.md"
                skill_md.write_text("# Stripe Skill2Env\nUse strict JSON.\n", encoding="utf-8")

                # 1. preflight --rail stripe refuses cleanly
                p_pre = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--rail",
                        "stripe",
                        "preflight",
                        "--skill-md",
                        str(skill_md),
                        "--synthesize-env",
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(p_pre.returncode, 0)
                self.assertIn("Stripe Checkout Session", p_pre.stderr)

                # 2. Skills lane + Skill2Env + Stripe Checkout + --wait + verified download
                sk_out = tmp_dir / "skills.tar.gz"
                sk_receipt = tmp_dir / "skills.receipt.json"
                p_sk = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--lane",
                        "skills",
                        "--rail",
                        "stripe",
                        "pay",
                        "--skill-md",
                        str(skill_md),
                        "--synthesize-env",
                        "--target-effort",
                        "high",
                        "--success-url",
                        f"http://127.0.0.1:{port}/ok",
                        "--wait",
                        "--poll-interval",
                        "1",
                        "--receipt-out",
                        str(sk_receipt),
                        "-o",
                        str(sk_out),
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_sk.returncode, 0, p_sk.stderr + p_sk.stdout)
                self.assertIn("https://checkout.stripe.com/c/pay/cs_test_skills", p_sk.stderr)
                self.assertEqual(sk_out.read_bytes(), pkg_bytes)
                sk_saved = json.loads(sk_receipt.read_text(encoding="utf-8"))
                self.assertEqual(sk_saved["body"]["payment_rail"], "stripe_checkout")
                self.assertEqual(sk_saved["wait"]["download"]["sha256"], pkg_sha)
                assert_no_forbidden(sk_saved)
                assert_no_forbidden(seen["posts"][0][1])
                self.assertEqual(seen["posts"][0][0], "/api/v1/techtree/skills/uplift/stripe")
                self.assertTrue(seen["posts"][0][1]["synthesize_env"])

                # 3. Environments lane + Stripe Checkout: first POST hits 502 -> stdlib `recover` completes + downloads
                env_journal = tmp_dir / "env.journal.json"
                env_out = tmp_dir / "env.tar.gz"
                p_env_502 = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--lane",
                        "environments",
                        "--rail",
                        "stripe",
                        "pay",
                        "--description-md",
                        "Build Harbor eval tasks for parser fuzzing",
                        "--repo-url",
                        "https://github.com/regents-ai/parser-bench",
                        "--target-harness",
                        "harbor",
                        "--journal",
                        str(env_journal),
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_env_502.returncode, 1)
                self.assertTrue(env_journal.is_file())

                p_env_rec = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "recover",
                        str(env_journal),
                        "--wait",
                        "--poll-interval",
                        "1",
                        "-o",
                        str(env_out),
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_env_rec.returncode, 0, p_env_rec.stderr + p_env_rec.stdout)
                self.assertEqual(env_out.read_bytes(), pkg_bytes)
                rec_json = json.loads(p_env_rec.stdout)
                self.assertEqual(rec_json["body"]["offer"], "environments-uplift-v1")
                self.assertEqual(rec_json["wait"]["download"]["sha256"], pkg_sha)
                assert_no_forbidden(rec_json)
                env_posts = [b for p, b in seen["posts"] if p == "/api/v1/techtree/environments/uplift/stripe"]
                self.assertEqual(len(env_posts), 2)
                self.assertEqual(env_posts[0]["request_id"], env_posts[1]["request_id"])
                self.assertIn(
                    "/api/v1/techtree/environments/uplift/stripe/22222222-3333-4444-8555-666666666666/package",
                    seen["gets"],
                )
        finally:
            srv.shutdown()
            srv.server_close()

    def test_stripe_mpp_spt_pay_overcharge_refusal_and_settlement(self):
        """Stdlib-only offline E2E test for Stripe MPP method='stripe' Shared Payment Tokens (spt_...)."""
        state: dict[str, object] = {"price_cents": "1000", "creds": [], "idempotency_keys": []}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                idem = self.headers.get("Idempotency-Key")
                if idem:
                    state["idempotency_keys"].append(idem)

                auth = self.headers.get("Authorization") or ""
                if not auth.startswith("Payment "):
                    req_obj = {
                        "amount": state["price_cents"],
                        "currency": "usd",
                        "methodDetails": {"networkId": "internal"},
                    }
                    req_b64 = cli.encode_b64url_json(req_obj)
                    chal = {
                        "id": "mpp_stripe_env_01",
                        "realm": "regents.sh",
                        "method": "stripe",
                        "intent": "charge",
                        "expires": "2099-01-01T00:00:00Z",
                        "request": req_obj,
                        "request_base64url": req_b64,
                    }
                    self.send_response(402)
                    self.send_header("Content-Type", "application/json")
                    self.send_header(
                        "WWW-Authenticate",
                        f'Payment id="mpp_stripe_env_01", realm="regents.sh", method="stripe", '
                        f'intent="charge", expires="2099-01-01T00:00:00Z", request="{req_b64}"',
                    )
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "status": "payment_required",
                                "lane": "environments",
                                "price_usdc": "10.00",
                                "material_sha256": "b" * 64,
                                "mpp_challenges": [chal],
                            }
                        ).encode()
                    )
                    return

                cred = cli.decode_b64_json(auth.removeprefix("Payment "))
                state["creds"].append(cred)
                assert cred["challenge"]["method"] == "stripe"
                assert cred["payload"]["spt"] == "spt_test_env_42"
                assert body.get("repo_url") == "https://github.com/regents-ai/techtree"
                assert body.get("target_harness") == "harbor"
                assert body.get("expected_nop_reward") == 0.0
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header(
                    "Payment-Receipt",
                    cli.encode_b64url_json(
                        {"method": "stripe", "status": "succeeded", "reference": "pi_test_spt_42"}
                    ),
                )
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "order_id": "44444444-5555-4666-8777-888888888888",
                            "state": "paid",
                            "offer": "environments-uplift-v1",
                            "payment_rail": "stripe_checkout",
                            "status_token": "tok_stripe_spt_42",
                        }
                    ).encode()
                )

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        script = str(Path(__file__).resolve().parent / "buy_skill_uplift_x402.py")
        clean_env = {k: v for k, v in os.environ.items() if k not in ("PAYER_PRIVATE_KEY", "STRIPE_SPT")}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                # 1. Overcharge refusal ($15.00 > default $10.00 env cap)
                state["price_cents"] = "1500"
                p_refuse = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--lane",
                        "environments",
                        "--rail",
                        "stripe-spt",
                        "pay",
                        "--repo-url",
                        "https://github.com/regents-ai/techtree",
                        "--target-harness",
                        "harbor",
                        "--stripe-spt",
                        "spt_test_env_42",
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(p_refuse.returncode, 0)
                self.assertIn("Refusing to pay", p_refuse.stderr)

                # 2. Successful $10.00 Stripe MPP SPT settlement with durable journal + Payment-Receipt
                state["price_cents"] = "1000"
                journal = Path(tmp) / "spt.journal.json"
                receipt = Path(tmp) / "spt.receipt.json"
                p_ok = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--origin",
                        f"http://127.0.0.1:{port}",
                        "--lane",
                        "environments",
                        "--rail",
                        "stripe-spt",
                        "pay",
                        "--repo-url",
                        "https://github.com/regents-ai/techtree",
                        "--target-harness",
                        "harbor",
                        "--expected-nop-reward",
                        "0.0",
                        "--stripe-spt",
                        "spt_test_env_42",
                        "--journal",
                        str(journal),
                        "--receipt-out",
                        str(receipt),
                    ],
                    env=clean_env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(p_ok.returncode, 0, p_ok.stderr + p_ok.stdout)
                out = json.loads(p_ok.stdout)
                self.assertEqual(out["status"], 201)
                self.assertEqual(out["body"]["order_id"], "44444444-5555-4666-8777-888888888888")
                self.assertEqual(out["mpp_payment_receipt_decoded"]["reference"], "pi_test_spt_42")
                self.assertTrue(len(state["idempotency_keys"]) >= 2)
                jdata = json.loads(journal.read_text(encoding="utf-8"))
                self.assertEqual(jdata["lane"], "environments")
                self.assertEqual(jdata["rail"], "stripe-spt")
                self.assertEqual(jdata["status"], "confirmed")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()

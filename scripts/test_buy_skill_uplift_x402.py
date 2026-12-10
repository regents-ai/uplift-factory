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


if __name__ == "__main__":
    unittest.main()

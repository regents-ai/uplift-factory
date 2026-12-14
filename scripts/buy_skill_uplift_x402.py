#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "eth-account>=0.13.0",
# ]
# ///
"""Permissionless multi-rail client for Techtree Skill & Environment Uplift.

Supports all eight shareable self-serve endpoints on https://regents.sh across
both `--lane skills` (default) and `--lane environments`:
  - Dual-rail    (`--rail dual`):   /api/v1/techtree/{skills,environments}/uplift
  - Base x402 v2 (`--rail x402`):   /api/v1/techtree/{skills,environments}/uplift/x402
  - Tempo MPP    (`--rail mpp`):    /api/v1/techtree/{skills,environments}/uplift/mpp
  - Stripe Card  (`--rail stripe`): /api/v1/techtree/{skills,environments}/uplift/stripe

Modes:
  - `discover` / `preflight` / `submit` / `recover` / `status` / `download`: work on stock Python 3 stdlib.
  - `pay`: one-command end-to-end purchase with durable pre-submission purchase journal, full
    challenge-term validation, built-in Base x402 EIP-3009, Tempo MPP pull-mode (`type: "transaction"`)
    TIP-20 `transferWithMemo` signing (`uv run scripts/buy_skill_uplift_x402.py pay ...`), or
    no-wallet Stripe Checkout Session creation (`--rail stripe`, stock stdlib), optional
    `--wait` polling, and SHA-256-verified `.tar.gz` download.

Production SDK note:
  - Base x402 v2: prefer the official Python `x402` SDK (`ExactEvmScheme`) or TypeScript
    `@x402/fetch` + `@x402/evm` (`scripts/examples/buy_skill_x402_fetch.ts`).
  - Tempo MPP: Tempo's native AA transaction format is TIP-0001 Type `0x76` (`fee_token`,
    `valid_before`, `feePayer`), supported natively by `wevm/mppx` (`scripts/examples/buy_skill_tempo_mppx.ts`).
    Python `eth-account` signs standard EVM Type 0 transactions accepted by Tempo's EVM-compatible RPC
    for plain EOA `transferWithMemo` pull payments (without Type `0x76` AA extensions).
  - Stripe Checkout: no EVM private key required; `POST .../uplift/stripe` returns a hosted
    `checkout_url` + `status_token` (idempotent on `request_id`).

No Regents account or SIWA sign-in is required — pay directly via Base x402,
Tempo MPP, or Stripe Checkout, poll live status with your signed `status_token`,
and download the verified uplift `.tar.gz` package when delivered.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

DEFAULT_ORIGIN = "https://regents.sh"
DEFAULT_TEMPO_RPC_URL = "https://rpc.tempo.xyz"
TEMPO_CHAIN_ID = 4217
BASE_CHAIN_ID = 8453
BASE_USDC_ASSET = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
TEMPO_USDCE_ASSET = "0x20c000000000000000000000b9537d11c60e8b50"
ZERO_ADDRESS = "0x" + "0" * 40
# keccak256("transferWithMemo(address,uint256,bytes32)")[:4]
TIP20_TRANSFER_WITH_MEMO_SELECTOR = "95777d59"
WORKFLOW_MIN_CASES = 12
EVIDENCE_RECOMMENDED_CASES = 28
LANE_BASE_PATHS = {
    "skills": "/api/v1/techtree/skills/uplift",
    "environments": "/api/v1/techtree/environments/uplift",
}
RAIL_SUFFIXES = {
    "dual": "",
    "x402": "/x402",
    "mpp": "/mpp",
    "stripe-spt": "/mpp",
    "stripe": "/stripe",
}
RAIL_ENDPOINTS = {
    rail: f"{LANE_BASE_PATHS['skills']}{suffix}" for rail, suffix in RAIL_SUFFIXES.items()
}
TARGET_EFFORTS = ("low", "medium", "high", "xhigh", "max")
TARGET_HARNESSES = ("harbor", "openenv", "verifiers")
MAX_ARCHIVE_BYTES = 5 * 1024 * 1024
TERMINAL_STATES = {"delivered", "failed", "cancelled", "refused", "expired"}


def endpoint_for_rail(rail: str, lane: str = "skills") -> str:
    base = LANE_BASE_PATHS.get(lane)
    if base is None:
        raise SystemExit(f"Unsupported --lane: {lane!r} (expected 'skills' or 'environments')")
    suffix = RAIL_SUFFIXES.get(rail)
    if suffix is None:
        raise SystemExit(
            f"Unsupported --rail: {rail!r} (expected 'dual', 'x402', 'mpp', 'stripe-spt', or 'stripe')"
        )
    return base + suffix


def default_package_filename(lane: str, order_id: str) -> Path:
    prefix = "env-uplift" if lane == "environments" else "skill-uplift"
    return Path(f"{prefix}-{order_id}.tar.gz")


def default_max_price_for_lane(lane: str) -> str:
    return "10.00" if lane == "environments" else "1.00"


def pack_skill_dir(
    folder: Path,
    cases_override: Path | None = None,
    *,
    allow_no_cases: bool = False,
) -> tuple[bytes, int]:
    """Create a deterministic .tar.gz containing SKILL.md and optional cases/*.json."""
    skill_md = folder / "SKILL.md" if folder.is_dir() else folder
    cases_dir = cases_override if cases_override is not None else (folder / "cases")
    if not skill_md.is_file():
        raise SystemExit(f"Missing SKILL.md at {skill_md}")

    case_files: list[Path] = []
    if cases_dir.is_dir():
        case_files = sorted(p for p in cases_dir.rglob("*.json") if p.is_file())
        if not allow_no_cases and len(case_files) < 3:
            raise SystemExit(f"Need at least 3 cases/*.json files; found {len(case_files)}")
    elif not allow_no_cases:
        raise SystemExit(
            f"Missing cases/ directory at {cases_dir} (pass --cases <dir> or --synthesize-env)"
        )

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        entries: list[tuple[str, bytes]] = [("SKILL.md", skill_md.read_bytes())]
        for path in case_files:
            rel = "cases/" + path.relative_to(cases_dir).as_posix()
            entries.append((rel, path.read_bytes()))
        if folder.is_dir():
            for extra_dir in ("references", "collateral"):
                sub = folder / extra_dir
                if sub.is_dir():
                    for path in sorted(p for p in sub.rglob("*") if p.is_file()):
                        if path.name.startswith(".") or path.name == ".DS_Store":
                            continue
                        rel = f"{extra_dir}/" + path.relative_to(sub).as_posix()
                        entries.append((rel, path.read_bytes()))
        for name, data in entries:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))
    archive = buf.getvalue()
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise SystemExit(f"Archive exceeds 5 MiB cap ({len(archive)} bytes)")
    return archive, len(case_files)


def pack_env_dir(folder: Path) -> tuple[bytes, None]:
    """Create a deterministic .tar.gz from an environment source directory."""
    if not folder.is_dir():
        raise SystemExit(f"Environment directory not found: {folder}")
    files = sorted(
        p
        for p in folder.rglob("*")
        if p.is_file()
        and not p.is_symlink()
        and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(folder).parts)
    )
    if not files:
        raise SystemExit(f"Environment directory contains no files: {folder}")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for path in files:
            rel = path.relative_to(folder).as_posix()
            data = path.read_bytes()
            info = tarfile.TarInfo(name=rel)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))
    archive = buf.getvalue()
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise SystemExit(f"Archive exceeds 5 MiB cap ({len(archive)} bytes)")
    return archive, None


def count_cases_in_archive(archive_bytes: bytes) -> int | None:
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
            return sum(
                1
                for m in tf.getmembers()
                if m.isfile()
                and m.name.endswith(".json")
                and ("/cases/" in f"/{m.name}")
            )
    except tarfile.TarError:
        return None


def load_archive_bytes(
    path: Path,
    cases_override: Path | None = None,
    *,
    lane: str = "skills",
    allow_no_cases: bool = False,
) -> tuple[bytes, int | None]:
    if lane == "environments" and path.is_dir():
        return pack_env_dir(path)
    if path.is_dir() or cases_override is not None:
        return pack_skill_dir(path, cases_override=cases_override, allow_no_cases=allow_no_cases)
    data = path.read_bytes()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SystemExit(f"Archive exceeds 5 MiB cap ({len(data)} bytes)")
    return data, (None if lane == "environments" else count_cases_in_archive(data))


def http_raw(
    method: str,
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    accept: str = "application/json",
    timeout: int = 60,
) -> tuple[int, dict[str, list[str]], bytes]:
    req_headers = {"Accept": accept, "User-Agent": "uplift-factory-multirail-client/3.0"}
    if headers:
        req_headers.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw_headers = resp.headers.items()
            raw = resp.read()
    except urllib.error.HTTPError as err:
        status = err.code
        raw_headers = err.headers.items()
        raw = err.read()

    resp_headers: dict[str, list[str]] = {}
    for k, v in raw_headers:
        resp_headers.setdefault(k.lower(), []).append(v)

    return status, resp_headers, raw


def http_json(
    method: str,
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 60,
) -> tuple[int, dict[str, list[str]], dict]:
    status, resp_headers, raw_bytes = http_raw(
        method, url, payload=payload, headers=headers, timeout=timeout
    )
    raw = raw_bytes.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        parsed = {"raw": raw}
    return status, resp_headers, parsed


def rpc_call(rpc_url: str, method: str, params: list) -> object:
    status, _headers, body = http_json(
        "POST",
        rpc_url,
        payload={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        timeout=20,
    )
    if status != 200 or not isinstance(body, dict):
        raise SystemExit(f"RPC {method} failed (HTTP {status}): {body}")
    if "error" in body and body["error"] is not None:
        raise SystemExit(f"RPC {method} error: {json.dumps(body['error'])}")
    return body.get("result")


def first_header(headers: dict[str, list[str]], name: str) -> str | None:
    vals = headers.get(name.lower())
    return vals[0] if vals else None


def decode_b64_json(value: str | None) -> dict | None:
    if not value:
        return None
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = value + "=" * (-len(value) % 4)
            return json.loads(decoder(padded).decode("utf-8"))
        except Exception:
            continue
    return None


def encode_b64_json(obj: dict) -> str:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def encode_b64url_json(obj: dict) -> str:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def parse_mpp_challenges(headers: dict[str, list[str]]) -> list[dict]:
    challenges: list[dict] = []
    for raw in headers.get("www-authenticate", []):
        parts = re.split(r",\s*(?=Payment\s+)", raw.strip())
        for part in parts:
            if not part.lower().startswith("payment "):
                continue
            attrs = {k.lower(): v for k, v in re.findall(r'([a-zA-Z0-9_-]+)="([^"]*)"', part)}
            if attrs:
                attrs["request_decoded"] = decode_b64_json(attrs.get("request"))
                challenges.append(attrs)
    return challenges


def parse_max_price_atomic(max_price_usdc: str) -> int:
    try:
        dec = Decimal(str(max_price_usdc).strip())
    except InvalidOperation as exc:
        raise SystemExit(f"Invalid --max-price-usdc value: {max_price_usdc!r}") from exc
    if dec <= 0:
        raise SystemExit(f"--max-price-usdc must be positive; got {max_price_usdc!r}")
    return int((dec * Decimal("1000000")).to_integral_exact())


def parse_exact_atomic_int(raw: object, label: str) -> int:
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]+", raw.strip()):
        raise SystemExit(f"Refusing to sign: {label} is not an exact decimal integer string ({raw!r}).")
    val = int(raw.strip())
    if val <= 0:
        raise SystemExit(f"Refusing to sign: {label} must be positive ({raw!r}).")
    return val


def is_valid_nonzero_evm_address(addr: object) -> bool:
    if not isinstance(addr, str):
        return False
    low = addr.strip().lower()
    return bool(re.fullmatch(r"0x[0-9a-f]{40}", low)) and low != ZERO_ADDRESS


def validate_x402_terms(
    req: dict, max_atomic: int, *, expected_pay_to: str | None = None
) -> dict[str, object]:
    """Validate full Base x402 v2 challenge terms before signing anything."""
    scheme = req.get("scheme")
    network = req.get("network")
    asset = str(req.get("asset") or "").strip().lower()
    pay_to = str(req.get("payTo") or "").strip().lower()
    if scheme != "exact":
        raise SystemExit(f"Refusing to sign: unexpected x402 scheme {scheme!r} (expected 'exact').")
    if network != f"eip155:{BASE_CHAIN_ID}":
        raise SystemExit(
            f"Refusing to sign: unexpected x402 network {network!r} (expected eip155:{BASE_CHAIN_ID})."
        )
    if asset != BASE_USDC_ASSET:
        raise SystemExit(
            f"Refusing to sign: unexpected Base USDC asset {asset!r} (expected {BASE_USDC_ASSET})."
        )
    if not is_valid_nonzero_evm_address(pay_to):
        raise SystemExit(f"Refusing to sign: invalid payTo address {pay_to!r}.")
    if expected_pay_to and pay_to != expected_pay_to.strip().lower():
        raise SystemExit(
            f"Refusing to sign: payTo {pay_to} does not match --expected-pay-to {expected_pay_to}."
        )
    amount_atomic = parse_exact_atomic_int(req.get("amount"), "x402 amount")
    if amount_atomic > max_atomic:
        raise SystemExit(
            f"Refusing to sign: server requested {amount_atomic} atomic USDC, "
            f"exceeding --max-price-usdc cap ({max_atomic})."
        )
    return {
        "scheme": scheme,
        "network": network,
        "asset": asset,
        "pay_to": pay_to,
        "amount_atomic": str(amount_atomic),
    }


def validate_tempo_mpp_terms(
    match: dict,
    max_atomic: int,
    *,
    expected_material_sha256: str | None = None,
    expected_pay_to: str | None = None,
) -> dict[str, object]:
    """Validate full Tempo MPP charge challenge terms (draft-tempo-charge-00) before signing."""
    if match.get("method") != "tempo" or match.get("intent") != "charge":
        raise SystemExit(f"Refusing to sign: unexpected MPP method/intent {match.get('method')}/{match.get('intent')}.")
    req_decoded = match.get("request_decoded") or decode_b64_json(match.get("request"))
    if not isinstance(req_decoded, dict):
        raise SystemExit("Refusing to sign: unreadable Tempo MPP challenge request.")
    details = req_decoded.get("methodDetails") or {}
    network = req_decoded.get("network")
    chain_id = details.get("chainId")
    currency = str(req_decoded.get("currency") or "").strip().lower()
    recipient = str(req_decoded.get("recipient") or "").strip().lower()
    memo = str(details.get("memo") or "").strip().lower()
    supported_modes = details.get("supportedModes")

    if network != f"eip155:{TEMPO_CHAIN_ID}" or chain_id != TEMPO_CHAIN_ID:
        raise SystemExit(
            f"Refusing to sign: unexpected Tempo network/chainId ({network!r}, {chain_id!r})."
        )
    if currency != TEMPO_USDCE_ASSET:
        raise SystemExit(
            f"Refusing to sign: unexpected Tempo currency {currency!r} (expected {TEMPO_USDCE_ASSET})."
        )
    if not is_valid_nonzero_evm_address(recipient):
        raise SystemExit(f"Refusing to sign: invalid Tempo recipient address {recipient!r}.")
    if expected_pay_to and recipient != expected_pay_to.strip().lower():
        raise SystemExit(
            f"Refusing to sign: recipient {recipient} does not match --expected-pay-to {expected_pay_to}."
        )
    if not re.fullmatch(r"0x[0-9a-f]{64}", memo):
        raise SystemExit(f"Refusing to sign: invalid or missing Tempo methodDetails.memo ({memo!r}).")
    if expected_material_sha256 and memo != "0x" + expected_material_sha256.strip().lower():
        raise SystemExit(
            f"Refusing to sign: Tempo challenge memo {memo} does not match submitted archive digest 0x{expected_material_sha256}."
        )
    amount_atomic = parse_exact_atomic_int(req_decoded.get("amount"), "Tempo MPP amount")
    if amount_atomic > max_atomic:
        raise SystemExit(
            f"Refusing to sign: server requested {amount_atomic} atomic USDC.e, "
            f"exceeding --max-price-usdc cap ({max_atomic})."
        )
    return {
        "method": "tempo",
        "intent": "charge",
        "network": network,
        "chain_id": chain_id,
        "currency": currency,
        "recipient": recipient,
        "memo": memo,
        "supported_modes": supported_modes,
        "amount_atomic": str(amount_atomic),
    }


def parse_max_price_cents(max_price_usdc: str) -> int:
    try:
        dec = Decimal(str(max_price_usdc).strip())
    except InvalidOperation as exc:
        raise SystemExit(f"Invalid --max-price-usdc value: {max_price_usdc!r}") from exc
    if dec <= 0:
        raise SystemExit(f"--max-price-usdc must be positive; got {max_price_usdc!r}")
    return int((dec * Decimal("100")).to_integral_exact())


def extract_mpp_challenge(
    headers: dict[str, list[str]], body: dict | None, method: str
) -> dict | None:
    """Find an MPP challenge by method from WWW-Authenticate headers or JSON body fallback."""
    header_challenges = parse_mpp_challenges(headers)
    match = next(
        (c for c in header_challenges if c.get("method") == method and c.get("intent") == "charge"),
        None,
    )
    if match:
        return match
    body_challenges = (body or {}).get("mpp_challenges") if isinstance(body, dict) else None
    if not isinstance(body_challenges, list):
        return None
    for item in body_challenges:
        if not isinstance(item, dict):
            continue
        if item.get("method") == method and item.get("intent") == "charge":
            raw_req = item.get("request_base64url") or (
                item.get("request") if isinstance(item.get("request"), str) else None
            )
            decoded_req = (
                item.get("request")
                if isinstance(item.get("request"), dict)
                else decode_b64_json(raw_req)
            )
            return {
                "id": item.get("id", ""),
                "realm": item.get("realm", ""),
                "method": item.get("method", ""),
                "intent": item.get("intent", ""),
                "expires": item.get("expires", ""),
                "request": raw_req or "",
                "request_decoded": decoded_req,
            }
    return None


def validate_stripe_mpp_terms(match: dict, max_cents: int) -> dict[str, object]:
    """Validate Stripe MPP method='stripe' Shared Payment Token challenge terms before sending."""
    if match.get("method") != "stripe" or match.get("intent") != "charge":
        raise SystemExit(
            f"Refusing to pay: unexpected Stripe MPP method/intent "
            f"{match.get('method')}/{match.get('intent')}."
        )
    req_decoded = match.get("request_decoded") or decode_b64_json(match.get("request"))
    if not isinstance(req_decoded, dict):
        raise SystemExit("Refusing to pay: unreadable Stripe MPP challenge request.")
    currency = str(req_decoded.get("currency") or "").strip().lower()
    if currency != "usd":
        raise SystemExit(
            f"Refusing to pay: unexpected Stripe MPP currency {currency!r} (expected 'usd')."
        )
    amount_cents = parse_exact_atomic_int(req_decoded.get("amount"), "Stripe MPP amount (cents)")
    if amount_cents > max_cents:
        raise SystemExit(
            f"Refusing to pay: server requested {amount_cents} USD cents, "
            f"exceeding --max-price-usdc cap ({max_cents} cents)."
        )
    details = req_decoded.get("methodDetails") or {}
    return {
        "method": "stripe",
        "intent": "charge",
        "currency": currency,
        "amount_cents": str(amount_cents),
        "network_id": details.get("networkId"),
    }


def write_json_atomic(path: Path, data: dict, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    os.replace(tmp, path)


def normalize_private_key(raw: str) -> str:
    trimmed = raw.strip()
    if not trimmed.startswith("0x"):
        trimmed = "0x" + trimmed
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", trimmed):
        raise SystemExit("Private key must be a 32-byte (64-hex-char) EVM private key.")
    return trimmed


def load_private_key(args: argparse.Namespace) -> str:
    env_name = getattr(args, "private_key_env", "PAYER_PRIVATE_KEY") or "PAYER_PRIVATE_KEY"
    key = os.environ.get(env_name, "").strip()
    if not key and getattr(args, "private_key_file", None):
        key = Path(args.private_key_file).expanduser().read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit(
            f"No signing key found. Export {env_name}=0x... or pass --private-key-file <path>."
        )
    return normalize_private_key(key)


def _try_import_eth_account():
    try:
        from eth_account import Account
        from eth_account.messages import encode_typed_data

        return Account, encode_typed_data
    except ImportError:
        return None, None


def encode_tip20_transfer_with_memo(recipient: str, amount_atomic: int, memo_hex: str) -> str:
    """ABI-encode TIP-20 transferWithMemo(address to, uint256 amount, bytes32 memo)."""
    addr = recipient.strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{40}", addr):
        raise ValueError(f"Invalid EVM recipient address: {recipient!r}")
    if not isinstance(amount_atomic, int) or amount_atomic <= 0:
        raise ValueError(f"amount_atomic must be a positive int, got {amount_atomic!r}")
    memo = memo_hex.strip().lower().removeprefix("0x")
    if not re.fullmatch(r"[0-9a-f]{64}", memo):
        raise ValueError(f"memo must be a 32-byte hex string, got {memo_hex!r}")
    word_to = addr.rjust(64, "0")
    word_amount = f"{amount_atomic:064x}"
    return "0x" + TIP20_TRANSFER_WITH_MEMO_SELECTOR + word_to + word_amount + memo


def parse_caip2_chain_id(network: str) -> int:
    m = re.fullmatch(r"eip155:(\d+)", (network or "").strip())
    if not m:
        raise ValueError(f"Expected CAIP-2 EVM network 'eip155:<chainId>', got {network!r}")
    return int(m.group(1))


def sign_x402_eip3009(
    requirement: dict,
    resource: dict | None,
    private_key: str,
    *,
    now: int | None = None,
    nonce_hex: str | None = None,
) -> tuple[str, dict, str]:
    """Sign an x402 v2 Exact EVM EIP-3009 TransferWithAuthorization header."""
    Account, encode_typed_data = _try_import_eth_account()
    chain_id = parse_caip2_chain_id(requirement["network"])
    extra = requirement.get("extra") or {}
    domain_name = extra.get("name", "USD Coin")
    domain_version = extra.get("version", "2")
    verifying_contract = requirement["asset"]
    pay_to = requirement["payTo"]
    value_int = int(requirement["amount"])
    max_timeout = int(requirement.get("maxTimeoutSeconds", 300))

    ts = int(time.time()) if now is None else int(now)
    valid_after = max(0, ts - 60)
    valid_before = ts + min(max_timeout, 300)
    nonce = nonce_hex or ("0x" + secrets.token_hex(32))
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", nonce):
        raise ValueError(f"Invalid EIP-3009 nonce: {nonce!r}")

    if Account is not None and encode_typed_data is not None:
        acct = Account.from_key(private_key)
        payer = acct.address
        typed = {
            "types": {
                "EIP712Domain": [
                    {"name": "name", "type": "string"},
                    {"name": "version", "type": "string"},
                    {"name": "chainId", "type": "uint256"},
                    {"name": "verifyingContract", "type": "address"},
                ],
                "TransferWithAuthorization": [
                    {"name": "from", "type": "address"},
                    {"name": "to", "type": "address"},
                    {"name": "value", "type": "uint256"},
                    {"name": "validAfter", "type": "uint256"},
                    {"name": "validBefore", "type": "uint256"},
                    {"name": "nonce", "type": "bytes32"},
                ],
            },
            "primaryType": "TransferWithAuthorization",
            "domain": {
                "name": domain_name,
                "version": domain_version,
                "chainId": chain_id,
                "verifyingContract": verifying_contract,
            },
            "message": {
                "from": payer,
                "to": pay_to,
                "value": value_int,
                "validAfter": valid_after,
                "validBefore": valid_before,
                "nonce": bytes.fromhex(nonce.removeprefix("0x")),
            },
        }
        signable = encode_typed_data(full_message=typed)
        signed = acct.sign_message(signable)
        sig_hex = "0x" + signed.signature.hex().removeprefix("0x")
        recovered = Account.recover_message(signable, signature=sig_hex)
        if recovered.lower() != payer.lower():
            raise RuntimeError("Local EIP-3009 signature recovery mismatch.")
    elif shutil.which("cast"):
        env = dict(os.environ)
        env["ETH_PRIVATE_KEY"] = private_key
        payer = subprocess.check_output(
            ["cast", "wallet", "address", "--private-key", private_key],
            text=True,
            stderr=subprocess.PIPE,
        ).strip()
        typed_json = json.dumps(
            {
                "types": {
                    "EIP712Domain": [
                        {"name": "name", "type": "string"},
                        {"name": "version", "type": "string"},
                        {"name": "chainId", "type": "uint256"},
                        {"name": "verifyingContract", "type": "address"},
                    ],
                    "TransferWithAuthorization": [
                        {"name": "from", "type": "address"},
                        {"name": "to", "type": "address"},
                        {"name": "value", "type": "uint256"},
                        {"name": "validAfter", "type": "uint256"},
                        {"name": "validBefore", "type": "uint256"},
                        {"name": "nonce", "type": "bytes32"},
                    ],
                },
                "primaryType": "TransferWithAuthorization",
                "domain": {
                    "name": domain_name,
                    "version": domain_version,
                    "chainId": chain_id,
                    "verifyingContract": verifying_contract,
                },
                "message": {
                    "from": payer,
                    "to": pay_to,
                    "value": str(value_int),
                    "validAfter": str(valid_after),
                    "validBefore": str(valid_before),
                    "nonce": nonce,
                },
            }
        )
        sig_hex = subprocess.check_output(
            ["cast", "wallet", "sign", "--data", typed_json, "--private-key", private_key],
            text=True,
            stderr=subprocess.PIPE,
        ).strip()
    else:
        raise SystemExit(
            "EIP-3009 signing requires `eth-account` (run via `uv run scripts/buy_skill_uplift_x402.py pay ...`) "
            "or Foundry `cast` on PATH."
        )

    authorization = {
        "from": payer,
        "to": pay_to,
        "value": str(value_int),
        "validAfter": str(valid_after),
        "validBefore": str(valid_before),
        "nonce": nonce.lower(),
    }
    payment_obj: dict[str, object] = {
        "x402Version": 2,
        "accepted": requirement,
        "payload": {
            "signature": sig_hex,
            "authorization": authorization,
        },
    }
    if resource:
        payment_obj["resource"] = resource
    return encode_b64_json(payment_obj), payment_obj, payer


def sign_tempo_mpp_transaction(
    challenge: dict,
    private_key: str,
    *,
    rpc_url: str = DEFAULT_TEMPO_RPC_URL,
    nonce: int | None = None,
    gas_price: int | None = None,
    gas_limit: int | None = None,
) -> tuple[str, str, str]:
    """Sign a Tempo Mainnet (4217) TIP-20 transferWithMemo raw transaction."""
    Account, _ = _try_import_eth_account()
    if Account is None:
        raise SystemExit(
            "Tempo MPP transaction signing requires `eth-account`. "
            "Run via `uv run scripts/buy_skill_uplift_x402.py pay --rail mpp ...`."
        )

    req_obj = challenge.get("request_decoded") or decode_b64_json(challenge.get("request"))
    if not isinstance(req_obj, dict):
        raise SystemExit("Invalid Tempo MPP challenge request payload.")
    currency = req_obj["currency"]
    recipient = req_obj["recipient"]
    amount_atomic = int(req_obj["amount"])
    details = req_obj.get("methodDetails") or {}
    chain_id = int(details.get("chainId", TEMPO_CHAIN_ID))
    memo = details.get("memo")
    if not memo:
        raise SystemExit("Tempo MPP challenge is missing methodDetails.memo archive digest.")

    acct = Account.from_key(private_key)
    payer = acct.address
    calldata = encode_tip20_transfer_with_memo(recipient, amount_atomic, memo)

    if nonce is None:
        chain_hex = rpc_call(rpc_url, "eth_chainId", [])
        if not isinstance(chain_hex, str) or int(chain_hex, 16) != chain_id:
            raise SystemExit(f"Tempo RPC {rpc_url} returned unexpected chainId {chain_hex!r}")
        nonce_hex = rpc_call(rpc_url, "eth_getTransactionCount", [payer, "pending"])
        nonce = int(str(nonce_hex), 16)

    if gas_price is None:
        gp_hex = rpc_call(rpc_url, "eth_gasPrice", [])
        gas_price = max(int(str(gp_hex), 16), 1)

    if gas_limit is None:
        try:
            est_hex = rpc_call(
                rpc_url,
                "eth_estimateGas",
                [{"from": payer, "to": currency, "data": calldata, "value": "0x0"}],
            )
            gas_limit = max(int(int(str(est_hex), 16) * 1.25), 120_000)
        except SystemExit:
            gas_limit = 180_000

    tx = {
        "chainId": chain_id,
        "nonce": nonce,
        "to": Account._parse_private_key if False else currency,  # noqa: SIM210
        "value": 0,
        "gas": gas_limit,
        "gasPrice": gas_price,
        "data": calldata,
    }
    # Normalize checksum address for eth_account when possible.
    try:
        from eth_utils import to_checksum_address

        tx["to"] = to_checksum_address(currency)
    except Exception:
        pass

    signed = acct.sign_transaction(tx)
    raw_hex = "0x" + signed.raw_transaction.hex().removeprefix("0x")
    tx_hash = "0x" + signed.hash.hex().removeprefix("0x")
    return raw_hex, tx_hash.lower(), payer


def broadcast_tempo_and_wait_receipt(
    rpc_url: str, raw_tx_hex: str, *, timeout_s: int = 30
) -> str:
    tx_hash = str(rpc_call(rpc_url, "eth_sendRawTransaction", [raw_tx_hex])).lower()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        receipt = rpc_call(rpc_url, "eth_getTransactionReceipt", [tx_hash])
        if isinstance(receipt, dict):
            if receipt.get("status") != "0x1":
                raise SystemExit(f"Tempo transaction reverted on-chain: {tx_hash}")
            return tx_hash
        time.sleep(0.5)
    raise SystemExit(
        f"Tempo tx {tx_hash} broadcast but receipt timed out after {timeout_s}s. "
        f"Once confirmed, retry cleanly with: submit --rail mpp --tempo-tx-hash {tx_hash}"
    )


def build_mpp_credential_header(match: dict, proof: dict) -> str:
    credential = {
        "challenge": {
            "id": match["id"],
            "realm": match.get("realm", ""),
            "method": match["method"],
            "intent": match["intent"],
            "expires": match["expires"],
            "request": match["request"],
        },
        "payload": proof,
    }
    return "Payment " + encode_b64url_json(credential)


def _validate_https_url(url: str, flag_name: str, *, allow_localhost: bool = False) -> str:
    trimmed = url.strip()
    if trimmed.startswith("https://"):
        return trimmed
    if allow_localhost and trimmed.startswith(("http://127.0.0.1", "http://localhost")):
        return trimmed
    raise SystemExit(f"{flag_name} must be an https:// URL; got {url!r}")


def build_payload(args: argparse.Namespace) -> dict:
    payload: dict[str, object] = {}
    case_count: int | None = None
    lane = getattr(args, "lane", "skills") or "skills"
    synthesize_env = bool(getattr(args, "synthesize_env", False))

    repo_url_raw = getattr(args, "repo_url", None)
    repo_url = _validate_https_url(repo_url_raw, "--repo-url") if repo_url_raw else None

    if lane == "environments":
        has_inline_env = any(
            getattr(args, attr, None)
            for attr in ("inline_skill_md", "description_md", "harbor_tasks_json")
        ) or bool(repo_url)
        if getattr(args, "archive", None):
            archive, _ = load_archive_bytes(Path(args.archive), lane="environments")
            sha256 = hashlib.sha256(archive).hexdigest()
            payload["material_archive_base64"] = base64.b64encode(archive).decode("ascii")
            payload["material_sha256"] = sha256
        elif has_inline_env:
            if getattr(args, "inline_skill_md", None):
                payload["skill_md"] = Path(args.inline_skill_md).read_text(encoding="utf-8")
            if getattr(args, "description_md", None):
                desc_val = str(args.description_md)
                desc_path = Path(desc_val)
                payload["description_md"] = (
                    desc_path.read_text(encoding="utf-8") if desc_path.is_file() else desc_val
                )
            if getattr(args, "harbor_tasks_json", None):
                tasks_data = json.loads(Path(args.harbor_tasks_json).read_text(encoding="utf-8"))
                if not isinstance(tasks_data, list) or len(tasks_data) < 1:
                    raise SystemExit("--harbor-tasks-json must contain a non-empty JSON array")
                payload["harbor_tasks"] = tasks_data
        else:
            raise SystemExit(
                "Environment lane requires an archive/folder path or at least one of "
                "--skill-md, --description-md, --repo-url, or --harbor-tasks-json."
            )

        if getattr(args, "target_harness", None):
            payload["target_harness"] = args.target_harness
        if getattr(args, "wanted_tasks", None) is not None:
            payload["wanted_tasks"] = int(args.wanted_tasks)
    else:
        if getattr(args, "inline_skill_md", None) or getattr(args, "inline_cases_json", None):
            if not getattr(args, "inline_skill_md", None):
                raise SystemExit(
                    "Inline mode requires --skill-md <SKILL.md> (with --cases-json or --synthesize-env)"
                )
            skill_text = Path(args.inline_skill_md).read_text(encoding="utf-8")
            payload["skill_md"] = skill_text
            if getattr(args, "inline_cases_json", None):
                cases_data = json.loads(Path(args.inline_cases_json).read_text(encoding="utf-8"))
                if not isinstance(cases_data, list) or len(cases_data) < 3:
                    raise SystemExit(
                        "--cases-json must contain a JSON array of at least 3 case objects"
                    )
                case_count = len(cases_data)
                payload["cases"] = cases_data
            elif not synthesize_env:
                raise SystemExit(
                    "Inline mode requires both --skill-md <SKILL.md> and --cases-json <cases.json> "
                    "(or pass --synthesize-env for zero-case Skill2Env auto-synthesis)"
                )
        elif getattr(args, "archive", None):
            cases_override = Path(args.cases) if getattr(args, "cases", None) else None
            archive, case_count = load_archive_bytes(
                Path(args.archive),
                cases_override=cases_override,
                lane="skills",
                allow_no_cases=synthesize_env,
            )
            sha256 = hashlib.sha256(archive).hexdigest()
            payload["material_archive_base64"] = base64.b64encode(archive).decode("ascii")
            payload["material_sha256"] = sha256
        else:
            raise SystemExit(
                "Provide either an archive/folder path, --skill-md + --cases-json, "
                "or --skill-md --synthesize-env for Skill2Env submission."
            )

        if synthesize_env:
            payload["synthesize_env"] = True
            payload["env_mode"] = "synthesized_skill2env"

    if (
        lane == "skills"
        and not synthesize_env
        and case_count is not None
        and case_count < WORKFLOW_MIN_CASES
    ):
        print(
            f"[advisory] Submitted {case_count} cases. The smoke minimum is 3; >= {WORKFLOW_MIN_CASES} cases are "
            f"recommended for workflow validation and >= {EVIDENCE_RECOMMENDED_CASES} distinct cases for paired binary statistical power.",
            file=sys.stderr,
        )
    elif (
        lane == "skills"
        and not synthesize_env
        and case_count is not None
        and case_count < EVIDENCE_RECOMMENDED_CASES
    ):
        print(
            f"[advisory] Submitted {case_count} cases (workflow-grade split). For statistically powered paired binary proof "
            f"(>= 7 independent final cases, exact two-sided McNemar p < 0.05), submit >= {EVIDENCE_RECOMMENDED_CASES} distinct cases.",
            file=sys.stderr,
        )

    if repo_url:
        payload["repo_url"] = repo_url
    if getattr(args, "expected_nop_reward", None) is not None:
        payload["expected_nop_reward"] = args.expected_nop_reward
    if getattr(args, "preferred_model", None):
        payload["preferred_model"] = args.preferred_model
    if getattr(args, "target_effort", None):
        payload["target_effort"] = args.target_effort
    if getattr(args, "success_url", None):
        payload["success_url"] = _validate_https_url(
            args.success_url, "--success-url", allow_localhost=True
        )
    if getattr(args, "cancel_url", None):
        payload["cancel_url"] = _validate_https_url(
            args.cancel_url, "--cancel-url", allow_localhost=True
        )

    collateral_urls = getattr(args, "collateral_urls", None)
    if collateral_urls:
        payload["collateral_urls"] = collateral_urls
    elif getattr(args, "collateral_none", False):
        payload["collateral_urls"] = "none"

    for field in (
        "title",
        "success",
        "customer_company",
        "customer_contact_name",
        "customer_contact_email",
        "adoption_workflow",
        "adoption_setup",
        "adoption_owner",
        "adoption_target",
        "adoption_failure_cost",
        "adoption_blocker",
        "request_id",
    ):
        val = getattr(args, field, None)
        if val:
            payload[field] = val
    return payload


def cmd_discover(args: argparse.Namespace) -> int:
    lane = getattr(args, "lane", "skills") or "skills"
    url = args.origin.rstrip("/") + endpoint_for_rail(args.rail, lane=lane)
    status, _headers, body = http_json("GET", url)
    print(json.dumps({"url": url, "status": status, "body": body}, indent=2))
    return 0 if status == 200 else 1


def parse_extra_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    for raw in getattr(args, "headers", None) or []:
        if ":" not in raw:
            raise SystemExit(f"Invalid --header value (expected 'Name: Value'): {raw}")
        k, v = raw.split(":", 1)
        headers[k.strip()] = v.strip()
    return headers


def cmd_preflight(args: argparse.Namespace) -> int:
    lane = getattr(args, "lane", "skills") or "skills"
    if args.rail == "stripe":
        raise SystemExit(
            "POST /uplift/stripe starts a Stripe Checkout Session directly instead of returning HTTP 402. "
            "Run `preflight --rail dual` for a $0 dry validation check, or `pay --rail stripe` to create a Checkout Session."
        )
    url = args.origin.rstrip("/") + endpoint_for_rail(args.rail, lane=lane)
    payload = build_payload(args)
    headers = parse_extra_headers(args)
    status, resp_headers, body = http_json("POST", url, payload=payload, headers=headers)
    pr_header = first_header(resp_headers, "payment-required")
    out = {
        "url": url,
        "status": status,
        "material_sha256": payload.get("material_sha256") or body.get("material_sha256"),
        "x402_payment_required_header": pr_header,
        "x402_payment_required_decoded": decode_b64_json(pr_header),
        "mpp_challenges": parse_mpp_challenges(resp_headers),
        "body": body,
    }
    print(json.dumps(out, indent=2))
    return 0 if status == 402 else 1


def build_mpp_authorization(
    url: str,
    payload: dict,
    method: str,
    tx_hash: str | None,
    raw_tx: str | None,
    extra_headers: dict[str, str] | None = None,
) -> str:
    """Preflight the endpoint to get a fresh HMAC-bound MPP challenge, then wrap tx proof."""
    pre_status, pre_headers, pre_body = http_json(
        "POST", url, payload=payload, headers=extra_headers
    )
    if pre_status != 402:
        raise SystemExit(
            f"Preflight expected HTTP 402 to obtain {method} MPP challenge, "
            f"got {pre_status}: {json.dumps(pre_body)}"
        )
    challenges = parse_mpp_challenges(pre_headers)
    match = next(
        (c for c in challenges if c.get("method") == method and c.get("intent") == "charge"),
        None,
    )
    if not match:
        raise SystemExit(
            f"No MPP method='{method}' intent='charge' challenge advertised in 402 response"
        )
    proof = (
        {"type": "hash", "hash": tx_hash}
        if tx_hash
        else {"type": "transaction", "signature": raw_tx}
    )
    return build_mpp_credential_header(match, proof)


def download_verified_package(
    origin: str,
    rail: str,
    order_id: str,
    token: str,
    out_path: Path,
    *,
    lane: str = "skills",
) -> dict:
    url = f"{origin.rstrip('/')}{endpoint_for_rail(rail, lane=lane)}/{order_id}/package"
    status, resp_headers, raw = http_raw(
        "GET",
        url,
        headers={"Authorization": f"Bearer {token.strip()}"},
        accept="application/gzip, application/json",
    )
    if status != 200:
        try:
            body = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            body = {"raw": raw.decode("utf-8", errors="replace")}
        return {"ok": False, "url": url, "status": status, "body": body}

    expected_sha = first_header(resp_headers, "x-package-sha256")
    actual_sha = hashlib.sha256(raw).hexdigest()
    if expected_sha and expected_sha.lower() != actual_sha.lower():
        raise SystemExit(
            f"SHA-256 mismatch on downloaded package: header={expected_sha} actual={actual_sha}"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    return {
        "ok": True,
        "url": url,
        "status": status,
        "output_path": str(out_path.resolve()),
        "size_bytes": len(raw),
        "sha256": actual_sha,
    }


def wait_for_order(
    origin: str,
    rail: str,
    order_id: str,
    token: str,
    *,
    lane: str = "skills",
    poll_interval_s: float = 15.0,
    timeout_s: float = 3600.0,
    download_out: Path | None = None,
) -> dict:
    status_url = f"{origin.rstrip('/')}{endpoint_for_rail(rail, lane=lane)}/{order_id}"
    deadline = time.monotonic() + timeout_s
    last_stage = None
    last_body: dict = {}

    while True:
        st, _hdrs, body = http_json(
            "GET", status_url, headers={"Authorization": f"Bearer {token.strip()}"}
        )
        if st != 200:
            raise SystemExit(f"Status poll returned HTTP {st}: {json.dumps(body)}")
        last_body = body
        state = str(body.get("state") or "")
        progress = body.get("live_progress") or {}
        stage_line = f"{state} | {progress.get('stage') or '-'}: {progress.get('message') or ''}"
        if stage_line != last_stage:
            print(f"[poll {order_id}] {stage_line}", file=sys.stderr, flush=True)
            last_stage = stage_line

        if state in TERMINAL_STATES:
            result: dict[str, object] = {"final_status": body}
            if state == "delivered" and download_out is not None:
                dl = download_verified_package(
                    origin, rail, order_id, token, download_out, lane=lane
                )
                result["download"] = dl
            return result

        if time.monotonic() >= deadline:
            return {
                "timed_out": True,
                "final_status": last_body,
            }
        time.sleep(max(1.0, poll_interval_s))


def cmd_pay(args: argparse.Namespace) -> int:
    """Preflight ($0), validate terms, write durable purchase journal BEFORE POST, pay via Base x402 / Tempo MPP / Stripe Checkout, and optionally wait/download."""
    lane = getattr(args, "lane", "skills") or "skills"
    # Lock dual to one explicit rail before signing; NEVER switch rails after an ambiguous outcome.
    rail = "x402" if args.rail == "dual" else args.rail
    url = args.origin.rstrip("/") + endpoint_for_rail(rail, lane=lane)
    payload = build_payload(args)
    if not payload.get("request_id"):
        payload["request_id"] = str(uuid.uuid4())
    request_id = str(payload["request_id"])

    extra_headers = parse_extra_headers(args)
    extra_headers.setdefault("Idempotency-Key", request_id)

    if rail == "stripe":
        journal_path = resolve_journal_path(args, request_id)
        receipt_meta: dict[str, object] = {
            "lane": lane,
            "rail": rail,
            "url": url,
            "request_id": request_id,
            "material_sha256": payload.get("material_sha256"),
        }
        journal_record: dict[str, object] = {
            "version": 2,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "pending_submission",
            "origin": args.origin.rstrip("/"),
            "lane": lane,
            "rail": rail,
            "url": url,
            "request_id": request_id,
            "material_sha256": payload.get("material_sha256"),
            "accepted_terms": {"rail": "stripe_checkout", "lane": lane},
            "meta": receipt_meta,
            "extra_headers": extra_headers,
            "payment_header_name": None,
            "payment_header_value": None,
            "payload": payload,
        }
        write_json_atomic(journal_path, journal_record)
        receipt_meta["journal_path"] = str(journal_path.resolve())
        return _submit_and_finalize_journal(
            journal_path,
            journal_record,
            dict(extra_headers),
            origin=args.origin,
            lane=lane,
            rail=rail,
            receipt_out=args.receipt_out,
            wait=args.wait,
            poll_interval=args.poll_interval,
            wait_timeout=args.wait_timeout,
            out_path=args.out,
            no_download=args.no_download,
        )

    max_price_str = args.max_price_usdc or default_max_price_for_lane(lane)
    max_atomic = parse_max_price_atomic(max_price_str)
    max_cents = parse_max_price_cents(max_price_str)
    expected_pay_to = getattr(args, "expected_pay_to", None)
    private_key: str | None = load_private_key(args) if rail in ("x402", "mpp") else None

    pre_status, pre_headers, pre_body = http_json("POST", url, payload=payload, headers=extra_headers)
    if pre_status != 402:
        print(json.dumps({"stage": "preflight", "url": url, "status": pre_status, "body": pre_body}, indent=2))
        return 1

    material_sha = payload.get("material_sha256") or pre_body.get("material_sha256")
    payment_header_name: str
    payment_header_value: str
    accepted_terms: dict[str, object]
    receipt_meta = {
        "lane": lane,
        "rail": rail,
        "url": url,
        "request_id": request_id,
        "material_sha256": material_sha,
    }

    if rail == "x402":
        assert private_key is not None
        pr_decoded = decode_b64_json(first_header(pre_headers, "payment-required")) or pre_body.get(
            "payment_required"
        )
        if not isinstance(pr_decoded, dict):
            raise SystemExit("402 response did not contain a decodable PAYMENT-REQUIRED header.")
        accepts = pr_decoded.get("accepts") or []
        req = next(
            (a for a in accepts if a.get("network") == f"eip155:{BASE_CHAIN_ID}" and a.get("scheme") == "exact"),
            None,
        )
        if not req:
            raise SystemExit(
                f"No exact Base Mainnet (eip155:{BASE_CHAIN_ID}) requirement found in 402 PAYMENT-REQUIRED."
            )
        accepted_terms = validate_x402_terms(req, max_atomic, expected_pay_to=expected_pay_to)
        sig_header, _payment_obj, payer = sign_x402_eip3009(
            req, pr_decoded.get("resource"), private_key
        )
        payment_header_name = "PAYMENT-SIGNATURE"
        payment_header_value = sig_header
        receipt_meta.update(
            payer=payer,
            amount_atomic=accepted_terms["amount_atomic"],
            network=accepted_terms["network"],
        )
    elif rail == "mpp":
        assert private_key is not None
        match = extract_mpp_challenge(pre_headers, pre_body, "tempo")
        if not match:
            raise SystemExit("No Tempo MPP charge challenge advertised in 402 WWW-Authenticate header.")
        accepted_terms = validate_tempo_mpp_terms(
            match,
            max_atomic,
            expected_material_sha256=str(material_sha) if material_sha else None,
            expected_pay_to=expected_pay_to,
        )
        raw_tx, tx_hash, payer = sign_tempo_mpp_transaction(
            match, private_key, rpc_url=args.tempo_rpc_url
        )
        # draft-tempo-charge-00: memo-bound challenges strictly use pull mode (type: "transaction")
        proof = {"type": "transaction", "signature": raw_tx}
        payment_header_name = "Authorization"
        payment_header_value = build_mpp_credential_header(match, proof)
        receipt_meta.update(
            payer=payer,
            amount_atomic=accepted_terms["amount_atomic"],
            network=accepted_terms["network"],
            signed_tx_hash=tx_hash,
        )
    elif rail == "stripe-spt":
        match = extract_mpp_challenge(pre_headers, pre_body, "stripe")
        if not match:
            raise SystemExit(
                'No Stripe MPP method="stripe" intent="charge" challenge advertised in 402 response.'
            )
        accepted_terms = validate_stripe_mpp_terms(match, max_cents)
        spt = (getattr(args, "stripe_spt", None) or os.environ.get("STRIPE_SPT", "")).strip()
        if not spt:
            raise SystemExit(
                f"Stripe MPP requires --stripe-spt spt_... or STRIPE_SPT env var "
                f"(networkId={accepted_terms.get('network_id')}, amount={accepted_terms.get('amount_cents')} cents)."
            )
        payment_header_name = "Authorization"
        payment_header_value = build_mpp_credential_header(match, {"spt": spt})
        receipt_meta.update(
            amount_cents=accepted_terms["amount_cents"],
            currency=accepted_terms["currency"],
            network_id=accepted_terms.get("network_id"),
        )
    else:
        raise SystemExit(f"Unsupported --rail for pay: {rail}")

    # Persist durable client purchase journal BEFORE sending the paid HTTP POST
    # (NEVER contains the private key) so any dropped 201 or 502 settlement_uncertain
    # can be recovered safely via `recover <journal.json>` without re-signing.
    journal_path = resolve_journal_path(args, request_id)
    journal_record = {
        "version": 2,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending_submission",
        "origin": args.origin.rstrip("/"),
        "lane": lane,
        "rail": rail,
        "url": url,
        "request_id": request_id,
        "material_sha256": material_sha,
        "accepted_terms": accepted_terms,
        "meta": receipt_meta,
        "extra_headers": extra_headers,
        "payment_header_name": payment_header_name,
        "payment_header_value": payment_header_value,
        "payload": payload,
    }
    write_json_atomic(journal_path, journal_record)
    receipt_meta["journal_path"] = str(journal_path.resolve())

    send_headers = dict(extra_headers)
    send_headers[payment_header_name] = payment_header_value
    return _submit_and_finalize_journal(
        journal_path,
        journal_record,
        send_headers,
        origin=args.origin,
        lane=lane,
        rail=rail,
        receipt_out=args.receipt_out,
        wait=args.wait,
        poll_interval=args.poll_interval,
        wait_timeout=args.wait_timeout,
        out_path=args.out,
        no_download=args.no_download,
    )


def resolve_journal_path(args: argparse.Namespace, request_id: str) -> Path:
    if getattr(args, "journal", None):
        return Path(args.journal)
    if getattr(args, "receipt_out", None):
        rp = Path(args.receipt_out)
        return rp.with_suffix(".journal.json")
    return Path(f".techtree-purchase-{request_id[:8]}.journal.json")


def _submit_and_finalize_journal(
    journal_path: Path,
    journal_record: dict[str, object],
    send_headers: dict[str, str],
    *,
    origin: str,
    lane: str = "skills",
    rail: str,
    receipt_out: str | None,
    wait: bool,
    poll_interval: float,
    wait_timeout: float,
    out_path: str | None,
    no_download: bool,
) -> int:
    url = str(journal_record["url"])
    payload = journal_record["payload"]
    assert isinstance(payload, dict)

    try:
        status, resp_headers, body = http_json(
            "POST", url, payload=payload, headers=send_headers, timeout=90
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        journal_record["status"] = "transport_error"
        journal_record["last_error"] = str(exc)
        write_json_atomic(journal_path, journal_record)
        print(
            f"[recovery] Network error while submitting paid request: {exc}\n"
            f"[recovery] DO NOT pay again. Recover your order safely with:\n"
            f"  python3 {Path(__file__).name} recover {journal_path.resolve()} --wait",
            file=sys.stderr,
        )
        return 1

    if isinstance(body, dict) and body.get("material_sha256") and not journal_record.get("material_sha256"):
        journal_record["material_sha256"] = body.get("material_sha256")
        meta = journal_record.get("meta")
        if isinstance(meta, dict):
            meta["material_sha256"] = body.get("material_sha256")

    pr_header = first_header(resp_headers, "payment-response") or first_header(
        resp_headers, "x-payment-response"
    )
    mpp_receipt = first_header(resp_headers, "payment-receipt")
    out: dict[str, object] = {
        "url": url,
        "status": status,
        "journal_path": str(journal_path.resolve()),
        "meta": journal_record.get("meta") or {},
        "x402_payment_response_decoded": decode_b64_json(pr_header),
        "mpp_payment_receipt_decoded": decode_b64_json(mpp_receipt),
        "body": body,
    }

    journal_record["status"] = "confirmed" if status in (200, 201) else f"http_{status}"
    journal_record["last_response"] = out
    write_json_atomic(journal_path, journal_record)

    if receipt_out:
        write_json_atomic(Path(receipt_out), out)

    if status not in (200, 201):
        if status in (409, 502):
            print(
                f"[recovery] HTTP {status} received. DO NOT sign a second payment. "
                f"To reconcile or recover your existing purchase using the exact original credential, run:\n"
                f"  python3 {Path(__file__).name} recover {journal_path.resolve()} --wait",
                file=sys.stderr,
            )
        print(json.dumps(out, indent=2))
        return 1

    if rail == "stripe" and isinstance(body, dict) and body.get("checkout_url"):
        tracking = body.get("tracking_url")
        msg = (
            f"[stripe] Checkout session created for order {body.get('order_id')}\n"
            f"[stripe] Complete payment at: {body.get('checkout_url')}"
        )
        if tracking:
            msg += f"\n[stripe] Live tracking page: {tracking}"
        print(msg, file=sys.stderr, flush=True)

    if wait and isinstance(body, dict) and body.get("order_id") and body.get("status_token"):
        dl_out = (
            Path(out_path)
            if out_path
            else default_package_filename(lane, str(body["order_id"]))
        )
        wait_res = wait_for_order(
            origin,
            rail,
            str(body["order_id"]),
            str(body["status_token"]),
            lane=lane,
            poll_interval_s=poll_interval,
            timeout_s=wait_timeout,
            download_out=dl_out if not no_download else None,
        )
        out["wait"] = wait_res
        journal_record["last_response"] = out
        write_json_atomic(journal_path, journal_record)
        if receipt_out:
            write_json_atomic(Path(receipt_out), out)

    print(json.dumps(out, indent=2))
    return 0


def cmd_recover(args: argparse.Namespace) -> int:
    """Safely recover a dropped 201 or reconcile a pending 502 settlement from a pre-written purchase journal (stdlib only, zero re-signing)."""
    journal_path = Path(args.journal_file)
    if not journal_path.is_file():
        raise SystemExit(f"Purchase journal not found: {journal_path}")
    journal_record = json.loads(journal_path.read_text(encoding="utf-8"))
    rail = str(journal_record.get("rail") or "x402") if isinstance(journal_record, dict) else ""
    if not isinstance(journal_record, dict) or (
        rail != "stripe" and not journal_record.get("payment_header_name")
    ):
        raise SystemExit(f"Invalid purchase journal: {journal_path}")

    origin = str(journal_record.get("origin") or args.origin)
    lane = str(journal_record.get("lane") or getattr(args, "lane", "skills") or "skills")
    send_headers = dict(journal_record.get("extra_headers") or {})
    if journal_record.get("payment_header_name"):
        send_headers[str(journal_record["payment_header_name"])] = str(
            journal_record["payment_header_value"]
        )

    return _submit_and_finalize_journal(
        journal_path,
        journal_record,
        send_headers,
        origin=origin,
        lane=lane,
        rail=rail,
        receipt_out=args.receipt_out,
        wait=args.wait,
        poll_interval=args.poll_interval,
        wait_timeout=args.wait_timeout,
        out_path=args.out,
        no_download=args.no_download,
    )


def cmd_submit(args: argparse.Namespace) -> int:
    lane = getattr(args, "lane", "skills") or "skills"
    rail = args.rail
    stripe_spt = (getattr(args, "stripe_spt", None) or os.environ.get("STRIPE_SPT", "")).strip()
    if rail == "dual":
        if stripe_spt:
            rail = "stripe-spt"
        elif args.tempo_tx_hash or args.tempo_raw_tx:
            rail = "mpp"
        elif args.payment_signature or os.environ.get("X402_PAYMENT_SIGNATURE"):
            rail = "x402"
    url = args.origin.rstrip("/") + endpoint_for_rail(rail, lane=lane)
    payload = build_payload(args)
    if not payload.get("request_id"):
        payload["request_id"] = str(uuid.uuid4())
    headers: dict[str, str] = parse_extra_headers(args)
    headers.setdefault("Idempotency-Key", str(payload["request_id"]))

    sig = args.payment_signature or os.environ.get("X402_PAYMENT_SIGNATURE")
    mpp_cred = args.mpp_credential or os.environ.get("MPP_PAYMENT_CREDENTIAL")

    if rail == "stripe":
        pass
    elif sig:
        headers["PAYMENT-SIGNATURE"] = sig.strip()
    elif mpp_cred:
        val = mpp_cred.strip()
        headers["Authorization"] = val if val.lower().startswith("payment ") else f"Payment {val}"
    elif rail == "stripe-spt" or stripe_spt:
        if not stripe_spt:
            raise SystemExit("Provide --stripe-spt spt_... or set STRIPE_SPT for --rail stripe-spt.")
        pre_status, pre_headers, pre_body = http_json("POST", url, payload=payload, headers=headers)
        if pre_status != 402:
            raise SystemExit(
                f"Preflight expected HTTP 402 to obtain stripe MPP challenge, got {pre_status}: {json.dumps(pre_body)}"
            )
        match = extract_mpp_challenge(pre_headers, pre_body, "stripe")
        if not match:
            raise SystemExit('No MPP method="stripe" intent="charge" challenge advertised in 402 response')
        headers["Authorization"] = build_mpp_credential_header(match, {"spt": stripe_spt})
    elif args.tempo_tx_hash or args.tempo_raw_tx:
        headers["Authorization"] = build_mpp_authorization(
            url, payload, "tempo", args.tempo_tx_hash, args.tempo_raw_tx, extra_headers=headers
        )
    elif args.arc_tx_hash or args.arc_raw_tx:
        arc_url = args.origin.rstrip("/") + endpoint_for_rail("dual", lane=lane)
        url = arc_url
        headers["Authorization"] = build_mpp_authorization(
            url, payload, "arc", args.arc_tx_hash, args.arc_raw_tx, extra_headers=headers
        )
    else:
        raise SystemExit(
            "Provide one payment proof: --payment-signature (Base/Arc x402), "
            "--mpp-credential (Authorization: Payment), --tempo-tx-hash / --tempo-raw-tx (Tempo MPP), "
            "--arc-tx-hash / --arc-raw-tx (Arc USDC), or use --rail stripe / the `pay` subcommand."
        )

    status, resp_headers, body = http_json("POST", url, payload=payload, headers=headers)
    pr_header = first_header(resp_headers, "payment-response") or first_header(
        resp_headers, "x-payment-response"
    )
    mpp_receipt = first_header(resp_headers, "payment-receipt")
    out: dict[str, object] = {
        "url": url,
        "status": status,
        "x402_payment_response_decoded": decode_b64_json(pr_header),
        "mpp_payment_receipt_decoded": decode_b64_json(mpp_receipt),
        "body": body,
    }
    if (
        status in (200, 201)
        and rail == "stripe"
        and isinstance(body, dict)
        and body.get("checkout_url")
    ):
        print(
            f"[stripe] Complete payment at: {body.get('checkout_url')}",
            file=sys.stderr,
            flush=True,
        )
    if (
        status in (200, 201)
        and getattr(args, "wait", False)
        and isinstance(body, dict)
        and body.get("order_id")
        and body.get("status_token")
    ):
        dl_out = (
            Path(args.out)
            if getattr(args, "out", None)
            else default_package_filename(lane, str(body["order_id"]))
        )
        out["wait"] = wait_for_order(
            args.origin,
            rail,
            str(body["order_id"]),
            str(body["status_token"]),
            lane=lane,
            poll_interval_s=args.poll_interval,
            timeout_s=args.wait_timeout,
            download_out=dl_out,
        )
    print(json.dumps(out, indent=2))
    return 0 if status in (200, 201) else 1


def cmd_status(args: argparse.Namespace) -> int:
    lane = getattr(args, "lane", "skills") or "skills"
    token = args.status_token or os.environ.get("TECHTREE_ORDER_STATUS_TOKEN")
    if not token:
        raise SystemExit("Provide --status-token or set TECHTREE_ORDER_STATUS_TOKEN.")
    if getattr(args, "wait", False):
        dl_out = Path(args.out) if getattr(args, "out", None) else None
        res = wait_for_order(
            args.origin,
            args.rail,
            args.order_id,
            token,
            lane=lane,
            poll_interval_s=args.poll_interval,
            timeout_s=args.wait_timeout,
            download_out=dl_out,
        )
        print(json.dumps(res, indent=2))
        return 0 if not res.get("timed_out") else 1

    url = f"{args.origin.rstrip('/')}{endpoint_for_rail(args.rail, lane=lane)}/{args.order_id}"
    status, _headers, body = http_json(
        "GET", url, headers={"Authorization": f"Bearer {token.strip()}"}
    )
    print(json.dumps({"url": url, "status": status, "body": body}, indent=2))
    return 0 if status == 200 else 1


def cmd_download(args: argparse.Namespace) -> int:
    lane = getattr(args, "lane", "skills") or "skills"
    token = args.status_token or os.environ.get("TECHTREE_ORDER_STATUS_TOKEN")
    if not token:
        raise SystemExit("Provide --status-token or set TECHTREE_ORDER_STATUS_TOKEN.")
    out_path = Path(args.out) if args.out else default_package_filename(lane, args.order_id)
    res = download_verified_package(
        args.origin, args.rail, args.order_id, token, out_path, lane=lane
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


def add_submission_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "archive",
        nargs="?",
        help="Path to a Skill/Environment .tar.gz archive, folder, or SKILL.md (with --cases or --synthesize-env)",
    )
    parser.add_argument(
        "--cases", help="Optional separate cases/*.json directory when packing from SKILL.md"
    )
    parser.add_argument(
        "--skill-md",
        dest="inline_skill_md",
        help="Inline JSON mode: path to SKILL.md (with --cases-json, --synthesize-env, or --lane environments)",
    )
    parser.add_argument(
        "--cases-json",
        dest="inline_cases_json",
        help="Inline JSON mode: path to JSON file containing an array of >= 3 {prompt, answer, wrong} or rubric cases",
    )
    parser.add_argument(
        "--synthesize-env",
        dest="synthesize_env",
        action="store_true",
        help="Zero-case Skill2Env auto-synthesis mode (allows bare SKILL.md without cases/)",
    )
    parser.add_argument(
        "--repo-url",
        dest="repo_url",
        help="Optional public https:// Git repository URL (Repo2RLEnv / coupled Skill2Env context)",
    )
    parser.add_argument(
        "--description-md",
        dest="description_md",
        help="Environment lane: path to description.md or inline markdown specification",
    )
    parser.add_argument(
        "--target-harness",
        dest="target_harness",
        choices=TARGET_HARNESSES,
        help="Environment lane target harness: harbor (default), openenv, or verifiers",
    )
    parser.add_argument(
        "--harbor-tasks-json",
        dest="harbor_tasks_json",
        help="Environment lane: path to JSON array of inline Harbor task objects",
    )
    parser.add_argument(
        "--wanted-tasks",
        dest="wanted_tasks",
        type=int,
        help="Environment lane: requested task count (1..100)",
    )
    parser.add_argument(
        "--expected-nop-reward",
        dest="expected_nop_reward",
        type=float,
        help="Environment lane: expected nop reward floor (default 0.0)",
    )
    parser.add_argument(
        "--preferred-model",
        dest="preferred_model",
        help="Target model this Skill/Env runs on most (default & recommended: gemini-4-neon at high effort; also claude-opus-5-5, claude-fable-5-2, gpt-6.2-astra, gpt-6.2-sol, inkling-2-mini, qwen4-35b-a3b)",
    )
    parser.add_argument(
        "--target-effort",
        dest="target_effort",
        choices=TARGET_EFFORTS,
        help="Target reasoning effort level (low, medium, high, xhigh, max)",
    )
    parser.add_argument(
        "--success-url",
        dest="success_url",
        help="Optional Stripe Checkout success return URL (only used with --rail stripe)",
    )
    parser.add_argument(
        "--cancel-url",
        dest="cancel_url",
        help="Optional Stripe Checkout cancel return URL (only used with --rail stripe)",
    )
    parser.add_argument(
        "--collateral-url",
        dest="collateral_urls",
        action="append",
        help="Optional public https:// collateral URL (repeatable)",
    )
    parser.add_argument(
        "--collateral-none",
        dest="collateral_none",
        action="store_true",
        help="Explicitly declare no external collateral URLs",
    )
    parser.add_argument(
        "--header",
        dest="headers",
        action="append",
        help="Optional extra HTTP header 'Name: Value' (e.g. SIWA headers to link a Regents account)",
    )
    parser.add_argument("--title", help="Short order title")
    parser.add_argument("--success", help="Success criteria note")
    parser.add_argument("--customer-company", dest="customer_company")
    parser.add_argument("--customer-contact-name", dest="customer_contact_name")
    parser.add_argument("--customer-contact-email", dest="customer_contact_email")
    parser.add_argument("--adoption-workflow", dest="adoption_workflow")
    parser.add_argument("--adoption-setup", dest="adoption_setup")
    parser.add_argument("--adoption-owner", dest="adoption_owner")
    parser.add_argument("--adoption-target", dest="adoption_target")
    parser.add_argument("--adoption-failure-cost", dest="adoption_failure_cost")
    parser.add_argument("--adoption-blocker", dest="adoption_blocker")
    parser.add_argument("--request-id", dest="request_id", help="Optional idempotency UUID")


def add_wait_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--wait", action="store_true", help="Poll status_url until terminal state")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=15.0,
        help="Seconds between status polls when --wait is enabled (default: 15)",
    )
    parser.add_argument(
        "--wait-timeout",
        type=float,
        default=3600.0,
        help="Maximum seconds to wait for order completion (default: 3600)",
    )
    parser.add_argument("-o", "--out", help="Output .tar.gz path when downloading delivered package")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Permissionless multi-rail Skill & Environment Uplift client (Base x402, Tempo MPP, Stripe Checkout, Arc USDC)."
    )
    parser.add_argument(
        "--origin", default=DEFAULT_ORIGIN, help=f"Site origin (default: {DEFAULT_ORIGIN})"
    )
    parser.add_argument(
        "--lane",
        choices=("skills", "environments"),
        default="skills",
        help="Target Techtree lane: skills (default) or environments",
    )
    parser.add_argument(
        "--rail",
        choices=("dual", "x402", "mpp", "stripe-spt", "stripe"),
        default="dual",
        help="Target endpoint rail: dual (/uplift), x402 (/uplift/x402), mpp (/uplift/mpp), stripe-spt (/uplift/mpp method='stripe'), or stripe (/uplift/stripe)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser(
        "discover", help="Inspect Base x402, Tempo MPP, Stripe Checkout, and Arc USDC pricing & refund terms"
    )
    p_disc.set_defaults(func=cmd_discover)

    p_pre = sub.add_parser(
        "preflight", help="Validate intake ($0) and inspect 402 x402 / MPP challenges"
    )
    add_submission_args(p_pre)
    p_pre.set_defaults(func=cmd_preflight)

    p_pay = sub.add_parser(
        "pay",
        help="One-command purchase: Base x402 EIP-3009, Tempo MPP transferWithMemo, or Stripe Checkout session, with optional wait & download",
    )
    add_submission_args(p_pay)
    add_wait_args(p_pay)
    p_pay.add_argument(
        "--private-key-env",
        default="PAYER_PRIVATE_KEY",
        help="Environment variable holding 0x-prefixed EVM private key (default: PAYER_PRIVATE_KEY; unused for --rail stripe)",
    )
    p_pay.add_argument(
        "--private-key-file",
        help="Optional file path holding 0x-prefixed EVM private key (read only if env var unset; unused for --rail stripe / stripe-spt)",
    )
    p_pay.add_argument(
        "--stripe-spt",
        dest="stripe_spt",
        help="Stripe MPP Shared Payment Token (spt_...) for --rail stripe-spt (or set STRIPE_SPT)",
    )
    p_pay.add_argument(
        "--max-price-usdc",
        default=None,
        help="Client safety cap in USDC for crypto rails; refuses to sign if server quotes more (default: 1.00 for skills, 10.00 for environments)",
    )
    p_pay.add_argument(
        "--expected-pay-to",
        help="Optional expected treasury 0x address; refuses to sign if server challenge payTo/recipient differs",
    )
    p_pay.add_argument(
        "--tempo-rpc-url",
        default=DEFAULT_TEMPO_RPC_URL,
        help=f"Tempo Mainnet RPC URL for --rail mpp (default: {DEFAULT_TEMPO_RPC_URL})",
    )
    p_pay.add_argument(
        "--journal",
        help="Path for durable pre-submission purchase journal JSON (written BEFORE paid POST; never stores private key)",
    )
    p_pay.add_argument(
        "--receipt-out",
        help="Optional JSON file path to persist order_id + status_token immediately after 201",
    )
    p_pay.add_argument(
        "--no-download",
        action="store_true",
        help="When --wait reaches delivered, skip downloading the .tar.gz archive",
    )
    p_pay.set_defaults(func=cmd_pay)

    p_rec = sub.add_parser(
        "recover",
        help="Recover a dropped 201 or reconcile a pending 502 settlement from a pre-written purchase journal without re-signing",
    )
    p_rec.add_argument("journal_file", help="Path to purchase journal JSON created by `pay`")
    add_wait_args(p_rec)
    p_rec.add_argument("--receipt-out", help="Optional JSON file path to save recovered receipt")
    p_rec.add_argument("--no-download", action="store_true", help="Skip downloading .tar.gz after --wait")
    p_rec.set_defaults(func=cmd_recover)

    p_sub = sub.add_parser(
        "submit", help="Submit intake with pre-signed Base/Arc x402, Tempo MPP, Arc USDC proof, or Stripe Checkout"
    )
    add_submission_args(p_sub)
    add_wait_args(p_sub)
    p_sub.add_argument(
        "--payment-signature",
        help="Base64-encoded x402 v2 PAYMENT-SIGNATURE header (Base or Arc)",
    )
    p_sub.add_argument("--mpp-credential", help="Pre-encoded MPP Authorization: Payment credential")
    p_sub.add_argument(
        "--stripe-spt",
        dest="stripe_spt",
        help="Stripe MPP Shared Payment Token (spt_...) for --rail stripe-spt (or set STRIPE_SPT)",
    )
    p_sub.add_argument(
        "--tempo-tx-hash", help="Confirmed Tempo Mainnet (4217) USDC.e transfer tx hash (0x...)"
    )
    p_sub.add_argument(
        "--tempo-raw-tx", help="Signed raw Tempo Mainnet (4217) USDC.e transfer hex (0x...)"
    )
    p_sub.add_argument(
        "--arc-tx-hash", help="Confirmed Arc Mainnet (5042) USDC transfer tx hash (0x...)"
    )
    p_sub.add_argument(
        "--arc-raw-tx", help="Signed raw Arc Mainnet (5042) USDC transfer hex (0x...)"
    )
    p_sub.set_defaults(func=cmd_submit)

    p_stat = sub.add_parser("status", help="Check order status using your private status_token")
    p_stat.add_argument("order_id", help="Order UUID returned by submit/pay")
    p_stat.add_argument("--status-token", help="Private status_token returned on creation")
    add_wait_args(p_stat)
    p_stat.set_defaults(func=cmd_status)

    p_dl = sub.add_parser(
        "download", help="Download verified uplift .tar.gz package using your private status_token"
    )
    p_dl.add_argument("order_id", help="Order UUID returned by submit/pay")
    p_dl.add_argument("--status-token", help="Private status_token returned on creation")
    p_dl.add_argument("-o", "--out", help="Output .tar.gz path")
    p_dl.set_defaults(func=cmd_download)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Call-less x402 v2 client for Techtree's Skill Uplift service.

Workflow (zero sales call, zero manual quote):
  1. `discover`  — GET  <origin>/api/v1/techtree/skills/uplift/x402 (free)
  2. `preflight` — POST <origin>/api/v1/techtree/skills/uplift/x402 without a
                   payment header: validates the Skill .tar.gz archive FIRST
                   (422 costs $0), and on valid archives returns HTTP 402 with
                   the standard base64-encoded `PAYMENT-REQUIRED` header.
  3. `submit`    — POST <origin>/api/v1/techtree/skills/uplift/x402 with
                   `PAYMENT-SIGNATURE: <base64_x402_payload>` (from your x402
                   wallet/signer), returning HTTP 201 + `PAYMENT-RESPONSE` +
                   `order_id` + `status_token`.
  4. `status`    — GET  <origin>/api/v1/techtree/skills/uplift/x402/<order_id>
                   with `Authorization: Bearer <status_token>`.

Pure Python standard library; no third-party packages required.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_ORIGIN = "https://regents.sh"
ENDPOINT = "/api/v1/techtree/skills/uplift/x402"
MAX_ARCHIVE_BYTES = 5 * 1024 * 1024


def pack_skill_dir(folder: Path, cases_override: Path | None = None) -> bytes:
    """Create a deterministic .tar.gz containing SKILL.md and cases/*.json."""
    skill_md = folder / "SKILL.md" if folder.is_dir() else folder
    cases_dir = cases_override if cases_override is not None else (folder / "cases")
    if not skill_md.is_file():
        raise SystemExit(f"Missing SKILL.md at {skill_md}")
    if not cases_dir.is_dir():
        raise SystemExit(f"Missing cases/ directory at {cases_dir} (pass --cases <dir> if separate)")
    case_files = sorted(p for p in cases_dir.rglob("*.json") if p.is_file())
    if len(case_files) < 3:
        raise SystemExit(f"Need at least 3 cases/*.json files; found {len(case_files)}")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        entries: list[tuple[str, bytes]] = [("SKILL.md", skill_md.read_bytes())]
        for path in case_files:
            rel = "cases/" + path.relative_to(cases_dir).as_posix()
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
    return archive


def load_archive_bytes(path: Path, cases_override: Path | None = None) -> bytes:
    if path.is_dir() or cases_override is not None:
        return pack_skill_dir(path, cases_override=cases_override)
    data = path.read_bytes()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SystemExit(f"Archive exceeds 5 MiB cap ({len(data)} bytes)")
    return data


def http_json(
    method: str,
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    req_headers = {"Accept": "application/json", "User-Agent": "uplift-factory-x402-client/1.0"}
    if headers:
        req_headers.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        status = err.code
        resp_headers = {k.lower(): v for k, v in err.headers.items()}
        raw = err.read().decode("utf-8", errors="replace")

    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        parsed = {"raw": raw}
    return status, resp_headers, parsed


def decode_b64_json(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        padded = value + "=" * (-len(value) % 4)
        return json.loads(base64.b64decode(padded).decode("utf-8"))
    except Exception:
        return None


def build_payload(args: argparse.Namespace) -> dict:
    cases_override = Path(args.cases) if getattr(args, "cases", None) else None
    archive = load_archive_bytes(Path(args.archive), cases_override=cases_override)
    sha256 = hashlib.sha256(archive).hexdigest()
    payload: dict[str, object] = {
        "material_archive_base64": base64.b64encode(archive).decode("ascii"),
        "material_sha256": sha256,
    }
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
    url = args.origin.rstrip("/") + ENDPOINT
    status, _headers, body = http_json("GET", url)
    print(json.dumps({"status": status, "body": body}, indent=2))
    return 0 if status == 200 else 1


def cmd_preflight(args: argparse.Namespace) -> int:
    url = args.origin.rstrip("/") + ENDPOINT
    payload = build_payload(args)
    status, headers, body = http_json("POST", url, payload=payload)
    payment_required_header = headers.get("payment-required")
    out = {
        "status": status,
        "material_sha256": payload["material_sha256"],
        "payment_required_header": payment_required_header,
        "payment_required_decoded": decode_b64_json(payment_required_header),
        "body": body,
    }
    print(json.dumps(out, indent=2))
    return 0 if status == 402 else 1


def cmd_submit(args: argparse.Namespace) -> int:
    sig = args.payment_signature or os.environ.get("X402_PAYMENT_SIGNATURE")
    if not sig:
        raise SystemExit(
            "Provide --payment-signature <base64_x402_payload> or set X402_PAYMENT_SIGNATURE."
        )
    url = args.origin.rstrip("/") + ENDPOINT
    payload = build_payload(args)
    status, headers, body = http_json(
        "POST", url, payload=payload, headers={"PAYMENT-SIGNATURE": sig.strip()}
    )
    payment_resp_header = headers.get("payment-response") or headers.get("x-payment-response")
    out = {
        "status": status,
        "payment_response_header": payment_resp_header,
        "payment_response_decoded": decode_b64_json(payment_resp_header),
        "body": body,
    }
    print(json.dumps(out, indent=2))
    return 0 if status in (200, 201) else 1


def cmd_status(args: argparse.Namespace) -> int:
    token = args.status_token or os.environ.get("TECHTREE_ORDER_STATUS_TOKEN")
    if not token:
        raise SystemExit("Provide --status-token or set TECHTREE_ORDER_STATUS_TOKEN.")
    url = f"{args.origin.rstrip('/')}{ENDPOINT}/{args.order_id}"
    status, _headers, body = http_json(
        "GET", url, headers={"Authorization": f"Bearer {token.strip()}"}
    )
    print(json.dumps({"status": status, "body": body}, indent=2))
    return 0 if status == 200 else 1


def add_submission_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("archive", help="Path to a Skill .tar.gz archive, folder (SKILL.md + cases/), or SKILL.md (with --cases)")
    parser.add_argument("--cases", help="Optional separate cases/*.json directory when packing from SKILL.md")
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Call-less x402 Skill Uplift client for Techtree.")
    parser.add_argument("--origin", default=DEFAULT_ORIGIN, help=f"Site origin (default: {DEFAULT_ORIGIN})")
    sub = parser.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser("discover", help="Inspect x402 pricing, archive rules, and refund guarantee")
    p_disc.set_defaults(func=cmd_discover)

    p_pre = sub.add_parser("preflight", help="Validate Skill archive ($0) and fetch 402 payment terms")
    add_submission_args(p_pre)
    p_pre.set_defaults(func=cmd_preflight)

    p_sub = sub.add_parser("submit", help="Submit Skill archive with signed PAYMENT-SIGNATURE header")
    add_submission_args(p_sub)
    p_sub.add_argument("--payment-signature", help="Base64-encoded x402 v2 PAYMENT-SIGNATURE header value")
    p_sub.set_defaults(func=cmd_submit)

    p_stat = sub.add_parser("status", help="Check order status using your private status_token")
    p_stat.add_argument("order_id", help="Order UUID returned by submit")
    p_stat.add_argument("--status-token", help="Private status_token returned on creation")
    p_stat.set_defaults(func=cmd_status)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

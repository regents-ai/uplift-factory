#!/usr/bin/env python3
"""Permissionless multi-rail client for Techtree's Agent Skill Uplift ($1.00 USDC).

Supports all three shareable endpoints on https://regents.sh:
  - Base x402 v2 (`--rail x402`): https://regents.sh/api/v1/techtree/skills/uplift/x402
  - Tempo MPP    (`--rail mpp`):  https://regents.sh/api/v1/techtree/skills/uplift/mpp
  - Dual-rail    (`--rail dual`): https://regents.sh/api/v1/techtree/skills/uplift

No Regents account or SIWA sign-in is required — pay 1.00 USDC directly from any
Base or Tempo wallet, poll live status with your signed `status_token`, and download
the verified uplift `.tar.gz` package when delivered.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_ORIGIN = "https://regents.sh"
RAIL_ENDPOINTS = {
    "dual": "/api/v1/techtree/skills/uplift",
    "x402": "/api/v1/techtree/skills/uplift/x402",
    "mpp": "/api/v1/techtree/skills/uplift/mpp",
}
MAX_ARCHIVE_BYTES = 5 * 1024 * 1024


def endpoint_for_rail(rail: str) -> str:
    return RAIL_ENDPOINTS.get(rail, RAIL_ENDPOINTS["dual"])


def pack_skill_dir(folder: Path, cases_override: Path | None = None) -> bytes:
    """Create a deterministic .tar.gz containing SKILL.md and cases/*.json."""
    skill_md = folder / "SKILL.md" if folder.is_dir() else folder
    cases_dir = cases_override if cases_override is not None else (folder / "cases")
    if not skill_md.is_file():
        raise SystemExit(f"Missing SKILL.md at {skill_md}")
    if not cases_dir.is_dir():
        raise SystemExit(
            f"Missing cases/ directory at {cases_dir} (pass --cases <dir> if separate)"
        )
    case_files = sorted(p for p in cases_dir.rglob("*.json") if p.is_file())
    if len(case_files) < 3:
        raise SystemExit(f"Need at least 3 cases/*.json files; found {len(case_files)}")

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
    return archive


def load_archive_bytes(path: Path, cases_override: Path | None = None) -> bytes:
    if path.is_dir() or cases_override is not None:
        return pack_skill_dir(path, cases_override=cases_override)
    data = path.read_bytes()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SystemExit(f"Archive exceeds 5 MiB cap ({len(data)} bytes)")
    return data


def http_raw(
    method: str,
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    accept: str = "application/json",
) -> tuple[int, dict[str, list[str]], bytes]:
    req_headers = {"Accept": accept, "User-Agent": "uplift-factory-multirail-client/2.0"}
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
) -> tuple[int, dict[str, list[str]], dict]:
    status, resp_headers, raw_bytes = http_raw(method, url, payload=payload, headers=headers)
    raw = raw_bytes.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        parsed = {"raw": raw}
    return status, resp_headers, parsed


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


def build_payload(args: argparse.Namespace) -> dict:
    payload: dict[str, object] = {}

    if getattr(args, "inline_skill_md", None) or getattr(args, "inline_cases_json", None):
        if not args.inline_skill_md or not args.inline_cases_json:
            raise SystemExit(
                "Inline mode requires both --skill-md <SKILL.md> and --cases-json <cases.json>"
            )
        skill_text = Path(args.inline_skill_md).read_text(encoding="utf-8")
        cases_data = json.loads(Path(args.inline_cases_json).read_text(encoding="utf-8"))
        if not isinstance(cases_data, list) or len(cases_data) < 3:
            raise SystemExit("--cases-json must contain a JSON array of at least 3 case objects")
        payload["skill_md"] = skill_text
        payload["cases"] = cases_data
    elif getattr(args, "archive", None):
        cases_override = Path(args.cases) if getattr(args, "cases", None) else None
        archive = load_archive_bytes(Path(args.archive), cases_override=cases_override)
        sha256 = hashlib.sha256(archive).hexdigest()
        payload["material_archive_base64"] = base64.b64encode(archive).decode("ascii")
        payload["material_sha256"] = sha256
    else:
        raise SystemExit(
            "Provide either an archive/folder path or --skill-md + --cases-json for inline submission."
        )

    if getattr(args, "preferred_model", None):
        payload["preferred_model"] = args.preferred_model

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
    url = args.origin.rstrip("/") + endpoint_for_rail(args.rail)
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
    url = args.origin.rstrip("/") + endpoint_for_rail(args.rail)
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


def cmd_submit(args: argparse.Namespace) -> int:
    rail = args.rail
    if rail == "dual":
        if args.tempo_tx_hash or args.tempo_raw_tx:
            rail = "mpp"
        elif args.payment_signature or os.environ.get("X402_PAYMENT_SIGNATURE"):
            rail = "x402"
    url = args.origin.rstrip("/") + endpoint_for_rail(rail)
    payload = build_payload(args)
    headers: dict[str, str] = parse_extra_headers(args)

    sig = args.payment_signature or os.environ.get("X402_PAYMENT_SIGNATURE")
    mpp_cred = args.mpp_credential or os.environ.get("MPP_PAYMENT_CREDENTIAL")

    if sig:
        headers["PAYMENT-SIGNATURE"] = sig.strip()
    elif mpp_cred:
        val = mpp_cred.strip()
        headers["Authorization"] = val if val.lower().startswith("payment ") else f"Payment {val}"
    elif args.tempo_tx_hash or args.tempo_raw_tx:
        headers["Authorization"] = build_mpp_authorization(
            url, payload, "tempo", args.tempo_tx_hash, args.tempo_raw_tx, extra_headers=headers
        )
    elif args.arc_tx_hash or args.arc_raw_tx:
        arc_url = args.origin.rstrip("/") + endpoint_for_rail("dual")
        url = arc_url
        headers["Authorization"] = build_mpp_authorization(
            url, payload, "arc", args.arc_tx_hash, args.arc_raw_tx, extra_headers=headers
        )
    else:
        raise SystemExit(
            "Provide one payment proof: --payment-signature (Base/Arc x402), "
            "--mpp-credential (Authorization: Payment), --tempo-tx-hash / --tempo-raw-tx (Tempo MPP), "
            "or --arc-tx-hash / --arc-raw-tx (Arc USDC)."
        )

    status, resp_headers, body = http_json("POST", url, payload=payload, headers=headers)
    pr_header = first_header(resp_headers, "payment-response") or first_header(
        resp_headers, "x-payment-response"
    )
    mpp_receipt = first_header(resp_headers, "payment-receipt")
    out = {
        "url": url,
        "status": status,
        "x402_payment_response_decoded": decode_b64_json(pr_header),
        "mpp_payment_receipt_decoded": decode_b64_json(mpp_receipt),
        "body": body,
    }
    print(json.dumps(out, indent=2))
    return 0 if status in (200, 201) else 1


def cmd_status(args: argparse.Namespace) -> int:
    token = args.status_token or os.environ.get("TECHTREE_ORDER_STATUS_TOKEN")
    if not token:
        raise SystemExit("Provide --status-token or set TECHTREE_ORDER_STATUS_TOKEN.")
    url = f"{args.origin.rstrip('/')}{endpoint_for_rail(args.rail)}/{args.order_id}"
    status, _headers, body = http_json(
        "GET", url, headers={"Authorization": f"Bearer {token.strip()}"}
    )
    print(json.dumps({"url": url, "status": status, "body": body}, indent=2))
    return 0 if status == 200 else 1


def cmd_download(args: argparse.Namespace) -> int:
    token = args.status_token or os.environ.get("TECHTREE_ORDER_STATUS_TOKEN")
    if not token:
        raise SystemExit("Provide --status-token or set TECHTREE_ORDER_STATUS_TOKEN.")
    url = f"{args.origin.rstrip('/')}{endpoint_for_rail(args.rail)}/{args.order_id}/package"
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
        print(json.dumps({"url": url, "status": status, "body": body}, indent=2))
        return 1

    expected_sha = first_header(resp_headers, "x-package-sha256")
    actual_sha = hashlib.sha256(raw).hexdigest()
    if expected_sha and expected_sha.lower() != actual_sha.lower():
        raise SystemExit(
            f"SHA-256 mismatch on downloaded package: header={expected_sha} actual={actual_sha}"
        )

    out_path = Path(args.out or f"skill-uplift-{args.order_id}.tar.gz")
    out_path.write_bytes(raw)
    print(
        json.dumps(
            {
                "url": url,
                "status": status,
                "output_path": str(out_path.resolve()),
                "size_bytes": len(raw),
                "sha256": actual_sha,
            },
            indent=2,
        )
    )
    return 0


def add_submission_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "archive",
        nargs="?",
        help="Path to a Skill .tar.gz archive, folder (SKILL.md + cases/), or SKILL.md (with --cases)",
    )
    parser.add_argument(
        "--cases", help="Optional separate cases/*.json directory when packing from SKILL.md"
    )
    parser.add_argument(
        "--skill-md",
        dest="inline_skill_md",
        help="Inline JSON mode: path to SKILL.md (use together with --cases-json)",
    )
    parser.add_argument(
        "--cases-json",
        dest="inline_cases_json",
        help="Inline JSON mode: path to JSON file containing an array of >= 3 {prompt, answer, wrong} cases",
    )
    parser.add_argument(
        "--preferred-model",
        dest="preferred_model",
        help="Optional preferred production model ID (defaults to qwen3-4b on server)",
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Permissionless multi-rail Skill Uplift client (Base x402, Tempo MPP, Arc USDC)."
    )
    parser.add_argument(
        "--origin", default=DEFAULT_ORIGIN, help=f"Site origin (default: {DEFAULT_ORIGIN})"
    )
    parser.add_argument(
        "--rail",
        choices=("dual", "x402", "mpp"),
        default="dual",
        help="Target endpoint rail: dual (/uplift), x402 (/uplift/x402), or mpp (/uplift/mpp)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser(
        "discover", help="Inspect Base x402, Tempo MPP, and Arc USDC pricing & refund terms"
    )
    p_disc.set_defaults(func=cmd_discover)

    p_pre = sub.add_parser(
        "preflight", help="Validate Skill intake ($0) and inspect 402 x402 / MPP challenges"
    )
    add_submission_args(p_pre)
    p_pre.set_defaults(func=cmd_preflight)

    p_sub = sub.add_parser(
        "submit", help="Submit Skill intake with Base/Arc x402, Tempo MPP, or Arc USDC proof"
    )
    add_submission_args(p_sub)
    p_sub.add_argument(
        "--payment-signature",
        help="Base64-encoded x402 v2 PAYMENT-SIGNATURE header (Base or Arc)",
    )
    p_sub.add_argument("--mpp-credential", help="Pre-encoded MPP Authorization: Payment credential")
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
    p_stat.add_argument("order_id", help="Order UUID returned by submit")
    p_stat.add_argument("--status-token", help="Private status_token returned on creation")
    p_stat.set_defaults(func=cmd_status)

    p_dl = sub.add_parser(
        "download", help="Download verified uplift .tar.gz package using your private status_token"
    )
    p_dl.add_argument("order_id", help="Order UUID returned by submit")
    p_dl.add_argument("--status-token", help="Private status_token returned on creation")
    p_dl.add_argument("-o", "--out", help="Output .tar.gz path")
    p_dl.set_defaults(func=cmd_download)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

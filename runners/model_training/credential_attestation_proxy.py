"""Host-Side Loopback Credential Proxy with Wire-Level Model Attestation.

Ported from Moonshiner for Uplift Factory sandboxes:
- Binds strictly to loopback (`127.0.0.1:0`), holding the real upstream API key
  only in host memory so sandboxed containers never see raw credentials.
- Injects `Authorization` strictly on outbound requests to a pinned `upstream_url`.
- Records an append-only cryptographic attestation ledger per request capturing
  `(requested_model, served_model, model_swap_detected, response_sha256,
  status_code, latency_ms, upstream_request_id)`.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class LoopbackAttestationProxy:
    """Context manager running a loopback-only credential-injecting attestation proxy."""

    def __init__(
        self,
        *,
        upstream_base_url: str,
        api_key: str,
        ledger_path: Path,
        allowed_models: set[str] | None = None,
        header_name: str = "Authorization",
        header_prefix: str = "Bearer ",
        timeout_seconds: float = 120.0,
    ) -> None:
        if not upstream_base_url.startswith(("http://", "https://")):
            raise ValueError(f"upstream_base_url must be http(s): {upstream_base_url!r}")
        self.upstream_base_url = upstream_base_url.rstrip("/")
        self._api_key = api_key
        self.ledger_path = Path(ledger_path)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.allowed_models = set(allowed_models) if allowed_models else None
        self.header_name = header_name
        self.header_prefix = header_prefix
        self.timeout_seconds = float(timeout_seconds)
        self._lock = threading.Lock()
        self._records: list[dict[str, Any]] = []
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("LoopbackAttestationProxy is not running")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def _record_attestation(self, rec: dict[str, Any]) -> None:
        with self._lock:
            self._records.append(rec)
            with self.ledger_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")

    def attestation_summary(self) -> dict[str, Any]:
        with self._lock:
            recs = list(self._records)
        swaps = [r for r in recs if r.get("model_swap_detected")]
        return {
            "total_requests": len(recs),
            "model_swaps_detected": len(swaps),
            "all_models_attested": len(swaps) == 0,
            "served_models": sorted({str(r["served_model"]) for r in recs if r.get("served_model")}),
            "ledger_path": str(self.ledger_path),
        }

    def start(self) -> LoopbackAttestationProxy:
        proxy = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                self._forward("POST")

            def do_GET(self) -> None:  # noqa: N802
                self._forward("GET")

            def _forward(self, method: str) -> None:
                t0 = time.monotonic()
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw_body = self.rfile.read(length) if length > 0 else b""
                req_model = None
                if raw_body:
                    try:
                        parsed_req = json.loads(raw_body.decode("utf-8"))
                        if isinstance(parsed_req, dict):
                            req_model = parsed_req.get("model")
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        pass

                if proxy.allowed_models is not None and req_model and str(req_model) not in proxy.allowed_models:
                    err_body = json.dumps({"error": f"model {req_model!r} not in allowed_models"}).encode("utf-8")
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err_body)))
                    self.end_headers()
                    self.wfile.write(err_body)
                    return

                target_url = proxy.upstream_base_url + self.path
                out_headers = {"Content-Type": self.headers.get("Content-Type", "application/json")}
                if proxy._api_key:
                    out_headers[proxy.header_name] = f"{proxy.header_prefix}{proxy._api_key}"

                req = urllib.request.Request(
                    target_url,
                    data=raw_body if method == "POST" else None,
                    headers=out_headers,
                    method=method,
                )
                status = 502
                resp_bytes = b""
                resp_headers: dict[str, str] = {}
                try:
                    with urllib.request.urlopen(req, timeout=proxy.timeout_seconds) as resp:
                        status = resp.status
                        resp_bytes = resp.read()
                        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                except urllib.error.HTTPError as exc:
                    status = exc.code
                    resp_bytes = exc.read()
                    resp_headers = {k.lower(): v for k, v in exc.headers.items()}
                except Exception as exc:
                    status = 502
                    resp_bytes = json.dumps({"error": str(exc)}).encode("utf-8")

                served_model = None
                try:
                    parsed_resp = json.loads(resp_bytes.decode("utf-8"))
                    if isinstance(parsed_resp, dict):
                        served_model = parsed_resp.get("model")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass

                swap_detected = bool(
                    req_model and served_model and str(req_model).strip() != str(served_model).strip()
                )
                proxy._record_attestation(
                    {
                        "timestamp": _utc_now(),
                        "method": method,
                        "path": self.path,
                        "status_code": int(status),
                        "requested_model": req_model,
                        "served_model": served_model,
                        "model_swap_detected": swap_detected,
                        "request_sha256": hashlib.sha256(raw_body).hexdigest(),
                        "response_sha256": hashlib.sha256(resp_bytes).hexdigest(),
                        "upstream_request_id": resp_headers.get("x-request-id") or resp_headers.get("request-id"),
                        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                    }
                )

                self.send_response(status)
                self.send_header("Content-Type", resp_headers.get("content-type", "application/json"))
                self.send_header("Content-Length", str(len(resp_bytes)))
                self.end_headers()
                self.wfile.write(resp_bytes)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> LoopbackAttestationProxy:
        return self.start()

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.stop()

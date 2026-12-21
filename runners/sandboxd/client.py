"""Stdlib HMAC-authenticated HTTP client for `sandboxd` (`runners/sandboxd/client.py`)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from typing import Any


class SandboxdError(RuntimeError):
    """Raised when `sandboxd` returns an error or cannot be reached."""

    def __init__(self, message: str, *, status: int | None = None, payload: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    pad = "=" * ((4 - len(encoded) % 4) % 4)
    return base64.urlsafe_b64decode(encoded + pad)


def mint_job_token(
    secret: str,
    *,
    job_id: str,
    ttl_seconds: int = 21_600,
    allowed_images: list[str] | None = None,
) -> str:
    """Mint a short-lived HMAC-SHA256 bearer token scoped to one `job_id`."""
    if not secret or len(secret) < 16:
        raise ValueError("sandboxd shared secret must be at least 16 characters")
    now = int(time.time())
    claims: dict[str, Any] = {
        "v": 1,
        "job_id": str(job_id),
        "iat": now,
        "exp": now + max(60, min(int(ttl_seconds), 43_200)),
    }
    if allowed_images:
        claims["allowed_images"] = sorted(set(allowed_images))
    body = _b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = _b64url_encode(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_job_token(secret: str, token: str, *, now: int | None = None) -> dict[str, Any]:
    """Verify an HMAC-SHA256 `sandboxd` bearer token and return its claims."""
    if not token or "." not in token:
        raise SandboxdError("Missing or malformed bearer token", status=401)
    body, sig = token.split(".", 1)
    expected = _b64url_encode(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise SandboxdError("Invalid bearer token signature", status=401)
    try:
        claims = json.loads(_b64url_decode(body).decode("utf-8"))
    except Exception as exc:
        raise SandboxdError(f"Unreadable token claims: {exc}", status=401) from exc
    if not isinstance(claims, dict) or not claims.get("job_id"):
        raise SandboxdError("Token missing job_id", status=401)
    ts = int(time.time()) if now is None else int(now)
    if int(claims.get("exp") or 0) < ts:
        raise SandboxdError("Bearer token expired", status=401)
    return claims


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> Any:
        raise SandboxdError("Unexpected HTTP redirect from sandboxd")


class SandboxdClient:
    """Zero-dependency HTTP client for a remote or local `sandboxd` instance."""

    def __init__(self, base_url: str, *, token: str, timeout: float = 180.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = float(timeout)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read(16 * 1024 * 1024)
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            body_raw = exc.read(1024 * 1024)
            try:
                err_obj = json.loads(body_raw.decode("utf-8", errors="replace"))
            except Exception:
                err_obj = {"error": body_raw.decode("utf-8", errors="replace")}
            raise SandboxdError(
                f"sandboxd {method} {path} returned HTTP {exc.code}: {err_obj.get('error') or err_obj}",
                status=exc.code,
                payload=err_obj if isinstance(err_obj, dict) else {},
            ) from exc
        except urllib.error.URLError as exc:
            raise SandboxdError(f"sandboxd {method} {path} connection failed: {exc}") from exc

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health", timeout=15.0)

    def build_repo_image(
        self,
        *,
        toolchain: str,
        repo_key: str,
        lock_files: dict[str, str],
        base_image: str | None = None,
        extra_install_cmd: str | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/v1/repos/image",
            {
                "toolchain": toolchain,
                "repo_key": repo_key,
                "lock_files": lock_files,
                "base_image": base_image,
                "extra_install_cmd": extra_install_cmd,
            },
            timeout=600.0,
        )

    def create_sessions(self, tasks: list[dict[str, Any]], *, ttl_seconds: int = 900) -> dict[str, Any]:
        return self._request("POST", "/v1/sessions/batch", {"tasks": tasks, "ttl_seconds": ttl_seconds}, timeout=180.0)

    def run_tool(self, session_id: str, *, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/sessions/{session_id}/tool",
            {"name": name, "arguments": arguments},
            timeout=90.0,
        )

    def verify_session(
        self,
        session_id: str,
        *,
        test_files: dict[str, str],
        test_sh: str,
        timeout_sec: float = 120.0,
        oracle_sh: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"test_files": test_files, "test_sh": test_sh, "timeout_sec": timeout_sec}
        if oracle_sh is not None:
            payload["oracle_sh"] = oracle_sh
        return self._request(
            "POST",
            f"/v1/sessions/{session_id}/verify",
            payload,
            timeout=max(150.0, timeout_sec + 30.0),
        )

    def delete_session(self, session_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/v1/sessions/{session_id}", timeout=30.0)

    def reap_job(self) -> dict[str, Any]:
        return self._request("POST", "/v1/sessions/reap", {}, timeout=60.0)

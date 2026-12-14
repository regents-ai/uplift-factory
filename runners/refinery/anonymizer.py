"""Isomorphic Structural Anonymizer & Fail-Closed Residual Leak Firewall.

Replaces secrets, PII, internal domains, customer/account identifiers, local
filesystem paths, and declared enterprise terms with **consistent schema-preserving
synthetic equivalents** so multi-step logical invariants stay 100% executable while
ZERO raw enterprise literals survive into synthesized RL tasks or exchange packs.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

_SECRET_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{12,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b")),
    ("cloak_box_pass", re.compile(r"\bcloak-[0-9a-fA-F]{32,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{16,}\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("stripe_key", re.compile(r"\b(?:rk|sk)_(?:live|test)_[0-9a-zA-Z]{16,}\b")),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    (
        "auth_header",
        re.compile(r"(?i)\b(?:Authorization|X-API-Key|PAYMENT-SIGNATURE):\s*(?:Bearer|Basic|Token)?\s*[A-Za-z0-9._~+/=-]{12,}"),
    ),
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
_URL_HOST_RE = re.compile(r"https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?::\d+)?")
_HOME_PATH_RE = re.compile(r"/(?:Users|home)/([A-Za-z0-9._-]+)")
_PREF_ID_RE = re.compile(r"\b(cus|acct|org|usr|inv|ord|proj|tenant)_([A-Za-z0-9]{4,32})\b")


class RefineryPrivacyError(ValueError):
    """Fail-closed exception raised when raw secrets, PII, or proprietary literals leak."""


@dataclass(frozen=True)
class AnonymizationReport:
    replacements_by_kind: dict[str, int]
    unique_entities_mapped: int
    raw_sensitive_literals_tracked: int
    zero_leak_verified: bool


@dataclass
class IsomorphicAnonymizer:
    """Deterministic bijective pseudonymizer preserving structure & cross-field equality."""

    salt: str = "techtree-refinery-iso-v1"
    org_terms: tuple[str, ...] = ()
    _mapping: dict[str, str] = field(default_factory=dict)
    _counts: dict[str, int] = field(default_factory=dict)
    _tracked_raw: set[str] = field(default_factory=set)

    def _synth_token(self, kind: str, raw: str, fmt: str) -> str:
        key = f"{kind}:{raw}"
        if key not in self._mapping:
            h = hashlib.sha256(f"{self.salt}:{key}".encode("utf-8")).hexdigest()[:6]
            idx = len([k for k in self._mapping if k.startswith(f"{kind}:")]) + 1
            self._mapping[key] = fmt.format(idx=idx, h=h)
        self._counts[kind] = self._counts.get(kind, 0) + 1
        if len(raw) >= 4:
            self._tracked_raw.add(raw)
        return self._mapping[key]

    def anonymize_text(self, text: str) -> str:
        if not text:
            return text
        out = text

        # 1. Secrets & credentials first (never allow them through even as tokens)
        for kind, pat in _SECRET_RES:
            out = pat.sub(
                lambda m, k=kind: self._synth_token(k, m.group(0), "SYN_CRED_{idx:03d}_{h}"),
                out,
            )

        # 2. Declared proprietary organization / customer terms (case-insensitive whole-word)
        for term in sorted(self.org_terms, key=len, reverse=True):
            t = term.strip()
            if not t:
                continue
            pat = re.compile(r"(?i)\b" + re.escape(t) + r"\b")
            out = pat.sub(
                lambda m, canon=t.lower(): self._synth_token("org_term", canon, "entity_{idx:02d}"),
                out,
            )
            self._tracked_raw.add(t)

        # 3. Emails -> deterministic RFC 2606 .example.test addresses
        out = _EMAIL_RE.sub(
            lambda m: self._synth_token("email", m.group(0).lower(), "user_{idx:03d}@syn.example.test"),
            out,
        )

        # 4. Internal URL hosts -> RFC 2606 .example.test hosts
        def _repl_url(m: re.Match[str]) -> str:
            host = m.group(1)
            if host.endswith(".example.test"):
                return m.group(0)
            syn_host = self._synth_token("url_host", host.lower(), "svc-{idx:02d}.example.test")
            return m.group(0).replace(host, syn_host, 1)

        out = _URL_HOST_RE.sub(_repl_url, out)

        # 5. Home paths
        out = _HOME_PATH_RE.sub(
            lambda m: "/workspace/" + self._synth_token("home_user", m.group(1), "operator_{idx:02d}"),
            out,
        )

        # 6. Structured prefixes (cus_*, acct_*, org_*, etc.) keeping prefix semantics intact
        def _repl_pref(m: re.Match[str]) -> str:
            prefix = m.group(1)
            full = m.group(0)
            if "_syn_" in full:
                return full
            return self._synth_token(f"id_{prefix}", full, f"{prefix}_syn_{{idx:03d}}")

        out = _PREF_ID_RE.sub(_repl_pref, out)

        # 7. SSNs, phones, IPv4 addresses (RFC 5737 TEST-NET-2 198.51.100.x)
        out = _SSN_RE.sub(
            lambda m: self._synth_token("ssn", m.group(0), "000-00-{idx:04d}"),
            out,
        )
        out = _PHONE_RE.sub(
            lambda m: self._synth_token("phone", m.group(0), "+1-555-010-{idx:04d}"),
            out,
        )
        out = _IPV4_RE.sub(
            lambda m: (
                m.group(0)
                if m.group(0).startswith("198.51.100.") or m.group(0) == "127.0.0.1"
                else self._synth_token("ipv4", m.group(0), "198.51.100.{idx}")
            ),
            out,
        )
        return out

    def anonymize_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.anonymize_text(value)
        if isinstance(value, list):
            return [self.anonymize_value(v) for v in value]
        if isinstance(value, tuple):
            return tuple(self.anonymize_value(v) for v in value)
        if isinstance(value, dict):
            return {
                self.anonymize_text(str(k)): self.anonymize_value(v)
                for k, v in value.items()
            }
        return value

    def tracked_sensitive_literals(self) -> set[str]:
        return set(self._tracked_raw)

    def build_report(self, *, zero_leak_verified: bool) -> AnonymizationReport:
        return AnonymizationReport(
            replacements_by_kind=dict(sorted(self._counts.items())),
            unique_entities_mapped=len(self._mapping),
            raw_sensitive_literals_tracked=len(self._tracked_raw),
            zero_leak_verified=zero_leak_verified,
        )


def audit_zero_raw_leakage(
    payload: Any,
    *,
    raw_literals: set[str] | tuple[str, ...] = (),
    org_terms: tuple[str, ...] = (),
) -> None:
    """Fail closed if ANY secret pattern, raw tracked literal, or org term appears in `payload`."""
    serialized = payload if isinstance(payload, str) else _flatten_text(payload)
    lowered = serialized.lower()

    for kind, pat in _SECRET_RES:
        if pat.search(serialized):
            raise RefineryPrivacyError(f"Residual secret pattern {kind!r} survived anonymization.")

    for lit in raw_literals:
        s = lit.strip()
        if len(s) >= 4 and s.lower() in lowered:
            raise RefineryPrivacyError(f"Raw sensitive literal survived anonymization (len={len(s)}).")

    for term in org_terms:
        t = term.strip()
        if len(t) >= 3 and re.search(r"(?i)\b" + re.escape(t) + r"\b", serialized):
            raise RefineryPrivacyError(f"Proprietary org term survived anonymization (len={len(t)}).")


def _flatten_text(obj: Any) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return "\n".join(f"{_flatten_text(k)} {_flatten_text(v)}" for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return "\n".join(_flatten_text(x) for x in obj)
    return str(obj)

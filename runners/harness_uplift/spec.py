"""Immutable 4-layer Harness specification and fail-closed safety validators (`techtree.harness_uplift.v1`)."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "techtree.harness_uplift.v1"

FORBIDDEN_COST_KEYS = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "max_cents_per_hour",
    }
)

_FORBIDDEN_IMPORTS = frozenset(
    {
        "socket",
        "urllib",
        "http",
        "requests",
        "httpx",
        "ftplib",
        "smtplib",
        "telnetlib",
        "ctypes",
        "subprocess",
        "shutil",
        "pty",
    }
)

_FORBIDDEN_CALLS = frozenset({"eval", "exec", "compile", "__import__", "system", "popen"})
_SCRIPT_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}\.py$")


class HarnessInvariantError(ValueError):
    """Raised when a harness candidate violates protected rules, script safety, or schema invariants."""


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if ks in FORBIDDEN_COST_KEYS:
                raise HarnessInvariantError(f"Forbidden internal cost/CU key {ks!r} at {path}.{ks}")
            assert_no_forbidden_keys(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, f"{path}[{idx}]")


@dataclass(frozen=True)
class HarnessBundle:
    """Four coupled deployable harness layers evaluated as one controlled artifact."""

    name: str
    version_tag: str
    skill_md: str
    protected_rules: tuple[str, ...] = ()
    bundled_scripts: dict[str, str] = field(default_factory=dict)
    mcp_tools: tuple[dict[str, Any], ...] = ()
    guardrails: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def digest(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["protected_rules"] = list(self.protected_rules)
        payload["mcp_tools"] = list(self.mcp_tools)
        assert_no_forbidden_keys(payload, f"harness.{self.name}")
        return payload


def verify_protected_rules_preserved(original: HarnessBundle, candidate: HarnessBundle) -> None:
    """Prevent catastrophic forgetting in text space: every protected rule must survive verbatim."""
    norm_cand = re.sub(r"\s+", " ", candidate.skill_md).lower()
    missing: list[str] = []
    for rule in original.protected_rules:
        needle = re.sub(r"\s+", " ", rule).strip().lower()
        if needle and needle not in norm_cand:
            missing.append(rule)
    if missing:
        raise HarnessInvariantError(
            f"Candidate {candidate.version_tag!r} dropped {len(missing)} protected rule(s): {missing}"
        )


def verify_bundled_scripts_safe(scripts: dict[str, str]) -> None:
    """AST-level safety and offline purity check for bundled deterministic offload scripts."""
    for name, src in sorted(scripts.items()):
        if not _SCRIPT_NAME_RE.match(name) or ".." in Path(name).parts:
            raise HarnessInvariantError(f"Unsafe bundled script filename: {name!r}")
        try:
            tree = ast.parse(src, filename=name)
        except SyntaxError as exc:
            raise HarnessInvariantError(f"Syntax error in bundled script {name}: {exc}") from exc

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in _FORBIDDEN_IMPORTS:
                        raise HarnessInvariantError(
                            f"Bundled script {name} imports forbidden module {root!r} (must be pure offline stdlib)."
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in _FORBIDDEN_IMPORTS:
                    raise HarnessInvariantError(
                        f"Bundled script {name} imports forbidden module {root!r} (must be pure offline stdlib)."
                    )
            elif isinstance(node, ast.Call):
                fn_name = ""
                if isinstance(node.func, ast.Name):
                    fn_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    fn_name = node.func.attr
                if fn_name in _FORBIDDEN_CALLS:
                    raise HarnessInvariantError(
                        f"Bundled script {name} invokes forbidden dynamic/shell call {fn_name!r}."
                    )


def verify_mcp_tool_schemas(tools: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> None:
    """Validate MCP tool definitions carry unambiguous schemas and actionable descriptions."""
    seen_names: set[str] = set()
    for tool in tools:
        if not isinstance(tool, dict):
            raise HarnessInvariantError("Each MCP tool definition must be a dict.")
        name = str(tool.get("name") or "").strip()
        desc = str(tool.get("description") or "").strip()
        schema = tool.get("inputSchema")
        if not name or not re.match(r"^[a-zA-Z0-9_.-]{1,64}$", name):
            raise HarnessInvariantError(f"Invalid MCP tool name: {name!r}")
        if name in seen_names:
            raise HarnessInvariantError(f"Duplicate MCP tool name: {name!r}")
        seen_names.add(name)
        if len(desc) < 12:
            raise HarnessInvariantError(f"MCP tool {name!r} description is too short/ambiguous.")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise HarnessInvariantError(f"MCP tool {name!r} inputSchema must be a JSON Schema object.")
        if not isinstance(schema.get("properties"), dict) or not schema["properties"]:
            raise HarnessInvariantError(f"MCP tool {name!r} inputSchema must declare non-empty properties.")


def validate_harness_candidate(original: HarnessBundle, candidate: HarnessBundle) -> None:
    """Run all fail-closed safety & structural invariants on a candidate HarnessBundle."""
    assert_no_forbidden_keys(candidate.to_dict(), f"candidate.{candidate.version_tag}")
    verify_protected_rules_preserved(original, candidate)
    verify_bundled_scripts_safe(candidate.bundled_scripts)
    verify_mcp_tool_schemas(candidate.mcp_tools)
    if candidate.guardrails.get("network_policy") not in (None, "no-network", "loopback-only"):
        raise HarnessInvariantError(
            f"Unsupported guardrail network_policy: {candidate.guardrails.get('network_policy')!r}"
        )

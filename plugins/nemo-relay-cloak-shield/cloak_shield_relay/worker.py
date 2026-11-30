"""NVIDIA NeMo-Relay `nvidia.nemo.relay.worker.v1` worker & in-process guardrail adapter
for Cloak-Shield (`techtree.cloak_shield`).
"""

from __future__ import annotations

import asyncio
import json
import sys
from copy import deepcopy
from typing import Any

from cloak_shield_relay.shield import CloakShieldConfig, CloakShieldEngine, validate_endpoint_url

PLUGIN_ID = "techtree.cloak_shield"

try:
    from nemo_relay_plugin import ConfigDiagnostic, DiagnosticLevel, WorkerPlugin, serve_plugin
except ImportError:  # Allows standalone & unit-test usage without the gRPC host wheel installed.
    WorkerPlugin = object  # type: ignore[misc,assignment]
    ConfigDiagnostic = None  # type: ignore[misc,assignment]
    DiagnosticLevel = None  # type: ignore[misc,assignment]
    serve_plugin = None  # type: ignore[misc,assignment]


def validate_config_dict(config: Any) -> list[dict[str, Any]]:
    if not isinstance(config, dict):
        return [{"level": "error", "code": f"{PLUGIN_ID}.invalid_config", "field": None, "message": "config must be an object"}]
    diagnostics: list[dict[str, Any]] = []
    mode = config.get("mode", "enforce")
    if mode not in {"enforce", "observe"}:
        diagnostics.append(
            {"level": "error", "code": f"{PLUGIN_ID}.unsupported_mode", "field": "mode", "message": "mode must be enforce or observe"}
        )
    clf = config.get("classifier")
    if isinstance(clf, dict) and clf.get("enabled"):
        url = str(clf.get("endpoint_url", "http://127.0.0.1:11434/v1"))
        err = validate_endpoint_url(url, allow_remote=bool(clf.get("allow_remote_endpoint", False)))
        if err:
            diagnostics.append(
                {"level": "error", "code": f"{PLUGIN_ID}.unsafe_endpoint", "field": "classifier.endpoint_url", "message": err}
            )
    return diagnostics


class CloakShieldWorker(WorkerPlugin):  # type: ignore[misc]
    """NeMo-Relay worker plugin enforcing Cloak-Shield before tool and LLM calls."""

    plugin_id = PLUGIN_ID
    allows_multiple_components = False

    def validate(self, config: Any) -> list[Any]:
        raw = validate_config_dict(config)
        if ConfigDiagnostic is None or DiagnosticLevel is None:
            return raw
        return [
            ConfigDiagnostic(
                level=DiagnosticLevel.ERROR,
                code=item["code"],
                component=self.plugin_id,
                field=item["field"],
                message=item["message"],
            )
            for item in raw
        ]

    def register(self, ctx: Any, config: Any) -> None:
        errors = validate_config_dict(config)
        if errors:
            raise ValueError(errors[0]["message"])
        shield_cfg = CloakShieldConfig.from_dict(config)
        engine = CloakShieldEngine(shield_cfg)
        priority = shield_cfg.priority

        def tool_policy(name: str, args: Any) -> str | None:
            verdict = engine.inspect_tool_call(name, args)
            return None if verdict.allowed else (verdict.reason or "blocked by Cloak-Shield")

        def llm_policy(request: dict[str, Any]) -> str | None:
            verdict = engine.inspect_llm_request(request)
            return None if verdict.allowed else (verdict.reason or "blocked by Cloak-Shield")

        def sanitize_tool(_name: str, value: Any) -> Any:
            return engine.sanitize_value(value)

        async def sanitize_llm_request(request: dict[str, Any], _context: Any = None) -> dict[str, Any]:
            copied = deepcopy(request)
            copied["content"] = engine.sanitize_value(copied.get("content"))
            return copied

        ctx.register_tool_conditional_execution_guardrail("cloak_shield_tool_policy", tool_policy, priority=priority)
        ctx.register_llm_conditional_execution_guardrail("cloak_shield_llm_policy", llm_policy, priority=priority)
        ctx.register_tool_sanitize_request_guardrail("cloak_shield_tool_request_sanitizer", sanitize_tool, priority=priority)
        ctx.register_tool_sanitize_response_guardrail("cloak_shield_tool_response_sanitizer", sanitize_tool, priority=priority)
        ctx.register_llm_sanitize_request_guardrail("cloak_shield_llm_request_sanitizer", sanitize_llm_request, priority=priority)


async def main() -> None:
    if serve_plugin is None:
        raise RuntimeError("nemo_relay_plugin package is required to serve the gRPC worker")
    await serve_plugin(CloakShieldWorker())


def run_cli() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "--inspect":
        payload = json.loads(sys.stdin.read())
        engine = CloakShieldEngine(CloakShieldConfig.from_dict(payload.get("config")))
        if payload.get("kind") == "tool":
            verdict = engine.inspect_tool_call(str(payload.get("tool_name", "")), payload.get("args"))
        else:
            verdict = engine.inspect_llm_request(payload.get("request") or {})
        print(json.dumps(verdict.__dict__, indent=2))
        raise SystemExit(0 if verdict.allowed else 1)
    asyncio.run(main())


if __name__ == "__main__":
    run_cli()

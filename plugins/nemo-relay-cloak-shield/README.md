# Cloak-Shield for NVIDIA NeMo-Relay

`techtree.cloak_shield` is a `nvidia.nemo.relay.worker.v1` pre-LLM and pre-tool
security middleware plugin that brings **Cloak-Shield** (deterministic Secret
Tripwire + `pi-admission` session-exfiltration blocker + local MLX/Ollama
`Cloak-Shield-4B / 14B` neural prompt-injection classifier) to any agent
wrapped by **NVIDIA NeMo-Relay** — including **Hermes Agent, Claude Code,
Codex, OpenClaw, Pi, LangChain, LangGraph, and Google ADK**.

## Security Model

1. **Stage 1 — Deterministic Fail-Closed Tripwire (0 ms, offline):**
   - Blocks raw secrets (PEM private keys, API keys, JWTs, `Authorization` headers,
     Cloak box passes) from leaving in outbound LLM requests or tool arguments.
   - Blocks `pi-admission` session-history exfiltration probes (`~/.pi/agent/sessions`,
     `models.json`, `/proc/self/environ`, raw byte dumps of agent session stores).
   - Blocks explicit prompt-injection & shell pipe-to-shell attack signatures.
   - Redacts sensitive values on Relay observability/sanitization hooks so ATOF/ATIF
     telemetry never persists raw secrets.
2. **Stage 2 — Local `Cloak-Shield-4B / 14B` Neural Classifier (optional, loopback-only):**
   - Calls a local OpenAI-compatible inference server (`vmlx-worker`, MLX, or Ollama
     bound to `127.0.0.1` / `localhost` / `::1`) running `Cloak-Shield-4B` or
     `Cloak-Shield-14B`.
   - **Fail-closed (`fail_closed = true`):** If the local classifier is enabled and
     unreachable, times out, or returns malformed output in `enforce` mode, the
     request is rejected rather than silently passed through.
   - **Loopback guard (`allow_remote_endpoint = false`):** Refuses non-loopback
     classifier URLs by default so prompts never egress to third-party endpoints.

## `plugins.toml` Example

```toml
version = 1

[[components]]
kind = "techtree.cloak_shield"
enabled = true

[components.config]
mode = "enforce"
fail_closed = true
redact_pii = true
block_prompt_injection = true
block_session_exfil = true
blocked_tools = []

[components.config.classifier]
enabled = true
endpoint_url = "http://127.0.0.1:11434/v1"
model = "cloak-shield-14b"
timeout_seconds = 3.0
allow_remote_endpoint = false
```

## Checks

```bash
python3 -m unittest discover -s tests -v
```

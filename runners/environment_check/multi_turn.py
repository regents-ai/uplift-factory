"""The bounded Ollama agent used by Harbor's multi-turn baseline."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from one_reply import MAX_TOKENS, TEMPERATURE, TOP_P

MAX_TURNS = 6
MAX_SCRIPT = 8192
MAX_OUTPUT = 4096
ASK = (
    "Work inside this task's isolated container. Inspect it and act as needed. "
    'Reply with exactly one JSON object: {"script":"a short bash script"} to run a command, '
    'or {"done":true} when finished. You will see the command result before the next turn. '
    "You have at most six replies. Only the resulting files count. There is no network."
)

FORWARDING_REFUSED = "Ollama redirected the local model request"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError(FORWARDING_REFUSED)


def local_opener() -> urllib.request.OpenerDirector:
    """Disable proxies and redirects for a local model request."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def ask(ollama: str, model: str, messages: list[dict[str, str]]) -> str:
    request = urllib.request.Request(
        f"{ollama}/v1/chat/completions",
        data=json.dumps(
            {
                "model": model,
                "messages": messages,
                "temperature": TEMPERATURE,
                "top_p": TOP_P,
                "max_tokens": MAX_TOKENS,
                "response_format": {"type": "json_object"},
            }
        ).encode(),
        headers={"Content-Type": "application/json"},
    )
    # This address comes only from the trusted local factory setting. Disable
    # proxy environment settings and redirects so the transcript stays there.
    with local_opener().open(request, timeout=60) as response:
        return json.loads(response.read(1024 * 1024))["choices"][0]["message"].get("content") or ""


def is_loopback(address: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(address)
    except ValueError:
        return False
    if (
        parsed.scheme != "http"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return False
    if parsed.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        return False


def action_of(reply: str) -> str | bool | None:
    if not isinstance(reply, str) or len(reply) > MAX_SCRIPT * 2:
        return None
    try:
        value = json.loads(reply)
    except (ValueError, RecursionError):
        return None
    if type(value) is not dict:
        return None
    if set(value) == {"done"} and value["done"] is True:
        return True
    script = value.get("script")
    if set(value) == {"script"} and isinstance(script, str) and script.strip() and "\x00" not in script:
        try:
            if len(script.encode("utf-8")) <= MAX_SCRIPT:
                return script
        except UnicodeEncodeError:
            return None
    return None


class MultiTurn(BaseAgent):
    """The agent is local; only its short scripts run inside the trial container."""

    def __init__(self, logs_dir: Path, ollama: str, **kwargs: Any) -> None:
        super().__init__(logs_dir=logs_dir, **kwargs)
        if not is_loopback(ollama):
            raise ValueError("Multi-turn evaluation requires a local Ollama address")
        self.ollama = ollama.rstrip("/")

    @staticmethod
    def name() -> str:
        return "multi-turn"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        messages = [{"role": "user", "content": f"{instruction.rstrip()}\n\n{ASK}"}]
        for turn in range(1, MAX_TURNS + 1):
            reply = await asyncio.to_thread(ask, self.ollama, self.model_name, messages)
            action = action_of(reply)
            if action is True:
                return
            observation: dict[str, Any]
            if action is None:
                observation = {"error": 'Reply with a short "script", or "done": true.'}
            else:
                observation = await self.command(environment, turn, action)
            messages.extend(
                [
                    {"role": "assistant", "content": reply[:2 * MAX_SCRIPT]},
                    {"role": "user", "content": "Container result: " + json.dumps(observation)},
                ]
            )

    @staticmethod
    async def command(environment: BaseEnvironment, turn: int, script: str) -> dict[str, Any]:
        # Harbor can mount the agent's log directory writable in the trial.
        # Keep upload sources outside its trial directories. Conversation
        # history stays in memory and is never written to its mounted logs.
        path = f"/tmp/techtree-command-{turn}.sh"
        with tempfile.TemporaryDirectory(prefix="techtree-agent-", dir="/tmp") as work:
            file = Path(work) / "command.sh"
            file.write_text(script, encoding="utf-8")
            await environment.upload_file(file, path)

        # The path comes from the turn number. Trim before Harbor reads output.
        command = (
            f"bash -c 'bash {path} > >(head -c {MAX_OUTPUT}) "
            f"2> >(head -c {MAX_OUTPUT} >&2)'"
        )
        result = await environment.exec(command, timeout_sec=30, user="root")
        return {
            "exit_status": result.return_code,
            "stdout": (result.stdout or "")[:MAX_OUTPUT],
            "stderr": (result.stderr or "")[:MAX_OUTPUT],
        }

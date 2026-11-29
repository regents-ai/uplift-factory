"""The baseline's one reply, run as a Harbor agent: one answer from the model, not an
agent at work.

Each attempt asks the model Ollama serves on this machine once, from this process over
this machine's own address: the task's instruction, then `ASK`, as one message, with the
settings every measurement shares (`runners/measure/measure.py`: temperature 1, top p
0.95, at most 4096 tokens, the model's thinking left on). The script is the first fenced
block of the reply, or the whole reply when it has none. It is written into the task's
container as `/tmp/reply.sh` and run there once with bash, as root; then Harbor's own
check of the task scores the container as the script left it. The model never sees the
container, the script's output or the score, and is asked nothing more.

Keeps, under `one-reply/<trial>/` outside the container's mounts: `reply.json`,
the message, the reply and the
script; `ran.json`, the script's exit status and what it printed.
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

ASK = (
    "Reply with one bash script that does this. It runs once, as root, in the task's "
    "container, with no network. Nothing else from your reply is used."
)
TEMPERATURE = 1.0
TOP_P = 0.95
MAX_TOKENS = 4096
SCRIPT = "/tmp/reply.sh"
FENCED = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)


def ask_with_usage(ollama: str, model: str, message: str) -> tuple[str, dict[str, int]]:
    """The model's reply to `message` plus reported token usage."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": message}],
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "max_tokens": MAX_TOKENS,
    }
    request = urllib.request.Request(
        f"{ollama}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        data = json.load(response)
    content = data["choices"][0]["message"].get("content") or ""
    usage = data.get("usage") or {}
    return content, {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }


def ask(ollama: str, model: str, message: str) -> str:
    """The model's reply to `message`; empty when it gave no answer within its tokens."""
    content, _usage = ask_with_usage(ollama, model, message)
    return content


def script_of(reply: str) -> str:
    """The first fenced block of `reply`, or all of it when it has none."""
    fenced = FENCED.search(reply)
    return fenced.group(1) if fenced else reply


class OneReply(BaseAgent):
    """`model_name` is the model Ollama serves; `ollama` its address on this machine."""

    def __init__(self, logs_dir: Path, ollama: str, **kwargs: Any) -> None:
        super().__init__(logs_dir=logs_dir, **kwargs)
        self.ollama = ollama

    @staticmethod
    def name() -> str:
        return "one-reply"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        message = f"{instruction.rstrip()}\n\n{ASK}"
        reply, usage = await asyncio.to_thread(ask_with_usage, self.ollama, self.model_name, message)
        script = script_of(reply)
        diagnostics = Path("one-reply", self.logs_dir.parent.name)
        diagnostics.mkdir(parents=True, exist_ok=True)
        (diagnostics / "reply.json").write_text(
            json.dumps({"message": message, "reply": reply, "script": script, "usage": usage}, indent=2) + "\n"
        )
        with tempfile.TemporaryDirectory(prefix="techtree-reply-", dir="/tmp") as scratch:
            written = Path(scratch) / "reply.sh"
            written.write_text(script)
            await environment.upload_file(written, SCRIPT)
        ran = await environment.exec(f"bash {SCRIPT}", user="root")
        (diagnostics / "ran.json").write_text(
            json.dumps(
                {"exit_status": ran.return_code, "stdout": ran.stdout, "stderr": ran.stderr}, indent=2
            )
            + "\n"
        )

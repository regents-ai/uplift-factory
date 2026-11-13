"""The harness every measurement asks with: the task's prompt, after its system message
when it has one, and the one reply.

It runs in this process with this environment's pinned OpenAI client, through the
rollout's interception address as every Verifiers harness does, so the sampling
settings and the trace are Verifiers' own. (Verifiers' `null` harness does the same
through a chat program whose packages uv resolves when the run starts, which would
reach the network and leave this lock.)
"""

from __future__ import annotations

from typing import Literal

import openai
import verifiers.v1 as vf

__all__ = ["OneReply"]


class OneReplyConfig(vf.HarnessConfig):
    dialect: Literal["chat_completions"] = "chat_completions"


class OneReply(vf.Harness[OneReplyConfig]):
    APPENDS_SYSTEM_PROMPT = True
    EXECUTES_CODE = False
    NEEDS_CONTAINER = False

    async def launch(
        self,
        ctx: vf.ModelContext,
        trace: vf.Trace,
        runtime: vf.Runtime,
        endpoint: str,
        secret: str,
        mcp_urls: dict[str, str],
        data: vf.TaskData,
    ) -> vf.ProgramResult:
        system_prompt, prompt = self.resolve_text_prompt(data)
        messages = [{"role": "system", "content": system_prompt}] if system_prompt else []
        messages.append({"role": "user", "content": prompt})
        async with openai.AsyncOpenAI(base_url=endpoint, api_key=secret) as client:
            await client.chat.completions.create(model=ctx.model, messages=messages)
        return vf.ProgramResult(exit_code=0, stdout="", stderr="")

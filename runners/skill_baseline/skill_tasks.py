"""The tasks a Skill is measured on, as a Verifiers taskset, and the harness that asks.

A task is one JSON file in the tasks folder, `{"prompt": ..., "answer": ...}`; its file
name without `.json` is its id. A reply solves its task when, with the whitespace
around it removed, it is exactly the answer. The reward is 1 for a solved task and 0
otherwise, so an arm's mean reward is the share of tasks it solved.

The harness sends the task's prompt, after the Skill as the system message when the
arm has one, and takes the one reply. It runs in this process with this environment's
pinned OpenAI client, through the rollout's interception address as every Verifiers
harness does, so the sampling settings and the trace are Verifiers' own. (Verifiers'
`null` harness does the same through a chat program whose packages uv resolves when
the run starts, which would reach the network and leave this lock.)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import openai
import verifiers.v1 as vf

__all__ = ["OneReply", "SkillTasks"]


class SkillTaskData(vf.TaskData):
    id: str
    answer: str


class SkillTask(vf.Task[SkillTaskData]):
    @property
    def key(self) -> str:
        return self.data.id

    @vf.stop
    async def single_turn(self, trace: vf.Trace) -> bool:
        return trace.num_turns >= 1

    @vf.reward(weight=1.0)
    async def exact(self, trace: vf.Trace) -> float:
        return float((trace.last_reply or "").strip() == self.data.answer)


class SkillTasksConfig(vf.TasksetConfig):
    tasks: Path
    """The folder of task files."""


class SkillTasks(vf.Taskset[SkillTask, SkillTasksConfig]):
    def load(self) -> list[SkillTask]:
        return [
            SkillTask(SkillTaskData(id=path.stem, **json.loads(path.read_text())), self.config.task)
            for path in sorted(self.config.tasks.glob("*.json"))
        ]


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

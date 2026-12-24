"""The cases a Skill is measured on, as a Verifiers taskset, and their scorer.

A case is one JSON file in the cases folder, `{"prompt": ..., "answer": ...}`, with a
plausible `"wrong"` answer where one is known; its file name without `.json` is its id.
A reply solves its case when, with the whitespace around it removed, it is exactly the
answer (`reward`). The reward is 1 for a solved case and 0 otherwise, so an arm's mean
reward is the share of attempts that solved their case.
"""

from __future__ import annotations

import json
from pathlib import Path

import verifiers.v1 as vf

__all__ = ["SkillTasks", "reward"]


def reward(reply: str | None, answer: str) -> float:
    """The reward of `reply` for a case whose answer is `answer`: 1 when, trimmed, it is
    exactly the answer, and 0 otherwise. Every Skill measurement scores with this."""
    return float((reply or "").strip() == answer)


class SkillTaskData(vf.TaskData):
    id: str
    answer: str
    wrong: str | None = None


class SkillTask(vf.Task[SkillTaskData]):
    @property
    def key(self) -> str:
        return self.data.id

    @vf.stop
    async def single_turn(self, trace: vf.Trace) -> bool:
        return trace.num_turns >= 1

    @vf.reward(weight=1.0)
    async def exact(self, trace: vf.Trace) -> float:
        return reward(trace.last_reply, self.data.answer)


class SkillTasksConfig(vf.TasksetConfig):
    tasks: Path
    """The folder of case files."""


class SkillTasks(vf.Taskset[SkillTask, SkillTasksConfig]):
    def load(self) -> list[SkillTask]:
        tasks: list[SkillTask] = []
        for path in sorted(self.config.tasks.glob("*.json")):
            raw = json.loads(path.read_text())
            fields = {k: v for k, v in raw.items() if k in {"prompt", "answer", "wrong"}}
            tasks.append(SkillTask(SkillTaskData(id=path.stem, **fields), self.config.task))
        return tasks

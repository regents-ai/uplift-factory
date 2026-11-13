"""The tasks a Skill is measured on, as a Verifiers taskset.

A task is one JSON file in the tasks folder, `{"prompt": ..., "answer": ...}`; its file
name without `.json` is its id. A reply solves its task when, with the whitespace
around it removed, it is exactly the answer. The reward is 1 for a solved task and 0
otherwise, so an arm's mean reward is the share of attempts that solved their task.
"""

from __future__ import annotations

import json
from pathlib import Path

import verifiers.v1 as vf

__all__ = ["SkillTasks"]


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

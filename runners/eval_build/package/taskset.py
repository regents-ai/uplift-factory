"""An eval's cases, as a Verifiers taskset.

Each case is one `<id>.json` file in this package's `cases/` folder: a `prompt`, the
input as the agent is asked it, and its known-good `answer`. Single turn. The `exact`
reward is 1 when the reply, with the whitespace around it removed, is exactly the
answer, and 0 otherwise; no judge model scores anything. The known-good answer, sent
as the reply, passes its case (`validate`).
"""

from __future__ import annotations

import json
from importlib.resources import files

import verifiers.v1 as vf


def passes(reply: str, answer: str) -> bool:
    """The reply, trimmed, is exactly the answer."""
    return reply.strip() == answer


class CaseData(vf.TaskData):
    id: str
    answer: str


class Case(vf.Task[CaseData]):
    @property
    def key(self) -> str:
        return self.data.id

    @vf.stop
    async def single_turn(self, trace: vf.Trace) -> bool:
        return trace.num_turns >= 1

    @vf.reward(weight=1.0)
    async def exact(self, trace: vf.Trace) -> float:
        return float(passes(trace.last_reply or "", self.data.answer))

    async def validate(self, runtime: vf.Runtime) -> bool:
        return passes(self.data.answer, self.data.answer)


class Cases(vf.Taskset[Case, vf.TasksetConfig]):
    def load(self) -> list[Case]:
        folder = files(__package__) / "cases"
        entries = sorted(
            (entry for entry in folder.iterdir() if entry.name.endswith(".json")),
            key=lambda entry: entry.name,
        )
        return [
            Case(
                CaseData(id=entry.name.removesuffix(".json"), **json.loads(entry.read_text())),
                self.config.task,
            )
            for entry in entries
        ]

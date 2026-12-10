"""The working cases a Skill may learn from, as a SkillOpt environment.

SkillOpt connects to a task family through its `EnvAdapter` extension point (its
guide, docs/guide/new-benchmark.md): a data loader that gives the trainer its splits,
and a rollout that runs the target model on a batch of tasks with the current Skill and
scores each one. Reflection, aggregation, edit selection, the update and the selection
gate are SkillOpt's own, unchanged.

A task is one case file in the working cases folder, `{"prompt": ..., "answer": ...}`,
with a plausible `"wrong"` answer that only the factory's scoring check reads; its file
name without `.json` is its id. A reply solves its task when, with the whitespace around
it removed, it is exactly the answer, as in the factory's measurements.

Every task here is one the improvement may learn from: SkillOpt's train split and its
own selection split are both these working cases, and its test split is empty, because
the job's selection and final cases are never given to this step. An edit is kept only
when it scores better on the working cases.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from skillopt.datasets.base import BatchSpec, SplitDataLoader
from skillopt.envs.base import EnvAdapter
from skillopt.model import chat_target

__all__ = ["SkillTasks"]

TASK_TYPE = "skill-task"


class LearningTasks(SplitDataLoader):
    def __init__(self, tasks: Path, seed: int) -> None:
        super().__init__(split_mode="split_dir", split_dir=str(tasks), seed=seed)
        self.tasks = tasks

    def setup(self, cfg: dict) -> None:
        items = [
            {"id": path.stem, **json.loads(path.read_text())}
            for path in sorted(self.tasks.glob("*.json"))
        ]
        self._splits = {"train": items, "val": items, "test": []}


class SkillTasks(EnvAdapter):
    def __init__(
        self,
        *,
        tasks: Path,
        seed: int,
        max_tokens: int,
        edit_budget: int,
        minibatch_size: int,
        batch_evaluator: Any = None,
    ) -> None:
        self.dataloader = LearningTasks(tasks, seed)
        self.max_tokens = max_tokens
        self.edit_budget = edit_budget
        self.minibatch_size = minibatch_size
        self.batch_evaluator = batch_evaluator
        # One model on this machine answers every call, so the analysts take turns.
        self.analyst_workers = 1
        self.failure_only = False
        # The share of the tasks each Skill solved the first time it was run on them,
        # by its SKILL.md's sha256: SkillOpt's own check of it.
        self.solved: dict[str, float] = {}

    def setup(self, cfg: dict) -> None:
        super().setup(cfg)
        self.dataloader.setup(cfg)

    def get_dataloader(self) -> LearningTasks:
        return self.dataloader

    def build_env_from_batch(self, batch: BatchSpec, **kwargs: Any) -> list[dict]:
        return list(batch.payload or [])

    def build_train_env(self, batch_size: int, seed: int, **kwargs: Any) -> list[dict]:
        return self.build_env_from_batch(self.dataloader.build_train_batch(batch_size, seed))

    def build_eval_env(self, env_num: int, split: str, seed: int, **kwargs: Any) -> list[dict]:
        return self.build_env_from_batch(self.dataloader.build_eval_batch(env_num, split, seed))

    def get_task_types(self) -> list[str]:
        return [TASK_TYPE]

    def rollout(
        self, env_manager: list[dict], skill_content: str, out_dir: str, **kwargs: Any
    ) -> list[dict]:
        predictions = Path(out_dir, "predictions")
        if self.batch_evaluator is not None:
            replies_by_id = self.batch_evaluator(skill_content, env_manager)
            results = [
                self._record_reply(item, skill_content, str(replies_by_id.get(item["id"], "")), predictions)
                for item in env_manager
            ]
        else:
            results = [self.attempt(item, skill_content, predictions) for item in env_manager]
        Path(out_dir, "rollouts.json").write_text(json.dumps(results, indent=2) + "\n")
        share = sum(result["hard"] for result in results) / len(results)
        self.solved.setdefault(hashlib.sha256(skill_content.encode()).hexdigest(), share)
        return results

    # One task at a time, so each reply is the model's alone.
    def attempt(self, item: dict, skill: str, predictions: Path) -> dict:
        reply, _usage = chat_target(
            system=skill, user=item["prompt"], max_completion_tokens=self.max_tokens
        )
        return self._record_reply(item, skill, reply, predictions)

    def _record_reply(self, item: dict, skill: str, raw_reply: str, predictions: Path) -> dict:
        reply = (raw_reply or "").strip()
        solved = reply == item["answer"]

        # SkillOpt's reflection reads each attempt's conversation from here.
        task_dir = predictions / item["id"]
        task_dir.mkdir(parents=True, exist_ok=True)
        conversation = [
            {"role": "system", "content": skill},
            {"role": "user", "content": item["prompt"]},
            {"role": "assistant", "content": reply},
        ]
        (task_dir / "conversation.json").write_text(json.dumps(conversation, indent=2) + "\n")

        return {
            "id": item["id"],
            "hard": int(solved),
            "soft": float(solved),
            "predicted_answer": reply,
            "task_description": item["prompt"],
            "task_type": TASK_TYPE,
            "fail_reason": "" if solved else f"The reply must be exactly {item['answer']!r}; it was {reply!r}.",
            "target_system_prompt": skill,
            "target_user_prompt": item["prompt"],
            "n_turns": 1,
        }

"""Rewrites a Skill once, plainly: one fixed instruction, the failures in view, no loop.

    python rewrite.py --skill DIR --cases DIR [--failure FILE ...] \
        --improver-address URL --improver-model NAME [--improver-key-env NAME] \
        --max-tokens N [--temperature T] [--top-p P] [--seed N] --report FILE

The improver (`improver`), the model at the OpenAI-compatible URL, is asked once, with
the fixed instruction below, to rewrite the Skill's SKILL.md so that an agent following
it answers like the failures right, in rules and guidance only, never the tasks, their
wording or their answers (the factory refuses a rewrite that holds one). Each FILE is
one failed attempt at a working case, as the factory's measurement wrote it (its case,
the answer and the reply); the case's prompt is read from its file in the cases DIR, the
only cases this step is given. It asks with the sampling given, at most N tokens for the
reply; the instruction keeps the new SKILL.md to twice the original's length. Nothing is
tried again, scored or chosen here.

Writes, into the working folder:

- `rewrite/`: the Skill folder as it came, with SKILL.md replaced by the model's rewrite.
  The original is never changed.
- `prompt.md`, the message sent, and `reply.json`, the model's reply, with its
  reasoning when the improver returns it.
- FILE: the improver's model, the settings sent, the requests made and the tokens they
  used, the instruction's sha256, the failures' case ids, the sha256 of the original and
  the rewrite, and whether it changed.

When the improver's key is not set, or the improver is not reachable, refuses or does
not have the model, it says which on its last line and exits with status 2, writing no
report. When the reply is cut off by the token limit or holds no Skill, it says so and
exits with status 1.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import improver

REWRITE = "rewrite"
PROMPT = "prompt.md"
REPLY = "reply.json"

INSTRUCTION = """\
You revise Skills: instructions an AI agent reads before it does a task. Below is a \
Skill's SKILL.md, then the tasks an agent following it got wrong: for each, the task, \
the answer it should have given and the reply it gave. Rewrite the SKILL.md so that an \
agent following it gives the right answer to tasks like these. Write rules and guidance \
that hold for every such task. Never put these tasks, their wording or their answers in \
the SKILL.md, not even as examples: a SKILL.md that holds one is refused. Keep its \
front matter and everything in it that already works. Keep it short: the new SKILL.md \
is at most twice as long as the one below. Reply with the complete new SKILL.md and \
nothing else."""

FENCED = re.compile(r"\A```[\w-]*\n(.*)\n```\Z", re.DOTALL)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def failure(path: Path, cases: Path) -> dict:
    attempt = json.loads(path.read_text())
    prompt = json.loads((cases / f"{attempt['case']}.json").read_text())["prompt"]
    return {"case": attempt["case"], "prompt": prompt, "answer": attempt["answer"], "reply": attempt["reply"]}


def message(skill: str, failures: list[dict]) -> str:
    parts = [INSTRUCTION, "## SKILL.md", skill, "## Tasks it got wrong"]
    if not failures:
        parts.append("None: it answered every task right.")
    for number, failed in enumerate(failures, start=1):
        parts += [
            f"### Task {number}",
            f"Task:\n{failed['prompt']}",
            f"Right answer:\n{failed['answer']}",
            f"Reply given:\n{failed['reply'] or ''}",
        ]
    return "\n\n".join(parts) + "\n"


def skill_text(reply: str) -> str:
    """The Skill in the model's reply: the reply, trimmed, out of a single code block
    when the whole reply is one."""
    text = reply.strip()
    fenced = FENCED.match(text)
    return (fenced.group(1).strip() if fenced else text) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skill", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--failure", type=Path, action="append", default=[])
    improver.add_arguments(parser)
    parser.add_argument("--top-p", type=float)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    sampling = {"temperature": args.temperature, "top_p": args.top_p, "seed": args.seed}

    try:
        chosen = improver.from_args(args)
        original = (args.skill / "SKILL.md").read_text()
        failures = [failure(path, args.cases) for path in args.failure]
        content = message(original, failures)
        Path(PROMPT).write_text(content)
        reply = improver.ask(chosen, content, sampling)
    except improver.Unavailable as unavailable:
        print(unavailable, file=sys.stderr)
        return 2

    choice = reply["choices"][0]
    Path(REPLY).write_text(json.dumps(choice["message"], indent=2) + "\n")

    if choice["finish_reason"] == "length":
        print(f"the model's rewrite was cut off at {chosen.max_tokens} tokens", file=sys.stderr)
        return 1
    rewritten = skill_text(choice["message"]["content"] or "")
    if rewritten.strip() == "":
        print("the model's reply holds no Skill", file=sys.stderr)
        return 1

    shutil.copytree(args.skill, REWRITE)
    Path(REWRITE, "SKILL.md").write_text(rewritten)

    report = {
        "improver": {
            "model": chosen.model,
            "settings": {**sampling, "max_tokens": chosen.max_tokens},
            "tokens": {
                "calls": 1,
                "prompt_tokens": reply["usage"]["prompt_tokens"],
                "completion_tokens": reply["usage"]["completion_tokens"],
            },
        },
        "instruction_sha256": sha256(INSTRUCTION),
        "failures": [failed["case"] for failed in failures],
        "original": {"sha256": sha256(original)},
        "rewrite": {"sha256": sha256(rewritten)},
        "changed": rewritten != original,
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

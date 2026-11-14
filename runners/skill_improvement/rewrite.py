"""Rewrites a Skill once, plainly: one fixed instruction, the failures in view, no loop.

    python rewrite.py --skill DIR --cases DIR [--failure FILE ...] \
        --improver-protocol PROTOCOL --improver-address URL --improver-model NAME \
        [--improver-key-env NAME] --max-tokens N \
        [--temperature T] [--top-p P] [--seed N] [--effort LEVEL] \
        --allowance-cents C --price-prompt P --price-completion P \
        --spend-record RECORD --report FILE

The improver (`improver`), the model at URL, asked in its PROTOCOL, is asked once, with
the fixed instruction below, to rewrite the Skill's SKILL.md so that an agent following
it answers like the failures right, in rules and guidance only, never the tasks, their
wording or their answers (the factory refuses a rewrite that holds one). Each FILE is
one failed attempt at a working case, as the factory's measurement wrote it (its case,
the answer and the reply); the case's prompt is read from its file in the cases DIR, the
only cases this step is given. It asks with the settings given, the sampling of an
OpenAI-compatible improver or the effort of an Anthropic one, at most N tokens for the
reply, thinking included; the instruction keeps the new SKILL.md to twice the original's
length. Nothing is tried again, scored or chosen here.

The request is counted against the step's allowance, C cents at the improver's price of
P cents a million prompt and completion tokens (`allowance`), and kept in RECORD as it
is sent and answered: one the allowance cannot cover at its most is not sent.

Writes, into the working folder:

- `rewrite/`: the Skill folder as it came, with SKILL.md replaced by the model's rewrite.
  The original is never changed.
- `prompt.md`, the message sent, and `reply.json`, the model's reply, with its
  reasoning when the improver returns it.
- FILE: the improver's model, the settings sent, the tokens the request used as the
  improver reported them, its allowance, what it spent and whether the request was sent
  or refused, the instruction's sha256, the failures' case ids, the sha256 of the
  original and the rewrite, and whether it changed.

When the improver's key is not set, or the improver is not reachable, refuses the request
or does not have the model, it says which on its last line and exits with status 2,
writing no report: nothing was answered. When the allowance is too small for the
request, nothing is sent; when the improver's reply breaks off, declines to answer, is
cut off by the token limit or holds no Skill, the reply was still paid for. Either way
FILE says why (`error`) beside the improver's model, settings, tokens and allowance,
with no rewrite, and it exits with status 1.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import allowance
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
    allowance.add_arguments(parser)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    given = {"temperature": args.temperature, "top_p": args.top_p, "seed": args.seed, "effort": args.effort}
    settings = {name: value for name, value in given.items() if value is not None}
    spend = allowance.from_args(args)

    try:
        chosen = improver.from_args(args)
        original = (args.skill / "SKILL.md").read_text()
        failures = [failure(path, args.cases) for path in args.failure]
        content = message(original, failures)
        Path(PROMPT).write_text(content)
        reply = spend.send(content, chosen.max_tokens, lambda: improver.ask(chosen, content, settings))
        Path(REPLY).write_text(json.dumps(reply.message, indent=2) + "\n")
        rewritten = skill_text(reply.text)
        stopped = reply.stopped or ("the improver's reply holds no Skill" if rewritten.strip() == "" else None)
    except improver.Unavailable as unavailable:
        print(unavailable, file=sys.stderr)
        return 2
    except (allowance.Refused, improver.Broken) as ended:
        stopped = str(ended)

    report = {
        "improver": {
            "model": chosen.model,
            "settings": {**settings, "max_tokens": chosen.max_tokens},
            **spend.report(),
        },
        "instruction_sha256": sha256(INSTRUCTION),
        "failures": [failed["case"] for failed in failures],
        "original": {"sha256": sha256(original)},
    }
    if stopped:
        Path(args.report).write_text(json.dumps({**report, "error": stopped}, indent=2) + "\n")
        print(stopped, file=sys.stderr)
        return 1

    shutil.copytree(args.skill, REWRITE)
    Path(REWRITE, "SKILL.md").write_text(rewritten)
    report |= {"rewrite": {"sha256": sha256(rewritten)}, "changed": rewritten != original}
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Rewrites a Skill once, plainly: one fixed instruction, the failures in view, no loop.

    python rewrite.py --skill DIR --cases DIR [--failure FILE ...] --model NAME \
        --ollama ADDRESS --report FILE

The model Ollama serves at ADDRESS is asked once, with the fixed instruction below, to
rewrite the Skill's SKILL.md so that an agent following it answers like the failures
right, in rules and guidance only, never the tasks, their wording or their answers (the
factory refuses a rewrite that holds one). Each FILE is one failed attempt at a working
case, as the factory's measurement wrote it (its case, the answer and the reply); the
case's prompt is read from its file in the cases DIR, the only cases this step is given.
The model answers with its thinking on and its own sampling (temperature 1, top p 0.95,
as nemotron-3-nano publishes them, the measurements' own), with a fixed seed: at
temperature 0 its thinking repeats itself word for word until it runs out of tokens.
The instruction keeps the new SKILL.md to twice the original's length, and the reply
may use as many tokens as the thinking's allowance and that much SKILL.md (a token is at
least a byte). Nothing is tried again, scored or chosen here.

Writes, into the working folder:

- `rewrite/`: the Skill folder as it came, with SKILL.md replaced by the model's rewrite.
  The original is never changed.
- `prompt.md`, the message sent, and `reply.json`, the model's reply with its thinking.
- FILE: the model and its weights' digest, the settings, the instruction's sha256, the
  failures' case ids, the sha256 of the original and the rewrite, whether it changed,
  and the tokens the model reported.

When Ollama is not running or does not have the model, it says which on its last line
and exits with status 2, writing nothing. When the reply is cut off by the token limit
or holds no Skill, it says so and exits with status 1.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import urllib.request
from pathlib import Path

from improve import Missing, weights

TEMPERATURE = 1.0
TOP_P = 0.95
THINKING_TOKENS = 6144
TIMEOUT_SECONDS = 1200
SEED = 42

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


def max_tokens(skill: str) -> int:
    """The thinking's allowance and a SKILL.md twice as long as `skill`."""
    return THINKING_TOKENS + 2 * len(skill.encode())


def ask(ollama: str, model: str, content: str, limit: int) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "stream": False,
        "think": True,
        "options": {"temperature": TEMPERATURE, "top_p": TOP_P, "num_predict": limit, "seed": SEED},
    }
    request = urllib.request.Request(
        f"{ollama}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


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
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    try:
        digest = weights(args.ollama, args.model)
    except Missing as missing:
        print(missing, file=sys.stderr)
        return 2

    original = (args.skill / "SKILL.md").read_text()
    failures = [failure(path, args.cases) for path in args.failure]
    content = message(original, failures)
    Path(PROMPT).write_text(content)

    limit = max_tokens(original)
    reply = ask(args.ollama, args.model, content, limit)
    Path(REPLY).write_text(json.dumps(reply["message"], indent=2) + "\n")

    if reply.get("done_reason") == "length":
        print(f"the model's rewrite was cut off at {limit} tokens", file=sys.stderr)
        return 1
    rewritten = skill_text(reply["message"]["content"])
    if rewritten.strip() == "":
        print("the model's reply holds no Skill", file=sys.stderr)
        return 1

    shutil.copytree(args.skill, REWRITE)
    Path(REWRITE, "SKILL.md").write_text(rewritten)

    report = {
        "model": args.model,
        "weights": digest,
        "settings": {
            "temperature": TEMPERATURE,
            "top_p": TOP_P,
            "max_tokens": limit,
            "thinking": True,
            "seed": SEED,
        },
        "instruction_sha256": sha256(INSTRUCTION),
        "failures": [failed["case"] for failed in failures],
        "original": {"sha256": sha256(original)},
        "rewrite": {"sha256": sha256(rewritten)},
        "changed": rewritten != original,
        "tokens": {"prompt_tokens": reply["prompt_eval_count"], "completion_tokens": reply["eval_count"]},
    }
    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

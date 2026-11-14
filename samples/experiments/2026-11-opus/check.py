"""Checks the three Skills' case files the way the backend reads and scores them.

    uv run --frozen --offline --project /tmp/tt-experiment-1114/runner python /tmp/tt-experiment-1114/check.py

The project is /tmp/tt-experiment-1114/runner, an unchanged copy of the backend's
runners/measure (the scorer needs its Verifiers install). For each Skill folder it checks:

- format, as the backend's case-file rules have it (`CaseFiles.valid?`): every
  `<id>.json` is an object with `prompt` and `answer`, a `wrong` answer, nothing else,
  all text; at least 80 cases;
- uniqueness: no two cases share a prompt, and no two prompts are near-duplicates (their
  similarity ratio, ignoring the shared question wording, stays below 0.9);
- scoring, with the backend's own scorer (`score_check.problems`, which calls
  `skill_tasks.reward`): the recorded answer passes, an empty reply fails and the
  recorded wrong answer fails;
- leaks: no prompt holds its answer as a stand-alone word (part of a file name, such as
  `docker` in `docker-compose.yml`, is not a leak), and no prompt shares a run of more
  than 60 characters with the Skill's SKILL.md. The Vercel questions are multiple choice:
  their choice lines (`- rule-id`) list the answer by design and are left out of the leak
  search; each lists five different choices, its answer and its wrong answer among them.
  The other two Skills' questions are open and list no choices.

It also confirms the scorer files in the copy still match the backend checkout's. It
prints one line per Skill and exits 1 when anything fails.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

from rich.console import Console

ROOT = Path("/tmp/tt-experiment-1114")
RUNNER = ROOT / "runner"
BACKEND = Path("/Users/sean/Documents/regent/repos/techtree/uplift-factory/runners/measure")
SKILLS = ["gitmoji", "dependabot", "vercel-react-best-practices"]
CHOICES = {"gitmoji": 0, "dependabot": 0, "vercel-react-best-practices": 5}
MIN_CASES = 80
NEAR = 0.9
SHARED_RUN = 60
CHOICE = re.compile(r"^- [a-z0-9-]+$", re.M)

sys.path.insert(0, str(RUNNER))
sys.dont_write_bytecode = True
from score_check import problems  # noqa: E402

console = Console(highlight=False)


def read(path: Path) -> dict | None:
    """The case in `path` when it is one by the backend's rules, else None."""
    try:
        case = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(case, dict) or not {"prompt", "answer", "wrong"} == set(case):
        return None
    if not all(isinstance(value, str) for value in case.values()):
        return None
    return case


def common_start(texts: list[str]) -> int:
    first, last = min(texts), max(texts)
    n = 0
    while n < min(len(first), len(last)) and first[n] == last[n]:
        n += 1
    return n


def own_text(cases: dict[str, dict]) -> dict[str, str]:
    """Each prompt without the question wording it shares with the prompts worded like it
    (prompts starting with the same 24 characters), at its start and at its end."""
    groups: dict[str, list[str]] = {}
    for case_id, case in cases.items():
        groups.setdefault(case["prompt"][:24], []).append(case_id)
    texts = {}
    for members in groups.values():
        prompts = [cases[m]["prompt"] for m in members]
        head = common_start(prompts) if len(members) > 1 else 0
        tail = common_start([p[::-1] for p in prompts]) if len(members) > 1 else 0
        for m in members:
            prompt = cases[m]["prompt"]
            texts[m] = prompt[head : len(prompt) - tail]
    return texts


def closest_pair(cases: dict[str, dict]) -> tuple[float, str]:
    """The highest similarity between two prompts' own text."""
    best, pair = 0.0, ""
    bodies = own_text(cases)
    ids = sorted(cases)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            matcher = difflib.SequenceMatcher(None, bodies[a], bodies[b], autojunk=False)
            if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
                continue
            ratio = matcher.ratio()
            if ratio > best:
                best, pair = ratio, f"{a} / {b}"
    return best, pair


def leaks(case: dict) -> bool:
    """Whether the prompt holds its answer as a stand-alone word outside its listed choices."""
    answer = re.escape(case["answer"].lower())
    text = CHOICE.sub("", case["prompt"]).lower()
    return re.search(rf"(?<![\w./-]){answer}(?![\w/-]|\.\w)", text) is not None


def choices_right(case: dict, count: int) -> bool:
    """Whether the prompt lists `count` different choices, its answer and its wrong answer
    among them (none at all for an open question)."""
    listed = [line[2:] for line in CHOICE.findall(case["prompt"])]
    if len(listed) != count or len(set(listed)) != count:
        return False
    return count == 0 or (case["answer"] in listed and case["wrong"] in listed)


def longest_shared(prompt: str, skill: str) -> int:
    match = difflib.SequenceMatcher(None, prompt, skill, autojunk=False).find_longest_match()
    return match.size


def same_scorer() -> list[str]:
    differ = []
    for name in ["skill_tasks.py", "score_check.py", "measure.py", "one_reply.py"]:
        mine = hashlib.sha256((RUNNER / name).read_bytes()).hexdigest()
        theirs = hashlib.sha256((BACKEND / name).read_bytes()).hexdigest()
        if mine != theirs:
            differ.append(name)
    return differ


def check(slug: str) -> bool:
    folder = ROOT / slug / "cases"
    skill = (ROOT / slug / "skill" / "SKILL.md").read_text()
    files = sorted(folder.glob("*.json"))
    cases = {path.stem: read(path) for path in files}
    bad_format = sorted(case_id for case_id, case in cases.items() if case is None)
    good = {case_id: case for case_id, case in cases.items() if case is not None}
    prompts: dict[str, list[str]] = {}
    for case_id, case in good.items():
        prompts.setdefault(case["prompt"], []).append(case_id)
    shared = [ids for ids in prompts.values() if len(ids) > 1]
    nearest, pair = closest_pair(good)
    scoring = {case_id: problems(case) for case_id, case in good.items()}
    unscored = sorted(case_id for case_id, found in scoring.items() if found)
    leaked = sorted(case_id for case_id, case in good.items() if leaks(case))
    miscounted = sorted(case_id for case_id, case in good.items() if not choices_right(case, CHOICES[slug]))
    copied = max((longest_shared(case["prompt"], skill), case_id) for case_id, case in good.items())

    failures = []
    if len(files) < MIN_CASES:
        failures.append(f"only {len(files)} cases")
    if bad_format:
        failures.append(f"not case files: {', '.join(bad_format)}")
    if shared:
        failures.append(f"shared prompts: {shared}")
    if nearest >= NEAR:
        failures.append(f"near-duplicates: {pair} ({nearest:.2f})")
    if unscored:
        failures.append(f"scoring: {', '.join(f'{c} ({"; ".join(scoring[c])})' for c in unscored)}")
    if leaked:
        failures.append(f"answer in prompt: {', '.join(leaked)}")
    if miscounted:
        failures.append(f"not {CHOICES[slug]} choices holding answer and wrong answer: {', '.join(miscounted)}")
    if copied[0] > SHARED_RUN:
        failures.append(f"{copied[1]} shares {copied[0]} characters with SKILL.md")

    status = "[green]ok[/green]" if not failures else "[red]FAIL[/red]"
    console.print(
        f"{status} {slug}: {len(files)} cases, {len(good)} well-formed, {len(prompts)} distinct prompts, "
        f"closest pair {nearest:.2f}, {len(good) - len(unscored)} score right, "
        f"{len(leaked)} leak the answer, {len(good) - len(miscounted)} with {CHOICES[slug]} choices, "
        f"longest run shared with SKILL.md {copied[0]} chars",
        soft_wrap=True,
    )
    for failure in failures:
        console.print(f"    {failure}", soft_wrap=True)
    return not failures


def main() -> int:
    differ = same_scorer()
    if differ:
        console.print(f"[red]FAIL[/red] scorer: {', '.join(differ)} differ from {BACKEND}", soft_wrap=True)
    else:
        console.print(f"[green]ok[/green] scorer: runner copy matches {BACKEND}", soft_wrap=True)
    results = [check(slug) for slug in SKILLS]
    return 0 if all(results) and not differ else 1


if __name__ == "__main__":
    sys.exit(main())

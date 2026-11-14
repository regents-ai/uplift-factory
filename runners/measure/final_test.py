"""Repeats a Skill job's final test on your own computer, from its package.

    uv run --frozen python final_test.py [--ollama ADDRESS]

Run from the package's `rerun/` folder, where this file sits beside the measuring tool
our test ran with (`measure.py`, `one_reply.py`, `skill_tasks.py`, and the
pyproject and lock that pin Prime Intellect's Verifiers). It reads `../manifest.json`
for the model, the settings every attempt asked with, the repeats and the Skill the job
selected, and asks each final case in `../cases/final/` that many times with the
original Skill (`../original/`) and, when the job selected a revision, as many with the
selected Skill (`../selected/`), one attempt at a time, against the model Ollama serves
at ADDRESS (http://127.0.0.1:11434 when not given), each attempt as our test asked it
(`measure.ask`), within the same time limit. An attempt that ends in an error or runs
out of time is tried again, up to three tries.

Then it prints each case's solved attempts with each Skill beside the package's, the
totals, the chance test and the verdict by the agreed rule, and writes them, with every
reply, to `result.json`. The chance test is our test's: Cochran-Mantel-Haenszel,
each case its own stratum, continuity-corrected, two-sided (`p_value`).

Exits with status 2 when Ollama is not running or does not have the model, and with
status 1 when an attempt has no result after three tries.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any

import verifiers.v1 as vf
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

import measure

PACKAGE = Path(__file__).resolve().parent.parent
RESULT = Path(__file__).resolve().parent / "result.json"
OLLAMA = "http://127.0.0.1:11434"
TRIES = 3
LABELS = {"original": "Original Skill", "rewrite": "Plain rewrite", "skillopt": "SkillOpt revision"}
VERDICTS = {"improved": "Improved", "inconclusive": "Inconclusive", "not_improved": "Not improved"}

console = Console()


class NoResult(Exception):
    """An attempt had no result after every try."""


def p_value(a: dict[str, tuple[int, int]], b: dict[str, tuple[int, int]]) -> float:
    """The Cochran-Mantel-Haenszel test of `a` against `b`, each case's solved attempts
    and attempts by case: how likely a difference at least this large is when asking
    again alone makes it. The same test as ours, line for line."""
    deviation = variance = 0.0
    for case, (solved_a, n_a) in a.items():
        solved_b, n_b = b[case]
        total = n_a + n_b
        solved = solved_a + solved_b
        deviation += solved_b - n_b * solved / total
        variance += n_a * n_b * solved * (total - solved) / (total * total * (total - 1))
    if variance == 0:
        return 1.0
    z = max(abs(deviation) - 0.5, 0.0) / math.sqrt(variance)
    return math.erfc(z / math.sqrt(2))


def verdict(selected: str, difference: int, p: float | None, level: float) -> str:
    """The agreed rule: improved only when the selected revision solves more by more
    than chance; inconclusive within chance; not improved when the original was kept or
    the revision did worse by more than chance."""
    if selected == "original" or p is None:
        return "not_improved"
    if p >= level:
        return "inconclusive"
    return "improved" if difference > 0 else "not_improved"


async def attempt(
    *, case: str, skill: Path, ollama: str, model: str, sampling: vf.SamplingConfig, seconds: int
) -> dict[str, Any]:
    """One attempt at `case` with the Skill in `skill`, within `seconds`, tried again
    while it ends in an error or runs out of time, up to three tries: whether it solved
    the case, and its reply."""
    why = None
    for _ in range(TRIES):
        try:
            trace = await asyncio.wait_for(
                measure.ask(
                    taskset=measure.task_set(PACKAGE / "cases" / "final", "tasks"),
                    case=case,
                    skill=skill,
                    ollama=ollama,
                    model=model,
                    sampling=sampling,
                ),
                timeout=seconds,
            )
        except TimeoutError:
            why = f"no reply within {seconds} seconds"
            continue
        why = measure.error(trace)
        if why is None:
            return {"solved": trace.reward == 1.0, "reply": trace.last_reply}
    raise NoResult(f"case {case}: {why}")


async def run(manifest: dict[str, Any], arms: list[str], ollama: str) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Every attempt, by case and arm, in order."""
    limits = manifest["setup"]["limits"]
    sampling = vf.SamplingConfig(
        temperature=limits["temperature"], top_p=limits["top_p"], max_tokens=limits["max_tokens"]
    )
    repeats = manifest["summary"]["repeats"]
    cases = [case["id"] for case in manifest["cases"]]
    attempts: dict[str, dict[str, list[dict[str, Any]]]] = {case: {arm: [] for arm in arms} for case in cases}

    columns = (TextColumn("{task.description}"), BarColumn(), MofNCompleteColumn(), TimeElapsedColumn())
    with Progress(*columns, console=console) as progress:
        task = progress.add_task("Asking the model", total=len(cases) * len(arms) * repeats)
        for case in cases:
            for arm in arms:
                for _ in range(repeats):
                    attempts[case][arm].append(
                        await attempt(
                            case=case,
                            skill=PACKAGE / arm,
                            ollama=ollama,
                            model=manifest["setup"]["model"],
                            sampling=sampling,
                            seconds=limits["time_limit_seconds"],
                        )
                    )
                    progress.advance(task)
    return attempts


def result(manifest: dict[str, Any], arms: list[str], attempts: dict[str, Any], weights: str) -> dict[str, Any]:
    """The rerun's result, shaped as the manifest's summary and cases."""
    repeats = manifest["summary"]["repeats"]
    candidate = manifest["summary"]["selected"]["candidate"]
    solved = {
        arm: {case: sum(a["solved"] for a in by_arm[arm]) for case, by_arm in attempts.items()} for arm in arms
    }
    # When the original was kept, the selected Skill is the original.
    selected_arm = arms[-1]
    totals = {arm: sum(solved[arm].values()) for arm in arms}
    difference = totals[selected_arm] - totals["original"]
    p = (
        p_value(
            {case: (n, repeats) for case, n in solved["original"].items()},
            {case: (n, repeats) for case, n in solved[selected_arm].items()},
        )
        if selected_arm != "original"
        else None
    )
    attempts_per_arm = len(attempts) * repeats

    return {
        "model": manifest["setup"]["model"],
        "weights": weights,
        "repeats": repeats,
        "original": {"solved": totals["original"], "attempts": attempts_per_arm},
        "selected": {"candidate": candidate, "solved": totals[selected_arm], "attempts": attempts_per_arm},
        "difference": difference,
        "p_value": p,
        "verdict": verdict(candidate, difference, p, manifest["setup"]["limits"]["chance_level"]),
        "cases": [
            {
                "id": case,
                "original_solved": solved["original"][case],
                "selected_solved": solved[selected_arm][case],
                "replies": {arm: [a["reply"] for a in by_arm[arm]] for arm in arms},
            }
            for case, by_arm in attempts.items()
        ],
    }


def of(totals: dict[str, Any]) -> str:
    return f"{totals['solved']} of {totals['attempts']}"


def chance(p: float) -> str:
    if p < 0.001:
        return "fewer than 1 in 1,000"
    return f"about {p * 100:.1f}".removesuffix(".0") + " in 100"


def show(manifest: dict[str, Any], rerun: dict[str, Any]) -> None:
    summary = manifest["summary"]
    candidate = summary["selected"]["candidate"]
    repeats = summary["repeats"]
    ours = {case["id"]: case for case in manifest["cases"]}
    two = candidate != "original"

    table = Table(title="Attempts solved at each final case", title_justify="left")
    table.add_column("Case")
    table.add_column("Original, ours", justify="right")
    table.add_column("Original, yours", justify="right", style="bold")
    if two:
        table.add_column(f"{LABELS[candidate]}, ours", justify="right")
        table.add_column(f"{LABELS[candidate]}, yours", justify="right", style="bold")
    arms = ["original", "selected"] if two else ["original"]
    for case in rerun["cases"]:
        row = [escape(case["id"])]
        for arm in arms:
            row += [f"{ours[case['id']][f'{arm}_solved']} of {repeats}", f"{case[f'{arm}_solved']} of {repeats}"]
        table.add_row(*row)
    table.add_section()
    row = ["All"]
    for arm in arms:
        row += [of(summary[arm]), of(rerun[arm])]
    table.add_row(*row)
    console.print(table)

    if two and rerun["difference"] == 0:
        how_sure = "The two Skills solved the same number of attempts: there is no difference to weigh."
    elif two:
        how_sure = (
            f"A difference of {abs(rerun['difference'])} attempts or more, either way, would turn up by chance "
            f"{chance(rerun['p_value'])} times if the two Skills were equally good."
        )
    else:
        how_sure = "Only the original Skill was tested, as in our test: there is no difference to weigh."

    colour = {"improved": "green", "inconclusive": "yellow", "not_improved": "red"}[rerun["verdict"]]
    yours, ours_verdict = VERDICTS[rerun["verdict"]], VERDICTS[manifest["verdict"]].lower()
    console.print(
        Panel(
            f"[bold {colour}]{yours}[/] on your computer; ours was {ours_verdict}.\n\n"
            f"{how_sure}\n\n"
            f"Model {escape(rerun['model'])}, weights {escape(rerun['weights'])}.\n"
            f"Every reply is in {RESULT.name}.",
            title="Result",
            border_style=colour,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ollama", default=OLLAMA, help=f"where Ollama listens (default {OLLAMA})")
    args = parser.parse_args()

    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    candidate = manifest["summary"]["selected"]["candidate"]
    arms = ["original"] if candidate == "original" else ["original", "selected"]

    try:
        weights = measure.weights(args.ollama, manifest["setup"]["model"])
        attempts = asyncio.run(run(manifest, arms, args.ollama))
    except measure.Missing as missing:
        console.print(Panel(escape(str(missing)), title="Cannot run", border_style="red"))
        return 2
    except NoResult as no_result:
        console.print(
            Panel(
                f"No result after {TRIES} tries at {escape(str(no_result))}. "
                "Check that Ollama is running and run again.",
                title="Stopped",
                border_style="red",
            )
        )
        return 1

    rerun = result(manifest, arms, attempts, weights)
    RESULT.write_text(json.dumps(rerun, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    show(manifest, rerun)
    return 0


if __name__ == "__main__":
    sys.exit(main())

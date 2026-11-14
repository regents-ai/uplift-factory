"""Measures a Skill's baseline on the local model, attempt by attempt, as the backend does.

    uv run --frozen --offline --project /tmp/tt-experiment-1114/runner \
        python /tmp/tt-experiment-1114/scripts/baseline.py --slug SLUG [--repeats N]
        [--arm with-skill|without-skill] [--only ID ...] [--out FILE]

Every attempt goes through the backend's own measuring code, copied unchanged into
/tmp/tt-experiment-1114/runner (`measure.ask`, `measure.error`, the one-reply harness and
the exact-match scorer in `skill_tasks.reward`), with the settings every backend
measurement uses (`Measurement.settings/0`: temperature 1.0, top p 0.95, at most 4096
tokens, thinking left on), the SKILL.md as the system message for the with-skill arm, and
the backend tool's time limit of 8 minutes. An attempt that ends in an error or runs out
of time is tried again, up to three tries, as the backend retries an errored attempt and
as its customer rerun (`final_test.py`) does. Attempts run one at a time.

Each finished attempt is appended to FILE (JSON lines), and attempts already in FILE are
skipped, so a stopped run resumes where it stopped.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

RUNNER = Path("/tmp/tt-experiment-1114/runner")
ROOT = Path("/tmp/tt-experiment-1114")
sys.dont_write_bytecode = True
sys.path.insert(0, str(RUNNER))

import measure  # noqa: E402
import verifiers.v1 as vf  # noqa: E402
from rich.console import Console  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
MODEL = "nemotron-3-nano:4b"
SAMPLING = vf.SamplingConfig(temperature=1.0, top_p=0.95, max_tokens=4096)
SECONDS = 8 * 60
TRIES = 3

console = Console()


async def attempt(cases: Path, case: str, skill: Path | None) -> dict:
    why = None
    for tries in range(1, TRIES + 1):
        started = time.monotonic()
        try:
            trace = await asyncio.wait_for(
                measure.ask(
                    taskset=measure.task_set(cases, "tasks"),
                    case=case,
                    skill=skill,
                    ollama=OLLAMA,
                    model=MODEL,
                    sampling=SAMPLING,
                ),
                timeout=SECONDS,
            )
        except TimeoutError:
            why = f"no reply within {SECONDS} seconds"
            continue
        why = measure.error(trace)
        if why is None:
            return {
                "solved": trace.reward == 1.0,
                "reply": trace.last_reply,
                "prompt_tokens": trace.usage.prompt_tokens,
                "completion_tokens": trace.usage.completion_tokens,
                "seconds": round(time.monotonic() - started, 1),
                "tries": tries,
                "error": None,
            }
    return {"solved": None, "reply": None, "tries": TRIES, "error": why}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--slug", required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--arm", choices=["with-skill", "without-skill"], default="with-skill")
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--cases", type=Path, help="cases folder (default: SLUG/cases)")
    parser.add_argument("--skill", type=Path, help="Skill folder (default: SLUG/skill)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    base = ROOT / args.slug
    cases = args.cases or base / "cases"
    skill = (args.skill or base / "skill") if args.arm == "with-skill" else None
    out = args.out or base / "measure" / f"{args.arm}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    ids = sorted(path.stem for path in cases.glob("*.json"))
    if args.only:
        ids = [i for i in ids if i in set(args.only)]
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            record = json.loads(line)
            if record["error"] is None:
                done.add((record["case"], record["repeat"]))

    weights = measure.weights(OLLAMA, MODEL)
    todo = [(r, c) for r in range(1, args.repeats + 1) for c in ids if (c, r) not in done]
    console.print(f"[bold]{args.slug}[/] {args.arm}: {len(todo)} attempts to run, {len(done)} already done")
    solved = 0
    for n, (repeat, case) in enumerate(todo, 1):
        result = asyncio.run(attempt(cases, case, skill))
        record = {"case": case, "repeat": repeat, "arm": args.arm, "model": MODEL, "weights": weights, **result}
        with out.open("a") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        solved += bool(result["solved"])
        mark = "[green]ok[/]" if result["solved"] else ("[red]ERR[/]" if result["error"] else "[yellow]--[/]")
        reply = (result["reply"] or result["error"] or "").strip().replace("\n", " ")[:70]
        console.print(f"{n:4}/{len(todo)} r{repeat} {mark} {case:42} {result.get('seconds', '')}s  {reply}")
    console.print(f"solved {solved} of {len(todo)} new attempts")
    return 0


if __name__ == "__main__":
    sys.exit(main())

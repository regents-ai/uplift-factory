"""Requalifies a packaged Skill, Eval, or specialist Model when a model, Skill, or regression suite changes.

    uv run --frozen python requalify.py [--test PATH] [--model MODEL] [--skill SKILL_MD]
        [--extra-cases DIR] [--require-extra-pass] [--ollama URL] [--out requalify_result.json]

Evaluates the candidate model and/or updated Skill on the package's held-out cases plus any
new failure cases in `--extra-cases` via `measure.ask_many`, compares against the baseline or
accepted score recorded in `manifest.json` (`uplift-package/1`) or `rerun/test.json`
(`uplift-package/2`), and writes a structured JSON receipt and human summary with
`recommendation` in `{"adopt", "keep_baseline", "regression_detected"}`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import verifiers.v1 as vf
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

import measure
import proper_scoring

HERE = Path(__file__).resolve().parent
DEFAULT_OLLAMA = "http://127.0.0.1:11434"
DEFAULT_OUT = "requalify_result.json"
TRIES = 3

console = Console()


def resolve_spec_path(explicit: Path | None = None, *, cwd: Path | None = None) -> Path:
    """Locates `test.json` (`uplift-package/2`) or `manifest.json` (`uplift-package/1`)."""
    base = (cwd or Path.cwd()).resolve()
    if explicit is not None:
        candidate = explicit if explicit.is_absolute() else (base / explicit)
        if candidate.is_file():
            return candidate.resolve()
        raise measure.Missing(f"Test specification not found at {explicit}")

    search_order = (
        base / "test.json",
        base / "rerun" / "test.json",
        HERE / "test.json",
        base.parent / "manifest.json",
        base / "manifest.json",
        HERE.parent / "manifest.json",
    )
    for path in search_order:
        if path.is_file():
            return path.resolve()
    raise measure.Missing(
        "Could not locate rerun/test.json or manifest.json; pass --test <path>."
    )


def _manifest_v1_spec(manifest: dict[str, Any], spec_path: Path) -> dict[str, Any]:
    package_dir = spec_path.parent
    summary = manifest["summary"]
    repeats = int(summary["repeats"])
    selected_info = summary["selected"]
    selected_cand = selected_info["candidate"]
    accepted_is_selected = manifest.get("verdict") == "improved" and selected_cand != "original"
    accepted_arm = "selected" if accepted_is_selected else "original"
    accepted_totals = selected_info if accepted_is_selected else summary["original"]

    per_case: dict[str, tuple[int, int]] = {}
    case_ids: list[str] = []
    field = "selected_solved" if accepted_is_selected else "original_solved"
    for row in manifest["cases"]:
        cid = str(row["id"])
        case_ids.append(cid)
        per_case[cid] = (int(row[field]), int(row.get("repeats", repeats)))

    setup = manifest["setup"]
    limits = setup["limits"]
    default_skill = package_dir / ("selected" if accepted_is_selected else "original")

    return {
        "package_schema": "uplift-package/1",
        "kind": "skills",
        "package_dir": package_dir,
        "taskset_path": package_dir / "cases" / "final",
        "taskset_kind": "tasks",
        "cases": case_ids,
        "repeats": repeats,
        "baseline_model": str(setup["model"]),
        "baseline_solved": int(accepted_totals["solved"]),
        "baseline_attempts": int(accepted_totals["attempts"]),
        "baseline_per_case": per_case,
        "pass_bar": summary.get("pass_bar"),
        "chance_level": float(limits.get("chance_level", 0.05)),
        "scorer": str(setup.get("scorer", "exact")),
        "judge_rubric": None,
        "baseline_proper_score": None,
        "sampling": {
            "temperature": float(limits["temperature"]),
            "top_p": float(limits["top_p"]),
            "max_tokens": int(limits["max_tokens"]),
            "time_limit_seconds": int(limits.get("time_limit_seconds", 300)),
        },
        "default_skill_dir": default_skill if (default_skill / "SKILL.md").is_file() else None,
        "inference_prompt_mode": "with_skill",
    }


def _test_v2_spec(config: dict[str, Any], spec_path: Path) -> dict[str, Any]:
    rerun_dir = spec_path.parent
    package_dir = rerun_dir.parent if rerun_dir.name == "rerun" else rerun_dir
    kind = str(config.get("kind") or "")
    if kind not in {"skills_baseline", "eval", "model"}:
        raise measure.Missing(
            f"Unsupported test.json kind {kind!r}; requalify.py supports skills, eval, and model packages."
        )

    cases = [str(c) for c in config["cases"]]
    repeats = int(config["repeats"])
    settings = config["settings"]
    models = config.get("models") or []
    baseline_model = str(models[-1]["name"]) if models else ""
    per_case: dict[str, tuple[int, int]] = {}
    pass_bar = config.get("pass_bar")
    chance_level = 0.05
    default_skill: Path | None = None
    prompt_mode: str | None = None

    if kind == "skills_baseline":
        qual = config["qualification"]
        baseline_solved = int(qual["solved"])
        baseline_attempts = int(qual["attempts"])
        taskset_path = rerun_dir / "qualification"
        taskset_kind = "tasks"
        cand_skill = package_dir / "original"
        default_skill = cand_skill if (cand_skill / "SKILL.md").is_file() else None
        prompt_mode = "with_skill"
    elif kind == "eval":
        measured = config.get("measured") or {}
        for cid in cases:
            if cid in measured:
                per_case[cid] = (int(measured[cid]), repeats)
        baseline_solved = sum(int(v) for v in measured.values())
        baseline_attempts = len(cases) * repeats
        taskset_path = package_dir / "eval" / "source"
        taskset_kind = "environment"
    else:
        held_out = config["held_out_result"]
        solved_map = held_out["solved"]
        chance_level = float(held_out.get("level", 0.05))
        before_sum = sum(int(v["before"]) for v in solved_map.values())
        after_sum = sum(int(v["after"]) for v in solved_map.values())
        arm_key = "after" if after_sum >= before_sum else "before"
        if arm_key == "before" and models:
            baseline_model = str(models[0]["name"])
        for cid in cases:
            if cid in solved_map:
                per_case[cid] = (int(solved_map[cid][arm_key]), repeats)
        baseline_solved = after_sum if arm_key == "after" else before_sum
        baseline_attempts = len(cases) * repeats
        taskset_path = package_dir / "cases" / "held-out"
        taskset_kind = "tasks"
        prompt_mode = str(config.get("inference_prompt_mode") or "no_skill")

    return {
        "package_schema": "uplift-package/2",
        "kind": kind,
        "package_dir": package_dir,
        "taskset_path": taskset_path,
        "taskset_kind": taskset_kind,
        "cases": cases,
        "repeats": repeats,
        "baseline_model": baseline_model,
        "baseline_solved": baseline_solved,
        "baseline_attempts": baseline_attempts,
        "baseline_per_case": per_case,
        "pass_bar": float(pass_bar) if pass_bar is not None else None,
        "chance_level": chance_level,
        "scorer": str(config.get("scorer", "exact")),
        "judge_rubric": config.get("judge_rubric"),
        "baseline_proper_score": config.get("mean_proper_score"),
        "sampling": {
            "temperature": float(settings["temperature"]),
            "top_p": float(settings["top_p"]),
            "max_tokens": int(settings["max_tokens"]),
            "time_limit_seconds": int(settings.get("time_limit_seconds", 300)),
        },
        "default_skill_dir": default_skill,
        "inference_prompt_mode": prompt_mode,
    }


def load_package_spec(spec_path: Path) -> dict[str, Any]:
    """Loads a package manifest (`uplift-package/1`) or `rerun/test.json` (`uplift-package/2`)."""
    raw = json.loads(spec_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise measure.Missing(f"Expected JSON object in {spec_path}")
    if raw.get("schema") == "uplift-package/1":
        return _manifest_v1_spec(raw, spec_path)
    if "kind" in raw:
        return _test_v2_spec(raw, spec_path)
    if raw.get("schema") == "uplift-package/2":
        test_json = spec_path.parent / "rerun" / "test.json"
        if test_json.is_file():
            return _test_v2_spec(json.loads(test_json.read_text(encoding="utf-8")), test_json)
    raise measure.Missing(f"Unrecognized specification schema in {spec_path}")


def load_extra_cases(extra_dir: Path) -> list[str]:
    """Validates a directory of new regression `*.json` case files and returns sorted case IDs."""
    if not extra_dir.is_dir():
        raise measure.Missing(f"Extra cases directory not found: {extra_dir}")
    files = sorted(extra_dir.glob("*.json"))
    if not files:
        raise measure.Missing(f"Extra cases directory {extra_dir} contains no *.json files")
    case_ids: list[str] = []
    for path in files:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise measure.Missing(f"Invalid JSON in extra case {path.name}: {exc}") from exc
        if not isinstance(body, dict) or not isinstance(body.get("prompt"), str) or not body["prompt"].strip():
            raise measure.Missing(f"Extra case {path.name} must define a non-empty 'prompt' string")
        if "answer" not in body:
            raise measure.Missing(f"Extra case {path.name} must define an 'answer' field")
        case_ids.append(path.stem)
    return case_ids


def resolve_endpoint_and_weights(address: str, model: str) -> tuple[str, str]:
    """Resolves either an Ollama daemon (`/api/tags`) or an OpenAI-compatible server (`/v1/models`)."""
    cleaned = address.rstrip("/")
    if cleaned.endswith("/v1"):
        cleaned = cleaned[:-3].rstrip("/")
    try:
        return cleaned, measure.weights(cleaned, model)
    except urllib.error.HTTPError:
        pass
    except measure.NotRunning:
        pass
    except measure.NoModel:
        # Check OpenAI-compatible /v1/models before reporting missing model, in case /api/tags is partial.
        pass

    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("OLLAMA_API_KEY") or "ollama"
    req = urllib.request.Request(
        f"{cleaned}/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise measure.NotRunning(f"Inference server is not reachable at {cleaned}") from exc

    entries = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(entries, list):
        available = {str(item.get("id")) for item in entries if isinstance(item, dict) and "id" in item}
        if available and model not in available:
            raise measure.NoModel(f"Endpoint {cleaned}/v1 has no model {model!r} (available: {sorted(available)})")
    return cleaned, "openai-compatible:unpinned"


def stage_skill_dir(
    skill_arg: Path | None,
    default_skill_dir: Path | None,
    temp_root: Path,
    *,
    inference_prompt_mode: str | None = None,
) -> tuple[Path | None, str | None]:
    """Prepares a directory holding `SKILL.md` for `measure.ask_many` and returns `(dir, sha256)`."""
    if skill_arg is not None:
        if inference_prompt_mode == "no_skill":
            raise measure.Missing(
                "Model package uses inference_prompt_mode='no_skill'; attaching --skill violates prompt alignment."
            )
        if skill_arg.is_file():
            raw = skill_arg.read_bytes()
            staged = temp_root / "candidate_skill"
            staged.mkdir(parents=True, exist_ok=True)
            (staged / "SKILL.md").write_bytes(raw)
            return staged, hashlib.sha256(raw).hexdigest()
        if skill_arg.is_dir() and (skill_arg / "SKILL.md").is_file():
            raw = (skill_arg / "SKILL.md").read_bytes()
            return skill_arg, hashlib.sha256(raw).hexdigest()
        raise measure.Missing(f"Skill path not found or missing SKILL.md: {skill_arg}")

    if default_skill_dir is not None and (default_skill_dir / "SKILL.md").is_file():
        raw = (default_skill_dir / "SKILL.md").read_bytes()
        return default_skill_dir, hashlib.sha256(raw).hexdigest()
    return None, None


def decide_recommendation(
    *,
    held_out_pass_rate: float,
    baseline_pass_rate: float,
    p_val: float | None,
    chance_level: float,
    pass_bar: float | None,
    candidate_model: str,
    baseline_model: str,
    skill_overridden: bool,
    extra_pass_rate: float | None,
    require_extra_pass: bool,
) -> tuple[str, list[str]]:
    """Determines `recommendation` in `{"adopt", "keep_baseline", "regression_detected"}`."""
    reasons: list[str] = []
    delta = held_out_pass_rate - baseline_pass_rate
    eps = 1e-9

    if extra_pass_rate is not None and require_extra_pass and extra_pass_rate < 1.0 - eps:
        reasons.append(
            f"Extra regression cases passed {extra_pass_rate:.1%}, below required 100.0% (--require-extra-pass)."
        )
        return "regression_detected", reasons

    baseline_met_bar = pass_bar is not None and baseline_pass_rate >= pass_bar - eps
    candidate_met_bar = pass_bar is not None and held_out_pass_rate >= pass_bar - eps

    if delta < -eps:
        statistically_worse = p_val is not None and p_val < chance_level
        material_drop = delta <= -0.05
        lost_pass_bar = baseline_met_bar and not candidate_met_bar
        if statistically_worse or material_drop or lost_pass_bar:
            reasons.append(
                f"Held-out pass rate dropped from {baseline_pass_rate:.1%} to {held_out_pass_rate:.1%} "
                f"(delta {delta:+.1%}" + (f", p={p_val:.4g}" if p_val is not None else "") + ")."
            )
            if lost_pass_bar and pass_bar is not None:
                reasons.append(f"Candidate fell below the agreed pass bar ({pass_bar:.1%}).")
            return "regression_detected", reasons

        reasons.append(
            f"Held-out pass rate ({held_out_pass_rate:.1%} vs {baseline_pass_rate:.1%}) is slightly lower within sampling noise."
        )
        return "keep_baseline", reasons

    if extra_pass_rate is not None and extra_pass_rate < 1.0 - eps and delta <= eps:
        reasons.append(
            f"Held-out score held steady ({held_out_pass_rate:.1%}), but extra cases only passed {extra_pass_rate:.1%}."
        )
        return "keep_baseline", reasons

    if delta > eps:
        reasons.append(
            f"Candidate improved held-out pass rate from {baseline_pass_rate:.1%} to {held_out_pass_rate:.1%} ({delta:+.1%})."
        )
        if extra_pass_rate is not None:
            reasons.append(f"Extra regression cases passed at {extra_pass_rate:.1%}.")
        return "adopt", reasons

    if extra_pass_rate is not None and extra_pass_rate >= 1.0 - eps:
        reasons.append(
            f"Candidate preserved held-out pass rate ({held_out_pass_rate:.1%}) and passed 100.0% of extra regression cases."
        )
        return "adopt", reasons

    if candidate_model != baseline_model:
        reasons.append(
            f"Candidate model {candidate_model} matched baseline {baseline_model} on held-out cases ({held_out_pass_rate:.1%})."
        )
        return "adopt", reasons

    if skill_overridden:
        reasons.append(
            f"Updated Skill matched baseline held-out pass rate ({held_out_pass_rate:.1%}) with no measurable gain."
        )
    else:
        reasons.append(
            f"Baseline reproduction matched recorded held-out pass rate ({held_out_pass_rate:.1%})."
        )
    return "keep_baseline", reasons


async def evaluate_requalification(
    spec: dict[str, Any],
    *,
    model: str,
    ollama: str,
    weights: str,
    skill_dir: Path | None,
    skill_sha256: str | None,
    skill_overridden: bool,
    extra_cases_dir: Path | None = None,
    extra_case_ids: list[str] | None = None,
    require_extra_pass: bool = False,
    repeats_override: int | None = None,
    concurrency: int = 4,
) -> dict[str, Any]:
    """Runs `measure.ask_many` on held-out cases and optional `--extra-cases` and builds the receipt."""
    repeats = int(repeats_override) if repeats_override is not None else int(spec["repeats"])
    samp_cfg = spec["sampling"]
    sampling = vf.SamplingConfig(
        temperature=samp_cfg["temperature"],
        top_p=samp_cfg["top_p"],
        max_tokens=samp_cfg["max_tokens"],
    )
    scorer_name = spec["scorer"]
    proper_rule = scorer_name if scorer_name in proper_scoring.PROPER_SCORERS else "exact"
    scorer_arg = "everystate-conform" if scorer_name == "everystate-conform" else proper_rule
    rubric = spec["judge_rubric"] if scorer_name == "local_judge" else None

    taskset = measure.task_set(spec["taskset_path"], spec["taskset_kind"])
    held_records = await measure.ask_many(
        taskset=taskset,
        cases=spec["cases"],
        repeats=repeats,
        skill=skill_dir,
        ollama=ollama,
        model=model,
        digest=weights,
        sampling=sampling,
        concurrency=concurrency,
        timeout_seconds=samp_cfg["time_limit_seconds"],
        tries=TRIES,
        judge_rubric=rubric,
        scorer=scorer_arg,
    )

    held_by_case: dict[str, list[dict[str, Any]]] = {cid: [] for cid in spec["cases"]}
    for rec in held_records:
        held_by_case[rec["case"]].append(rec)

    cand_solved = sum(int(bool(r["solved"])) for r in held_records)
    cand_attempts = len(spec["cases"]) * repeats
    cand_pass_rate = cand_solved / cand_attempts if cand_attempts > 0 else 0.0

    base_solved = int(spec["baseline_solved"])
    base_attempts = int(spec["baseline_attempts"])
    base_pass_rate = base_solved / base_attempts if base_attempts > 0 else 0.0

    base_per_case: dict[str, tuple[int, int]] = spec["baseline_per_case"]
    cand_strata = {cid: (sum(int(bool(r["solved"])) for r in held_by_case[cid]), repeats) for cid in spec["cases"]}
    p_val: float | None = None
    if base_per_case and set(base_per_case) == set(cand_strata):
        p_val = proper_scoring.cmh_p_value(base_per_case, cand_strata)

    regressed_cases: list[str] = []
    improved_cases: list[str] = []
    per_case_rows: list[dict[str, Any]] = []
    for cid in spec["cases"]:
        c_s, c_n = cand_strata[cid]
        c_rate = c_s / c_n if c_n > 0 else 0.0
        b_pair = base_per_case.get(cid)
        b_rate = (b_pair[0] / b_pair[1]) if (b_pair and b_pair[1] > 0) else None
        if b_rate is not None:
            if c_rate < b_rate - 1e-9:
                regressed_cases.append(cid)
            elif c_rate > b_rate + 1e-9:
                improved_cases.append(cid)
        per_case_rows.append(
            {
                "id": cid,
                "candidate_solved": c_s,
                "candidate_attempts": c_n,
                "baseline_solved": b_pair[0] if b_pair else None,
                "baseline_attempts": b_pair[1] if b_pair else None,
            }
        )

    extra_block: dict[str, Any] | None = None
    extra_pass_rate: float | None = None
    if extra_cases_dir is not None and extra_case_ids:
        extra_taskset = measure.task_set(extra_cases_dir, "tasks")
        extra_records = await measure.ask_many(
            taskset=extra_taskset,
            cases=extra_case_ids,
            repeats=repeats,
            skill=skill_dir,
            ollama=ollama,
            model=model,
            digest=weights,
            sampling=sampling,
            concurrency=concurrency,
            timeout_seconds=samp_cfg["time_limit_seconds"],
            tries=TRIES,
            judge_rubric=rubric,
            scorer=scorer_arg,
        )
        extra_by_case: dict[str, list[dict[str, Any]]] = {cid: [] for cid in extra_case_ids}
        for rec in extra_records:
            extra_by_case[rec["case"]].append(rec)
        ex_solved = sum(int(bool(r["solved"])) for r in extra_records)
        ex_attempts = len(extra_case_ids) * repeats
        extra_pass_rate = ex_solved / ex_attempts if ex_attempts > 0 else 0.0
        failed_extra = [
            cid
            for cid in extra_case_ids
            if sum(int(bool(r["solved"])) for r in extra_by_case[cid]) < repeats
        ]
        extra_block = {
            "cases": len(extra_case_ids),
            "solved": ex_solved,
            "attempts": ex_attempts,
            "pass_rate": round(extra_pass_rate, 6),
            "require_all_pass": bool(require_extra_pass),
            "all_passed": ex_solved == ex_attempts,
            "failed_cases": failed_extra,
            "per_case": [
                {
                    "id": cid,
                    "solved": sum(int(bool(r["solved"])) for r in extra_by_case[cid]),
                    "attempts": repeats,
                }
                for cid in extra_case_ids
            ],
        }

    pass_bar = spec["pass_bar"]
    recommendation, reasons = decide_recommendation(
        held_out_pass_rate=cand_pass_rate,
        baseline_pass_rate=base_pass_rate,
        p_val=p_val,
        chance_level=spec["chance_level"],
        pass_bar=pass_bar,
        candidate_model=model,
        baseline_model=spec["baseline_model"],
        skill_overridden=skill_overridden,
        extra_pass_rate=extra_pass_rate,
        require_extra_pass=require_extra_pass,
    )

    summary_line = f"Recommendation: {recommendation}. " + " ".join(reasons)
    return {
        "schema": "techtree-requalify/1",
        "package_schema": spec["package_schema"],
        "kind": spec["kind"],
        "model": model,
        "baseline_model": spec["baseline_model"],
        "weights": weights,
        "skill_sha256": skill_sha256,
        "repeats": repeats,
        "scorer": scorer_name,
        "held_out": {
            "cases": len(spec["cases"]),
            "solved": cand_solved,
            "attempts": cand_attempts,
            "pass_rate": round(cand_pass_rate, 6),
            "baseline_solved": base_solved,
            "baseline_attempts": base_attempts,
            "baseline_pass_rate": round(base_pass_rate, 6),
            "delta_pass_rate": round(cand_pass_rate - base_pass_rate, 6),
            "p_value": p_val,
            "pass_bar": pass_bar,
            "pass_bar_met": (cand_pass_rate >= pass_bar - 1e-9) if pass_bar is not None else None,
            "regressed_cases": regressed_cases,
            "improved_cases": improved_cases,
            "per_case": per_case_rows,
        },
        "extra_cases": extra_block,
        "recommendation": recommendation,
        "reasons": reasons,
        "summary": summary_line,
    }


def render_human_summary(receipt: dict[str, Any], out_path: Path) -> None:
    held = receipt["held_out"]
    table = Table(title="Requalification Summary", title_justify="left")
    table.add_column("Split")
    table.add_column("Baseline", justify="right")
    table.add_column("Candidate", justify="right", style="bold")
    table.add_column("Delta", justify="right")

    table.add_row(
        f"Held-out ({held['cases']} cases)",
        f"{held['baseline_solved']}/{held['baseline_attempts']} ({held['baseline_pass_rate']:.1%})",
        f"{held['solved']}/{held['attempts']} ({held['pass_rate']:.1%})",
        f"{held['delta_pass_rate']:+.1%}",
    )
    if (extra := receipt.get("extra_cases")) is not None:
        gate_note = "required 100%" if extra["require_all_pass"] else "advisory"
        table.add_row(
            f"Extra cases ({extra['cases']} cases)",
            gate_note,
            f"{extra['solved']}/{extra['attempts']} ({extra['pass_rate']:.1%})",
            "PASS" if extra["all_passed"] else f"{len(extra['failed_cases'])} failed",
        )
    console.print(table)

    colour = {
        "adopt": "green",
        "keep_baseline": "yellow",
        "regression_detected": "red",
    }[receipt["recommendation"]]
    reasons_text = "\n".join(f"- {escape(r)}" for r in receipt["reasons"])
    console.print(
        Panel(
            f"Recommendation: [bold {colour}]{escape(receipt['recommendation'])}[/]\n"
            f"Candidate model: {escape(receipt['model'])} ({escape(receipt['weights'])})\n\n"
            f"{reasons_text}\n\n"
            f"Wrote receipt to {escape(str(out_path))}.",
            title="Requalification Verdict",
            border_style=colour,
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--test",
        type=Path,
        help="path to rerun/test.json or manifest.json (auto-detected when omitted)",
    )
    parser.add_argument(
        "--model",
        help="candidate Ollama or OpenAI-compatible model (defaults to package model)",
    )
    parser.add_argument(
        "--skill",
        type=Path,
        help="optional path to an updated SKILL.md file (or directory containing SKILL.md)",
    )
    parser.add_argument(
        "--extra-cases",
        type=Path,
        help="optional directory of new production failure *.json cases",
    )
    parser.add_argument(
        "--require-extra-pass",
        action="store_true",
        help="require 100%% pass rate on --extra-cases (otherwise flags regression_detected)",
    )
    parser.add_argument(
        "--ollama",
        default=DEFAULT_OLLAMA,
        help=f"Ollama or OpenAI-compatible base URL (default {DEFAULT_OLLAMA})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(DEFAULT_OUT),
        help=f"output JSON receipt path (default {DEFAULT_OUT})",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        help="override repeats per case (defaults to package repeats)",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="concurrent attempts (default 4)",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="exit with status 3 when recommendation is regression_detected",
    )
    args = parser.parse_args(argv)

    os.environ.setdefault("OLLAMA_API_KEY", os.environ.get("OPENAI_API_KEY") or "ollama")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

    try:
        spec_path = resolve_spec_path(args.test)
        spec = load_package_spec(spec_path)
        candidate_model = args.model or spec["baseline_model"]
        if not candidate_model:
            raise measure.Missing("No model specified and none recorded in package specification")
        if args.repeats is not None and args.repeats <= 0:
            raise measure.Missing("--repeats must be a positive integer")

        extra_dir = args.extra_cases.resolve() if args.extra_cases is not None else None
        extra_ids = load_extra_cases(extra_dir) if extra_dir is not None else None

        with tempfile.TemporaryDirectory(prefix="techtree-requalify-") as tmp:
            skill_dir, skill_sha = stage_skill_dir(
                args.skill,
                spec["default_skill_dir"],
                Path(tmp),
                inference_prompt_mode=spec["inference_prompt_mode"],
            )
            endpoint, weights = resolve_endpoint_and_weights(args.ollama, candidate_model)
            receipt = asyncio.run(
                evaluate_requalification(
                    spec,
                    model=candidate_model,
                    ollama=endpoint,
                    weights=weights,
                    skill_dir=skill_dir,
                    skill_sha256=skill_sha,
                    skill_overridden=args.skill is not None,
                    extra_cases_dir=extra_dir,
                    extra_case_ids=extra_ids,
                    require_extra_pass=args.require_extra_pass,
                    repeats_override=args.repeats,
                    concurrency=args.concurrency,
                )
            )
    except measure.Missing as missing:
        console.print(Panel(escape(str(missing)), title="Cannot requalify", border_style="red"))
        return 2
    except RuntimeError as err:
        console.print(Panel(escape(str(err)), title="Requalification stopped", border_style="red"))
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    render_human_summary(receipt, args.out)
    if args.fail_on_regression and receipt["recommendation"] == "regression_detected":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())

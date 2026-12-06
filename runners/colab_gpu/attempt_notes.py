"""Write immutable evidence in the current factory step before and after an experiment."""

import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(".attempt-notes")
CATALOG = json.loads(Path(__file__).with_name("attempt_note_catalog.json").read_text())
VARIANT = re.compile(r"[a-z][a-z0-9_]{0,95}\Z")


def encoded(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(path, data):
    """A hard link publishes complete bytes once, including an interrupted/retried writer."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise ValueError("An immutable attempt receipt changed")
            sync_dir(path.parent)
        finally:
            os.unlink(tmp.name)


def snapshot(value):
    data = encoded(value)
    key = digest(data)
    folder = ROOT / "artifacts"
    folder.mkdir(mode=0o700, exist_ok=True)
    publish(folder / key, data)
    return key


def capsule(data):
    return encoded({"body": data.decode(), "sha256": digest(data)})


def input_manifest(spec, lane):
    part = {
        "skill": "tasks",
        "eval": "source",
        "environment": "source",
        "model": "rows",
        "forecasting": "working_dir",
    }[lane]
    path = Path(spec[part])
    paths = [path] if path.is_file() else sorted(path.rglob("*"))
    files = {}
    for item in paths:
        if (
            item.is_symlink()
            or not item.is_file()
            or item.name in (".env", ".envrc", ".env.local")
        ):
            continue
        with item.open("rb") as data:
            files[item.name if item == path else str(item.relative_to(path))] = (
                hashlib.file_digest(data, "sha256").hexdigest()
            )
    if not files:
        raise ValueError("No working inputs are available for this attempt")
    here = Path(__file__).parent
    tools = {
        "skill": [],
        "eval": ["managed_eval.py", "../eval_build/check.py"],
        "environment": [
            "managed_environment.py",
            "../environment_check/generate_tasks.py",
            "../environment_check/tasks.py",
            "../environment_check/soundness.py",
        ],
        "model": ["managed_model.py", "managed_model_remote.py", "train_prime_rl.py"],
        "forecasting": [
            "managed_forecasting.py",
            "../forecasting/intake_check.py",
            "../forecasting/license_gate.py",
            "../forecasting/evaluate.py",
        ],
    }[lane] + ["skills_loop.py", "search_approaches.py"]
    configuration = {
        key: spec[key]
        for key in (
            "model",
            "repeats",
            "success",
            "image",
            "n_origins",
            "step_size",
            "baseline_solved",
            "baseline_attempts",
            "learning_rate",
            "horizon",
            "season_length",
            "cutoff_ratio",
        )
        if key in spec
    }
    if lane == "model":
        configuration["source_weights"] = spec["source"]
    return {
        "files": files,
        "settings": configuration,
        "tools": {key: digest((here / key).read_bytes()) for key in sorted(tools)},
    }


def begin(spec, round_number, family, family_attempt, variant, incumbent, score_before):
    lane = spec.get("lane", "skill")
    definition = CATALOG[lane]
    if (
        not VARIANT.fullmatch(variant)
        or type(round_number) is not int
        or round_number < 1
    ):
        raise ValueError("Invalid planned attempt")
    if (
        type(family_attempt) is not int
        or family_attempt < 1
        or not (score_before is None or finite(score_before))
    ):
        raise ValueError("Invalid incumbent or family attempt")
    ticket = str(uuid4())
    root = ROOT
    root.mkdir(mode=0o700, exist_ok=True)
    folder = root / ticket
    folder.mkdir(mode=0o700)
    plan = {
        "schema": "factory-attempt-plan/1",
        "attempt_id": ticket,
        "job_id": str(UUID(spec["job_id"])),
        "order_id": str(UUID(spec["order_id"])),
        "lane": lane,
        "round": round_number,
        "family": family,
        "family_attempt": family_attempt,
        "variant": variant,
        "hypothesis": definition["families"][family],
        "test": definition["test"],
        "metric": definition["metric"],
        "test_inputs_sha256": snapshot(input_manifest(spec, lane)),
        "incumbent_sha256": snapshot(incumbent),
        "score_before": score_before,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    data = encoded(plan)
    publish(folder / "plan.json", capsule(data))
    sync_dir(root)
    return ticket


def safe_observations(lane, rows):
    fields = {
        "skill": {"case_id", "repeat", "score"},
        "eval": {"accepted_controls", "submitted_cases"},
        "environment": {"sound_tasks", "proposed_tasks"},
        "model": {"nll", "base_nll", "validation_cases", "training_cases"},
        "forecasting": {"crps", "wql", "mase", "coverage_80", "origins"},
    }[lane]
    optional = {"environment": {"repair_rounds", "autofa_clean"}}.get(lane, set())
    if not isinstance(rows, list):
        raise TypeError("Expected a list of working observations")
    for row in rows:
        if not isinstance(row, dict) or not fields.issubset(row) or not set(row).issubset(fields | optional):
            raise ValueError("Unexpected working observation fields")
        if lane == "skill":
            case_id = row["case_id"]
            if (
                not isinstance(case_id, str)
                or not 0 < len(case_id.encode()) <= 256
                or not case_id.isprintable()
            ):
                raise ValueError("Invalid working case ID")
            if (
                type(row["repeat"]) is not int
                or row["repeat"] < 1
                or type(row["score"]) is not int
                or row["score"] not in (0, 1)
            ):
                raise ValueError("Invalid exact-answer observation")
        elif lane == "environment":
            for key, value in row.items():
                if key == "autofa_clean":
                    if type(value) is not bool:
                        raise ValueError("Expected boolean autofa_clean working observation")
                elif not finite(value):
                    raise ValueError("Expected finite numeric working measurements")
        elif not all(finite(value) for value in row.values()):
            raise ValueError("Expected finite numeric working measurements")
    return rows


def complete(ticket, proposed, score, kept, item):
    folder = ROOT / str(UUID(ticket))
    saved = json.loads((folder / "plan.json").read_bytes())
    plan = saved["body"].encode()
    before = json.loads(plan)
    plan_sha = digest(plan)
    if saved["sha256"] != plan_sha:
        raise ValueError("The original attempt plan changed")
    status = item.get("status", "measured")
    if type(kept) is not bool or (status == "measured" and not finite(score)):
        raise ValueError("A measured attempt needs a finite observed score")
    if status == "invalid_proposal" and (
        score is not None
        or kept
        or item.get("reason") not in ("invalid_format", "invalid_task")
    ):
        raise ValueError("An invalid proposal cannot have a measured score or be kept")
    if status not in ("invalid_proposal", "measured"):
        raise ValueError("Unknown observed attempt status")
    if kept and before["score_before"] is not None and score <= before["score_before"]:
        raise ValueError("A retained attempt must improve the incumbent")
    if status == "invalid_proposal":
        reason = item["reason"]
    elif not kept:
        reason = "no_retained_improvement"
    elif before["score_before"] is None:
        reason = "first_measured_candidate"
    else:
        reason = "improved_incumbent"
    record = {
        "schema": "factory-attempt-result/1",
        "plan_sha256": plan_sha,
        "status": status,
        "proposed_sha256": snapshot(proposed),
        "score": score,
        "observations": safe_observations(before["lane"], item["observations"]),
        "decision": "keep" if kept else "discard",
        "reason": reason,
        "retained_score": score if kept else before["score_before"],
        "retained_sha256": snapshot(item.get("retained_candidate", proposed))
        if kept
        else before["incumbent_sha256"],
    }
    data = encoded(record)
    publish(folder / "result.json", capsule(data))
    sha = digest(data)
    return {"attempt_id": ticket, "plan_sha256": plan_sha, "result_sha256": sha}

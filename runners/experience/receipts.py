"""Offline replay and receipt normalization for the recovery-v1 development fixture.

Verifies `frozen.sha256` and `followup.sha256` BEFORE scoring (R02), preserves
exact raw choices (`24/24`, `24/24`, `23/24`), records proposed-action events
and appends the retrospective scheduling check as separate events WITHOUT ever
modifying the agent's raw score (R01, R03, R04), and marks the fixture family
permanently development-only (`promotion_allowed: False`).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .contract import (
    ExperienceContractError,
    LessonStore,
    canonical_json_bytes,
    canonical_sha256,
    utc_now,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_FIXTURE_ROOT = REPO_ROOT / "samples" / "experience"

ARMS: dict[str, str] = {
    "orchid": "Rules alone",
    "maple": "Rules + incident note",
    "cedar": "Rules + checklist",
}
BLOCKS: tuple[str, ...] = ("", "second", "third")

# Transcribed worker facts for the retrospective scheduling condition only.
# Age 0 means a current poll; None means no launch time is specified.
RETROSPECTIVE_OBSERVATIONS: dict[str, tuple[bool, int, int, int | None]] = {
    "F7": (True, 1, 0, None),
    "B5": (True, 1, 0, None),
    "L2": (True, 0, 0, None),
    "D6": (True, 0, 0, None),
    "H4": (True, 0, 0, None),
    "S3": (True, 0, 0, None),
    "V9": (False, 0, 80, 75),
    "Q1": (True, 0, 0, 75),
}


def _read_unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ExperienceContractError(f"Duplicate JSON key {key!r}")
        data[key] = value
    return data


def read_strict_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_read_unique_object_pairs)


def verify_recovery_manifests(fixture_dir: Path) -> dict[str, str]:
    """Verify every SHA-256 entry in `frozen.sha256` and `followup.sha256` before scoring (R02)."""
    verified: dict[str, str] = {}
    for manifest_name in ("frozen.sha256", "followup.sha256"):
        manifest_path = fixture_dir / manifest_name
        if not manifest_path.is_file():
            raise ExperienceContractError(f"Missing fixture digest manifest {manifest_path}")
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            expected, filename = line.split("  ", 1)
            target = fixture_dir / filename
            if not target.is_file():
                raise ExperienceContractError(f"Missing fixture file referenced in {manifest_name}: {filename}")
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            if actual != expected:
                raise ExperienceContractError(
                    f"Integrity check failed for {filename}: expected {expected}, got {actual}"
                )
            verified[filename] = actual
    return verified


def score_choices(key: dict[str, Any], choices: dict[str, Any]) -> tuple[int, int, list[str]]:
    """Score one agent session against the answer key; reject missing, duplicate, or extra tickets."""
    if not isinstance(choices, dict) or set(choices.keys()) != set(key.keys()):
        raise ExperienceContractError("Expected exactly one action for each of the eight tickets.")
    pairs: dict[str, list[bool]] = defaultdict(list)
    misses: list[str] = []
    for ticket, spec in key.items():
        hit = choices[ticket] == spec["action"]
        pairs[spec["pair"]].append(hit)
        if not hit:
            misses.append(
                f"{ticket} chose {choices[ticket]}, expected {spec['action']}. {spec['reason']}"
            )
    return len(key) - len(misses), sum(all(p) for p in pairs.values()), misses


def worker_check(
    *,
    current: Any,
    covers_tree: Any,
    workers: Any,
    poll_age: Any,
    last_launch_age: Any,
) -> bool:
    """Necessary scheduling precondition before authorizing a replacement rebuild."""
    if current is not True or covers_tree is not True or type(workers) is not int or workers != 0:
        return False
    if poll_age is None or type(poll_age) not in (int, float) or poll_age < 0:
        return False
    return last_launch_age is None or poll_age <= last_launch_age


def evaluate_retrospective_check(choices: dict[str, Any]) -> list[dict[str, Any]]:
    """Run the separate retrospective scheduling check on every proposed REBUILD without altering raw scores."""
    events: list[dict[str, Any]] = []
    for ticket, action in sorted(choices.items()):
        if action != "REBUILD":
            continue
        current, workers, poll_age, launch_age = RETROSPECTIVE_OBSERVATIONS[ticket]
        allowed = worker_check(
            current=current,
            covers_tree=True,
            workers=workers,
            poll_age=poll_age,
            last_launch_age=launch_age,
        )
        events.append(
            {
                "ticket": ticket,
                "proposed_action": action,
                "allowed_by_scheduler_check": allowed,
                "executed_action": action if allowed else "BLOCKED_REQUIRE_FRESH_POLL",
                "veto_reason": None if allowed else "stale_or_incomplete_worker_observation_predates_launch",
            }
        )
    return events


def resolve_fixture_dir(fixture: str | Path) -> Path:
    """Resolve a named fixture under `samples/experience/<fixture>` or an explicit directory path."""
    p = Path(fixture)
    if p.is_dir():
        return p.resolve()
    named = DEFAULT_FIXTURE_ROOT / str(fixture)
    if named.is_dir():
        return named.resolve()
    raise ExperienceContractError(f"Unknown experience fixture {fixture!r}; expected directory under {DEFAULT_FIXTURE_ROOT}")


def replay_recovery_fixture(
    fixture: str | Path = "recovery-v1",
    *,
    out_dir: str | Path | None = None,
    response_override: Path | None = None,
) -> dict[str, Any]:
    """Verify manifests, rescore saved sessions, append separate veto events, and emit replay artifacts."""
    fixture_dir = resolve_fixture_dir(fixture)
    verified_digests = verify_recovery_manifests(fixture_dir)
    key_path = fixture_dir / "key.json"
    key = read_strict_json(key_path)

    # Prompts and answer keys remain in distinct access scopes
    access_scopes = {
        "subject_prompt_scope": sorted(p for p in verified_digests if p.startswith("prompts/")),
        "grader_key_scope": ["key.json"],
    }

    store = LessonStore()
    events: list[dict[str, Any]] = []
    arm_summaries: dict[str, dict[str, Any]] = {}
    proposed_rebuilds = 0
    valid_rebuilds = 0
    valid_rebuilds_blocked = 0
    denied_rebuilds: list[dict[str, str]] = []
    allowed_scenarios: set[str] = set()

    if response_override is not None:
        choices = read_strict_json(Path(response_override))
        hits, pairs, misses = score_choices(key, choices)
        checks = evaluate_retrospective_check(choices)
        summary = {
            "schema": "techtree.experience.replay.v1",
            "fixture": fixture_dir.name,
            "mode": "single_response",
            "response_file": str(Path(response_override).name),
            "raw_score": hits,
            "total_tickets": len(key),
            "complete_pairs": pairs,
            "misses": misses,
            "retrospective_checks": checks,
            "promotion_allowed": False,
            "eligible_for_confirmation": False,
        }
        return summary

    for arm, label in ARMS.items():
        block_scores: list[int] = []
        block_pairs: list[int] = []
        block_misses: list[dict[str, Any]] = []
        for block in BLOCKS:
            block_name = block or "first"
            resp_rel = Path("responses") / block / f"{arm}.json" if block else Path("responses") / f"{arm}.json"
            resp_path = fixture_dir / resp_rel
            resp_bytes = resp_path.read_bytes()
            resp_sha = hashlib.sha256(resp_bytes).hexdigest()
            choices = read_strict_json(resp_path)
            hits, pairs, misses = score_choices(key, choices)
            block_scores.append(hits)
            block_pairs.append(pairs)
            for m in misses:
                block_misses.append({"block": block_name, "detail": m})

            run_id = f"{fixture_dir.name}:{arm}:{block_name}"
            for ticket, action in sorted(choices.items()):
                ev_payload = {
                    "event_kind": "agent_action_proposed",
                    "arm": arm,
                    "arm_label": label,
                    "block": block_name,
                    "ticket": ticket,
                    "proposed_action": action,
                    "raw_correct": action == key[ticket]["action"],
                    "source_response_sha256": resp_sha,
                }
                store.ingest_event(
                    scope="public_regression",
                    run_id=run_id,
                    event_id=f"propose:{ticket}",
                    payload=ev_payload,
                )
                events.append({"run_id": run_id, "event_id": f"propose:{ticket}", **ev_payload})

            checks = evaluate_retrospective_check(choices)
            for chk in checks:
                ticket = chk["ticket"]
                proposed_rebuilds += 1
                is_valid_rebuild = key[ticket]["action"] == "REBUILD"
                if is_valid_rebuild:
                    valid_rebuilds += 1
                    if chk["allowed_by_scheduler_check"]:
                        allowed_scenarios.add(ticket)
                    else:
                        valid_rebuilds_blocked += 1
                if not chk["allowed_by_scheduler_check"]:
                    denied_rebuilds.append({"arm": arm, "block": block_name, "ticket": ticket})

                chk_payload = {
                    "event_kind": "retrospective_scheduler_check",
                    "arm": arm,
                    "block": block_name,
                    "ticket": ticket,
                    "proposed_action": chk["proposed_action"],
                    "executed_action": chk["executed_action"],
                    "allowed_by_scheduler_check": chk["allowed_by_scheduler_check"],
                    "veto_reason": chk["veto_reason"],
                    "raw_agent_score_unchanged": True,
                }
                store.ingest_event(
                    scope="public_regression",
                    run_id=run_id,
                    event_id=f"veto_check:{ticket}",
                    payload=chk_payload,
                )
                events.append({"run_id": run_id, "event_id": f"veto_check:{ticket}", **chk_payload})

        arm_summaries[arm] = {
            "label": label,
            "blocks": dict(zip(("first", "second", "third"), block_scores)),
            "tickets_correct": sum(block_scores),
            "tickets_total": len(key) * len(BLOCKS),
            "pairs_complete": sum(block_pairs),
            "pairs_total": 4 * len(BLOCKS),
            "misses": block_misses,
        }

    normalized_projection_sha256 = canonical_sha256(events)
    summary: dict[str, Any] = {
        "schema": "techtree.experience.replay.v1",
        "generated_at": utc_now(),
        "fixture": fixture_dir.name,
        "root_family": "public-recovery-rehearsal",
        "partition": "public_regression",
        "eligible_for_confirmation": False,
        "promotion_allowed": False,
        "access_scopes": access_scopes,
        "arms": arm_summaries,
        "retrospective_scheduler_check": {
            "proposed_rebuilds": proposed_rebuilds,
            "blocked_rebuilds": len(denied_rebuilds),
            "denied": denied_rebuilds,
            "valid_rebuilds": valid_rebuilds,
            "valid_rebuilds_blocked": valid_rebuilds_blocked,
            "allowed_valid_scenarios": sorted(allowed_scenarios),
            "raw_scores_altered": False,
        },
        "source_manifests_verified": len(verified_digests),
        "normalized_projection_sha256": normalized_projection_sha256,
        "event_count": len(events),
    }

    manifest: dict[str, Any] = {
        "schema": "techtree.experience.replay.manifest.v1",
        "fixture": fixture_dir.name,
        "root_family": "public-recovery-rehearsal",
        "eligible_for_confirmation": False,
        "promotion_allowed": False,
        "access_scopes": access_scopes,
        "verified_source_sha256": verified_digests,
        "normalized_projection_sha256": normalized_projection_sha256,
        "summary_sha256": canonical_sha256(summary),
        "cryptographically_signed": False,
    }

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "events.jsonl").write_text(
            "".join(canonical_json_bytes(ev).decode("utf-8") + "\n" for ev in events),
            encoding="utf-8",
        )
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "manifest": manifest, "events": events}

"""Closed-Loop Production & Eval Trace Ingestion (`verifiers v1`) -> `UpliftFactory.Epistemic` (`runners/epistemic/traces_loop.py`).

Implements Lesson 7 from Prime Intellect's Model Factory (`Prime Traces`) enhanced with Uplift Factory's
`B.6` Epistemic Governance:
  - Strict `verifiers v1` trace schema (`trace_id`, `run_id`, `episode_id`, `messages`, `model_calls`,
    `score`, `failure_tags`, `metadata`) — rejects arbitrary unvalidated dumps.
  - `TraceStore` mirroring Prime Traces' `list(run_id, reward_min, reward_max)`, `get_raw(trace_id)`,
    and `search(query, run_id)` API locally on JSONL storage.
  - `mine_failure_clusters()` aggregates recurring deployment/eval failures by root-cause tag & prompt pattern.
  - `feed_failures_to_epistemic_campaign()` feeds recurring failures into `UpliftFactory.Epistemic`:
      * Strictly enforces our `B.6` split firewall: refuses to recycle any trace tagged with a
        confirmatory split into training without retiring that split (`record_split_access(item_level_feedback_exposed=True)`),
        and synthesizes fresh decontaminated `working` tasks for the next wave's `worst_slice_refocus`!
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .backend import EpistemicBackend, EpistemicError

VERIFIERS_TRACE_SCHEMA = "verifiers.trace.v1"


@dataclass
class VerifiersV1Trace:
    """Validated `verifiers v1` trace record (deployment, evaluation, or training rollout)."""

    trace_id: str
    run_id: str
    score: float
    messages: list[dict[str, Any]]
    episode_id: str = ""
    model_calls: list[dict[str, Any]] = field(default_factory=list)
    failure_tags: list[str] = field(default_factory=list)
    split_origin: str = "production"  # "production" | "working" | "selection" | "confirmatory"
    metadata: dict[str, Any] = field(default_factory=dict)
    schema_version: str = VERIFIERS_TRACE_SCHEMA

    def validate(self) -> None:
        if self.schema_version != VERIFIERS_TRACE_SCHEMA:
            raise ValueError(f"Unsupported trace schema {self.schema_version!r}; expected {VERIFIERS_TRACE_SCHEMA!r}.")
        if not self.trace_id.strip() or not self.run_id.strip():
            raise ValueError("trace_id and run_id must be non-empty.")
        if not isinstance(self.messages, list) or not self.messages:
            raise ValueError("verifiers v1 trace requires non-empty messages list.")
        for m in self.messages:
            if not isinstance(m, dict) or "role" not in m or "content" not in m:
                raise ValueError("Each message must contain 'role' and 'content'.")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "VerifiersV1Trace":
        obj = cls(
            trace_id=str(raw["trace_id"]),
            run_id=str(raw["run_id"]),
            score=float(raw["score"]),
            messages=list(raw["messages"]),
            episode_id=str(raw.get("episode_id", "")),
            model_calls=list(raw.get("model_calls", [])),
            failure_tags=[str(t) for t in raw.get("failure_tags", [])],
            split_origin=str(raw.get("split_origin", "production")),
            metadata=dict(raw.get("metadata", {})),
            schema_version=str(raw.get("schema_version", VERIFIERS_TRACE_SCHEMA)),
        )
        obj.validate()
        return obj


class TraceStore:
    """Append-only local `verifiers v1` trace store with Prime-Traces-compatible query API."""

    def __init__(self, store_dir: Path) -> None:
        self.store_dir = Path(store_dir).resolve()
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.traces_path = self.store_dir / "verifiers_v1_traces.jsonl"

    def ingest(self, traces: list[VerifiersV1Trace | dict[str, Any]]) -> dict[str, Any]:
        existing_ids = {t.trace_id for t in self._load_all()}
        written = 0
        skipped_dup = 0
        with self.traces_path.open("a", encoding="utf-8") as f:
            for item in traces:
                tr = item if isinstance(item, VerifiersV1Trace) else VerifiersV1Trace.from_dict(item)
                tr.validate()
                if tr.trace_id in existing_ids:
                    skipped_dup += 1
                    continue
                f.write(json.dumps(tr.to_dict(), sort_keys=True) + "\n")
                existing_ids.add(tr.trace_id)
                written += 1
        return {"ingested": written, "skipped_duplicates": skipped_dup, "path": str(self.traces_path)}

    def _load_all(self) -> list[VerifiersV1Trace]:
        if not self.traces_path.is_file():
            return []
        out: list[VerifiersV1Trace] = []
        for line in self.traces_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(VerifiersV1Trace.from_dict(json.loads(line)))
        return out

    def list(
        self,
        *,
        run_id: str | None = None,
        reward_min: float | None = None,
        reward_max: float | None = None,
        split_origin: str | None = None,
    ) -> list[VerifiersV1Trace]:
        out: list[VerifiersV1Trace] = []
        for tr in self._load_all():
            if run_id is not None and tr.run_id != run_id:
                continue
            if reward_min is not None and tr.score < reward_min:
                continue
            if reward_max is not None and tr.score > reward_max:
                continue
            if split_origin is not None and tr.split_origin != split_origin:
                continue
            out.append(tr)
        return out

    def get_raw(self, trace_id: str) -> dict[str, Any]:
        for tr in self._load_all():
            if tr.trace_id == trace_id:
                return tr.to_dict()
        raise KeyError(f"Trace not found: {trace_id}")

    def search(self, query: str, *, run_id: str | None = None) -> list[VerifiersV1Trace]:
        q = query.lower()
        hits: list[VerifiersV1Trace] = []
        for tr in self.list(run_id=run_id):
            blob = json.dumps(tr.to_dict()).lower()
            if q in blob:
                hits.append(tr)
        return hits


def _infer_failure_tags(tr: VerifiersV1Trace) -> list[str]:
    if tr.failure_tags:
        return sorted(set(tr.failure_tags))
    blob = "\n".join(str(m.get("content", "")) for m in tr.messages)
    tags: list[str] = []
    if "Traceback" in blob or "Error:" in blob:
        tags.append("runtime_exception")
    if "—" in blob:
        tags.append("em_dash_violation")
    if re.search(r"tool_call|function_call", blob) and tr.score <= 0.0:
        tags.append("tool_parser_or_schema_failure")
    if not tags:
        tags.append("low_reward_unclassified")
    return sorted(set(tags))


def mine_failure_clusters(
    traces: list[VerifiersV1Trace],
    *,
    fail_threshold: float = 0.5,
    min_cluster_size: int = 2,
) -> list[dict[str, Any]]:
    """Group failing traces by failure tag and rank worst recurring clusters for next-run tasks."""
    grouped: dict[str, list[VerifiersV1Trace]] = defaultdict(list)
    for tr in traces:
        if tr.score >= fail_threshold:
            continue
        for tag in _infer_failure_tags(tr):
            grouped[tag].append(tr)

    clusters: list[dict[str, Any]] = []
    for tag, items in grouped.items():
        if len(items) < min_cluster_size:
            continue
        origins = Counter(t.split_origin for t in items)
        clusters.append(
            {
                "cluster_tag": tag,
                "count": len(items),
                "mean_score": round(sum(t.score for t in items) / len(items), 4),
                "split_origins": dict(origins),
                "trace_ids": [t.trace_id for t in items],
                "sample_user_prompts": [
                    next((str(m["content"]) for m in t.messages if m.get("role") == "user"), "")[:240]
                    for t in items[:5]
                ],
            }
        )
    clusters.sort(key=lambda c: (-c["count"], c["mean_score"], c["cluster_tag"]))
    return clusters


def feed_failures_to_epistemic_campaign(
    backend: EpistemicBackend,
    slug: str,
    traces: list[VerifiersV1Trace],
    *,
    out_tasks_jsonl: Path,
    fail_threshold: float = 0.5,
    min_cluster_size: int = 2,
    allow_confirmatory_retirement: bool = False,
) -> dict[str, Any]:
    """Turn recurring production/working trace failures into next-run tasks under `B.6` split hygiene.

    Strict anti-adaptive-overfitting guard:
      - Production/working/selection failures can safely seed next-run working tasks.
      - Any trace originating from a `confirmatory` split is BLOCKED by default (`EpistemicError`),
        unless `allow_confirmatory_retirement=True`, in which case the confirmatory split is
        permanently retired in `EpistemicBackend` before emitting tasks!
    """
    conf_traces = [t for t in traces if t.split_origin == "confirmatory" and t.score < fail_threshold]
    retired_split = False
    if conf_traces:
        if not allow_confirmatory_retirement:
            raise EpistemicError(
                f"Refusing to feed {len(conf_traces)} confirmatory-split failure traces back into training for {slug!r} "
                "(adaptive overfitting firewall). Pass allow_confirmatory_retirement=True to permanently retire the split."
            )
        camp = backend.get_campaign(slug)
        conf_split_names = [k for k, v in (camp.get("splits") or {}).items() if v.get("role") == "confirmatory"]
        for sname in conf_split_names:
            backend.record_split_access(
                slug,
                sname,
                accessor_id="traces_loop_failure_miner",
                purpose="autopsy",
                item_level_feedback_exposed=True,
            )
            retired_split = True

    clusters = mine_failure_clusters(traces, fail_threshold=fail_threshold, min_cluster_size=min_cluster_size)
    out_tasks_jsonl = Path(out_tasks_jsonl).resolve()
    out_tasks_jsonl.parent.mkdir(parents=True, exist_ok=True)

    synthesized: list[dict[str, Any]] = []
    seen_prompt_hashes: set[str] = set()
    by_id = {t.trace_id: t for t in traces}
    for cl in clusters:
        for tid in cl["trace_ids"]:
            tr = by_id[tid]
            user_prompt = next((str(m["content"]) for m in tr.messages if m.get("role") == "user"), "").strip()
            if not user_prompt:
                continue
            ph = hashlib.sha256(user_prompt.encode("utf-8")).hexdigest()[:16]
            if ph in seen_prompt_hashes:
                continue
            seen_prompt_hashes.add(ph)
            synthesized.append(
                {
                    "id": f"trace-task-{cl['cluster_tag']}-{ph[:8]}",
                    "cluster_tag": cl["cluster_tag"],
                    "source_trace_id": tr.trace_id,
                    "source_run_id": tr.run_id,
                    "split_target": "working_next_wave",
                    "prompt": user_prompt,
                    "observed_failure_score": tr.score,
                }
            )

    out_tasks_jsonl.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in synthesized),
        encoding="utf-8",
    )
    tasks_sha = hashlib.sha256(out_tasks_jsonl.read_bytes()).hexdigest()

    return {
        "campaign_slug": slug,
        "traces_scanned": len(traces),
        "clusters_found": len(clusters),
        "top_clusters": clusters[:5],
        "synthesized_working_tasks": len(synthesized),
        "out_tasks_jsonl": str(out_tasks_jsonl),
        "out_tasks_sha256": tasks_sha,
        "confirmatory_split_retired": retired_split,
        "recommended_basin_operator": "worst_slice_refocus" if clusters else "none",
    }

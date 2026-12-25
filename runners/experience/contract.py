"""Digest-bound contracts, root-family split isolation, and revocable lesson store.

Implements the five study record contracts (`Observation`, `Lesson`, `Release`,
`Study`, `Attempt`), canonical JSON digesting across Python and Elixir,
root-family grouping before split assignment (with exact, normalized, and
6-gram leakage checks), idempotent event ingestion (identical bytes allowed,
conflicting payloads rejected), tenant isolation, and lesson revocation that
invalidates retrieval indexes and flags dependent releases.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LESSON_SCHEMA = "techtree.experience.lesson.v1-draft"
DESIGN_SCHEMA = "techtree.experience.design.v1-draft"
OBSERVATION_SCHEMA = "techtree.experience.observation.v1"
RELEASE_SCHEMA = "techtree.experience.release.v1"
STUDY_SCHEMA = "techtree.experience.study.v1"
ATTEMPT_SCHEMA = "techtree.experience.attempt.v1"

VALID_LESSON_STATUSES = frozenset({"proposed", "corroborated", "superseded", "revoked"})
VALID_PARTITIONS = frozenset({"working", "authorized_production", "public_regression"})
VALID_FAILURE_CLASSES = frozenset(
    {"bound", "empirical_loss", "inconclusive", "infrastructure", "evaluator", "judgment", "invariant"}
)
VALID_ROUTES = frozenset({"skill", "environment", "runtime", "grader", "regression", "defer"})

_SHA256_HEX_RE = re.compile(r"^[a-f0-9]{64}$")
_FORBIDDEN_INTERNAL_KEY_RE = re.compile(
    r"(?:\Acolab\Z|_cents\Z|\Amax_cents_per_hour\Z|\Acompute_units|_cu\Z|"
    r"\Ausage_rate_per_hr\Z|\Amax_cu\Z|\Abudget_tripped\Z|\Acost\Z|_cost\Z|"
    r"\Acost_(?!per_1k_usd)|cogs|\Amargin\Z|_margin\Z|\Amargin_(?:usd|cents|pct)\Z)",
    re.IGNORECASE,
)

_ALLOWED_DESIGN_KEYS = frozenset(
    {
        "schema",
        "study_id",
        "mode",
        "axis",
        "epistemic_track",
        "release_permission",
        "family_count",
        "variants",
        "repeats",
        "order_seed",
        "arms",
        "metrics",
        "trial_caps",
        "contrasts",
        "axis_overrides",
        "slice_contrasts",
    }
)

_ALLOWED_LESSON_KEYS = frozenset(
    {
        "schema",
        "id",
        "revision",
        "status",
        "source",
        "observed",
        "hypothesis",
        "failure_class",
        "route",
        "applicability",
        "counterexample",
        "reopen_when",
        "proposed_change",
        "prohibited_inferences",
        "approval",
    }
)

_ALLOWED_LESSON_SOURCE_KEYS = frozenset(
    {
        "run",
        "event_id",
        "root_family",
        "partition",
        "scope",
        "artifact_sha256",
        "context_sha256",
    }
)


class ExperienceContractError(ValueError):
    """Raised whenever an experience-study invariant or publication boundary fails."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def canonical_json_bytes(obj: Any) -> bytes:
    """Canonical UTF-8 JSON serialization matching Elixir sorted-key encoding.

    Uses `ensure_ascii=False` so Unicode codepoints serialize identically to
    `Jason.encode!/1`, with sorted keys and compact `(",", ":")` separators.
    """
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """Return lowercase 64-char hex SHA-256 of canonical JSON bytes."""
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def assert_customer_safe_dict(payload: Any, path: str = "$") -> None:
    """Reject nested internal spend/CU/COGS keys before publication."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            ks = str(k)
            if _FORBIDDEN_INTERNAL_KEY_RE.search(ks):
                raise ExperienceContractError(f"Internal spend/CU key {ks!r} forbidden at {path}.{ks}")
            assert_customer_safe_dict(v, f"{path}.{ks}")
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            assert_customer_safe_dict(item, f"{path}[{idx}]")


def _normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text or "").lower()
    tokens = re.findall(r"[a-z0-9_]+", norm)
    return " ".join(tokens)


def _char_ngrams(text: str, n: int = 6) -> set[str]:
    tokens = _normalize_text(text).split()
    if len(tokens) < n:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def _word_shingles(text: str, n: int = 3) -> set[str]:
    tokens = _normalize_text(text).split()
    if len(tokens) < n:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _require_non_empty_str(val: Any, name: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise ExperienceContractError(f"{name} must be a non-empty string")
    return val.strip()


def _require_unique_str_list(val: Any, name: str) -> list[str]:
    if not isinstance(val, list) or not val:
        raise ExperienceContractError(f"{name} must be a non-empty list of strings")
    cleaned = [_require_non_empty_str(x, f"{name}[]") for x in val]
    if len(set(cleaned)) != len(cleaned):
        raise ExperienceContractError(f"{name} must contain unique items")
    return cleaned


def validate_lesson_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Strictly validate a `techtree.experience.lesson.v1-draft` document.

    Rejects unrecognized keys (`additionalProperties: false`), invalid digests,
    or any `approval` value other than `"none"` (intake confers no release rights).
    """
    if not isinstance(raw, dict):
        raise ExperienceContractError("Lesson payload must be a JSON object")
    extra = set(raw.keys()) - _ALLOWED_LESSON_KEYS
    missing = _ALLOWED_LESSON_KEYS - set(raw.keys())
    if extra:
        raise ExperienceContractError(f"Unrecognized fields in lesson payload: {sorted(extra)}")
    if missing:
        raise ExperienceContractError(f"Missing required fields in lesson payload: {sorted(missing)}")
    if raw["schema"] != LESSON_SCHEMA:
        raise ExperienceContractError(f"Unsupported lesson schema {raw['schema']!r}")
    _require_non_empty_str(raw["id"], "id")
    if type(raw["revision"]) is not int or raw["revision"] < 1:
        raise ExperienceContractError("revision must be an integer >= 1")
    if raw["status"] not in VALID_LESSON_STATUSES:
        raise ExperienceContractError(f"Invalid lesson status {raw['status']!r}")
    if raw["failure_class"] not in VALID_FAILURE_CLASSES:
        raise ExperienceContractError(f"Invalid failure_class {raw['failure_class']!r}")
    if raw["route"] not in VALID_ROUTES:
        raise ExperienceContractError(f"Invalid route {raw['route']!r}")
    if raw["approval"] != "none":
        raise ExperienceContractError("Lesson intake approval must be 'none'; schema confers no release rights")

    src = raw["source"]
    if not isinstance(src, dict):
        raise ExperienceContractError("source must be a JSON object")
    src_extra = set(src.keys()) - _ALLOWED_LESSON_SOURCE_KEYS
    src_missing = _ALLOWED_LESSON_SOURCE_KEYS - set(src.keys())
    if src_extra:
        raise ExperienceContractError(f"Unrecognized fields in lesson.source: {sorted(src_extra)}")
    if src_missing:
        raise ExperienceContractError(f"Missing required fields in lesson.source: {sorted(src_missing)}")
    for field_name in ("run", "event_id", "root_family", "scope"):
        _require_non_empty_str(src[field_name], f"source.{field_name}")
    if src["partition"] not in VALID_PARTITIONS:
        raise ExperienceContractError(f"Invalid source.partition {src['partition']!r}")
    for digest_field in ("artifact_sha256", "context_sha256"):
        if not isinstance(src[digest_field], str) or not _SHA256_HEX_RE.match(src[digest_field]):
            raise ExperienceContractError(f"source.{digest_field} must be a 64-char lowercase hex SHA-256")

    for text_field in ("observed", "hypothesis", "counterexample", "proposed_change"):
        _require_non_empty_str(raw[text_field], text_field)
    for list_field in ("applicability", "reopen_when", "prohibited_inferences"):
        _require_unique_str_list(raw[list_field], list_field)

    assert_customer_safe_dict(raw, "lesson")
    return dict(raw)


def load_study_design(
    path: Path,
    *,
    require_promotable: bool = False,
) -> dict[str, Any]:
    """Load and validate a study design manifest, rejecting unknown fields and non-promotable promotion requests."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ExperienceContractError("Study design must be a JSON object")
    extra = set(raw.keys()) - _ALLOWED_DESIGN_KEYS
    if extra:
        raise ExperienceContractError(f"Unrecognized fields in study design: {sorted(extra)}")
    if raw.get("schema") != DESIGN_SCHEMA:
        raise ExperienceContractError(f"Unsupported study design schema {raw.get('schema')!r}")
    _require_non_empty_str(raw.get("study_id"), "study_id")
    mode = _require_non_empty_str(raw.get("mode"), "mode")
    if mode not in {"development_only", "confirmatory"}:
        raise ExperienceContractError(f"Invalid study mode {mode!r}")
    release_permission = raw.get("release_permission")
    if type(release_permission) is not bool:
        raise ExperienceContractError("release_permission must be a boolean")
    if require_promotable and (mode == "development_only" or not release_permission):
        raise ExperienceContractError(
            f"Refused final/promotion run for non-promotable design (study_id={raw['study_id']!r}, "
            f"mode={mode!r}, release_permission={release_permission!r})"
        )
    arms = raw.get("arms")
    if not isinstance(arms, dict) or len(arms) < 2 or len(arms) % 2 != 0:
        raise ExperienceContractError("arms must be an even-sized mapping of >= 2 arms")
    contrasts = raw.get("contrasts")
    if not isinstance(contrasts, dict) or not contrasts:
        raise ExperienceContractError("contrasts must be a non-empty mapping")
    for cname, weights in contrasts.items():
        if not isinstance(weights, dict) or not weights:
            raise ExperienceContractError(f"Contrast {cname!r} must be a non-empty weight mapping")
        unknown_arms = set(weights.keys()) - set(arms.keys())
        if unknown_arms:
            raise ExperienceContractError(f"Contrast {cname!r} references unknown arms {sorted(unknown_arms)}")
        if sum(weights.values()) != 0:
            raise ExperienceContractError(f"Contrast {cname!r} weights must sum to 0")
    assert_customer_safe_dict(raw, "study_design")
    return raw


@dataclass(frozen=True)
class ObservationRecord:
    """Scoped immutable observation record."""

    observation_id: str
    tenant_id: str
    source_run: str
    source_event_id: str
    source_partition: str
    root_family: str
    allowed_audience: str
    build_fingerprint: str
    environment_fingerprint: str
    observed_result: dict[str, Any]
    evidence_digest: str
    observed_at: str = field(default_factory=utc_now)
    reviewer_status: str = "unreviewed"
    schema: str = OBSERVATION_SCHEMA

    def digest(self) -> str:
        return canonical_sha256(asdict(self))


@dataclass(frozen=True)
class LessonRecord:
    """Append-only scoped lesson record with revision, supersession, and revocation metadata."""

    payload: dict[str, Any]
    tenant_id: str
    observation_ids: tuple[str, ...]
    limiting_assumption: str
    affected_layer: str
    supersedes: str | None = None
    revoked_reason: str | None = None
    recorded_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        validate_lesson_payload(self.payload)
        _require_non_empty_str(self.tenant_id, "tenant_id")
        if not self.observation_ids:
            raise ExperienceContractError("LessonRecord requires at least one observation_id")

    @property
    def lesson_id(self) -> str:
        return str(self.payload["id"])

    @property
    def revision(self) -> int:
        return int(self.payload["revision"])

    @property
    def status(self) -> str:
        return str(self.payload["status"])

    def digest(self) -> str:
        return canonical_sha256(asdict(self))


@dataclass(frozen=True)
class ReleaseRecord:
    """Immutable candidate release record binding parent, evidence, component digests, and rollback."""

    release_id: str
    tenant_id: str
    parent_digest: str
    allowed_evidence_digests: tuple[str, ...]
    lesson_ids: tuple[str, ...]
    optimizer: str
    seed: int
    changed_paths: tuple[str, ...]
    component_digests: dict[str, str]
    protected_rule_check_passed: bool
    selection_receipt_digest: str
    rollback_target: str
    target_model: str
    target_harness: str
    axis: str = "skill_md"
    schema: str = RELEASE_SCHEMA

    def __post_init__(self) -> None:
        if not self.protected_rule_check_passed:
            raise ExperienceContractError("Cannot create ReleaseRecord when protected_rule_check_passed is False")
        if self.axis == "skill_md":
            non_skill = [p for p in self.changed_paths if p != "SKILL.md"]
            if non_skill:
                raise ExperienceContractError(
                    f"Skill-only release rejected unspecified changed_paths: {non_skill}"
                )

    def digest(self) -> str:
        canonical_view = asdict(self)
        canonical_view["allowed_evidence_digests"] = sorted(self.allowed_evidence_digests)
        canonical_view["lesson_ids"] = sorted(self.lesson_ids)
        canonical_view["changed_paths"] = sorted(self.changed_paths)
        return canonical_sha256(canonical_view)


@dataclass(frozen=True)
class StudyRecord:
    """Frozen study manifest pinning arms, splits, model/harness revisions, caps, and contrasts."""

    study_id: str
    mode: str
    release_permission: bool
    arm_manifests: dict[str, str]
    family_split_digests: dict[str, str]
    model_revision: str
    harness_digest: str
    grader_digest: str
    caps: dict[str, Any]
    time_cutoff_utc: str
    order_seed: int
    contrasts: dict[str, dict[str, int]]
    decision_rule: dict[str, Any]
    schema: str = STUDY_SCHEMA

    def digest(self) -> str:
        return canonical_sha256(asdict(self))


@dataclass(frozen=True)
class AttemptRecord:
    """Single scheduled cell execution record separating proposed from executed actions."""

    study_id: str
    release_digest: str
    family: str
    case_id: str
    arm: str
    repeat: int
    assigned_position: int
    root_execution_id: str
    child_execution_ids: tuple[str, ...]
    input_digest: str
    output_digest: str
    requested_actions: tuple[str, ...]
    executed_actions: tuple[str, ...]
    veto_reasons: tuple[str, ...]
    elapsed_seconds: float
    human_interventions: int
    verifier_passed: bool
    shutdown_confirmed: bool
    schema: str = ATTEMPT_SCHEMA

    def digest(self) -> str:
        return canonical_sha256(asdict(self))


class RootFamilyRegistry:
    """Enforces root-family separation and paraphrase/n-gram quarantine before split freezing (R07)."""

    def __init__(self, *, paraphrase_threshold: float = 0.50) -> None:
        self.paraphrase_threshold = float(paraphrase_threshold)
        self._items_by_root: dict[str, list[dict[str, Any]]] = {}
        self._root_split: dict[str, str] = {}

    def register_item(
        self,
        *,
        item_id: str,
        root_family: str,
        prompt: str,
        partition: str,
        aliases: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Register an item into a split, quarantining cross-split root reuse or paraphrases."""
        if partition not in {"working", "selection", "final", "public_regression"}:
            raise ExperienceContractError(f"Unsupported split partition {partition!r}")
        if partition == "final" and root_family == "public-recovery-rehearsal":
            raise ExperienceContractError("Public regression family is permanently ineligible for final confirmation")

        # 1. Root-family split lock: one root_family can NEVER span two splits
        existing_split = self._root_split.get(root_family)
        if existing_split is not None and existing_split != partition:
            raise ExperienceContractError(
                f"Root-family leakage quarantined: root_family={root_family!r} already assigned "
                f"to {existing_split!r}; cannot place item={item_id!r} in {partition!r}"
            )

        # 2. Exact, normalized, 6-gram, and 3-word shingle overlap against all OTHER splits
        norm_new = _normalize_text(prompt)
        ngrams_new = _char_ngrams(prompt, n=6)
        shingles_new = _word_shingles(prompt, n=3)
        alias_set = {a.strip().lower() for a in aliases if a and a.strip()}

        for other_root, other_items in self._items_by_root.items():
            other_split = self._root_split[other_root]
            if other_split == partition:
                continue
            for prev in other_items:
                prev_aliases = set(prev.get("aliases") or ())
                if alias_set and (alias_set & prev_aliases):
                    raise ExperienceContractError(
                        f"Derived/fork alias overlap quarantined between {item_id!r} ({partition}) "
                        f"and {prev['item_id']!r} ({other_split})"
                    )
                if norm_new and norm_new == prev["norm_prompt"]:
                    raise ExperienceContractError(
                        f"Exact/normalized text duplicate quarantined between {item_id!r} ({partition}) "
                        f"and {prev['item_id']!r} ({other_split})"
                    )
                if ngrams_new and (ngrams_new & prev["ngrams"]):
                    raise ExperienceContractError(
                        f"6-gram overlap quarantined between {item_id!r} ({partition}) "
                        f"and {prev['item_id']!r} ({other_split})"
                    )
                sim = _jaccard(shingles_new, prev["shingles"])
                if sim >= self.paraphrase_threshold:
                    raise ExperienceContractError(
                        f"Paraphrased sibling quarantined (similarity={sim:.2f} >= {self.paraphrase_threshold:.2f}) "
                        f"between {item_id!r} ({partition}) and {prev['item_id']!r} ({other_split})"
                    )

        rec = {
            "item_id": item_id,
            "root_family": root_family,
            "partition": partition,
            "norm_prompt": norm_new,
            "ngrams": ngrams_new,
            "shingles": shingles_new,
            "aliases": sorted(alias_set),
        }
        self._root_split[root_family] = partition
        self._items_by_root.setdefault(root_family, []).append(rec)
        return {"item_id": item_id, "root_family": root_family, "partition": partition}

    def split_digest(self, partition: str) -> str:
        rows = []
        for root, items in sorted(self._items_by_root.items()):
            if self._root_split.get(root) == partition:
                for it in sorted(items, key=lambda x: x["item_id"]):
                    rows.append({"item_id": it["item_id"], "root_family": root, "norm_prompt": it["norm_prompt"]})
        return canonical_sha256(rows)


class LessonStore:
    """In-memory / JSON-backed scoped store enforcing idempotent events, tenant isolation, and revocation (R03, R04, R11, R12)."""

    def __init__(self) -> None:
        self._events: dict[tuple[str, str, str], bytes] = {}
        self._lessons: dict[tuple[str, str], list[LessonRecord]] = {}
        self._active_index: dict[str, set[str]] = {}  # tenant_id -> set of active lesson_ids
        self._releases: dict[str, dict[str, Any]] = {}  # release_digest -> release + status metadata
        self._index_version: int = 0

    @property
    def index_version(self) -> int:
        return self._index_version

    def ingest_event(
        self,
        *,
        scope: str,
        run_id: str,
        event_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Idempotent event write: identical canonical bytes succeed as no-op; conflicting bytes raise (R03/R04)."""
        key = (_require_non_empty_str(scope, "scope"), _require_non_empty_str(run_id, "run_id"), _require_non_empty_str(event_id, "event_id"))
        raw = canonical_json_bytes(payload)
        existing = self._events.get(key)
        if existing is not None:
            if existing == raw:
                return {"status": "idempotent_noop", "key": key, "sha256": hashlib.sha256(raw).hexdigest()}
            raise ExperienceContractError(
                f"Conflicting payload for existing event key={key}; original preserved."
            )
        self._events[key] = raw
        return {"status": "recorded", "key": key, "sha256": hashlib.sha256(raw).hexdigest()}

    def record_lesson(self, lesson: LessonRecord) -> dict[str, Any]:
        key = (lesson.tenant_id, lesson.lesson_id)
        history = self._lessons.setdefault(key, [])
        if history and lesson.revision <= history[-1].revision:
            raise ExperienceContractError(
                f"Lesson {lesson.lesson_id!r} revision must strictly increase (got {lesson.revision}, latest {history[-1].revision})"
            )
        history.append(lesson)
        active = self._active_index.setdefault(lesson.tenant_id, set())
        if lesson.status in {"proposed", "corroborated"}:
            active.add(lesson.lesson_id)
        else:
            active.discard(lesson.lesson_id)
        self._index_version += 1
        return {"lesson_id": lesson.lesson_id, "revision": lesson.revision, "digest": lesson.digest(), "index_version": self._index_version}

    def register_release(self, release: ReleaseRecord) -> str:
        digest = release.digest()
        self._releases[digest] = {
            "release": release,
            "digest": digest,
            "flagged_for_revocation": False,
            "revoked_lesson_ids": [],
        }
        return digest

    def revoke_lesson(self, *, tenant_id: str, lesson_id: str, reason: str) -> dict[str, Any]:
        """Append revocation revision, invalidate tenant retrieval index, and flag dependent releases (R11)."""
        key = (tenant_id, lesson_id)
        history = self._lessons.get(key)
        if not history:
            raise ExperienceContractError(f"Unknown lesson {lesson_id!r} for tenant {tenant_id!r}")
        latest = history[-1]
        revoked_payload = dict(latest.payload)
        revoked_payload["revision"] = latest.revision + 1
        revoked_payload["status"] = "revoked"
        revoked_rec = LessonRecord(
            payload=revoked_payload,
            tenant_id=tenant_id,
            observation_ids=latest.observation_ids,
            limiting_assumption=latest.limiting_assumption,
            affected_layer=latest.affected_layer,
            supersedes=latest.digest(),
            revoked_reason=_require_non_empty_str(reason, "reason"),
        )
        self.record_lesson(revoked_rec)

        flagged_releases: list[str] = []
        for digest, meta in self._releases.items():
            rel: ReleaseRecord = meta["release"]
            if rel.tenant_id == tenant_id and lesson_id in rel.lesson_ids:
                meta["flagged_for_revocation"] = True
                if lesson_id not in meta["revoked_lesson_ids"]:
                    meta["revoked_lesson_ids"].append(lesson_id)
                flagged_releases.append(digest)

        return {
            "lesson_id": lesson_id,
            "revoked_revision": revoked_rec.revision,
            "index_version": self._index_version,
            "flagged_releases": sorted(flagged_releases),
        }

    def retrieve_lessons(self, *, requesting_tenant_id: str, target_tenant_id: str | None = None) -> list[LessonRecord]:
        """Deny cross-tenant retrieval by default and omit revoked/superseded lessons (R11/R12)."""
        target = target_tenant_id or requesting_tenant_id
        if target != requesting_tenant_id:
            raise ExperienceContractError(
                f"Cross-tenant lesson retrieval denied: requester={requesting_tenant_id!r}, target={target!r}"
            )
        active_ids = sorted(self._active_index.get(requesting_tenant_id, set()))
        return [self._lessons[(requesting_tenant_id, lid)][-1] for lid in active_ids]

    def get_release_status(self, release_digest: str) -> dict[str, Any]:
        if release_digest not in self._releases:
            raise ExperienceContractError(f"Unknown release digest {release_digest!r}")
        meta = self._releases[release_digest]
        return {
            "digest": release_digest,
            "flagged_for_revocation": meta["flagged_for_revocation"],
            "revoked_lesson_ids": list(meta["revoked_lesson_ids"]),
        }

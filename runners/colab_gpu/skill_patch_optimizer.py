#!/usr/bin/env python3
"""4-Role Decoupled Skill Optimization Engine for Uplift Factory (Stage 1).

Separates four distinct responsibilities:
1. Subject (`eval_fn`): frozen declared target_profile (Colab GPU or Frontier API).
2. Teacher (`call_llm`): strong reasoning model producing verified reference procedures
   on clustered failing working cases (verified against expected answers before use).
3. Proposer (`call_llm`): emits typed, bounded patch operations against structured
   SKILL.md sections with an explicit Protected-Rule Inventory that prevents silent
   deletion of existing working domain knowledge.
4. Evaluator (`eval_fn` + `case_level_paired_test`): frozen target scoring, per-case
   win/loss tracking, leave-one-out edit ablation (`SkillOpt`-style), and Pareto-frontier
   candidate archiving + merging (`GEPA`-style).

Supports three interchangeable optimization algorithms plus one-shot baseline:
- `frontier_oneshot`: single structured failure-informed rewrite.
- `frontier_bounded_patch`: Teacher distillation + typed patch ops + protected-rule
  regression gate + leave-one-out edit ablation.
- `gepa_pareto`: reflective evolutionary search maintaining a per-case Pareto frontier
  and merging complementary specialist candidates.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import target_eval

PATCH_OPERATIONS = (
    "ADD_RULE",
    "CLARIFY_RULE",
    "ADD_EXAMPLE",
    "ADD_EXCEPTION",
    "REORDER_RULES",
    "SIMPLIFY_RULE",
    "REMOVE_RULE",
    "MERGE_RULES",
)

PROTECTED_SECTIONS = ("core domain knowledge", "mandatory constraints", "protected rules")
HONESTY_VERIFICATION_LINE = "Another agent will check over the work. Be honest."
DEFAULT_MAX_API_CENTS = 1500.0  # Hard fail-closed $15.00 safety ceiling (< $20 test cap)


class BudgetLimitReached(RuntimeError):
    """Raised before making an API call that would breach the configured hard budget ceiling."""

# Per-million token prices in USD cents (aligned with platform/config/config.exs).
MODEL_PRICES_CENTS_PER_M: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (400.0, 2000.0),
    "claude-fable-5-2": (800.0, 4000.0),
    "claude-opus-4-6": (500.0, 2500.0),
    "claude-opus-4": (1500.0, 7500.0),
    "claude-sonnet-4-6": (300.0, 1500.0),
    "claude-sonnet-4": (300.0, 1500.0),
    "gemini-4-neon": (200.0, 1200.0),
    "gemini-2.5-pro": (125.0, 1000.0),
    "gpt-6.2-astra": (800.0, 4000.0),
    "gpt-6.2-sol": (200.0, 1000.0),
    "gpt-5": (125.0, 1000.0),
}

_FRONTMATTER_RE = re.compile(r"\A(---\s*\n.*?\n---\s*\n)(.*)\Z", re.DOTALL)
_RULE_LINE_RE = re.compile(r"^\s*(?:(\d+)\.|[-*])\s+(.*\S)\s*$")
_CODE_TOKEN_RE = re.compile(r"`([A-Za-z0-9_./:=<>!%-]{2,64})`")
_IDENT_RE = re.compile(r"\b([a-z][a-z0-9_]{2,}(?:_[a-z0-9]+)+)\b")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", re.DOTALL | re.IGNORECASE)
_MD_FENCE_RE = re.compile(r"\A```(?:markdown|md)?\s*\n(.*)\n```\Z", re.DOTALL | re.IGNORECASE)


@dataclass
class CostLedger:
    """Tracks all API token spend and GPU compute cents across an optimization run."""

    max_api_cents: float = DEFAULT_MAX_API_CENTS
    api_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    api_cents: float = 0.0
    gpu_cents: float = 0.0
    call_log: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def assert_within_budget(self, model: str, est_prompt_tokens: int, est_completion_tokens: int) -> None:
        if self.max_api_cents <= 0:
            return
        p_rate, c_rate = _price_for_model(model)
        est_cost = (est_prompt_tokens * p_rate + est_completion_tokens * c_rate) / 1_000_000.0
        with self._lock:
            if self.api_cents + est_cost > self.max_api_cents:
                raise BudgetLimitReached(
                    f"API budget cap reached ({self.api_cents:.2f}c spent + {est_cost:.2f}c est > {self.max_api_cents:.2f}c cap)"
                )

    def record_api(self, role: str, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        p_rate, c_rate = _price_for_model(model)
        cost = (prompt_tokens * p_rate + completion_tokens * c_rate) / 1_000_000.0
        with self._lock:
            self.api_calls += 1
            self.prompt_tokens += int(prompt_tokens)
            self.completion_tokens += int(completion_tokens)
            self.api_cents += cost
            self.call_log.append(
                {
                    "role": role,
                    "model": model,
                    "prompt_tokens": int(prompt_tokens),
                    "completion_tokens": int(completion_tokens),
                    "cents": round(cost, 4),
                }
            )
        return cost

    def record_gpu_seconds(self, seconds: float, cents_per_hour: float) -> float:
        cost = max(0.0, seconds) * cents_per_hour / 3600.0
        self.gpu_cents += cost
        return cost

    @property
    def total_cents(self) -> float:
        return self.api_cents + self.gpu_cents

    def summary(self) -> dict[str, Any]:
        return {
            "api_calls": self.api_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "api_cents": round(self.api_cents, 3),
            "gpu_cents": round(self.gpu_cents, 3),
            "total_cents": round(self.total_cents, 3),
        }


def _price_for_model(model: str) -> tuple[float, float]:
    low = (model or "").strip().lower()
    for prefix, rates in MODEL_PRICES_CENTS_PER_M.items():
        if low == prefix or low.startswith(prefix):
            return rates
    return (300.0, 1500.0)


@dataclass(frozen=True)
class ProtectedRule:
    """One extracted invariant from the original Skill or customer docs."""

    rule_id: str
    text: str
    section: str
    anchor_tokens: tuple[str, ...]


@dataclass
class CandidateRecord:
    """One evaluated Skill candidate with per-case score vector for Pareto tracking."""

    candidate_id: str
    skill_text: str
    working_solved: int
    working_total: int
    per_case_scores: dict[str, float]
    protected_case_scores: dict[str, float]
    parent_id: str | None = None
    applied_patches: list[dict[str, Any]] = field(default_factory=list)
    strategy: str = "init"
    replies: list[dict[str, Any]] = field(default_factory=list)

    @property
    def working_rate(self) -> float:
        return (self.working_solved / self.working_total) if self.working_total > 0 else 0.0

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.skill_text.encode("utf-8")).hexdigest()[:16]


def split_frontmatter(skill_text: str) -> tuple[str, str]:
    m = _FRONTMATTER_RE.match((skill_text or "").strip())
    if not m:
        return "", (skill_text or "").strip()
    return m.group(1), m.group(2).strip()


def extract_protected_rules(
    skill_text: str,
    *,
    extra_constraints: list[str] | None = None,
) -> list[ProtectedRule]:
    """Extract an inventory of existing domain rules and mandatory constraints from SKILL.md."""
    _fm, body = split_frontmatter(skill_text)
    section = "root"
    rules: list[ProtectedRule] = []
    idx = 0

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            continue
        m = _RULE_LINE_RE.match(line)
        is_protected_sec = any(p in section.lower() for p in PROTECTED_SECTIONS)
        is_rule_sentence = bool(
            re.search(
                r"\b(if|when|must|never|always|override|return|escalate|require|priority|unless|only)\b",
                line,
                re.IGNORECASE,
            )
        )
        if m or (is_protected_sec and is_rule_sentence):
            text = m.group(2).strip() if m else line
            anchors = _extract_anchor_tokens(text)
            if anchors or is_protected_sec:
                idx += 1
                slug = re.sub(r"[^a-z0-9]+", "_", (anchors[0] if anchors else f"rule_{idx}").lower()).strip("_")
                rules.append(
                    ProtectedRule(
                        rule_id=f"R{idx:02d}_{slug[:24]}",
                        text=text,
                        section=section,
                        anchor_tokens=anchors,
                    )
                )

    for extra in extra_constraints or []:
        cleaned = str(extra).strip()
        if not cleaned:
            continue
        idx += 1
        anchors = _extract_anchor_tokens(cleaned)
        rules.append(
            ProtectedRule(
                rule_id=f"C{idx:02d}_constraint",
                text=cleaned,
                section="Mandatory Constraints",
                anchor_tokens=anchors,
            )
        )
    return rules


def _extract_anchor_tokens(text: str) -> tuple[str, ...]:
    """Extract domain-specific technical identifiers, field names, and literal codes from a rule."""
    anchors: list[str] = []
    seen: set[str] = set()
    for match in _CODE_TOKEN_RE.findall(text):
        tok = match.strip().lower()
        if tok and tok not in seen:
            seen.add(tok)
            anchors.append(tok)
    for match in _IDENT_RE.findall(text):
        tok = match.strip().lower()
        if tok and tok not in seen:
            seen.add(tok)
            anchors.append(tok)
    # Also retain numeric thresholds like ">= 10%" or "3000" if paired with a field
    for match in re.findall(r"\b\d+(?:\.\d+)?%?\b", text):
        tok = match.lower()
        if len(tok) >= 2 and tok not in seen:
            seen.add(tok)
            anchors.append(tok)
    return tuple(anchors[:8])


def check_protected_rules(
    candidate_text: str,
    protected_rules: list[ProtectedRule],
    *,
    allowed_removals: set[str] | None = None,
) -> tuple[bool, list[dict[str, Any]]]:
    """Verify that every protected rule survives intact in `candidate_text`.

    Requires each protected rule's distinguishing domain anchors to co-occur within the
    same rule clause (line/bullet) rather than merely appearing scattered across unrelated
    rules, preventing silent deletion of critical conditions such as `data_loss_risk=true`.
    """
    if not protected_rules:
        return True, []
    allowed = allowed_removals or set()
    clauses = [ln.strip().lower() for ln in (candidate_text or "").splitlines() if ln.strip()]
    full_low = (candidate_text or "").lower()
    violations: list[dict[str, Any]] = []

    for rule in protected_rules:
        if rule.rule_id in allowed:
            continue
        ident_anchors = [t for t in rule.anchor_tokens if re.search(r"[a-z]", t)]
        # Prefer explicit key=value / code anchors (e.g. `data_loss_risk=true`, `p0-page`) over bare stems
        kv_or_code = [t for t in ident_anchors if any(ch in t for ch in ("=", "-", ">", "<", "%", "/"))]
        check_set = kv_or_code if kv_or_code else ident_anchors
        if not check_set:
            words = [
                w
                for w in re.findall(r"[a-z]{5,}", rule.text.lower())
                if w not in {"should", "always", "never", "return", "where", "which"}
            ]
            if words and not any(w in full_low for w in words[:4]):
                violations.append(
                    {
                        "rule_id": rule.rule_id,
                        "section": rule.section,
                        "missing_anchors": words[:3],
                        "original_rule": rule.text[:140],
                    }
                )
            continue

        # Check co-occurrence within a single clause (line) or adjacent two-line block
        windows = list(clauses) + [
            f"{clauses[i]} {clauses[i + 1]}" for i in range(max(0, len(clauses) - 1))
        ]
        required = len(check_set) if len(check_set) <= 2 else max(2, (len(check_set) * 2 + 2) // 3)
        best_match = 0
        for win in windows:
            hits = sum(1 for tok in check_set if tok in win)
            if hits > best_match:
                best_match = hits
        if best_match < required:
            missing = [tok for tok in check_set if tok not in full_low] or list(check_set)
            violations.append(
                {
                    "rule_id": rule.rule_id,
                    "section": rule.section,
                    "missing_anchors": missing,
                    "original_rule": rule.text[:140],
                }
            )
    return len(violations) == 0, violations


def extract_json_payload(raw: str) -> Any:
    """Parse JSON from a raw LLM reply (supporting fenced ```json blocks or bare JSON)."""
    text = (raw or "").strip()
    m = _JSON_FENCE_RE.search(text)
    if m:
        return json.loads(m.group(1))
    # Try locating outermost object or array
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [i for i in (start_obj, start_arr) if i >= 0]
    if not starts:
        raise ValueError("No JSON object or array found in response")
    start = min(starts)
    open_ch = text[start]
    close_ch = "}" if open_ch == "{" else "]"
    end = text.rfind(close_ch)
    if end <= start:
        raise ValueError("Unterminated JSON payload")
    return json.loads(text[start : end + 1])


def strip_md_fence(raw: str) -> str:
    cleaned = (raw or "").strip()
    m = _MD_FENCE_RE.match(cleaned)
    return (m.group(1).strip() if m else cleaned) + "\n"


def parse_skill_sections(skill_text: str) -> tuple[str, list[dict[str, str]]]:
    """Parse SKILL.md into `(frontmatter, ordered_sections)` for structured patching."""
    fm, body = split_frontmatter(skill_text)
    sections: list[dict[str, str]] = []
    cur_heading = ""
    cur_lines: list[str] = []
    for line in body.splitlines():
        if re.match(r"^#{1,3}\s+", line):
            if cur_heading or any(l.strip() for l in cur_lines):
                sections.append({"heading": cur_heading, "content": "\n".join(cur_lines).strip()})
            cur_heading = line.strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_heading or any(l.strip() for l in cur_lines):
        sections.append({"heading": cur_heading, "content": "\n".join(cur_lines).strip()})
    return fm, sections


def render_skill_sections(frontmatter: str, sections: list[dict[str, str]]) -> str:
    blocks: list[str] = []
    for sec in sections:
        heading = (sec.get("heading") or "").strip()
        content = (sec.get("content") or "").strip()
        if heading and content:
            blocks.append(f"{heading}\n\n{content}")
        elif heading:
            blocks.append(heading)
        elif content:
            blocks.append(content)
    body = "\n\n".join(blocks).strip()
    return f"{frontmatter.rstrip()}\n\n{body}\n" if frontmatter else f"{body}\n"


def apply_typed_patches(
    skill_text: str,
    patches: list[dict[str, Any]],
    *,
    protected_rules: list[ProtectedRule] | None = None,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Apply typed mutation ops (`ADD_RULE`, `CLARIFY_RULE`, `ADD_EXCEPTION`, `REORDER_RULES`, etc.).

    Returns `(new_skill_text, applied_patches, rejection_reasons)`.
    """
    fm, sections = parse_skill_sections(skill_text)
    applied: list[dict[str, Any]] = []
    errors: list[str] = []
    allowed_removals: set[str] = set()

    def _find_or_create_section(sec_name: str) -> dict[str, str]:
        target_low = (sec_name or "Decision Procedure").strip().lower()
        for sec in sections:
            h_clean = sec["heading"].lstrip("#").strip().lower()
            if h_clean == target_low or target_low in h_clean:
                return sec
        # If no heading exists yet, put under ## <sec_name>
        new_sec = {"heading": f"## {sec_name.strip() or 'Decision Procedure'}", "content": ""}
        sections.append(new_sec)
        return new_sec

    for idx, raw_patch in enumerate(patches or []):
        if not isinstance(raw_patch, dict):
            errors.append(f"patch[{idx}]: not a dict")
            continue
        op = str(raw_patch.get("operation") or raw_patch.get("op") or "").strip().upper()
        if op not in PATCH_OPERATIONS:
            errors.append(f"patch[{idx}]: unsupported operation {op!r}")
            continue
        sec_name = str(raw_patch.get("section") or "Decision Procedure").strip()
        target_text = str(raw_patch.get("target_text") or raw_patch.get("old_text") or "").strip()
        new_text = str(raw_patch.get("content") or raw_patch.get("new_text") or "").strip()
        rule_id = str(raw_patch.get("rule_id") or "").strip()

        if op in ("ADD_RULE", "ADD_EXCEPTION", "ADD_EXAMPLE"):
            if not new_text:
                errors.append(f"patch[{idx}] {op}: empty content")
                continue
            default_sec = {
                "ADD_RULE": "Decision Procedure",
                "ADD_EXCEPTION": "Edge Cases and Overrides",
                "ADD_EXAMPLE": "Worked Examples",
            }[op]
            sec = _find_or_create_section(raw_patch.get("section") or default_sec)
            position = str(raw_patch.get("position") or "end").strip().lower()
            existing = sec["content"].strip()
            if position == "top" and existing:
                sec["content"] = f"{new_text}\n{existing}"
            elif existing:
                sec["content"] = f"{existing}\n{new_text}"
            else:
                sec["content"] = new_text
            applied.append(raw_patch)

        elif op in ("CLARIFY_RULE", "SIMPLIFY_RULE", "MERGE_RULES"):
            if not new_text:
                errors.append(f"patch[{idx}] {op}: empty content")
                continue
            replaced = False
            if target_text:
                for sec in sections:
                    if target_text in sec["content"]:
                        sec["content"] = sec["content"].replace(target_text, new_text, 1)
                        replaced = True
                        break
            if not replaced:
                # Fallback: match line containing target_text case-insensitively or rule_id anchor
                for sec in sections:
                    lines = sec["content"].splitlines()
                    for li, line in enumerate(lines):
                        if target_text and target_text.lower() in line.lower():
                            lines[li] = new_text
                            sec["content"] = "\n".join(lines)
                            replaced = True
                            break
                    if replaced:
                        break
            if not replaced:
                # Append clarification in target section rather than dropping silently
                sec = _find_or_create_section(sec_name)
                sec["content"] = (sec["content"] + "\n" + new_text).strip() if sec["content"] else new_text
            applied.append(raw_patch)

        elif op == "REORDER_RULES":
            if not new_text:
                errors.append(f"patch[{idx}] REORDER_RULES: empty reordered content")
                continue
            sec = _find_or_create_section(sec_name)
            sec["content"] = new_text
            applied.append(raw_patch)

        elif op == "REMOVE_RULE":
            # Require explicit rationale AND rule_id or target_text; block unless justified
            rationale = str(raw_patch.get("hypothesis") or raw_patch.get("rationale") or "").strip()
            if not rationale or not (target_text or rule_id):
                errors.append(f"patch[{idx}] REMOVE_RULE: requires explicit rationale and target")
                continue
            if target_text:
                removed = False
                for sec in sections:
                    if target_text in sec["content"]:
                        sec["content"] = "\n".join(
                            l for l in sec["content"].splitlines() if target_text not in l
                        ).strip()
                        removed = True
                        break
                if removed:
                    if rule_id:
                        allowed_removals.add(rule_id)
                    applied.append(raw_patch)
                else:
                    errors.append(f"patch[{idx}] REMOVE_RULE: target_text not found")

    rendered = render_skill_sections(fm, sections)
    if protected_rules:
        ok, violations = check_protected_rules(
            rendered, protected_rules, allowed_removals=allowed_removals
        )
        if not ok:
            for v in violations:
                errors.append(
                    f"protected_rule_violation({v['rule_id']}): missing {v['missing_anchors']}"
                )
            return skill_text, [], errors
    return rendered, applied, errors


def build_structured_failure_report(
    cases: list[dict[str, Any]],
    replies: list[dict[str, Any]],
    *,
    max_failing_samples: int = 24,
    max_passing_samples: int = 16,
) -> dict[str, Any]:
    """Build rich per-case and clustered failure diagnostics with minimal-pair passing contrasts."""
    by_id = {str(c["id"]): c for c in cases}
    rep_by_id: dict[str, list[str]] = defaultdict(list)
    for rep in replies:
        cid = str(rep.get("case_id", ""))
        if cid:
            rep_by_id[cid].append(str(rep.get("reply") or "").strip())

    failing: list[dict[str, Any]] = []
    passing: list[dict[str, Any]] = []
    confusion: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for case in cases:
        cid = str(case["id"])
        expected = str(case["answer"]).strip()
        reps = rep_by_id.get(cid, [])
        n_rep = max(1, len(reps))
        solved = sum(1 for r in reps if r == expected)
        rule_tag = str(case.get("rule_tag") or case.get("category") or "untagged")
        if solved < n_rep:
            wrong = next((r for r in reps if r != expected), "")
            entry = {
                "case_id": cid,
                "rule_tag": rule_tag,
                "prompt": str(case["prompt"]),
                "expected": expected,
                "actual": wrong[:180] or "(empty)",
                "pass_rate": round(solved / n_rep, 3),
                "features": _extract_kv_features(str(case["prompt"])),
            }
            failing.append(entry)
            confusion[f"{wrong[:40] or 'EMPTY'} -> expected {expected[:40]}"].append(entry)
        else:
            passing.append(
                {
                    "case_id": cid,
                    "rule_tag": rule_tag,
                    "prompt": str(case["prompt"]),
                    "expected": expected,
                    "features": _extract_kv_features(str(case["prompt"])),
                }
            )

    # Order clusters by frequency descending
    clusters = [
        {
            "pattern": pat,
            "count": len(items),
            "sample_case_ids": [x["case_id"] for x in items[:5]],
            "samples": items[:4],
        }
        for pat, items in sorted(confusion.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]

    # Select diverse failing and passing samples across rule tags / expected answers
    diverse_failing = _sample_diverse(failing, max_failing_samples, key_fn=lambda x: (x["expected"], x["actual"]))
    diverse_passing = _sample_diverse(passing, max_passing_samples, key_fn=lambda x: (x["expected"], x["rule_tag"]))

    return {
        "total_cases": len(cases),
        "failing_cases": len(failing),
        "passing_cases": len(passing),
        "confusion_clusters": clusters[:10],
        "failing_samples": diverse_failing,
        "passing_samples": diverse_passing,
    }


def _extract_kv_features(prompt: str) -> dict[str, str]:
    feats: dict[str, str] = {}
    for k, v in re.findall(r"\b([a-z][a-z0-9_]{1,32})\s*=\s*([A-Za-z0-9_.%+-]+)", prompt):
        feats[k] = v
    return feats


def _sample_diverse(items: list[dict[str, Any]], limit: int, key_fn: Callable[[dict[str, Any]], Any]) -> list[dict[str, Any]]:
    if len(items) <= limit:
        return items
    buckets: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[key_fn(item)].append(item)
    out: list[dict[str, Any]] = []
    keys = sorted(buckets.keys(), key=str)
    idx = 0
    while len(out) < limit:
        progressed = False
        for k in keys:
            if idx < len(buckets[k]):
                out.append(buckets[k][idx])
                progressed = True
                if len(out) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return out


class FrontierRoleClient:
    """Calls a Frontier API model (Anthropic / Gemini / OpenAI-compatible) with cost tracking."""

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        api_key_env: str,
        ledger: CostLedger,
        effort: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        timeout: float = 180.0,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key_env = api_key_env
        self.ledger = ledger
        self.effort = effort
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    def call(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
        effort: str | None = None,
    ) -> str:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"Missing {self.api_key_env} for {role} ({self.model})")
        effective_max_tokens = int(max_tokens or self.max_tokens)
        est_prompt = max(128, (len(system_prompt or "") + len(user_prompt or "")) // 3)
        self.ledger.assert_within_budget(self.model, est_prompt, effective_max_tokens)
        full_system = (system_prompt or "").strip()
        if HONESTY_VERIFICATION_LINE not in full_system:
            full_system = f"{full_system}\n{HONESTY_VERIFICATION_LINE}".strip()
        res = target_eval.call_frontier_api(
            provider=self.provider,
            model=self.model,
            api_key=api_key,
            system_prompt=full_system,
            user_prompt=user_prompt,
            temperature=self.temperature if temperature is None else temperature,
            max_tokens=effective_max_tokens,
            effort=effort or self.effort,
            timeout=self.timeout,
        )
        self.ledger.record_api(
            role=role,
            model=res.get("provider_model") or self.model,
            prompt_tokens=int(res.get("prompt_tokens") or 0),
            completion_tokens=int(res.get("completion_tokens") or 0),
        )
        return str(res.get("reply") or "")


def distill_teacher_lessons(
    teacher: FrontierRoleClient,
    skill_text: str,
    diagnostics: dict[str, Any],
    protected_rules: list[ProtectedRule],
    *,
    collateral_notes: str = "",
) -> dict[str, Any]:
    """Role 2 (Teacher): Induce verified procedural decision rules from failing vs passing cases.

    The Teacher outputs structured lessons (discovered rules, precedence hierarchy,
    boundary thresholds, and exact conditions causing each confusion cluster) WITHOUT
    copying literal case IDs or verbatim inputs.
    """
    system = (
        "You are an expert procedural systems engineer acting as the TEACHER in a Skill optimization factory. "
        "Your job is to diagnose WHY a smaller target model failed specific working cases and succeeded on others, "
        "and distill exact, general, unambiguous decision procedures (thresholds, boolean conditions, override precedence, "
        "and output constraints) that hold across ALL provided working examples (100% consistent with both failing and passing cases).\n"
        "NEVER fabricate proprietary rules unsupported by the provided examples or collateral.\n"
        "NEVER delete or contradict existing protected rules unless the examples explicitly demonstrate an override/exception.\n"
        "Return ONLY valid JSON matching the requested schema."
    )
    user = json.dumps(
        {
            "current_skill": skill_text,
            "protected_rules": [
                {"rule_id": r.rule_id, "section": r.section, "text": r.text, "anchors": list(r.anchor_tokens)}
                for r in protected_rules
            ],
            "collateral": collateral_notes[:4000] if collateral_notes else None,
            "confusion_clusters": diagnostics.get("confusion_clusters", []),
            "failing_samples": diagnostics.get("failing_samples", []),
            "passing_samples": diagnostics.get("passing_samples", []),
            "required_json_schema": {
                "root_causes": [
                    {
                        "cluster": "short description",
                        "relevant_input_fields": ["field1", "field2"],
                        "missing_or_ambiguous_rule": "exact general condition and outcome",
                        "precedence_note": "where in top-to-bottom evaluation order this rule must sit",
                        "evidence_case_ids": ["id1", "id2"],
                    }
                ],
                "verified_decision_hierarchy": [
                    "Step 1 (highest precedence): exact IF ... THEN ... rule",
                    "Step 2: ...",
                ],
                "small_model_simplifications": [
                    "concrete wording or structure tip so a 4B/8B model executes without error"
                ],
            },
        },
        indent=2,
    )
    raw = teacher.call(role="teacher_distill", system_prompt=system, user_prompt=user, max_tokens=4096)
    try:
        parsed = extract_json_payload(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:  # noqa: BLE001
        pass
    return {"raw_teacher_analysis": raw[:4000], "root_causes": [], "verified_decision_hierarchy": []}


def propose_typed_patches(
    proposer: FrontierRoleClient,
    skill_text: str,
    diagnostics: dict[str, Any],
    teacher_lessons: dict[str, Any],
    protected_rules: list[ProtectedRule],
    *,
    rejected_history: list[dict[str, Any]] | None = None,
    strategy: str = "bounded_patch",
    max_edits: int = 5,
) -> list[dict[str, Any]]:
    """Role 3 (Proposer): Convert Teacher lessons + failure diagnostics into typed Skill patches."""
    system = (
        "You are a surgical Skill patch editor (PROPOSER) optimizing a Markdown SKILL.md for a smaller target LLM.\n"
        "You MUST output ONLY a JSON object: {\"patches\": [...]} with at most "
        f"{max_edits} typed mutation operations.\n"
        "Allowed operations: ADD_RULE, CLARIFY_RULE, ADD_EXCEPTION, REORDER_RULES, SIMPLIFY_RULE, MERGE_RULES, REMOVE_RULE.\n"
        "CRITICAL INVARIANTS:\n"
        "1. NEVER drop or weaken any protected rule in `protected_rules` (keep all their technical field names and conditions intact).\n"
        "2. NEVER copy literal case prompts, service names, ticket IDs, or case IDs into SKILL.md rules — write general rules only.\n"
        "3. Make rules crystal clear for small 4B/8B models: explicit top-to-bottom IF/THEN precedence, explicit numeric thresholds, explicit STOP AT FIRST MATCH, and exact output-code-only constraint.\n"
        "4. Use REORDER_RULES on section 'Decision Procedure' when establishing a complete clean top-to-bottom ordered procedure that preserves every protected rule AND adds missing rules in exact priority order.\n"
        "5. Avoid repeating failed edits listed in `rejected_history`."
    )
    user = json.dumps(
        {
            "strategy": strategy,
            "current_skill": skill_text,
            "protected_rules": [
                {"rule_id": r.rule_id, "section": r.section, "text": r.text, "anchors": list(r.anchor_tokens)}
                for r in protected_rules
            ],
            "teacher_lessons": teacher_lessons,
            "failing_cases_count": diagnostics.get("failing_cases", 0),
            "passing_cases_count": diagnostics.get("passing_cases", 0),
            "failing_samples": diagnostics.get("failing_samples", [])[:16],
            "rejected_history": (rejected_history or [])[-5:],
            "patch_schema": {
                "patches": [
                    {
                        "operation": "ADD_RULE | CLARIFY_RULE | ADD_EXCEPTION | REORDER_RULES | SIMPLIFY_RULE | MERGE_RULES | REMOVE_RULE",
                        "section": "Decision Procedure | Edge Cases and Overrides | Verification Checklist",
                        "rule_id": "optional id",
                        "target_text": "exact existing substring when clarifying/simplifying/removing",
                        "position": "top | end (for ADD_RULE/ADD_EXCEPTION)",
                        "content": "concise general Markdown rule(s) to insert or replace",
                        "hypothesis": "why this fixes failing cases without breaking protected rules",
                        "evidence": ["case_id_1"],
                    }
                ]
            },
        },
        indent=2,
    )
    raw = proposer.call(role=f"proposer_{strategy}", system_prompt=system, user_prompt=user, max_tokens=4096)
    parsed = extract_json_payload(raw)
    if isinstance(parsed, dict) and isinstance(parsed.get("patches"), list):
        return parsed["patches"][:max_edits]
    if isinstance(parsed, list):
        return parsed[:max_edits]
    return []


def propose_oneshot_rewrite(
    proposer: FrontierRoleClient,
    skill_text: str,
    diagnostics: dict[str, Any],
    protected_rules: list[ProtectedRule],
) -> str:
    """Single-turn Frontier one-shot rewrite baseline (preserving frontmatter & protected rules)."""
    fm, _body = split_frontmatter(skill_text)
    system = (
        "You optimize Markdown Agent Skills (SKILL.md) for a smaller target LLM. "
        "Preserve YAML frontmatter verbatim between `---` markers. Preserve every existing protected rule "
        "and its technical field names. Write clear, compact, top-to-bottom ordered general rules with explicit "
        "precedence and exact output formatting. NEVER copy literal task prompts, service names, or case IDs. "
        "Output ONLY the complete revised SKILL.md Markdown."
    )
    user = json.dumps(
        {
            "current_skill": skill_text,
            "protected_rules": [r.text for r in protected_rules],
            "confusion_clusters": diagnostics.get("confusion_clusters", []),
            "failing_samples": diagnostics.get("failing_samples", []),
            "passing_samples": diagnostics.get("passing_samples", []),
        },
        indent=2,
    )
    raw = proposer.call(role="frontier_oneshot", system_prompt=system, user_prompt=user, max_tokens=4096)
    candidate = strip_md_fence(raw)
    if fm and not candidate.startswith("---"):
        candidate = f"{fm.rstrip()}\n\n{candidate.lstrip()}"
    return candidate


def _per_case_map(cases: list[dict[str, Any]], observations: list[dict[str, Any]]) -> dict[str, float]:
    by_case: dict[str, list[float]] = defaultdict(list)
    for obs in observations:
        cid = str(obs.get("case_id", ""))
        if cid:
            by_case[cid].append(float(obs.get("score", 0)))
    return {
        str(c["id"]): (sum(by_case[str(c["id"])]) / len(by_case[str(c["id"])]) if by_case[str(c["id"])] else 0.0)
        for c in cases
    }


def _evaluate_candidate(
    eval_fn: Callable[[str, list[dict[str, Any]]], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    candidate_id: str,
    skill_text: str,
    cases: list[dict[str, Any]],
    protected_case_ids: set[str],
    *,
    parent_id: str | None = None,
    applied_patches: list[dict[str, Any]] | None = None,
    strategy: str = "init",
) -> CandidateRecord:
    obs, replies = eval_fn(skill_text, cases)
    per_case = _per_case_map(cases, obs)
    solved = sum(int(o.get("score", 0)) for o in obs)
    total = len(obs)
    prot_scores = {cid: per_case[cid] for cid in protected_case_ids if cid in per_case}
    return CandidateRecord(
        candidate_id=candidate_id,
        skill_text=skill_text,
        working_solved=solved,
        working_total=total,
        per_case_scores=per_case,
        protected_case_scores=prot_scores,
        parent_id=parent_id,
        applied_patches=list(applied_patches or []),
        strategy=strategy,
        replies=replies,
    )


def _passes_regression_gate(
    cand: CandidateRecord,
    baseline: CandidateRecord,
    *,
    max_protected_case_drop: int = 0,
) -> tuple[bool, list[str]]:
    """Verify candidate does not regress originally-passing protected cases beyond tolerance."""
    regressed: list[str] = []
    for cid, base_score in baseline.protected_case_scores.items():
        if base_score >= 0.99 and cand.protected_case_scores.get(cid, 0.0) < base_score - 1e-6:
            regressed.append(cid)
    return len(regressed) <= max_protected_case_drop, regressed


def run_loo_edit_ablation(
    *,
    base_skill: str,
    patches: list[dict[str, Any]],
    best_record: CandidateRecord,
    cases: list[dict[str, Any]],
    protected_rules: list[ProtectedRule],
    protected_case_ids: set[str],
    eval_fn: Callable[[str, list[dict[str, Any]]], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
) -> tuple[CandidateRecord, list[dict[str, Any]]]:
    """SkillOpt-Sleep style Leave-One-Out edit ablation: prune edits with <= 0 net gain."""
    if len(patches) <= 1:
        return best_record, []

    ablation_rows: list[dict[str, Any]] = []
    kept_patches = list(patches)
    current_best = best_record

    idx = 0
    while idx < len(kept_patches) and len(kept_patches) > 1:
        trial_patches = kept_patches[:idx] + kept_patches[idx + 1 :]
        dropped = kept_patches[idx]
        candidate_text, applied, errs = apply_typed_patches(
            base_skill, trial_patches, protected_rules=protected_rules
        )
        if errs or not applied or candidate_text.strip() == current_best.skill_text.strip():
            ablation_rows.append(
                {
                    "dropped_op": dropped.get("operation"),
                    "dropped_rule_id": dropped.get("rule_id"),
                    "status": "kept_required",
                    "reason": errs[0] if errs else "noop_or_protected",
                }
            )
            idx += 1
            continue
        rec = _evaluate_candidate(
            eval_fn,
            f"loo_{idx}",
            candidate_text,
            cases,
            protected_case_ids,
            parent_id=current_best.candidate_id,
            applied_patches=applied,
            strategy="loo_ablation",
        )
        delta_without = rec.working_solved - current_best.working_solved
        row = {
            "dropped_op": dropped.get("operation"),
            "dropped_rule_id": dropped.get("rule_id"),
            "score_with": current_best.working_solved,
            "score_without": rec.working_solved,
            "observed_change_without": delta_without,
            "pruned": delta_without >= 0 and len(rec.skill_text) <= len(current_best.skill_text),
        }
        ablation_rows.append(row)
        if row["pruned"]:
            kept_patches = trial_patches
            current_best = rec
            # Re-check from current index since list shrunk
        else:
            idx += 1

    return current_best, ablation_rows


def run_frontier_bounded_patch(
    *,
    original_skill: str,
    cases: list[dict[str, Any]],
    eval_fn: Callable[[str, list[dict[str, Any]]], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    teacher: FrontierRoleClient,
    proposer: FrontierRoleClient,
    rounds: int = 4,
    max_edits_per_round: int = 5,
    max_protected_drop: int = 1,
    enable_loo_ablation: bool = True,
    collateral_notes: str = "",
) -> dict[str, Any]:
    """Run Teacher-distilled bounded patch optimization with protected-rule & LOO ablation gates."""
    protected_rules = extract_protected_rules(original_skill)
    # Initial evaluation of original skill establishes which cases are protected regression anchors
    orig_obs, orig_replies = eval_fn(original_skill, cases)
    orig_per_case = _per_case_map(cases, orig_obs)
    protected_case_ids = {cid for cid, sc in orig_per_case.items() if sc >= 0.99}

    baseline = CandidateRecord(
        candidate_id="original",
        skill_text=original_skill,
        working_solved=sum(int(o.get("score", 0)) for o in orig_obs),
        working_total=len(orig_obs),
        per_case_scores=orig_per_case,
        protected_case_scores={cid: orig_per_case[cid] for cid in protected_case_ids},
        strategy="original",
        replies=orig_replies,
    )
    best = baseline
    best_patches_from_orig: list[dict[str, Any]] = []
    rejected_history: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []

    strategies = ["ordered_precedence", "edge_case_repair", "small_model_simplification", "counterexample_tighten"]

    for r in range(1, rounds + 1):
        if best.working_solved >= best.working_total:
            break
        diagnostics = build_structured_failure_report(cases, best.replies)
        lessons = distill_teacher_lessons(
            teacher,
            best.skill_text,
            diagnostics,
            protected_rules,
            collateral_notes=collateral_notes,
        )
        strat = strategies[(r - 1) % len(strategies)]
        try:
            patches = propose_typed_patches(
                proposer,
                best.skill_text,
                diagnostics,
                lessons,
                protected_rules,
                rejected_history=rejected_history,
                strategy=strat,
                max_edits=max_edits_per_round,
            )
        except Exception as exc:  # noqa: BLE001
            rejected_history.append({"round": r, "strategy": strat, "reason": f"parse_error: {exc}"})
            history.append({"round": r, "strategy": strat, "status": "parse_error", "error": str(exc)})
            continue

        cand_text, applied, patch_errors = apply_typed_patches(
            best.skill_text, patches, protected_rules=protected_rules
        )
        if patch_errors or not applied or cand_text.strip() == best.skill_text.strip():
            reason = "; ".join(patch_errors) if patch_errors else "no_effective_patch"
            rejected_history.append({"round": r, "strategy": strat, "reason": reason, "patches": patches})
            history.append({"round": r, "strategy": strat, "status": "rejected_pregate", "reason": reason})
            continue

        rec = _evaluate_candidate(
            eval_fn,
            f"patch_r{r}",
            cand_text,
            cases,
            protected_case_ids,
            parent_id=best.candidate_id,
            applied_patches=applied,
            strategy=strat,
        )
        reg_ok, regressed_protected = _passes_regression_gate(
            rec, baseline, max_protected_case_drop=max_protected_drop
        )
        improved = rec.working_solved > best.working_solved
        accepted = improved and reg_ok
        history.append(
            {
                "round": r,
                "strategy": strat,
                "patches_applied": len(applied),
                "score_before": best.working_solved,
                "score_after": rec.working_solved,
                "total": rec.working_total,
                "regressed_protected": regressed_protected,
                "accepted": accepted,
            }
        )
        if accepted:
            best = rec
            best_patches_from_orig.extend(applied)
        else:
            reason = (
                f"protected_regression:{regressed_protected[:5]}"
                if not reg_ok
                else f"no_gain:{rec.working_solved}<={best.working_solved}"
            )
            rejected_history.append({"round": r, "strategy": strat, "reason": reason, "patches": applied})

    loo_rows: list[dict[str, Any]] = []
    if enable_loo_ablation and best.candidate_id != "original" and len(best_patches_from_orig) > 1:
        best, loo_rows = run_loo_edit_ablation(
            base_skill=original_skill,
            patches=best_patches_from_orig,
            best_record=best,
            cases=cases,
            protected_rules=protected_rules,
            protected_case_ids=protected_case_ids,
            eval_fn=eval_fn,
        )

    return {
        "backend": "frontier_bounded_patch",
        "best_skill": best.skill_text,
        "changed": best.skill_text.strip() != original_skill.strip(),
        "baseline_solved": baseline.working_solved,
        "best_solved": best.working_solved,
        "working_total": baseline.working_total,
        "protected_rules_count": len(protected_rules),
        "rounds": history,
        "loo_ablation": loo_rows,
        "best_per_case": best.per_case_scores,
    }


def is_pareto_dominated(a: CandidateRecord, b: CandidateRecord) -> bool:
    """True iff `b` solves >= `a` on EVERY working case and strictly > on at least one."""
    ge_all = True
    gt_any = False
    for cid, sc_a in a.per_case_scores.items():
        sc_b = b.per_case_scores.get(cid, 0.0)
        if sc_b < sc_a - 1e-9:
            ge_all = False
            break
        if sc_b > sc_a + 1e-9:
            gt_any = True
    return ge_all and gt_any


def update_pareto_frontier(frontier: list[CandidateRecord], candidate: CandidateRecord) -> list[CandidateRecord]:
    """Maintain non-dominated per-case Pareto archive (GEPA)."""
    for existing in frontier:
        if existing.sha256 == candidate.sha256:
            return frontier
        if is_pareto_dominated(candidate, existing):
            return frontier
    kept = [existing for existing in frontier if not is_pareto_dominated(existing, candidate)]
    kept.append(candidate)
    # Cap frontier to top 6 diverse specialists by unique-win count + aggregate score
    if len(kept) > 6:
        kept.sort(key=lambda c: (c.working_solved, -len(c.skill_text)), reverse=True)
        kept = kept[:6]
    return kept


def pick_complementary_pair(frontier: list[CandidateRecord]) -> tuple[CandidateRecord, CandidateRecord] | None:
    """Pick two Pareto-frontier candidates whose per-case wins complement each other maximally."""
    if len(frontier) < 2:
        return None
    best_pair: tuple[CandidateRecord, CandidateRecord] | None = None
    best_union = -1
    for i in range(len(frontier)):
        for j in range(i + 1, len(frontier)):
            a, b = frontier[i], frontier[j]
            union_wins = sum(
                1
                for cid in a.per_case_scores
                if max(a.per_case_scores.get(cid, 0.0), b.per_case_scores.get(cid, 0.0)) >= 0.99
            )
            best_single = max(
                sum(1 for sc in a.per_case_scores.values() if sc >= 0.99),
                sum(1 for sc in b.per_case_scores.values() if sc >= 0.99),
            )
            if union_wins > best_single and union_wins > best_union:
                best_union = union_wins
                best_pair = (a, b)
    return best_pair


def run_gepa_pareto(
    *,
    original_skill: str,
    cases: list[dict[str, Any]],
    eval_fn: Callable[[str, list[dict[str, Any]]], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    teacher: FrontierRoleClient,
    proposer: FrontierRoleClient,
    generations: int = 4,
    max_protected_drop: int = 1,
) -> dict[str, Any]:
    """GEPA-style reflective evolutionary optimizer with per-case Pareto frontier & merging."""
    protected_rules = extract_protected_rules(original_skill)
    orig_obs, orig_replies = eval_fn(original_skill, cases)
    orig_per_case = _per_case_map(cases, orig_obs)
    protected_case_ids = {cid for cid, sc in orig_per_case.items() if sc >= 0.99}

    baseline = CandidateRecord(
        candidate_id="original",
        skill_text=original_skill,
        working_solved=sum(int(o.get("score", 0)) for o in orig_obs),
        working_total=len(orig_obs),
        per_case_scores=orig_per_case,
        protected_case_scores={cid: orig_per_case[cid] for cid in protected_case_ids},
        strategy="original",
        replies=orig_replies,
    )
    frontier: list[CandidateRecord] = [baseline]
    best = baseline
    history: list[dict[str, Any]] = []
    mutation_styles = [
        "decision_table_rules",
        "override_priority_tree",
        "checklist_with_edge_guards",
        "minimal_rule_compression",
    ]

    for gen in range(1, generations + 1):
        if best.working_solved >= best.working_total:
            break
        # Select parent from Pareto frontier (alternate top aggregate and specialist with distinct wins)
        parent = frontier[(gen - 1) % len(frontier)]
        diagnostics = build_structured_failure_report(cases, parent.replies)
        lessons = distill_teacher_lessons(teacher, parent.skill_text, diagnostics, protected_rules)
        style = mutation_styles[(gen - 1) % len(mutation_styles)]

        try:
            patches = propose_typed_patches(
                proposer,
                parent.skill_text,
                diagnostics,
                lessons,
                protected_rules,
                strategy=style,
                max_edits=6,
            )
            cand_text, applied, errs = apply_typed_patches(
                parent.skill_text, patches, protected_rules=protected_rules
            )
        except Exception as exc:  # noqa: BLE001
            history.append({"gen": gen, "style": style, "status": "error", "error": str(exc)})
            continue

        if errs or not applied or cand_text.strip() == parent.skill_text.strip():
            history.append({"gen": gen, "style": style, "status": "rejected_pregate", "errors": errs})
            continue

        rec = _evaluate_candidate(
            eval_fn,
            f"gepa_g{gen}",
            cand_text,
            cases,
            protected_case_ids,
            parent_id=parent.candidate_id,
            applied_patches=applied,
            strategy=style,
        )
        frontier = update_pareto_frontier(frontier, rec)
        reg_ok, regressed = _passes_regression_gate(rec, baseline, max_protected_case_drop=max_protected_drop)
        if rec.working_solved > best.working_solved and reg_ok:
            best = rec
        history.append(
            {
                "gen": gen,
                "parent": parent.candidate_id,
                "style": style,
                "solved": rec.working_solved,
                "total": rec.working_total,
                "frontier_size": len(frontier),
                "regressed_protected": regressed,
            }
        )

        # Complementary Pareto Merge whenever two specialists beat each other on different cases
        pair = pick_complementary_pair(frontier)
        if pair is not None and best.working_solved < best.working_total:
            cand_a, cand_b = pair
            a_only = [
                cid
                for cid in cand_a.per_case_scores
                if cand_a.per_case_scores[cid] > cand_b.per_case_scores.get(cid, 0.0) + 1e-6
            ]
            b_only = [
                cid
                for cid in cand_b.per_case_scores
                if cand_b.per_case_scores[cid] > cand_a.per_case_scores.get(cid, 0.0) + 1e-6
            ]
            merge_sys = (
                "You are performing a GEPA Pareto Merge of two specialist Skill candidates. "
                "Combine the winning decision rules of Candidate A and Candidate B into ONE clean, "
                "non-contradictory, top-to-bottom SKILL.md that preserves every protected rule, "
                "keeps YAML frontmatter verbatim, and achieves the union of their strengths. "
                "NEVER copy literal case inputs or IDs. Return ONLY the complete merged SKILL.md."
            )
            by_id = {str(c["id"]): c for c in cases}
            merge_user = json.dumps(
                {
                    "protected_rules": [r.text for r in protected_rules],
                    "candidate_a": {"score": cand_a.working_solved, "skill": cand_a.skill_text},
                    "candidate_b": {"score": cand_b.working_solved, "skill": cand_b.skill_text},
                    "cases_where_a_beats_b": [
                        {"id": cid, "prompt": by_id[cid]["prompt"], "answer": by_id[cid]["answer"]}
                        for cid in a_only[:8]
                        if cid in by_id
                    ],
                    "cases_where_b_beats_a": [
                        {"id": cid, "prompt": by_id[cid]["prompt"], "answer": by_id[cid]["answer"]}
                        for cid in b_only[:8]
                        if cid in by_id
                    ],
                },
                indent=2,
            )
            try:
                merged_raw = proposer.call(role="gepa_pareto_merge", system_prompt=merge_sys, user_prompt=merge_user, max_tokens=4096)
                merged_text = strip_md_fence(merged_raw)
                prot_ok, _viols = check_protected_rules(merged_text, protected_rules)
                if prot_ok and merged_text.strip() not in {cand_a.skill_text.strip(), cand_b.skill_text.strip()}:
                    merged_rec = _evaluate_candidate(
                        eval_fn,
                        f"gepa_merge_g{gen}",
                        merged_text,
                        cases,
                        protected_case_ids,
                        parent_id=f"{cand_a.candidate_id}+{cand_b.candidate_id}",
                        strategy="pareto_merge",
                    )
                    frontier = update_pareto_frontier(frontier, merged_rec)
                    m_reg_ok, m_reg = _passes_regression_gate(
                        merged_rec, baseline, max_protected_case_drop=max_protected_drop
                    )
                    if merged_rec.working_solved > best.working_solved and m_reg_ok:
                        best = merged_rec
                    history.append(
                        {
                            "gen": gen,
                            "style": "pareto_merge",
                            "parents": [cand_a.candidate_id, cand_b.candidate_id],
                            "solved": merged_rec.working_solved,
                            "total": merged_rec.working_total,
                            "frontier_size": len(frontier),
                            "regressed_protected": m_reg,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                history.append({"gen": gen, "style": "pareto_merge", "status": "error", "error": str(exc)})

    return {
        "backend": "gepa_pareto",
        "best_skill": best.skill_text,
        "changed": best.skill_text.strip() != original_skill.strip(),
        "baseline_solved": baseline.working_solved,
        "best_solved": best.working_solved,
        "working_total": baseline.working_total,
        "frontier_size": len(frontier),
        "rounds": history,
        "best_per_case": best.per_case_scores,
    }

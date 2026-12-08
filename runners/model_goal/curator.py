"""Autonomous Data Curation, Hygiene Scrubbing, Decontamination Firewall & Contrastive Pair Builder.

Implements the data engineering lessons from Cadence-9B + NVIDIA NeMo Curator / Data Designer:
  1. Zero-width & invisible unicode detection/removal (prevents DPO-v1 hidden-char leaks),
  2. Artifact scrubbing (email timestamps, stray Reddit quotes, secret redaction, wall-of-text rejection),
  3. Exact + 8-gram Jaccard test-set decontamination firewall (0% eval overlap),
  4. Strict held-out detector firewall (detectors like Pangram/GPTZero are forbidden in curation/filtering),
  5. Prompt-side input synthesis + NeMo Data Designer spec export (zero synthetic targets when human_targets_only=True),
  6. On-policy contrastive DPO preference pair assembly (chosen = clean human/verified, rejected = on-policy model output).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# Invisible, zero-width, and directional control characters that can silently
# contaminate scraped corpora (e.g., Reddit markdown U+200B) or spoof detectors.
INVISIBLE_UNICODE_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\uffa0]"
)
EMAIL_HEADER_LINE_RE = re.compile(
    r"(?im)^(?:-----Original Message-----|From:|Sent:|To:|Cc:|Bcc:|Subject:|Date:)\s*.*$"
)
EMAIL_TIMESTAMP_RE = re.compile(
    r"(?i)\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+\d{1,2}\s+"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[+-]\d{4}|\s*[A-Z]{2,4})?"
)
QUOTE_PREFIX_RE = re.compile(r"(?m)^\s*(?:>\s*)+")
EM_DASH_RE = re.compile(r"\s*[—–]\s*")
SECRET_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|ykn_[A-Za-z0-9_-]{16,})\b"
)
WHITESPACE_LINE_RE = re.compile(r"[ \t]+")
MULTI_BLANK_RE = re.compile(r"\n{3,}")


class FirewallViolationError(RuntimeError):
    """Raised when a held-out detector or synthetic target violates the curation firewall."""


def count_invisible_unicode(text: str) -> int:
    return len(INVISIBLE_UNICODE_RE.findall(text))


def assert_eval_only_firewall(
    filter_tools: Iterable[str],
    held_out_detectors: Iterable[str],
) -> None:
    held = {d.strip().lower() for d in held_out_detectors if d and d.strip()}
    for tool in filter_tools:
        low = tool.strip().lower()
        if any(det in low for det in held):
            raise FirewallViolationError(
                f"Held-out detector {tool!r} is forbidden in curation/training filtering (held_out={sorted(held)})"
            )


@dataclass
class ScrubStats:
    invisible_chars_removed: int = 0
    email_headers_removed: int = 0
    email_timestamps_removed: int = 0
    quote_prefixes_removed: int = 0
    em_dashes_normalized: int = 0
    secrets_redacted: int = 0


def scrub_text(
    text: str,
    *,
    strip_em_dashes: bool = True,
    strip_email_artifacts: bool = True,
    strip_quote_markers: bool = True,
) -> tuple[str, ScrubStats]:
    stats = ScrubStats()
    out = text.replace("\r\n", "\n").replace("\r", "\n")

    inv = INVISIBLE_UNICODE_RE.findall(out)
    if inv:
        stats.invisible_chars_removed = len(inv)
        out = INVISIBLE_UNICODE_RE.sub("", out)

    if strip_email_artifacts:
        out, n_hdr = EMAIL_HEADER_LINE_RE.subn("", out)
        stats.email_headers_removed = n_hdr
        out, n_ts = EMAIL_TIMESTAMP_RE.subn("", out)
        stats.email_timestamps_removed = n_ts

    if strip_quote_markers:
        out, n_q = QUOTE_PREFIX_RE.subn("", out)
        stats.quote_prefixes_removed = n_q

    if strip_em_dashes:
        out, n_em = EM_DASH_RE.subn(", ", out)
        stats.em_dashes_normalized = n_em

    out, n_sec = SECRET_RE.subn("[REDACTED_SECRET]", out)
    stats.secrets_redacted = n_sec

    lines = [WHITESPACE_LINE_RE.sub(" ", line).strip() for line in out.split("\n")]
    out = MULTI_BLANK_RE.sub("\n\n", "\n".join(lines)).strip()
    return out, stats


def is_wall_of_text(text: str, max_single_paragraph_chars: int = 1200) -> bool:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return len(paragraphs) == 1 and len(paragraphs[0]) > max_single_paragraph_chars


def _word_ngrams(text: str, n: int = 8) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    if len(words) < n:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def _normalize_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.lower()).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def curate_corpus(
    rows: list[dict[str, Any]],
    *,
    held_out_texts: Iterable[str] = (),
    held_out_detectors: Iterable[str] = ("pangram", "gptzero"),
    filter_tools: Iterable[str] = (),
    human_targets_only: bool = True,
    max_source_year: int | None = 2022,
    strip_em_dashes: bool = True,
    min_chars: int = 40,
    max_single_paragraph_chars: int = 1200,
    ngram_size: int = 8,
    max_overlap_jaccard: float = 0.15,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Scrub, provenance-check, deduplicate, and decontaminate a training corpus."""
    assert_eval_only_firewall(filter_tools, held_out_detectors)

    held_hashes: set[str] = set()
    held_ngrams: list[set[tuple[str, ...]]] = []
    for ht in held_out_texts:
        if not ht or not ht.strip():
            continue
        held_hashes.add(_normalize_hash(ht))
        grams = _word_ngrams(ht, ngram_size)
        if grams:
            held_ngrams.append(grams)

    seen_hashes: set[str] = set()
    curated: list[dict[str, Any]] = []
    audit: dict[str, Any] = {
        "input_rows": len(rows),
        "kept_rows": 0,
        "dropped": {
            "synthetic_target_blocked": 0,
            "post_cutoff_year_blocked": 0,
            "too_short": 0,
            "wall_of_text": 0,
            "duplicate": 0,
            "held_out_overlap": 0,
        },
        "scrubbed": {
            "invisible_chars_removed": 0,
            "email_headers_removed": 0,
            "email_timestamps_removed": 0,
            "quote_prefixes_removed": 0,
            "em_dashes_normalized": 0,
            "secrets_redacted": 0,
        },
        "residual_invisible_chars": 0,
    }

    for row in rows:
        is_synth_target = bool(row.get("synthetic_target", False)) or str(
            row.get("target_origin", "human")
        ).lower() in ("synthetic", "model", "llm")
        if human_targets_only and is_synth_target:
            audit["dropped"]["synthetic_target_blocked"] += 1
            continue

        year = row.get("source_year")
        if max_source_year is not None and isinstance(year, int) and year > max_source_year:
            audit["dropped"]["post_cutoff_year_blocked"] += 1
            continue

        raw_target = str(row.get("target") or row.get("completion") or "")
        cleaned_target, stats = scrub_text(raw_target, strip_em_dashes=strip_em_dashes)
        for field_name in audit["scrubbed"]:
            audit["scrubbed"][field_name] += getattr(stats, field_name)

        if len(cleaned_target) < min_chars:
            audit["dropped"]["too_short"] += 1
            continue
        if is_wall_of_text(cleaned_target, max_single_paragraph_chars=max_single_paragraph_chars):
            audit["dropped"]["wall_of_text"] += 1
            continue

        digest = _normalize_hash(cleaned_target)
        if digest in seen_hashes:
            audit["dropped"]["duplicate"] += 1
            continue

        contaminated = digest in held_hashes
        if not contaminated and held_ngrams:
            cand_grams = _word_ngrams(cleaned_target, ngram_size)
            for hgrams in held_ngrams:
                inter = len(cand_grams & hgrams)
                if inter > 0:
                    denom = max(1, min(len(cand_grams), len(hgrams)))
                    if (inter / denom) >= max_overlap_jaccard:
                        contaminated = True
                        break
        if contaminated:
            audit["dropped"]["held_out_overlap"] += 1
            continue

        seen_hashes.add(digest)
        raw_prompt = str(row.get("prompt") or "")
        cleaned_prompt, p_stats = scrub_text(raw_prompt, strip_em_dashes=False)
        audit["scrubbed"]["invisible_chars_removed"] += p_stats.invisible_chars_removed
        audit["scrubbed"]["secrets_redacted"] += p_stats.secrets_redacted

        sys_prompt = row.get("system_prompt")
        if isinstance(sys_prompt, str):
            sys_prompt, s_stats = scrub_text(sys_prompt, strip_em_dashes=False)
            audit["scrubbed"]["invisible_chars_removed"] += s_stats.invisible_chars_removed

        new_row = {
            "id": row.get("id") or f"row-{len(curated) + 1:06d}",
            "source": row.get("source", "unknown"),
            "task_type": row.get("task_type", "rewrite"),
            "system_prompt": sys_prompt,
            "prompt": cleaned_prompt,
            "target": cleaned_target,
            "target_origin": "human" if human_targets_only else row.get("target_origin", "verified"),
            "target_sha256": digest,
        }
        audit["residual_invisible_chars"] += (
            count_invisible_unicode(cleaned_target)
            + count_invisible_unicode(cleaned_prompt)
            + (count_invisible_unicode(sys_prompt) if isinstance(sys_prompt, str) else 0)
        )
        curated.append(new_row)

    audit["kept_rows"] = len(curated)
    if audit["residual_invisible_chars"] != 0:
        raise RuntimeError("Curator invariant violated: non-zero residual invisible unicode")
    return curated, audit


SYSTEM_PROMPT_TEMPLATES: dict[str, tuple[str, ...]] = {
    "email": (
        "You are an account executive writing a brief, direct email to a colleague. Keep every factual detail intact.",
        "Write a clear workplace email with zero filler or corporate clichés.",
    ),
    "essay": (
        "You are an editor writing a grounded op-ed. Open directly with concrete facts and avoid theatrical transitions.",
        "Write a natural essay in plain English for an informed general audience.",
    ),
    "rewrite": (
        "Rewrite the draft below so it sounds like a real person wrote it. Preserve every fact, number, and constraint.",
        "Tighten the wording of this draft without adding slogans, em dashes, or AI filler.",
    ),
    "explanation": (
        "Answer the reader's question clearly and directly, matching natural human forum prose.",
    ),
}


def synthesize_prompt_side_sft_rows(
    curated_rows: list[dict[str, Any]],
    *,
    include_system_prompts: bool = True,
) -> list[dict[str, Any]]:
    """Build chat-formatted SFT rows while keeping targets 100% untouched clean targets."""
    sft_rows: list[dict[str, Any]] = []
    for idx, row in enumerate(curated_rows):
        task_type = str(row.get("task_type") or "rewrite")
        sys_prompt = row.get("system_prompt")
        if include_system_prompts and not sys_prompt:
            templates = SYSTEM_PROMPT_TEMPLATES.get(task_type, SYSTEM_PROMPT_TEMPLATES["rewrite"])
            sys_prompt = templates[idx % len(templates)]

        user_prompt = row.get("prompt") or (
            f"Write a {task_type} covering the core facts below in plain, natural prose."
        )
        messages_prompt: list[dict[str, str]] = []
        if sys_prompt:
            messages_prompt.append({"role": "system", "content": sys_prompt})
        messages_prompt.append({"role": "user", "content": user_prompt})

        sft_rows.append(
            {
                "id": row["id"],
                "task_type": task_type,
                "source": row["source"],
                "prompt": messages_prompt,
                "completion": [{"role": "assistant", "content": row["target"]}],
            }
        )
    return sft_rows


def build_contrastive_dpo_pairs(
    sft_rows: list[dict[str, Any]],
    on_policy_rejections: dict[str, str],
    *,
    format_anchor_pairs: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pair clean preferred targets against on-policy model rejections + format anchors."""
    pairs: list[dict[str, Any]] = []
    skipped_identical = 0
    skipped_missing = 0
    skipped_dirty = 0

    for row in sft_rows:
        rid = str(row["id"])
        rejected_text = on_policy_rejections.get(rid)
        if not rejected_text or not rejected_text.strip():
            skipped_missing += 1
            continue
        chosen_text = row["completion"][0]["content"]
        if count_invisible_unicode(chosen_text) > 0:
            skipped_dirty += 1
            continue
        if _normalize_hash(chosen_text) == _normalize_hash(rejected_text):
            skipped_identical += 1
            continue
        pairs.append(
            {
                "id": rid,
                "pair_kind": "on_policy_contrastive",
                "prompt": row["prompt"],
                "chosen": [{"role": "assistant", "content": chosen_text}],
                "rejected": [{"role": "assistant", "content": rejected_text}],
            }
        )

    anchors_added = 0
    for anchor in format_anchor_pairs or []:
        chosen_text = anchor["chosen"][0]["content"]
        if count_invisible_unicode(chosen_text) > 0:
            skipped_dirty += 1
            continue
        pairs.append(dict(anchor, pair_kind="format_anchor"))
        anchors_added += 1

    summary = {
        "total_pairs": len(pairs),
        "on_policy_pairs": len(pairs) - anchors_added,
        "format_anchor_pairs": anchors_added,
        "skipped_missing_rejection": skipped_missing,
        "skipped_identical": skipped_identical,
        "skipped_dirty_chosen": skipped_dirty,
    }
    return pairs, summary


def build_nemo_data_designer_spec(blueprint: dict[str, Any], seed_jsonl: str) -> dict[str, Any]:
    """Emit a runnable NVIDIA NeMo Data Designer + Curator prompt-side synthesis config."""
    domain = blueprint["domain"]
    human_only = domain == "writing_humanization"
    return {
        "schema_version": "nemo.data_designer.recipe.v1",
        "libraries": ["NVIDIA-NeMo/DataDesigner", "NVIDIA-NeMo/Curator"],
        "seed_dataset": seed_jsonl,
        "human_targets_only": human_only,
        "strict_held_out_detectors": blueprint["gate_contract"].get("strict_held_out_detectors", []),
        "curator_pipeline": [
            {"op": "unicode_invisible_strip", "fail_on_residual": True},
            {"op": "artifact_scrub", "rules": ["email_headers", "email_timestamps", "quote_markers", "secrets"]},
            {"op": "exact_and_ngram_dedup", "ngram_size": 8},
            {"op": "eval_decontamination", "max_jaccard": 0.15},
        ],
        "data_designer_columns": [
            {
                "name": "persona_header",
                "type": "sampler",
                "values": ["direct colleague", "technical editor", "founder update", "subject-matter practitioner"],
            },
            {
                "name": "synthetic_prompt_input",
                "type": "llm_text",
                "role": "prompt_only",
                "instruction": (
                    "Given the clean human target text, synthesize ONLY the realistic user request, factual brief, "
                    "or stiff draft that a user would submit. NEVER rewrite or replace the target text."
                    if human_only
                    else "Synthesize diverse verifiable user prompts, edge cases, and explicit formatting bounds."
                ),
            },
            {
                "name": "system_prompt",
                "type": "llm_text",
                "role": "prompt_only",
                "instruction": "Generate a realistic production app system prompt to prevent OOD chatbot-voice snapback.",
            },
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Curate, scrub, and decontaminate a goal-model corpus.")
    parser.add_argument("--input", required=True, help="Input JSONL with target texts.")
    parser.add_argument("--held-out", default=None, help="Optional JSONL of held-out eval texts for decontamination.")
    parser.add_argument("--out-dir", required=True, help="Output directory for curated SFT JSONL + audit.")
    parser.add_argument("--human-targets-only", action="store_true")
    parser.add_argument("--max-source-year", type=int, default=2022)
    args = parser.parse_args()

    rows = [json.loads(line) for line in Path(args.input).read_text(encoding="utf-8").splitlines() if line.strip()]
    held_texts: list[str] = []
    if args.held_out:
        for line in Path(args.held_out).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            for key in ("text", "target", "prompt", "reference"):
                if isinstance(obj.get(key), str):
                    held_texts.append(obj[key])

    curated, audit = curate_corpus(
        rows,
        held_out_texts=held_texts,
        human_targets_only=args.human_targets_only,
        max_source_year=args.max_source_year if args.human_targets_only else None,
    )
    sft_rows = synthesize_prompt_side_sft_rows(curated, include_system_prompts=True)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "curated.jsonl").write_text(
        "\n".join(json.dumps(r) for r in curated) + ("\n" if curated else ""), encoding="utf-8"
    )
    (out_dir / "sft_train.jsonl").write_text(
        "\n".join(json.dumps(r) for r in sft_rows) + ("\n" if sft_rows else ""), encoding="utf-8"
    )
    (out_dir / "hygiene_audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(f"Curated {audit['kept_rows']}/{audit['input_rows']} rows -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

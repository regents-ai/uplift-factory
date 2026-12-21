"""Pre-tuning data hygiene, entity-group leakage firewall, class-imbalance metric
override, context-length outlier detection, and untuned-baseline retention for
Techtree evaluations.

Pure Python 3 standard library (`uplift.data_hygiene.v1`) so it runs offline
and ships cleanly inside customer rerun bundles. Zero internal COGS/CU keys.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from eval_rigor import (
    assert_no_forbidden_keys,
    audit_split_leakage,
    normalize_text,
)

SCHEMA_VERSION = "uplift.data_hygiene.v1"

DEFAULT_GROUP_KEYS: tuple[str, ...] = (
    "entity_id",
    "group_id",
    "patient_id",
    "subject_id",
    "user_id",
    "customer_id",
    "account_id",
    "repo",
    "repository",
    "document_id",
    "doc_id",
    "thread_id",
    "session_id",
    "cluster_id",
)

DEFAULT_IMBALANCE_RATIO_THRESHOLD = 10.0
DEFAULT_MAJORITY_SHARE_THRESHOLD = 0.90
DEFAULT_CONTEXT_OUTLIER_TOKENS = 32_768
DEFAULT_TRAINING_SEQ_LIMIT_TOKENS = 4_096


def _item_id(item: dict[str, Any], fallback: str) -> str:
    for key in ("id", "case_id", "task_id", "track_id"):
        val = item.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return fallback


def _item_prompt(item: dict[str, Any]) -> str:
    return str(item.get("prompt") or item.get("instruction") or item.get("input") or "")


def _item_label(item: dict[str, Any]) -> str | None:
    for key in ("label", "class", "category_label", "answer", "target"):
        val = item.get(key)
        if val is not None and str(val).strip():
            return normalize_text(str(val))
    return None


def _extract_group_values(
    item: dict[str, Any],
    group_keys: tuple[str, ...],
) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    for key in group_keys:
        val = item.get(key) if key in item else meta.get(key)
        if val is not None and str(val).strip():
            found.append((key, normalize_text(str(val))))
    return found


def estimate_token_count(item: dict[str, Any]) -> int:
    """Conservative offline token estimator (uses explicit `token_count` when present)."""
    explicit = item.get("token_count")
    if isinstance(explicit, int) and not isinstance(explicit, bool) and explicit >= 0:
        return explicit
    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    meta_tok = meta.get("token_count")
    if isinstance(meta_tok, int) and not isinstance(meta_tok, bool) and meta_tok >= 0:
        return meta_tok

    parts = [
        _item_prompt(item),
        str(item.get("context") or ""),
        str(item.get("system") or ""),
        str(item.get("answer") or ""),
    ]
    joined = "\n".join(p for p in parts if p)
    if not joined:
        return 0
    by_chars = math.ceil(len(joined) / 4.0)
    by_words = math.ceil(len(joined.split()) * 1.33)
    return max(by_chars, by_words)


def audit_entity_split_integrity(
    train_items: list[dict[str, Any]],
    held_out_items: list[dict[str, Any]],
    *,
    selection_items: list[dict[str, Any]] | None = None,
    group_keys: tuple[str, ...] = DEFAULT_GROUP_KEYS,
) -> dict[str, Any]:
    """Ensure no entity/group identifier crosses from train/selection into held-out."""
    train_index: dict[tuple[str, str], list[str]] = defaultdict(list)
    selection_index: dict[tuple[str, str], list[str]] = defaultdict(list)
    keys_observed: set[str] = set()

    for idx, item in enumerate(train_items):
        cid = _item_id(item, f"train_{idx}")
        for gkey, gval in _extract_group_values(item, group_keys):
            keys_observed.add(gkey)
            train_index[(gkey, gval)].append(cid)

    for idx, item in enumerate(selection_items or []):
        cid = _item_id(item, f"selection_{idx}")
        for gkey, gval in _extract_group_values(item, group_keys):
            keys_observed.add(gkey)
            selection_index[(gkey, gval)].append(cid)

    overlaps: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str, str]] = set()

    for idx, item in enumerate(held_out_items):
        hid = _item_id(item, f"held_out_{idx}")
        for gkey, gval in _extract_group_values(item, group_keys):
            keys_observed.add(gkey)
            in_train = train_index.get((gkey, gval), [])
            in_sel = selection_index.get((gkey, gval), [])
            if in_train and (gkey, gval, "train") not in seen_pairs:
                seen_pairs.add((gkey, gval, "train"))
                overlaps.append(
                    {
                        "group_key": gkey,
                        "group_value": gval,
                        "source_split": "train",
                        "source_case_ids": sorted(set(in_train)),
                        "held_out_case_ids": [hid],
                    }
                )
            elif in_train:
                for row in overlaps:
                    if (
                        row["group_key"] == gkey
                        and row["group_value"] == gval
                        and row["source_split"] == "train"
                    ):
                        if hid not in row["held_out_case_ids"]:
                            row["held_out_case_ids"].append(hid)
            if in_sel and (gkey, gval, "selection") not in seen_pairs:
                seen_pairs.add((gkey, gval, "selection"))
                overlaps.append(
                    {
                        "group_key": gkey,
                        "group_value": gval,
                        "source_split": "selection",
                        "source_case_ids": sorted(set(in_sel)),
                        "held_out_case_ids": [hid],
                    }
                )
            elif in_sel:
                for row in overlaps:
                    if (
                        row["group_key"] == gkey
                        and row["group_value"] == gval
                        and row["source_split"] == "selection"
                    ):
                        if hid not in row["held_out_case_ids"]:
                            row["held_out_case_ids"].append(hid)

    for row in overlaps:
        row["held_out_case_ids"].sort()
    overlaps.sort(key=lambda r: (r["group_key"], r["group_value"], r["source_split"]))

    return {
        "clean": len(overlaps) == 0,
        "group_keys_observed": sorted(keys_observed),
        "overlap_count": len(overlaps),
        "overlaps": overlaps,
    }


def audit_intra_split_duplicates(
    items: list[dict[str, Any]],
    *,
    split_name: str,
) -> dict[str, Any]:
    """Detect exact and normalized duplicate prompts inside a single split."""
    by_norm: dict[str, list[str]] = defaultdict(list)
    for idx, item in enumerate(items):
        cid = _item_id(item, f"{split_name}_{idx}")
        norm = normalize_text(_item_prompt(item))
        if norm:
            by_norm[norm].append(cid)

    groups = [
        {"case_ids": sorted(ids), "count": len(ids), "prompt_sha256": hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]}
        for norm, ids in by_norm.items()
        if len(ids) > 1
    ]
    groups.sort(key=lambda g: (-g["count"], g["case_ids"]))
    extra_rows = sum(g["count"] - 1 for g in groups)
    total = len(items)
    return {
        "split": split_name,
        "clean": extra_rows == 0,
        "total_items": total,
        "duplicate_group_count": len(groups),
        "redundant_rows": extra_rows,
        "duplicate_rate": round(extra_rows / total, 6) if total else 0.0,
        "groups": groups[:25],
    }


def audit_class_imbalance(
    items: list[dict[str, Any]],
    *,
    imbalance_ratio_threshold: float = DEFAULT_IMBALANCE_RATIO_THRESHOLD,
    majority_share_threshold: float = DEFAULT_MAJORITY_SHARE_THRESHOLD,
) -> dict[str, Any]:
    """Detect class skew and mandate balanced metrics whenever raw accuracy is misleading."""
    labels = [lbl for item in items if (lbl := _item_label(item)) is not None]
    if not labels:
        return {
            "applicable": False,
            "labeled_count": 0,
            "distinct_classes": 0,
            "majority_class": None,
            "minority_class": None,
            "majority_share": None,
            "imbalance_ratio": None,
            "extreme_imbalance": False,
            "raw_accuracy_disallowed": False,
            "recommended_primary_metric": "exact_match",
            "secondary_metrics": [],
            "class_counts": {},
            "metric_override_reason": None,
        }

    counts = Counter(labels)
    distinct = len(counts)
    total = len(labels)
    most_label, most_count = counts.most_common(1)[0]
    least_label, least_count = min(counts.items(), key=lambda kv: (kv[1], kv[0]))
    majority_share = most_count / total
    imbalance_ratio = (most_count / least_count) if least_count > 0 else float("inf")

    # Single-class or discrete low-cardinality skew (distinct <= 50) triggers classification skew guard.
    is_discrete_classification = 2 <= distinct <= 50 and total >= 10
    extreme = bool(
        is_discrete_classification
        and (
            imbalance_ratio >= imbalance_ratio_threshold
            or majority_share >= majority_share_threshold
        )
    )
    single_class_collapse = distinct == 1 and total >= 2

    if extreme:
        reason = (
            f"Class skew {imbalance_ratio:.1f}:1 (majority class {most_label!r} = "
            f"{majority_share * 100:.2f}% of {total} items) makes raw accuracy trivial "
            "via majority-class collapse; require balanced_accuracy / macro_f1."
        )
        primary = "balanced_accuracy"
        secondary = ["macro_f1", "minority_recall"]
    elif single_class_collapse:
        reason = (
            f"Dataset contains only 1 distinct label ({most_label!r}) across {total} items; "
            "accuracy cannot discriminate class boundaries."
        )
        primary = "balanced_accuracy"
        secondary = ["macro_f1"]
    else:
        reason = None
        primary = "exact_match"
        secondary = []

    top_counts = dict(counts.most_common(20))
    return {
        "applicable": True,
        "labeled_count": total,
        "distinct_classes": distinct,
        "majority_class": most_label,
        "minority_class": least_label,
        "majority_share": round(majority_share, 6),
        "imbalance_ratio": round(imbalance_ratio, 4) if math.isfinite(imbalance_ratio) else None,
        "extreme_imbalance": extreme,
        "single_class_collapse": single_class_collapse,
        "raw_accuracy_disallowed": extreme or single_class_collapse,
        "recommended_primary_metric": primary,
        "secondary_metrics": secondary,
        "class_counts": top_counts,
        "metric_override_reason": reason,
    }


def compute_imbalance_metrics(
    y_true: list[str],
    y_pred: list[str],
) -> dict[str, Any]:
    """Compute raw accuracy, balanced accuracy, macro-F1, and per-class recall offline."""
    if len(y_true) != len(y_pred):
        raise ValueError(f"y_true ({len(y_true)}) and y_pred ({len(y_pred)}) must have equal length")
    if not y_true:
        return {
            "n": 0,
            "raw_accuracy": 0.0,
            "balanced_accuracy": 0.0,
            "macro_f1": 0.0,
            "per_class": {},
        }

    norm_true = [normalize_text(str(v)) for v in y_true]
    norm_pred = [normalize_text(str(v)) for v in y_pred]
    classes = sorted(set(norm_true))
    correct = sum(1 for t, p in zip(norm_true, norm_pred) if t == p)
    raw_acc = correct / len(norm_true)

    recalls: list[float] = []
    f1s: list[float] = []
    per_class: dict[str, dict[str, Any]] = {}
    for cls in classes:
        tp = sum(1 for t, p in zip(norm_true, norm_pred) if t == cls and p == cls)
        fn = sum(1 for t, p in zip(norm_true, norm_pred) if t == cls and p != cls)
        fp = sum(1 for t, p in zip(norm_true, norm_pred) if t != cls and p == cls)
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        recalls.append(recall)
        f1s.append(f1)
        per_class[cls] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(f1, 6),
        }

    return {
        "n": len(norm_true),
        "raw_accuracy": round(raw_acc, 6),
        "balanced_accuracy": round(sum(recalls) / len(recalls), 6),
        "macro_f1": round(sum(f1s) / len(f1s), 6),
        "per_class": per_class,
    }


def audit_context_outliers(
    splits: dict[str, list[dict[str, Any]]],
    *,
    outlier_limit_tokens: int = DEFAULT_CONTEXT_OUTLIER_TOKENS,
    training_seq_limit_tokens: int = DEFAULT_TRAINING_SEQ_LIMIT_TOKENS,
) -> dict[str, Any]:
    """Flag >32k token extreme outliers and prompts exceeding the planned sequence window."""
    outliers_32k: list[dict[str, Any]] = []
    over_seq_limit: list[dict[str, Any]] = []
    max_tokens = 0
    total_checked = 0

    for split_name, items in sorted(splits.items()):
        for idx, item in enumerate(items):
            cid = _item_id(item, f"{split_name}_{idx}")
            toks = estimate_token_count(item)
            total_checked += 1
            if toks > max_tokens:
                max_tokens = toks
            if toks > outlier_limit_tokens:
                outliers_32k.append(
                    {"split": split_name, "case_id": cid, "estimated_tokens": toks}
                )
            elif toks > training_seq_limit_tokens:
                over_seq_limit.append(
                    {"split": split_name, "case_id": cid, "estimated_tokens": toks}
                )

    return {
        "clean": len(outliers_32k) == 0,
        "checked_count": total_checked,
        "max_estimated_tokens": max_tokens,
        "outlier_limit_tokens": outlier_limit_tokens,
        "training_seq_limit_tokens": training_seq_limit_tokens,
        "outlier_count": len(outliers_32k),
        "over_training_seq_count": len(over_seq_limit),
        "truncation_risk": len(outliers_32k) > 0,
        "outliers": outliers_32k[:50],
        "over_training_seq": over_seq_limit[:50],
    }


def evaluate_baseline_retention(
    *,
    baseline_score: float,
    candidate_score: float,
    verdict: str,
    selected_candidate: str,
    min_improvement: float = 0.0,
    subgroup_regressions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Enforce untuned-baseline retention whenever tuning fails to beat held-out baseline."""
    delta = round(float(candidate_score) - float(baseline_score), 6)
    regs = subgroup_regressions or []
    regressed = (
        delta <= min_improvement
        or verdict in ("worse", "regression", "not_improved", "inconclusive")
        or any(bool(r.get("statistically_negative")) for r in regs)
    )

    if regressed:
        if delta < 0:
            reason = f"Candidate regressed by {delta:+.4f} vs untuned baseline; retaining untuned baseline."
        elif verdict == "inconclusive":
            reason = "Held-out delta did not clear statistical confidence bar; retaining untuned baseline."
        elif any(bool(r.get("statistically_negative")) for r in regs):
            reason = "Statistically significant subgroup regression detected; retaining untuned baseline."
        else:
            reason = f"Candidate did not beat minimum uplift bar ({min_improvement:+.4f}); retaining untuned baseline."
        return {
            "baseline_retained": True,
            "recommended_artifact": "original",
            "tuning_discarded": selected_candidate != "original",
            "baseline_score": round(float(baseline_score), 6),
            "candidate_score": round(float(candidate_score), 6),
            "delta": delta,
            "retention_reason": reason,
        }

    return {
        "baseline_retained": False,
        "recommended_artifact": selected_candidate,
        "tuning_discarded": False,
        "baseline_score": round(float(baseline_score), 6),
        "candidate_score": round(float(candidate_score), 6),
        "delta": delta,
        "retention_reason": None,
    }


def run_data_hygiene_audit(
    train_items: list[dict[str, Any]],
    held_out_items: list[dict[str, Any]],
    *,
    selection_items: list[dict[str, Any]] | None = None,
    candidate_artifacts: dict[str, str] | None = None,
    group_keys: tuple[str, ...] = DEFAULT_GROUP_KEYS,
    imbalance_ratio_threshold: float = DEFAULT_IMBALANCE_RATIO_THRESHOLD,
    majority_share_threshold: float = DEFAULT_MAJORITY_SHARE_THRESHOLD,
    outlier_limit_tokens: int = DEFAULT_CONTEXT_OUTLIER_TOKENS,
    training_seq_limit_tokens: int = DEFAULT_TRAINING_SEQ_LIMIT_TOKENS,
) -> dict[str, Any]:
    """Execute full pre-tuning data hygiene & leakage audit and return structured receipt."""
    assert_no_forbidden_keys(train_items, "train_items")
    assert_no_forbidden_keys(held_out_items, "held_out_items")
    if selection_items:
        assert_no_forbidden_keys(selection_items, "selection_items")

    selection = selection_items or []
    entity_integrity = audit_entity_split_integrity(
        train_items,
        held_out_items,
        selection_items=selection,
        group_keys=group_keys,
    )
    text_leakage = audit_split_leakage(
        train_items + selection,
        held_out_items,
        candidate_artifacts=candidate_artifacts,
    )
    train_dups = audit_intra_split_duplicates(train_items, split_name="train")
    held_out_dups = audit_intra_split_duplicates(held_out_items, split_name="held_out")
    all_items = train_items + selection + held_out_items
    imbalance = audit_class_imbalance(
        all_items,
        imbalance_ratio_threshold=imbalance_ratio_threshold,
        majority_share_threshold=majority_share_threshold,
    )
    context_outliers = audit_context_outliers(
        {"train": train_items, "selection": selection, "held_out": held_out_items},
        outlier_limit_tokens=outlier_limit_tokens,
        training_seq_limit_tokens=training_seq_limit_tokens,
    )

    hazards: list[dict[str, Any]] = []
    if not entity_integrity["clean"]:
        hazards.append(
            {
                "code": "entity_split_leakage",
                "severity": "blocking",
                "message": (
                    f"{entity_integrity['overlap_count']} entity/group value(s) appear in both "
                    "train/selection and held-out splits."
                ),
            }
        )
    if not text_leakage["clean"]:
        hazards.append(
            {
                "code": "cross_split_text_or_id_leakage",
                "severity": "blocking",
                "message": "Cross-split ID, exact/normalized prompt, 6-gram, candidate leak, or held-out repetition detected.",
            }
        )
    if imbalance["raw_accuracy_disallowed"]:
        hazards.append(
            {
                "code": "extreme_class_imbalance",
                "severity": "metric_override",
                "message": imbalance["metric_override_reason"],
                "required_primary_metric": imbalance["recommended_primary_metric"],
            }
        )
    if context_outliers["truncation_risk"]:
        hazards.append(
            {
                "code": "context_length_outlier",
                "severity": "mitigation_required",
                "message": (
                    f"{context_outliers['outlier_count']} case(s) exceed "
                    f"{outlier_limit_tokens} estimated tokens (max {context_outliers['max_estimated_tokens']})."
                ),
            }
        )
    if not held_out_dups["clean"]:
        hazards.append(
            {
                "code": "held_out_intra_duplicates",
                "severity": "warning",
                "message": (
                    f"{held_out_dups['redundant_rows']} duplicate prompt row(s) detected inside held-out split."
                ),
            }
        )

    blocking_hazards = [h for h in hazards if h["severity"] == "blocking"]
    report = {
        "schema": SCHEMA_VERSION,
        "clean": len(blocking_hazards) == 0 and not context_outliers["truncation_risk"],
        "blocking_clean": len(blocking_hazards) == 0,
        "split_counts": {
            "train": len(train_items),
            "selection": len(selection),
            "held_out": len(held_out_items),
        },
        "recommended_primary_metric": imbalance["recommended_primary_metric"],
        "raw_accuracy_disallowed": imbalance["raw_accuracy_disallowed"],
        "hazards": hazards,
        "blocking_hazard_codes": [h["code"] for h in blocking_hazards],
        "entity_split_integrity": entity_integrity,
        "text_leakage": text_leakage,
        "intra_split_duplicates": {
            "train": train_dups,
            "held_out": held_out_dups,
        },
        "class_imbalance": imbalance,
        "context_outliers": context_outliers,
    }
    assert_no_forbidden_keys(report, "data_hygiene_report")
    return report


def _load_json_items(path: Path) -> list[dict[str, Any]]:
    if path.is_dir():
        items: list[dict[str, Any]] = []
        for file_path in sorted(path.glob("*.json")):
            obj = json.loads(file_path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                obj.setdefault("id", file_path.stem)
                items.append(obj)
        return items
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict) and isinstance(raw.get("cases"), list):
        return [x for x in raw["cases"] if isinstance(x, dict)]
    raise ValueError(f"Unsupported cases payload at {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-tuning data hygiene & leakage audit.")
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--held-out", type=Path, required=True)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--outlier-limit-tokens", type=int, default=DEFAULT_CONTEXT_OUTLIER_TOKENS)
    parser.add_argument("--training-seq-limit-tokens", type=int, default=DEFAULT_TRAINING_SEQ_LIMIT_TOKENS)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    result = run_data_hygiene_audit(
        _load_json_items(args.train),
        _load_json_items(args.held_out),
        selection_items=_load_json_items(args.selection) if args.selection else None,
        outlier_limit_tokens=args.outlier_limit_tokens,
        training_seq_limit_tokens=args.training_seq_limit_tokens,
    )
    payload = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0 if result["blocking_clean"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

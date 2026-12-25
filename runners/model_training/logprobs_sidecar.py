"""Tokenizer-Free, Un-Renormalized Top-K Logprob Sidecar (`logprobs_sidecar_v1`).

Ported from Moonshiner's highest-ROI distillation invariant for Uplift Factory:
- Keys every teacher logprob entry by `(trajectory_id, assistant_turn_index, token_index)`.
- Stores raw integer `token_id`s (never decoded strings) to prevent silent
  re-tokenization shift during KL distillation.
- Preserves raw `float32` logprobs WITHOUT renormalization (`sum(exp(lp)) <= 1.0`)
  so tail mass outside top-K remains intact for reverse/forward KL objectives.
- Records explicit `segment="assistant_generated"` and `system_prompt_sha256`.
- Strictly rejects truncated top-K payloads (`len(top_k) < required_k`), non-finite
  values, positive logprobs, or non-integer token IDs.
- Writes zstd Parquet when `pyarrow` is installed, with a byte-verified
  `.jsonl.gz` fallback using the identical row contract.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "logprobs_sidecar_v1"


class LogprobsSidecarError(ValueError):
    """Raised when a teacher logprob payload violates distillation invariants."""


def _to_f32(val: float) -> float:
    return struct.unpack("!f", struct.pack("!f", float(val)))[0]


def validate_token_logprobs_entry(
    entry: dict[str, Any],
    *,
    required_k: int,
) -> dict[str, Any]:
    """Validate and normalize one assistant-generated token's un-renormalized top-K logprobs."""
    if required_k < 1:
        raise LogprobsSidecarError(f"required_k must be >= 1, got {required_k}")
    tid = str(entry.get("trajectory_id") or "").strip()
    if not tid:
        raise LogprobsSidecarError("trajectory_id is required")
    turn_idx = entry.get("assistant_turn_index")
    tok_idx = entry.get("token_index")
    chosen_id = entry.get("chosen_token_id")
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (turn_idx, tok_idx, chosen_id)):
        raise LogprobsSidecarError("assistant_turn_index, token_index, and chosen_token_id must be non-negative ints")

    segment = str(entry.get("segment") or "assistant_generated")
    if segment != "assistant_generated":
        raise LogprobsSidecarError(
            f"Only assistant_generated tokens belong in distillation sidecars; got {segment!r}"
        )

    top_ids = entry.get("top_token_ids")
    top_lps = entry.get("top_logprobs")
    if not isinstance(top_ids, list) or not isinstance(top_lps, list):
        raise LogprobsSidecarError("top_token_ids and top_logprobs must be lists")
    if len(top_ids) != len(top_lps):
        raise LogprobsSidecarError("top_token_ids and top_logprobs length mismatch")
    if len(top_ids) < required_k:
        raise LogprobsSidecarError(
            f"Truncated top-K logprobs rejected: expected >= {required_k}, got {len(top_ids)}"
        )

    clean_ids: list[int] = []
    clean_lps: list[float] = []
    prob_sum = 0.0
    for tok_id, lp in zip(top_ids[:required_k], top_lps[:required_k]):
        if not isinstance(tok_id, int) or isinstance(tok_id, bool) or tok_id < 0:
            raise LogprobsSidecarError(f"Tokenizer-free invariant violated: non-integer token_id {tok_id!r}")
        if not isinstance(lp, (int, float)) or isinstance(lp, bool) or not math.isfinite(float(lp)):
            raise LogprobsSidecarError(f"Non-finite logprob rejected: {lp!r}")
        lp_f32 = _to_f32(float(lp))
        if lp_f32 > 1e-5:
            raise LogprobsSidecarError(f"Positive logprob rejected: {lp_f32}")
        lp_f32 = min(0.0, lp_f32)
        clean_ids.append(tok_id)
        clean_lps.append(lp_f32)
        prob_sum += math.exp(lp_f32)

    if prob_sum > 1.005:
        raise LogprobsSidecarError(
            f"Invalid logprob mass sum(exp(lp))={prob_sum:.6f} > 1.005 (corrupted or mismatched scale)"
        )

    tail_mass = round(max(0.0, 1.0 - min(1.0, prob_sum)), 6)
    return {
        "trajectory_id": tid,
        "assistant_turn_index": turn_idx,
        "token_index": tok_idx,
        "segment": "assistant_generated",
        "chosen_token_id": chosen_id,
        "top_token_ids": clean_ids,
        "top_logprobs": clean_lps,
        "topk_prob_mass": round(min(1.0, prob_sum), 6),
        "tail_prob_mass": tail_mass,
    }


def write_logprobs_sidecar(
    rows: list[dict[str, Any]],
    out_path: Path,
    *,
    required_k: int,
    teacher_model: str,
    system_prompt: str,
) -> dict[str, Any]:
    """Validate every row and persist as zstd Parquet (if pyarrow present) or `.jsonl.gz`."""
    if not rows:
        raise LogprobsSidecarError("Cannot write empty logprobs sidecar")
    if not teacher_model.strip():
        raise LogprobsSidecarError("teacher_model is required")

    validated = [validate_token_logprobs_entry(r, required_k=required_k) for r in rows]
    sys_sha = "sha256:" + hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
    meta = {
        "schema_version": SCHEMA_VERSION,
        "teacher_model": teacher_model.strip(),
        "required_k": int(required_k),
        "row_count": len(validated),
        "renormalized": False,
        "dtype": "float32",
        "system_prompt_sha256": sys_sha,
    }

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    storage_format = "jsonl.gz"

    if out_path.suffix == ".parquet":
        try:
            import pyarrow as pa  # type: ignore[import-not-found]
            import pyarrow.parquet as pq  # type: ignore[import-not-found]

            table = pa.Table.from_pylist(validated)
            existing_meta = dict(table.schema.metadata or {})
            existing_meta[b"techtree_logprobs_meta"] = json.dumps(meta, sort_keys=True).encode("utf-8")
            table = table.replace_schema_metadata(existing_meta)
            pq.write_table(table, out_path, compression="zstd")
            storage_format = "parquet.zstd"
        except ImportError:
            out_path = out_path.with_suffix(".jsonl.gz")

    if storage_format == "jsonl.gz":
        with gzip.open(out_path, "wt", encoding="utf-8") as gz:
            gz.write(json.dumps({"_meta": meta}, sort_keys=True) + "\n")
            for row in validated:
                gz.write(json.dumps(row, sort_keys=True) + "\n")

    file_sha = "sha256:" + hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {
        **meta,
        "path": str(out_path),
        "storage_format": storage_format,
        "file_sha256": file_sha,
        "mean_topk_prob_mass": round(sum(r["topk_prob_mass"] for r in validated) / len(validated), 6),
    }


def read_logprobs_sidecar(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read a previously written Parquet or `.jsonl.gz` top-K logprob sidecar."""
    path = Path(path)
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq  # type: ignore[import-not-found]

        table = pq.read_table(path)
        meta_raw = (table.schema.metadata or {}).get(b"techtree_logprobs_meta", b"{}")
        return json.loads(meta_raw.decode("utf-8")), table.to_pylist()

    rows: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    with gzip.open(path, "rt", encoding="utf-8") as gz:
        for line in gz:
            rec = json.loads(line)
            if "_meta" in rec and not meta:
                meta = rec["_meta"]
            else:
                rows.append(rec)
    return meta, rows


def compute_topk_kl_divergence(
    student_logprobs_by_id: dict[int, float],
    teacher_row: dict[str, Any],
    *,
    default_student_tail_lp: float = -20.0,
) -> float:
    """Compute tail-preserving truncated KL(P_teacher || P_student) over un-renormalized top-K."""
    kl = 0.0
    for tok_id, t_lp in zip(teacher_row["top_token_ids"], teacher_row["top_logprobs"]):
        p_t = math.exp(float(t_lp))
        s_lp = min(0.0, float(student_logprobs_by_id.get(int(tok_id), default_student_tail_lp)))
        kl += p_t * (float(t_lp) - s_lp)
    return round(max(0.0, kl), 6)

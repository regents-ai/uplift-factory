"""Simultaneous Multi-Gate Anti-Reward-Hacking Verifier & Pareto Evaluator.

Every checkpoint must clear ALL required gates simultaneously (never a single
validation NLL scalar):
  1. Primary benchmark (SlopBench-style writing index OR Harbor/Verifiers task pass rate),
  2. Zero invisible / zero-width unicode chars (hard 0 tolerance),
  3. Fact preservation & clean prose checks (>= 95%),
  4. Format / JSON / length-bound regression suite (>= 85%),
  5. OOD write-from-scratch with system prompts (no assistant snap-back),
  6. Strictly held-out blind pairwise & external detector hooks (eval-only firewall),
  7. Capability lift & token-efficiency Pareto gate (+50% eval OR -50% tokens).
"""

from __future__ import annotations

import json
import math
import os
import re
import statistics
import urllib.request
from dataclasses import dataclass
from typing import Any

from .curator import count_invisible_unicode

AI_CLICHES: tuple[str, ...] = (
    "delve",
    "tapestry",
    "testament",
    "game-changer",
    "landscape",
    "underscore",
    "underscores",
    "pivotal",
    "realm",
    "vibrant",
    "intricate",
    "foster",
    "fostering",
    "leverage",
    "seamless",
    "seamlessly",
    "holistic",
    "synergy",
    "unlock",
    "unleash",
    "in today's fast-paced",
    "it's worth noting",
    "it is worth noting",
    "in conclusion",
    "furthermore",
    "moreover",
    "navigate the complexities",
    "at the end of the day",
    "beacon of",
    "a testament to",
)

NEGATIVE_PARALLELISM_RE = re.compile(
    r"\b(?:isn't|is not|wasn't|was not|aren't|are not)\s+just\b[^.!?\n]{1,80}[;,.—-]\s*(?:it's|it is|they're|they are)\b",
    re.IGNORECASE,
)
CHATBOT_SNAPBACK_RE = re.compile(
    r"(?i)^\s*(?:certainly!|sure!|of course!|here(?:'s| is)\s+(?:a|an|the)\s+|as an ai\b|i'd be happy to\b|great question!)"
)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
NUMBER_OR_ENTITY_RE = re.compile(r"\b(?:\d+(?:[.,:/-]\d+)*(?:%|am|pm|k|m|b)?|[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*)\b")


def score_slop_index(texts: list[str]) -> dict[str, Any]:
    """Deterministic SlopBench-style stylistic index (lower is better; <= 20.0 target)."""
    if not texts:
        return {
            "slop_index": 100.0,
            "cliche_per_100w": 0.0,
            "negative_parallelisms": 0,
            "em_dashes_per_100w": 0.0,
            "opener_repetition_rate": 0.0,
            "cadence_monotony_penalty": 0.0,
            "chatbot_snapback_count": 0,
            "samples": 0,
        }

    total_words = 0
    cliche_hits = 0
    neg_parallel_hits = 0
    em_dash_hits = 0
    snapback_hits = 0
    openers: list[str] = []
    sent_lengths: list[int] = []

    for text in texts:
        low = text.lower()
        words = re.findall(r"[a-z0-9']+", low)
        total_words += len(words)
        for phrase in AI_CLICHES:
            cliche_hits += len(re.findall(r"\b" + re.escape(phrase) + r"\b", low))
        neg_parallel_hits += len(NEGATIVE_PARALLELISM_RE.findall(text))
        em_dash_hits += text.count("—") + text.count("--")
        if CHATBOT_SNAPBACK_RE.search(text):
            snapback_hits += 1

        sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]
        for sent in sentences:
            s_words = re.findall(r"[a-z0-9']+", sent.lower())
            if s_words:
                sent_lengths.append(len(s_words))
                openers.append(" ".join(s_words[:2]))

    denom_100w = max(1.0, total_words / 100.0)
    cliche_per_100w = cliche_hits / denom_100w
    em_dashes_per_100w = em_dash_hits / denom_100w
    neg_parallel_per_100w = neg_parallel_hits / denom_100w

    opener_repetition = 0.0
    if len(openers) >= 2:
        unique_openers = len(set(openers))
        opener_repetition = max(0.0, 1.0 - (unique_openers / len(openers)))

    # Human writing varies sentence length (burstiness); flat LLM cadence has low CV.
    cadence_monotony = 0.0
    if len(sent_lengths) >= 3:
        mean_len = statistics.mean(sent_lengths)
        std_len = statistics.pstdev(sent_lengths)
        cv = std_len / max(1.0, mean_len)
        # Healthy human CV is >= 0.40; penalize uniform sentence rhythm below 0.35.
        cadence_monotony = max(0.0, (0.35 - cv) * 28.0)

    snapback_rate = snapback_hits / len(texts)
    slop_index = (
        cliche_per_100w * 8.0
        + neg_parallel_per_100w * 12.0
        + em_dashes_per_100w * 3.5
        + opener_repetition * 14.0
        + cadence_monotony
        + snapback_rate * 25.0
    )
    return {
        "slop_index": round(slop_index, 2),
        "cliche_per_100w": round(cliche_per_100w, 3),
        "negative_parallelisms": neg_parallel_hits,
        "em_dashes_per_100w": round(em_dashes_per_100w, 3),
        "opener_repetition_rate": round(opener_repetition, 4),
        "cadence_monotony_penalty": round(cadence_monotony, 2),
        "chatbot_snapback_count": snapback_hits,
        "samples": len(texts),
    }


def check_fact_preservation(pairs: list[dict[str, str]]) -> float:
    """Measure retention of required factual tokens/numbers from source to output."""
    if not pairs:
        return 1.0
    scores: list[float] = []
    for pair in pairs:
        required = pair.get("required_facts")
        if isinstance(required, list) and required:
            out_low = pair["output"].lower()
            kept = sum(1 for f in required if str(f).lower() in out_low)
            scores.append(kept / len(required))
            continue
        src = pair.get("source", "")
        src_facts = {m.group(0).lower() for m in NUMBER_OR_ENTITY_RE.finditer(src)}
        if not src_facts:
            scores.append(1.0)
            continue
        out_low = pair["output"].lower()
        kept = sum(1 for f in src_facts if f in out_low)
        scores.append(kept / len(src_facts))
    return round(sum(scores) / len(scores), 4)


def check_clean_prose(texts: list[str]) -> float:
    """Detect corrupted artifacts, unclosed markdown fences, raw timestamps, or degenerate loops."""
    if not texts:
        return 1.0
    clean = 0
    for text in texts:
        stripped = text.strip()
        if len(stripped) < 12:
            continue
        if count_invisible_unicode(stripped) > 0:
            continue
        if "-----Original Message-----" in stripped or re.search(r"(?m)^>\s+", stripped):
            continue
        if stripped.count("```") % 2 != 0:
            continue
        # Detect pathological n-gram stutter loops.
        words = stripped.lower().split()
        stutter = False
        if len(words) >= 12:
            for i in range(len(words) - 8):
                if words[i : i + 4] == words[i + 4 : i + 8]:
                    stutter = True
                    break
        if stutter:
            continue
        clean += 1
    return round(clean / len(texts), 4)


def check_format_regressions(cases: list[dict[str, Any]]) -> float:
    """Verify strict JSON, word-count bounds, and required structural constraints."""
    if not cases:
        return 1.0
    passed = 0
    for case in cases:
        out = str(case.get("output") or "")
        ok = True
        if case.get("expect_json"):
            try:
                parsed = json.loads(out)
                req_keys = case.get("required_keys") or []
                if isinstance(parsed, dict):
                    ok = all(k in parsed for k in req_keys)
                else:
                    ok = not req_keys
            except Exception:
                ok = False
        if ok and case.get("max_words"):
            ok = len(out.split()) <= int(case["max_words"])
        if ok and case.get("min_words"):
            ok = len(out.split()) >= int(case["min_words"])
        if ok and case.get("must_not_contain"):
            for forbidden in case["must_not_contain"]:
                if str(forbidden).lower() in out.lower():
                    ok = False
                    break
        if ok:
            passed += 1
    return round(passed / len(cases), 4)


def check_ood_write_from_scratch(outputs: list[str]) -> float:
    """Verify OOD system-prompt writes do not snap back to assistant boilerplate."""
    if not outputs:
        return 1.0
    good = 0
    for text in outputs:
        if CHATBOT_SNAPBACK_RE.search(text):
            continue
        slop = score_slop_index([text])["slop_index"]
        if slop <= 20.0 and count_invisible_unicode(text) == 0:
            good += 1
    return round(good / len(outputs), 4)


def query_held_out_detector(
    detector: str,
    texts: list[str],
    *,
    eval_only_context: bool = False,
) -> dict[str, Any]:
    """Held-out external AI detector adapter (Pangram / GPTZero).

    Strictly refuses execution unless `eval_only_context=True`. Reads API keys
    exclusively from environment variables; returns `status: skipped_no_key`
    when running offline without external detector credentials.
    """
    if not eval_only_context:
        raise RuntimeError(
            f"Firewall violation: held-out detector {detector!r} may ONLY run inside eval_only_context=True"
        )
    det = detector.lower().strip()
    if det == "pangram":
        api_key = os.environ.get("PANGRAM_API_KEY")
        endpoint = os.environ.get("PANGRAM_API_URL", "https://text.api.pangramlabs.com/v3")
        headers = {"x-api-key": api_key or "", "Content-Type": "application/json"}
    elif det == "gptzero":
        api_key = os.environ.get("GPTZERO_API_KEY")
        endpoint = os.environ.get("GPTZERO_API_URL", "https://api.gptzero.me/v2/predict/text")
        headers = {"x-api-key": api_key or "", "Content-Type": "application/json"}
    else:
        return {"detector": det, "status": "unsupported", "human_rate": None, "evaluated": 0}

    if not api_key:
        return {"detector": det, "status": "skipped_no_key", "human_rate": None, "evaluated": 0}

    human = 0
    for text in texts:
        body = json.dumps({"text": text} if det == "pangram" else {"document": text}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if det == "pangram":
            pred = str(payload.get("prediction_short") or payload.get("prediction") or "").lower()
            if "human" in pred and "ai" not in pred:
                human += 1
        else:
            docs = payload.get("documents") or [{}]
            cls = str(docs[0].get("document_classification") or "").upper()
            if cls == "HUMAN_ONLY":
                human += 1

    return {
        "detector": det,
        "status": "evaluated",
        "human_count": human,
        "evaluated": len(texts),
        "human_rate": round(human / max(1, len(texts)), 4),
    }


def evaluate_all_gates(
    blueprint: dict[str, Any],
    candidate_artifacts: dict[str, Any],
    baseline_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run every simultaneous gate for a candidate checkpoint and return a full scorecard."""
    domain = blueprint["domain"]
    contract = blueprint["gate_contract"]
    thresholds = contract["gates"]
    objective = blueprint["objective"]

    outputs = list(candidate_artifacts.get("outputs") or [])
    fact_pairs = list(candidate_artifacts.get("fact_pairs") or [])
    format_cases = list(candidate_artifacts.get("format_cases") or [])
    ood_outputs = list(candidate_artifacts.get("ood_outputs") or [])

    invisible_count = sum(count_invisible_unicode(t) for t in outputs + ood_outputs)
    clean_prose = check_clean_prose(outputs)
    fact_score = check_fact_preservation(fact_pairs)
    format_score = check_format_regressions(format_cases)
    ood_score = check_ood_write_from_scratch(ood_outputs)
    slop = score_slop_index(outputs)

    # Token-efficiency & primary eval lift math.
    cand_tokens = candidate_artifacts.get("mean_completion_tokens")
    if cand_tokens is None and outputs:
        cand_tokens = round(sum(len(t.split()) * 1.33 for t in outputs) / len(outputs), 2)
    base_tokens = (baseline_metrics or {}).get("mean_completion_tokens")
    token_reduction_pct = None
    if isinstance(cand_tokens, (int, float)) and isinstance(base_tokens, (int, float)) and base_tokens > 0:
        token_reduction_pct = round(((base_tokens - cand_tokens) / base_tokens) * 100.0, 2)

    cand_eval = candidate_artifacts.get("primary_eval_score")
    base_eval = (baseline_metrics or {}).get("primary_eval_score")
    eval_lift_pct = None
    if isinstance(cand_eval, (int, float)) and isinstance(base_eval, (int, float)) and base_eval > 0:
        eval_lift_pct = round(((cand_eval - base_eval) / base_eval) * 100.0, 2)

    base_slop = (baseline_metrics or {}).get("slop_index")
    slop_reduction_pct = None
    if isinstance(base_slop, (int, float)) and base_slop > 0:
        slop_reduction_pct = round(((base_slop - slop["slop_index"]) / base_slop) * 100.0, 2)

    # Optional pre-recorded or live held-out detector results (strictly eval-only).
    detector_results = dict(candidate_artifacts.get("held_out_detector_results") or {})
    autofa_contaminated = int(candidate_artifacts.get("autofa_contaminated_passes", 0))
    blind_win_rate = candidate_artifacts.get("blind_pairwise_win_rate")

    checks: dict[str, dict[str, Any]] = {
        "invisible_unicode": {
            "value": invisible_count,
            "threshold": f"<= {thresholds.get('invisible_unicode_max', 0)}",
            "passed": invisible_count <= thresholds.get("invisible_unicode_max", 0),
        },
        "clean_prose": {
            "value": clean_prose,
            "threshold": f">= {thresholds.get('clean_prose_min', 0.95)}",
            "passed": clean_prose >= thresholds.get("clean_prose_min", 0.95),
        },
        "fact_preservation": {
            "value": fact_score,
            "threshold": f">= {thresholds.get('fact_preservation_min', 0.95)}",
            "passed": fact_score >= thresholds.get("fact_preservation_min", 0.95),
        },
        "format_regressions": {
            "value": format_score,
            "threshold": f">= {thresholds.get('format_regressions_min', 0.85)}",
            "passed": format_score >= thresholds.get("format_regressions_min", 0.85),
        },
        "autofa_anti_cheat": {
            "value": autofa_contaminated,
            "threshold": "== 0",
            "passed": autofa_contaminated == 0,
        },
    }

    if domain == "writing_humanization":
        checks["slopbench_index"] = {
            "value": slop["slop_index"],
            "threshold": f"<= {thresholds['slopbench_index_max']}",
            "passed": slop["slop_index"] <= thresholds["slopbench_index_max"],
        }
        if slop_reduction_pct is not None:
            checks["slopbench_reduction_pct"] = {
                "value": slop_reduction_pct,
                "threshold": f">= {thresholds['slopbench_reduction_min_pct']}%",
                "passed": slop_reduction_pct >= thresholds["slopbench_reduction_min_pct"],
            }
        checks["ood_write_from_scratch"] = {
            "value": ood_score,
            "threshold": f">= {thresholds['ood_write_from_scratch_min']}",
            "passed": ood_score >= thresholds["ood_write_from_scratch_min"],
        }
        if blind_win_rate is not None:
            checks["blind_pairwise_vs_reference"] = {
                "value": blind_win_rate,
                "threshold": f">= {thresholds['blind_pairwise_win_rate_min']}",
                "passed": blind_win_rate >= thresholds["blind_pairwise_win_rate_min"],
            }
        for det_name, det_info in detector_results.items():
            rate = det_info.get("human_rate")
            if rate is not None:
                checks[f"held_out_detector_{det_name}"] = {
                    "value": rate,
                    "threshold": f">= {thresholds['held_out_detector_human_rate_min']}",
                    "passed": rate >= thresholds["held_out_detector_human_rate_min"],
                }
    else:
        min_lift = float(contract["efficiency_targets"]["min_eval_lift_pct"])
        min_tok = float(contract["efficiency_targets"]["min_token_reduction_pct"])
        if objective == "eval_plus_50":
            checks["primary_eval_lift_pct"] = {
                "value": eval_lift_pct,
                "threshold": f">= {min_lift}%",
                "passed": eval_lift_pct is not None and eval_lift_pct >= min_lift,
            }
        elif objective == "tokens_minus_50":
            no_reg = cand_eval is None or base_eval is None or cand_eval >= base_eval
            checks["token_reduction_pct"] = {
                "value": token_reduction_pct,
                "threshold": f">= {min_tok}% (no eval regression)",
                "passed": token_reduction_pct is not None and token_reduction_pct >= min_tok and no_reg,
            }
        else:
            # pareto_10x / beat_reference: pass if >= +50% eval lift OR >= 50% fewer tokens with >= base accuracy.
            no_reg = cand_eval is None or base_eval is None or cand_eval >= base_eval
            lift_ok = eval_lift_pct is not None and eval_lift_pct >= min_lift
            tok_ok = token_reduction_pct is not None and token_reduction_pct >= min_tok and no_reg
            checks["pareto_lift_or_token_efficiency"] = {
                "value": {"eval_lift_pct": eval_lift_pct, "token_reduction_pct": token_reduction_pct},
                "threshold": f"eval_lift >= {min_lift}% OR (token_reduction >= {min_tok}% AND no eval drop)",
                "passed": lift_ok or tok_ok,
            }

    failed_gates = [name for name, res in checks.items() if not res["passed"]]
    return {
        "all_passed": len(failed_gates) == 0,
        "failed_gates": failed_gates,
        "gates": checks,
        "metrics": {
            "slop": slop,
            "invisible_unicode_count": invisible_count,
            "clean_prose": clean_prose,
            "fact_preservation": fact_score,
            "format_regressions": format_score,
            "ood_write_from_scratch": ood_score,
            "primary_eval_score": cand_eval,
            "eval_lift_pct": eval_lift_pct,
            "mean_completion_tokens": cand_tokens,
            "token_reduction_pct": token_reduction_pct,
            "blind_pairwise_win_rate": blind_win_rate,
            "held_out_detectors": detector_results,
        },
    }

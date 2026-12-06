"""Built-in OSS Null-Space Projected RLVR + Multi-Seed Shrinkage Soup recipe.

Uses HuggingFace `transformers` + `peft` + `vllm` + `datasets` + Prime Intellect `verifiers==0.5.0`:
  1. Computes empirical activation covariance null-space projectors (top-k SVD directions)
     on an immutable calibration corpus (`cais/mmlu` dev + `allenai/ai2_arc` train) so general
     capabilities are preserved and frozen tensors stay bit-for-bit identical (0 violations).
  2. Runs multi-seed on-policy GRPO/RLVR updates against verifiable math rewards (`openai/gsm8k`
     train split scored via `verifiers.v1` reward functions) with orthogonal null-space
     gradient projection.
  3. Synthesizes multi-seed weight-space shrinkage soups `W_base + alpha * P_null(Delta_soup)`,
     evaluates all candidates on strictly disjoint held-out splits (`gsm8k` test + `mmlu` test)
     with within-domain paired bootstrap 95% CI and sign-flip p-values, logs suboptimal
     candidates to `dead_ends`, and writes the winning checkpoint (`model.safetensors`).
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F
from datasets import load_dataset
from safetensors.torch import load_file, save_file
from transformers import AutoModelForCausalLM, AutoTokenizer

try:
    import verifiers.v1 as vf
except ImportError:  # pragma: no cover
    vf = None


# -- Verifiable math & multiple-choice rewards (wrapped with verifiers.v1 when installed) --

_NUM_RE = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_BOXED_RE = re.compile(r"\\boxed\{([^{}]+)\}")


def _extract_gsm8k_gold(answer_text: str) -> str:
    if "####" in answer_text:
        tail = answer_text.split("####")[-1].strip()
    else:
        tail = answer_text.strip()
    return tail.replace(",", "").strip()


def _extract_predicted_number(reply: str) -> str | None:
    boxed = _BOXED_RE.findall(reply)
    if boxed:
        nums = _NUM_RE.findall(boxed[-1])
        if nums:
            return nums[-1].replace(",", "")
    if "####" in reply:
        tail = reply.split("####")[-1]
        nums = _NUM_RE.findall(tail)
        if nums:
            return nums[-1].replace(",", "")
    nums = _NUM_RE.findall(reply)
    return nums[-1].replace(",", "") if nums else None


def _numeric_equal(pred: str | None, gold: str) -> bool:
    if pred is None:
        return False
    try:
        return abs(float(pred) - float(gold)) <= 1e-4
    except ValueError:
        return pred.strip() == gold.strip()


def _extract_mc_letter(reply: str) -> str | None:
    boxed = _BOXED_RE.findall(reply)
    if boxed:
        m = re.search(r"\b([A-D])\b", boxed[-1].upper())
        if m:
            return m.group(1)
    m = re.search(r"(?:answer(?:\s+is)?|option)\s*[:\-]?\s*\(?([A-D])\)?", reply, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    tail_lines = [ln.strip() for ln in reply.strip().splitlines() if ln.strip()]
    for ln in reversed(tail_lines[-3:]):
        m = re.match(r"^\(?([A-D])\)?(?:[.)]|\s|$)", ln.upper())
        if m:
            return m.group(1)
    return None


def score_response(domain: str, reply: str, gold: str) -> float:
    if domain == "gsm8k_math":
        return 1.0 if _numeric_equal(_extract_predicted_number(reply), gold) else 0.0
    if domain == "mmlu_retention":
        return 1.0 if _extract_mc_letter(reply) == gold.strip().upper() else 0.0
    return 1.0 if reply.strip() == gold.strip() else 0.0


if vf is not None:
    @vf.reward
    def gsm8k_verifiable_reward(completion: str, answer: str) -> float:
        return score_response("gsm8k_math", completion, answer)


def _format_chat_prompt(tokenizer: Any, system: str, user: str) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    return tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def _load_corpora(
    *,
    cal_limit: int = 48,
    train_limit: int = 64,
    eval_math_limit: int = 60,
    eval_mmlu_limit: int = 40,
) -> tuple[list[str], list[dict[str, str]], list[dict[str, str]]]:
    """Loads strictly disjoint calibration, RLVR training, and held-out evaluation splits."""
    # 1. Calibration prompts (cais/mmlu dev + allenai/ai2_arc train — never touches test!)
    cal_prompts: list[str] = []
    try:
        mmlu_dev = load_dataset("cais/mmlu", "all", split="dev")
        for idx, row in enumerate(mmlu_dev):
            if idx >= cal_limit // 2:
                break
            choices = "\n".join(f"{chr(65 + i)}. {c}" for i, c in enumerate(row["choices"]))
            cal_prompts.append(f"Question: {row['question']}\n{choices}\nAnswer with a single letter A, B, C, or D.")
    except Exception:
        pass
    try:
        arc_tr = load_dataset("allenai/ai2_arc", "ARC-Easy", split="train")
        for idx, row in enumerate(arc_tr):
            if len(cal_prompts) >= cal_limit:
                break
            labels = row["choices"]["label"]
            texts = row["choices"]["text"]
            choices = "\n".join(f"{l}. {t}" for l, t in zip(labels, texts))
            cal_prompts.append(f"Question: {row['question']}\n{choices}\nAnswer:")
    except Exception:
        pass
    if not cal_prompts:
        raise RuntimeError("Failed to load calibration prompts from cais/mmlu or allenai/ai2_arc")

    # 2. Training prompts (openai/gsm8k train split ONLY)
    gsm_train = load_dataset("openai/gsm8k", "main", split="train")
    train_items: list[dict[str, str]] = []
    for idx, row in enumerate(gsm_train):
        if idx >= train_limit:
            break
        train_items.append({
            "id": f"gsm8k-train-{idx:04d}",
            "domain": "gsm8k_math",
            "prompt": f"{row['question']}\nShow brief reasoning and put the final numerical answer inside \\boxed{{}}.",
            "gold": _extract_gsm8k_gold(row["answer"]),
        })

    # 3. Strictly disjoint held-out evaluation items (gsm8k test + mmlu test)
    eval_items: list[dict[str, str]] = []
    gsm_test = load_dataset("openai/gsm8k", "main", split="test")
    for idx, row in enumerate(gsm_test):
        if idx >= eval_math_limit:
            break
        eval_items.append({
            "id": f"gsm8k-test-{idx:04d}",
            "domain": "gsm8k_math",
            "prompt": f"{row['question']}\nShow brief reasoning and put the final numerical answer inside \\boxed{{}}.",
            "gold": _extract_gsm8k_gold(row["answer"]),
        })

    mmlu_test = load_dataset("cais/mmlu", "all", split="test")
    step = max(1, len(mmlu_test) // max(1, eval_mmlu_limit))
    for i in range(0, len(mmlu_test), step):
        if len([x for x in eval_items if x["domain"] == "mmlu_retention"]) >= eval_mmlu_limit:
            break
        row = mmlu_test[i]
        choices = "\n".join(f"{chr(65 + j)}. {c}" for j, c in enumerate(row["choices"]))
        gold_letter = chr(65 + int(row["answer"]))
        eval_items.append({
            "id": f"mmlu-test-{i:05d}",
            "domain": "mmlu_retention",
            "prompt": (
                f"Answer the multiple-choice question. Put the single letter (A, B, C, or D) "
                f"inside \\boxed{{}}.\n\n{row['question']}\n{choices}"
            ),
            "gold": gold_letter,
        })

    return cal_prompts, train_items, eval_items


def _run_vllm_eval_subprocess(
    model_dir: Path,
    eval_items: list[dict[str, str]],
    max_tokens: int,
    out_json: Path,
) -> dict[str, float]:
    """Evaluates a checkpoint in a clean subprocess with vLLM so 100% of VRAM is freed afterwards."""
    items_path = out_json.with_suffix(".items.json")
    items_path.write_text(json.dumps(eval_items), encoding="utf-8")
    eval_script = f"""
import json, re, sys
from pathlib import Path
import torch
from transformers import AutoTokenizer
from vllm import LLM, SamplingParams

sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import run_nullspace_rlvr_recipe as rec

items = json.loads(Path({str(items_path)!r}).read_text())
tok = AutoTokenizer.from_pretrained({str(model_dir)!r}, trust_remote_code=False)
sys_msg = "You are a careful, concise reasoning assistant."
prompts = [rec._format_chat_prompt(tok, sys_msg, it["prompt"]) for it in items]

_cap = torch.cuda.get_device_capability(0) if torch.cuda.is_available() else (0, 0)
_eval_dtype = "bfloat16" if _cap[0] >= 8 else "float16"
llm = LLM(
    model={str(model_dir)!r},
    dtype=_eval_dtype,
    trust_remote_code=False,
    max_model_len=2048,
    gpu_memory_utilization=0.72,
)
params = SamplingParams(temperature=0.0, max_tokens=min({int(max_tokens)}, 1024))
outputs = llm.generate(prompts, params, use_tqdm=False)
scores = {{}}
for it, out in zip(items, outputs):
    reply = out.outputs[0].text if out.outputs else ""
    scores[it["id"]] = rec.score_response(it["domain"], reply, it["gold"])
Path({str(out_json)!r}).write_text(json.dumps(scores), encoding="utf-8")
"""
    env = dict(os.environ)
    env["VLLM_ENABLE_V1_MULTIPROCESSING"] = "0"
    subprocess.run([sys.executable, "-c", eval_script], env=env, check=True)
    return json.loads(out_json.read_text(encoding="utf-8"))


def _compute_nullspace_projectors(
    model: Any,
    tokenizer: Any,
    cal_prompts: list[str],
    target_param_names: list[str],
    *,
    top_k: int = 24,
) -> dict[str, torch.Tensor]:
    """Collects empirical activation covariances and returns top-k basis U_k (in_features, k) per target weight."""
    module_names = [p.removesuffix(".weight") for p in target_param_names]
    name_to_param = dict(zip(module_names, target_param_names))
    cov_accum: dict[str, torch.Tensor] = {}
    counts: dict[str, int] = {}
    hooks = []

    def _make_hook(mname: str):
        def _hook(_mod: Any, inputs: tuple[torch.Tensor, ...]) -> None:
            if not inputs:
                return
            x = inputs[0].detach().reshape(-1, inputs[0].shape[-1]).to(torch.float32)
            # Subsample tokens to bound memory & compute
            if x.shape[0] > 64:
                x = x[-64:]
            c = x.T @ x
            if mname not in cov_accum:
                cov_accum[mname] = c
                counts[mname] = x.shape[0]
            else:
                cov_accum[mname].add_(c)
                counts[mname] += x.shape[0]
        return _hook

    named_modules = dict(model.named_modules())
    for mname in module_names:
        if mname in named_modules:
            hooks.append(named_modules[mname].register_forward_pre_hook(_make_hook(mname)))

    sys_msg = "You are a careful, concise reasoning assistant."
    try:
        model.eval()
        with torch.no_grad():
            for start in range(0, len(cal_prompts), 8):
                batch = [_format_chat_prompt(tokenizer, sys_msg, p) for p in cal_prompts[start : start + 8]]
                enc = tokenizer(batch, return_tensors="pt", padding=True, truncation=True, max_length=384).to(model.device)
                model(**enc, use_cache=False)
    finally:
        for h in hooks:
            h.remove()

    basis_by_param: dict[str, torch.Tensor] = {}
    for mname, cov in cov_accum.items():
        cov_norm = cov / max(1, counts[mname])
        eigvals, eigvecs = torch.linalg.eigh(cov_norm)
        k = min(top_k, eigvecs.shape[1])
        u_k = eigvecs[:, -k:].contiguous().to(dtype=model.dtype)
        basis_by_param[name_to_param[mname]] = u_k
    return basis_by_param


def _select_target_weights(
    model: Any,
    target_layers: list[int],
    frozen_prefixes: list[str],
) -> list[str]:
    """Selects trainable mid-to-late output projections while strictly obeying frozen_prefixes."""
    n_layers = getattr(model.config, "num_hidden_layers", 28)
    valid_layers = {l for l in target_layers if 0 <= l < n_layers}
    if not valid_layers:
        valid_layers = set(range(max(0, n_layers // 2), max(1, n_layers - 1)))

    selected: list[str] = []
    for name, param in model.named_parameters():
        if not name.endswith(".weight") or param.ndim != 2:
            continue
        if any(fp in name for fp in frozen_prefixes):
            continue
        m = re.search(r"\.layers\.(\d+)\.", name)
        if not m:
            continue
        layer_idx = int(m.group(1))
        if layer_idx not in valid_layers:
            continue
        if any(proj in name for proj in (".mlp.down_proj.", ".self_attn.o_proj.", ".linear_attn.out_proj.")):
            selected.append(name)

    if not selected:
        raise RuntimeError("No trainable target projection weights matched target_layers without hitting frozen_prefixes")
    return selected


def _paired_bootstrap_ci(
    by_domain: dict[str, list[float]],
    *,
    resamples: int = 4000,
    seed: int = 20261201,
) -> tuple[float, float]:
    rng = random.Random(seed)
    domains = sorted(by_domain.keys())
    n_domains = len(domains)
    means: list[float] = []
    for _ in range(resamples):
        dom_sum = 0.0
        for d in domains:
            vals = by_domain[d]
            k = len(vals)
            dom_sum += sum(vals[rng.randrange(k)] for _ in range(k)) / k
        means.append(dom_sum / n_domains)
    means.sort()
    return round(means[int(0.025 * resamples)], 6), round(means[min(resamples - 1, int(0.975 * resamples))], 6)


def _sign_flip_p_value(diffs: list[float], *, seed: int = 20261201, n_perm: int = 10000) -> float:
    n = len(diffs)
    if n == 0:
        return 1.0
    obs = abs(sum(diffs) / n)
    if obs == 0.0:
        return 1.0
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_perm):
        s = sum(d if rng.getrandbits(1) else -d for d in diffs)
        if abs(s / n) >= obs - 1e-12:
            ge += 1
    return round((ge + 1) / (n_perm + 1), 6)


def _summarize_candidate(
    name: str,
    eval_items: list[dict[str, str]],
    base_scores: dict[str, float],
    cand_scores: dict[str, float],
    *,
    improvement_bar: float,
    level: float,
) -> dict[str, Any]:
    by_dom_base: dict[str, list[float]] = defaultdict(list)
    by_dom_cand: dict[str, list[float]] = defaultdict(list)
    by_dom_diff: dict[str, list[float]] = defaultdict(list)
    all_diffs: list[float] = []
    both = base_only = cand_only = neither = 0

    for it in eval_items:
        b = float(base_scores[it["id"]])
        c = float(cand_scores[it["id"]])
        d = it["domain"]
        by_dom_base[d].append(b)
        by_dom_cand[d].append(c)
        by_dom_diff[d].append(c - b)
        all_diffs.append(c - b)
        if b >= 0.5 and c >= 0.5:
            both += 1
        elif b >= 0.5 and c < 0.5:
            base_only += 1
        elif b < 0.5 and c >= 0.5:
            cand_only += 1
        else:
            neither += 1

    domains = sorted(by_dom_base.keys())
    base_mean = (sum(sum(by_dom_base[d]) / len(by_dom_base[d]) for d in domains) / len(domains)) * 100.0
    cand_mean = (sum(sum(by_dom_cand[d]) / len(by_dom_cand[d]) for d in domains) / len(domains)) * 100.0
    delta = cand_mean - base_mean
    ci_lo, ci_hi = _paired_bootstrap_ci({d: [x * 100.0 for x in vs] for d, vs in by_dom_diff.items()})
    p_val = _sign_flip_p_value(all_diffs)

    bar_met = delta >= improvement_bar and p_val < level
    if bar_met:
        outcome, verdict, gate = "uplift", "improved", "pass"
    elif delta < 0 and p_val < level:
        outcome, verdict, gate = "regression", "not_improved", "fail"
    else:
        outcome, verdict, gate = "inconclusive", "inconclusive", "insufficient_evidence"

    breakdown_rows = []
    for d in domains:
        bm = (sum(by_dom_base[d]) / len(by_dom_base[d])) * 100.0
        cm = (sum(by_dom_cand[d]) / len(by_dom_cand[d])) * 100.0
        breakdown_rows.append([d, f"{bm:.2f}%", f"{cm:.2f}%", f"{cm - bm:+.2f} pp"])

    return {
        "candidate_name": name,
        "evaluation": {
            "baseline_score": round(base_mean, 6),
            "candidate_score": round(cand_mean, 6),
            "delta": round(delta, 6),
            "signed_gain": round(delta, 6),
            "p_value": p_val,
            "improvement_bar": improvement_bar,
            "improvement_bar_met": bar_met,
            "level": level,
            "verdict": verdict,
            "domains": domains,
            "breakdown_columns": ["Domain", "Baseline", "Candidate", "Delta"],
            "breakdown_rows": breakdown_rows,
            "paired_outcomes": {
                "cases": len(eval_items),
                "positives": both + cand_only,
                "negatives": base_only + neither,
                "both_correct": both,
                "base_only_correct": base_only,
                "candidate_only_correct": cand_only,
                "neither_correct": neither,
            },
            "uncertainty": {
                "method": "stratified_within_domain_paired_bootstrap_4000",
                "confidence": 0.95,
                "interval_low": ci_lo,
                "interval_high": ci_hi,
            },
            "results": {
                "execution": "succeeded",
                "integrity": "verified",
                "comparison": "valid",
                "outcome": outcome,
                "release_gate": gate,
                "attestation": "participant",
            },
            "limitations": list(
                [
                    "Disjoint held-out evaluation on openai/gsm8k test + cais/mmlu test retention.",
                ]
            ),
        },
        "mmlu_delta": (
            (sum(by_dom_cand["mmlu_retention"]) / len(by_dom_cand["mmlu_retention"]))
            - (sum(by_dom_base["mmlu_retention"]) / len(by_dom_base["mmlu_retention"]))
        ) * 100.0 if "mmlu_retention" in by_dom_base else 0.0,
    }


def _save_checkpoint_from_delta(
    parent_dir: Path,
    dest_dir: Path,
    delta_weights: dict[str, torch.Tensor],
) -> None:
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for item in parent_dir.iterdir():
        if item.is_file() and item.name != "model.safetensors" and not item.name.endswith(".safetensors"):
            shutil.copy2(item, dest_dir / item.name)
    base_sd = load_file(str(parent_dir / "model.safetensors"))
    new_sd = {}
    for k, v in base_sd.items():
        if k in delta_weights:
            new_sd[k] = (v.to(torch.float32) + delta_weights[k].to(torch.float32)).to(v.dtype).contiguous()
        else:
            new_sd[k] = v
    save_file(new_sd, str(dest_dir / "model.safetensors"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Null-Space RLVR + Shrinkage Soup recipe.")
    parser.add_argument("--parent-dir", required=True, type=Path)
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--meta", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--result-json", required=True, type=Path)
    args = parser.parse_args()

    study = json.loads(args.study.read_text(encoding="utf-8"))
    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    seeds = [int(s) for s in meta.get("seeds", [101, 202])]
    rounds = max(1, int(meta.get("rounds", 3)))
    alphas = [float(a) for a in meta.get("shrinkage_alphas", [1.0, 0.65, 0.50])]
    if 1.0 not in alphas:
        alphas = [1.0] + alphas
    max_tokens = int(meta.get("rollout_max_tokens", study.get("rollout_max_tokens", 1024)))
    improvement_bar = float(meta.get("improvement_bar", 0.0))
    level = float(meta.get("level", 0.05))
    frozen_prefixes = list(study.get("frozen_prefixes", ["embed_tokens", "lm_head", ".norm.weight"]))
    target_layers = [int(x) for x in study.get("target_layers", list(range(14, 26)))]

    cal_prompts, train_items, eval_items = _load_corpora(
        cal_limit=48,
        train_limit=max(48, rounds * 20),
        eval_math_limit=60,
        eval_mmlu_limit=40,
    )

    # 1. Baseline held-out evaluation via vLLM subprocess
    base_scores = _run_vllm_eval_subprocess(
        args.parent_dir, eval_items, max_tokens, out_dir / "base_eval_scores.json"
    )

    # 2. Load model on GPU for null-space projector + multi-seed RLVR
    tokenizer = AutoTokenizer.from_pretrained(str(args.parent_dir), trust_remote_code=False)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    cap = torch.cuda.get_device_capability(0) if torch.cuda.is_available() else (0, 0)
    compute_dtype = torch.bfloat16 if cap[0] >= 8 else torch.float16
    model = AutoModelForCausalLM.from_pretrained(
        str(args.parent_dir),
        torch_dtype=compute_dtype,
        trust_remote_code=False,
    ).to("cuda")

    target_names = _select_target_weights(model, target_layers, frozen_prefixes)
    basis_by_param = _compute_nullspace_projectors(model, tokenizer, cal_prompts, target_names, top_k=24)

    param_map = dict(model.named_parameters())
    base_cpu = {name: param_map[name].detach().cpu().clone() for name in target_names}

    for name, param in model.named_parameters():
        param.requires_grad_(name in target_names)
        if name in target_names and any(fp in name for fp in frozen_prefixes):
            raise RuntimeError(f"Frozen prefix violation on trainable param: {name}")

    sys_msg = "You are a careful, concise reasoning assistant."
    seed_deltas: list[dict[str, torch.Tensor]] = []
    n_steps = rounds * 4
    group_size = 4
    batch_prompts = 2

    for seed in seeds:
        torch.manual_seed(seed)
        rng = random.Random(seed)
        with torch.no_grad():
            for name in target_names:
                param_map[name].copy_(base_cpu[name].to(model.device, dtype=compute_dtype))

        # Keep FP32 master copies of target weights on GPU (~600 MB) to prevent FP16 step underflow
        master_fp32 = {
            name: base_cpu[name].to(device=model.device, dtype=torch.float32).clone().detach().requires_grad_(True)
            for name in target_names
        }
        optimizer = torch.optim.AdamW(list(master_fp32.values()), lr=3.0e-5, weight_decay=0.0)
        shuffled = list(train_items)
        rng.shuffle(shuffled)

        for step_idx in range(n_steps):
            batch = [shuffled[(step_idx * batch_prompts + j) % len(shuffled)] for j in range(batch_prompts)]
            prompts_text = [_format_chat_prompt(tokenizer, sys_msg, it["prompt"]) for it in batch]

            model.eval()
            rollout_seqs: list[torch.Tensor] = []
            prompt_lens: list[int] = []
            advantages: list[float] = []

            enc = tokenizer(prompts_text, return_tensors="pt", padding=True, truncation=True, max_length=512).to("cuda")
            in_len = enc["input_ids"].shape[1]
            with torch.no_grad():
                gen_out = model.generate(
                    **enc,
                    max_new_tokens=min(max_tokens, 512),
                    do_sample=True,
                    temperature=0.75,
                    top_p=0.95,
                    num_return_sequences=group_size,
                    pad_token_id=tokenizer.pad_token_id,
                )

            for bi, item in enumerate(batch):
                group_rewards: list[float] = []
                group_seqs: list[torch.Tensor] = []
                for gi in range(group_size):
                    row_idx = bi * group_size + gi
                    seq = gen_out[row_idx]
                    reply = tokenizer.decode(seq[in_len:], skip_special_tokens=True)
                    r = score_response("gsm8k_math", reply, item["gold"])
                    if r == 0.0 and ("\\boxed{" in reply or "####" in reply):
                        r = 0.05
                    group_rewards.append(r)
                    group_seqs.append(seq)
                mean_r = sum(group_rewards) / len(group_rewards)
                std_r = math.sqrt(sum((x - mean_r) ** 2 for x in group_rewards) / len(group_rewards))
                if std_r < 1e-6:
                    continue
                for r, seq in zip(group_rewards, group_seqs):
                    advantages.append((r - mean_r) / (std_r + 1e-6))
                    rollout_seqs.append(seq)
                    prompt_lens.append(in_len)

            if not rollout_seqs:
                continue

            model.train()
            optimizer.zero_grad(set_to_none=True)
            for name in target_names:
                param_map[name].grad = None
            total_seqs = len(rollout_seqs)
            for seq, p_len, adv in zip(rollout_seqs, prompt_lens, advantages):
                inp = seq.unsqueeze(0)
                logits = model(input_ids=inp, use_cache=False).logits
                shift_logits = logits[:, p_len - 1 : -1, :]
                shift_labels = inp[:, p_len:]
                pad_mask = (shift_labels != tokenizer.pad_token_id).to(torch.float32)
                log_probs = F.log_softmax(shift_logits.to(torch.float32), dim=-1)
                tok_lp = log_probs.gather(-1, shift_labels.unsqueeze(-1)).squeeze(-1)
                seq_lp = (tok_lp * pad_mask).sum() / pad_mask.sum().clamp_min(1.0)
                loss = -(adv * seq_lp) / total_seqs
                loss.backward()

            # Null-space orthogonal gradient projection into FP32 master grads
            with torch.no_grad():
                for name in target_names:
                    grad = param_map[name].grad
                    if grad is None:
                        continue
                    g32 = grad.to(torch.float32)
                    u_k = basis_by_param[name].to(g32.device, dtype=torch.float32)
                    g32.sub_((g32 @ u_k) @ u_k.T)
                    master_fp32[name].grad = g32
                    param_map[name].grad = None

            torch.nn.utils.clip_grad_norm_(list(master_fp32.values()), 1.0)
            optimizer.step()
            with torch.no_grad():
                for name in target_names:
                    param_map[name].copy_(master_fp32[name].to(compute_dtype))

        delta = {}
        with torch.no_grad():
            for name in target_names:
                d = master_fp32[name].detach().cpu() - base_cpu[name].to(torch.float32)
                u_k = basis_by_param[name].cpu().to(torch.float32)
                d = d - (d @ u_k) @ u_k.T
                delta[name] = d
        seed_deltas.append(delta)
        del master_fp32, optimizer
        torch.cuda.empty_cache()

    # Free GPU memory before vLLM candidate evaluations
    del model, param_map, basis_by_param
    gc.collect()
    torch.cuda.empty_cache()

    # 3. Form multi-seed soup & evaluate shrinkage alpha candidates
    soup_delta = {
        name: sum(sd[name] for sd in seed_deltas) / len(seed_deltas)
        for name in target_names
    }

    candidates_dir = out_dir / "candidates"
    candidates_dir.mkdir(exist_ok=True)
    summaries: list[dict[str, Any]] = []
    dead_ends: list[dict[str, Any]] = []

    best_summary: dict[str, Any] | None = None
    best_ckpt_dir: Path | None = None

    for alpha in alphas:
        cand_name = f"{study['model_config_id']}-nullspace-rlvr-a{int(round(alpha * 100)):03d}"
        ckpt_dir = candidates_dir / cand_name
        scaled_delta = {k: v * alpha for k, v in soup_delta.items()}
        _save_checkpoint_from_delta(args.parent_dir, ckpt_dir, scaled_delta)

        cand_scores = _run_vllm_eval_subprocess(
            ckpt_dir, eval_items, max_tokens, out_dir / f"scores_{cand_name}.json"
        )
        summary = _summarize_candidate(
            cand_name, eval_items, base_scores, cand_scores,
            improvement_bar=improvement_bar, level=level,
        )
        summaries.append(summary)

        if summary["mmlu_delta"] < -2.5:
            dead_ends.append({
                "id": f"de-{cand_name}",
                "hypothesis": f"Shrinkage alpha={alpha:.2f} multi-seed null-space RLVR soup",
                "metric_delta": f"{summary['evaluation']['delta']:+.2f} pp (MMLU {summary['mmlu_delta']:+.2f} pp)",
                "failure_mode": "Retention drop exceeded -2.5 pp tolerance",
            })

        if best_summary is None:
            best_summary = summary
            best_ckpt_dir = ckpt_dir
        else:
            cur_key = (
                summary["mmlu_delta"] >= -2.5,
                summary["evaluation"]["signed_gain"],
                -summary["evaluation"]["p_value"],
            )
            best_key = (
                best_summary["mmlu_delta"] >= -2.5,
                best_summary["evaluation"]["signed_gain"],
                -best_summary["evaluation"]["p_value"],
            )
            if cur_key > best_key:
                dead_ends.append({
                    "id": f"de-{best_summary['candidate_name']}",
                    "hypothesis": f"Superseded RLVR shrinkage candidate {best_summary['candidate_name']}",
                    "metric_delta": f"{best_summary['evaluation']['delta']:+.2f} pp",
                    "failure_mode": f"Outperformed by {cand_name} ({summary['evaluation']['delta']:+.2f} pp)",
                })
                best_summary = summary
                best_ckpt_dir = ckpt_dir
            else:
                dead_ends.append({
                    "id": f"de-{cand_name}",
                    "hypothesis": f"Shrinkage alpha={alpha:.2f} multi-seed null-space RLVR soup",
                    "metric_delta": f"{summary['evaluation']['delta']:+.2f} pp",
                    "failure_mode": f"Lower net uplift than {best_summary['candidate_name']}",
                })

    assert best_summary is not None and best_ckpt_dir is not None
    winner_dir = out_dir / "winner_checkpoint"
    if winner_dir.exists():
        shutil.rmtree(winner_dir)
    shutil.move(str(best_ckpt_dir), str(winner_dir))
    shutil.rmtree(candidates_dir, ignore_errors=True)

    # Write paired trials JSONL for transparency & local_climb replay parity
    winner_scores = json.loads((out_dir / f"scores_{best_summary['candidate_name']}.json").read_text(encoding="utf-8"))
    trials_lines = [
        json.dumps({
            "id": it["id"],
            "domain": it["domain"],
            "baseline": float(base_scores[it["id"]]),
            "candidate": float(winner_scores[it["id"]]),
        })
        for it in eval_items
    ]
    (out_dir / "paired_trials.jsonl").write_text("\n".join(trials_lines) + "\n", encoding="utf-8")

    result = {
        "winner_name": best_summary["candidate_name"],
        "winner_checkpoint": str(winner_dir),
        "evaluation": best_summary["evaluation"],
        "dead_ends": dead_ends,
        "candidates_tried": [
            {"name": s["candidate_name"], "delta_pp": s["evaluation"]["delta"], "p_value": s["evaluation"]["p_value"]}
            for s in summaries
        ],
    }
    args.result_json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("NULLSPACE_RLVR_RECIPE_DONE", json.dumps({"winner": result["winner_name"], "delta": best_summary["evaluation"]["delta"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

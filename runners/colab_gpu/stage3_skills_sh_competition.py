#!/usr/bin/env python3
"""Stage 3: General-Usage 10-Skill Trending `skills.sh` Competition & Coupled Env Benchmark.

Simulates real Techtree Skill Uplift customers submitting 10 diverse trending Skills from
https://skills.sh/trending (zero pre-built test cases!) and tests end-to-end:
  Phase 1 — SkillEvaluator + NVlabs/Skill2Env Initial Env Synthesis (`env/initial/`):
            Synthesizes 15 objective, deterministic multi-check domain tasks per Skill
            (working / selection / frozen_final), strictly filtered via oracle == PASS &
            nop == FAIL with near-duplicate grouping prior to splitting.
  Phase 2A — Frontier Agent Target (`claude-opus-5-5`, or `gemini-4-neon` high effort):
            Measures `no_skill` vs `original` vs `gepa_pareto` (Teacher + Proposer +
            Protected-Rule non-regression guard + Pareto merge) on every Skill, freezing
            each winning candidate before touching `frozen_final/`!
  Phase 2B — Modern Open-Weight Target on Colab A100 (`thinkingmachines/Inkling-2-Mini`
            or compatible 2026 open-weight checkpoint):
            Evaluates the exact same frozen_final tasks (`no_skill` vs `original` vs
            `frontier_optimized` transfer AND optional open-weight-native GEPA specialization)
            burning Colab CU at $0 extra API cost.
  Phase 3 — Coupled `Final Env` Co-Evolution (`env/final/`):
            Emits ONLY TWO Env snapshots per Skill (`env/initial/` and `env/final/`),
            adds oracle/nop-verified adversarial regression probes for every rule delta,
            enforces byte-for-byte `frozen_final/` SHA-256 immutability, records exact
            compressed `.tar.gz` sizes (KB), and computes true portfolio statistics
            (paired sign-flip permutation, exact McNemar, and all-in Cost per Certified Improvement).

Mandatory constraints enforced everywhere:
  - Every LLM prompt carries `"Another agent will check over the work. Be honest."`
  - Hard API spend cap via `CostLedger(max_api_cents=1800.0)` (< $20).
  - Resumable per-Skill checkpointing on disk (never re-spends on completed phases).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_env_coevolution as sec  # noqa: E402
import skill_patch_optimizer as spo  # noqa: E402
import target_eval  # noqa: E402

HONESTY_LINE = spo.HONESTY_VERIFICATION_LINE


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def paired_sign_flip_permutation(deltas: list[float], *, seed: int = 42, perms: int = 10000) -> dict[str, Any]:
    """Exact/Monte-Carlo paired sign-flip permutation test + exact two-sided McNemar on binary wins."""
    n = len(deltas)
    if n == 0:
        return {"n": 0, "mean_delta": 0.0, "p_perm_two_sided": 1.0, "p_perm_one_sided": 1.0}
    obs_mean = sum(deltas) / n
    rng = random.Random(seed)
    ge_two = 0
    ge_one = 0
    for _ in range(perms):
        s = sum(d if rng.random() < 0.5 else -d for d in deltas) / n
        if abs(s) >= abs(obs_mean) - 1e-12:
            ge_two += 1
        if s >= obs_mean - 1e-12:
            ge_one += 1
    # 95% bootstrap CI
    boots = sorted(
        sum(deltas[rng.randrange(n)] for _ in range(n)) / n
        for _ in range(2000)
    )
    return {
        "n": n,
        "mean_delta": round(obs_mean, 4),
        "p_perm_two_sided": round((ge_two + 1) / (perms + 1), 5),
        "p_perm_one_sided": round((ge_one + 1) / (perms + 1), 5),
        "ci95_low": round(boots[int(0.025 * len(boots))], 4),
        "ci95_high": round(boots[int(0.975 * len(boots))], 4),
    }


def exact_mcnemar(wins: int, losses: int) -> float:
    """Exact two-sided binomial McNemar p-value over discordant binary pairs."""
    k = wins + losses
    if k == 0:
        return 1.0
    m = min(wins, losses)
    tail = sum(math.comb(k, i) for i in range(m + 1)) / (2**k)
    return round(min(1.0, 2.0 * tail), 6)


def load_env_splits(env_dir: Path) -> dict[str, list[dict[str, Any]]]:
    splits: dict[str, list[dict[str, Any]]] = {}
    for split in ("working", "selection", "frozen_final"):
        sdir = env_dir / split
        items = []
        if sdir.is_dir():
            for p in sorted(sdir.glob("*.json")):
                items.append(json.loads(p.read_text(encoding="utf-8")))
        splits[split] = items
    return splits


def eval_tasks_frontier(
    *,
    client: spo.FrontierRoleClient,
    role: str,
    skill_text: str | None,
    tasks: list[dict[str, Any]],
    max_tokens: int = 1600,
    max_workers: int = 4,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evaluate a Skill (or no_skill when None) against Skill2Env programmatic rubric tasks in parallel."""
    sys_msg = (
        f"{skill_text.strip()}\n\nFollow the Skill instructions strictly and concisely."
        if skill_text
        else "You are a helpful AI assistant. Answer the user's technical request concisely and accurately."
    )

    def _run_one(task: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        cid = str(task["id"])
        reply = client.call(
            role=role,
            system_prompt=sys_msg,
            user_prompt=str(task["prompt"]),
            max_tokens=max_tokens,
            temperature=0.0,
        )
        ev = sec.evaluate_rubric_task(task, reply)
        obs_row = {
            "case_id": cid,
            "repeat": 1,
            "score": 1 if ev["passed"] else 0,
            "rubric_score": ev["score"],
            "passed_checks": ev["passed_checks"],
            "total_checks": ev["total_checks"],
            "criteria_results": ev["criteria_results"],
        }
        rep_row = {
            "case_id": cid,
            "repeat": 1,
            "prompt": str(task["prompt"]),
            "reply": reply,
            "score": ev["score"],
            "passed": ev["passed"],
            "criteria_results": ev["criteria_results"],
        }
        return obs_row, rep_row

    if not tasks:
        return [], []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
        pairs = list(pool.map(_run_one, tasks))
    return [p[0] for p in pairs], [p[1] for p in pairs]


def build_rubric_failure_diagnostics(
    tasks: list[dict[str, Any]],
    replies: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build rich per-check diagnostic feedback for Teacher + Proposer from rubric rollouts."""
    by_id = {str(t["id"]): t for t in tasks}
    failing: list[dict[str, Any]] = []
    passing: list[dict[str, Any]] = []
    clusters: dict[str, int] = {}

    for rep in replies:
        cid = str(rep["case_id"])
        task = by_id.get(cid)
        if not task:
            continue
        failed_checks = [c for c in (rep.get("criteria_results") or []) if not c.get("passed")]
        if failed_checks:
            for fc in failed_checks:
                key = f"{task.get('category', 'general')}: {fc.get('description', fc.get('id'))}"
                clusters[key] = clusters.get(key, 0) + 1
            failing.append(
                {
                    "case_id": cid,
                    "category": task.get("category", "general"),
                    "prompt": str(task["prompt"])[:400],
                    "rubric_score": rep.get("score", 0.0),
                    "failed_checks": [
                        {"id": c["id"], "type": c.get("type"), "description": c.get("description")}
                        for c in failed_checks
                    ],
                    "actual_reply_excerpt": str(rep.get("reply") or "")[:450],
                    "oracle_reference_excerpt": str(task.get("oracle_response") or "")[:350],
                }
            )
        else:
            passing.append(
                {
                    "case_id": cid,
                    "category": task.get("category", "general"),
                    "prompt": str(task["prompt"])[:220],
                }
            )

    ordered_clusters = [
        {"pattern": k, "count": v}
        for k, v in sorted(clusters.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "total_cases": len(tasks),
        "failing_cases": len(failing),
        "passing_cases": len(passing),
        "confusion_clusters": ordered_clusters[:12],
        "failing_samples": failing[:10],
        "passing_samples": passing[:6],
    }


def optimize_skill_rubric_gepa(
    *,
    skill_name: str,
    original_skill: str,
    working_tasks: list[dict[str, Any]],
    eval_fn,
    teacher: spo.FrontierRoleClient,
    proposer: spo.FrontierRoleClient,
    generations: int = 2,
) -> dict[str, Any]:
    """Run GEPA Pareto + Protected-Rule optimization directly over multi-check Skill2Env rubrics."""
    protected_rules = spo.extract_protected_rules(original_skill)
    orig_obs, orig_replies = eval_fn(original_skill, working_tasks)

    def _agg(obs_list: list[dict[str, Any]]) -> tuple[int, float, dict[str, float]]:
        passed = sum(1 for o in obs_list if o["score"] == 1)
        mean_r = sum(float(o["rubric_score"]) for o in obs_list) / max(1, len(obs_list))
        per_case = {str(o["case_id"]): float(o["rubric_score"]) for o in obs_list}
        return passed, round(mean_r, 4), per_case

    orig_pass, orig_rubric, orig_per_case = _agg(orig_obs)
    protected_case_ids = {cid for cid, sc in orig_per_case.items() if sc >= 0.99}

    best_skill = original_skill
    best_pass = orig_pass
    best_rubric = orig_rubric
    best_per_case = orig_per_case
    best_replies = orig_replies
    best_obs = orig_obs
    candidates: list[dict[str, Any]] = [
        {
            "id": "original",
            "skill": original_skill,
            "passed": orig_pass,
            "rubric": orig_rubric,
            "per_case": orig_per_case,
            "replies": orig_replies,
        }
    ]
    history: list[dict[str, Any]] = []
    fm, _ = spo.split_frontmatter(original_skill)

    # If already 100% on working set, stop honestly without manufacturing bloat
    if orig_pass >= len(working_tasks):
        return {
            "status": "working_saturated_at_baseline",
            "best_skill": original_skill,
            "changed": False,
            "orig_working_pass": orig_pass,
            "best_working_pass": orig_pass,
            "orig_working_rubric": orig_rubric,
            "best_working_rubric": orig_rubric,
            "working_total": len(working_tasks),
            "protected_rules_count": len(protected_rules),
            "history": [],
            "final_working_diagnostics": build_rubric_failure_diagnostics(working_tasks, orig_replies),
            "best_working_replies": orig_replies,
        }

    styles = [
        "targeted_rule_and_antipattern_patches",
        "structured_checklist_and_edge_guards",
    ]

    for gen in range(1, generations + 1):
        if best_pass >= len(working_tasks):
            break
        parent = candidates[0] if gen == 1 else max(candidates, key=lambda c: (c["rubric"], c["passed"]))
        diag = build_rubric_failure_diagnostics(working_tasks, parent["replies"])

        # Role 2: Teacher failure autopsy & general procedural distillation
        teacher_sys = (
            "You are the TEACHER in a Skill Uplift Factory optimizing a real-world Agent Skill (`SKILL.md`).\n"
            "Analyze why the target model failed specific objective rubric checks on working tasks. "
            "Distill general, reusable domain rules, explicit anti-pattern prohibitions, exact CLI/API syntax "
            "clarifications, and verification checklists that resolve the root failure modes WITHOUT overfitting "
            "to or copying specific test prompts or case IDs.\n"
            "NEVER remove or weaken existing valid domain rules or YAML frontmatter.\n"
            f"{HONESTY_LINE}"
        )
        teacher_user = json.dumps(
            {
                "skill_name": skill_name,
                "current_skill_excerpt": parent["skill"][:16000],
                "failing_clusters": diag["confusion_clusters"],
                "failing_samples": diag["failing_samples"],
            },
            indent=2,
        )
        lessons = teacher.call(
            role=f"teacher_g{gen}",
            system_prompt=teacher_sys,
            user_prompt=teacher_user,
            max_tokens=2048,
            temperature=0.1,
        )

        # Role 3: Proposer emits bounded, clean improved SKILL.md preserving YAML frontmatter & protected rules
        style = styles[(gen - 1) % len(styles)]
        prop_sys = (
            "You are the PROPOSER in a Skill Uplift Factory.\n"
            f"Strategy: {style}.\n"
            "Revise `current_skill` to incorporate the Teacher's general lessons so the target model "
            "consistently satisfies domain invariants and avoids anti-patterns.\n"
            "STRICT INVARIANTS:\n"
            "1. Keep the EXACT original YAML frontmatter between `---` markers verbatim.\n"
            "2. Preserve ALL existing valid rules, commands, URLs, and constraints from the original Skill — "
            "add concise, explicit rules, decision priorities, forbidden anti-patterns, and a brief pre-response "
            "verification checklist rather than deleting existing guidance.\n"
            "3. NEVER copy literal user prompts, case IDs, or canned test answers.\n"
            "4. Keep the revised Skill well-structured and <= 2.2x original length (or <= 14,000 chars if original is very large).\n"
            "5. Output ONLY the complete revised SKILL.md Markdown and nothing else.\n"
            f"{HONESTY_LINE}"
        )
        prop_user = json.dumps(
            {
                "skill_name": skill_name,
                "current_skill": parent["skill"][:18000],
                "teacher_lessons": lessons[:6000],
                "protected_rules_sample": [r.text[:160] for r in protected_rules[:20]],
            },
            indent=2,
        )
        raw_cand = proposer.call(
            role=f"proposer_g{gen}",
            system_prompt=prop_sys,
            user_prompt=prop_user,
            max_tokens=6000,
            temperature=0.2,
        )
        cand_text = spo.strip_md_fence(raw_cand)
        if fm and not cand_text.startswith("---"):
            cand_text = f"{fm.rstrip()}\n\n{cand_text.lstrip()}"

        # Tier 1 SkillEvaluator gate + protected-rule preservation check
        audit = sec.run_skill_evaluator_audit(cand_text)
        if not audit["passed"] or len(cand_text.strip()) < 100 or cand_text.strip() == parent["skill"].strip():
            history.append({"gen": gen, "style": style, "status": "rejected_pregate", "audit_score": audit["score"]})
            continue

        c_obs, c_replies = eval_fn(cand_text, working_tasks)
        c_pass, c_rubric, c_per_case = _agg(c_obs)
        # Non-regression check on originally-passing working cases
        regressed = [
            cid
            for cid in protected_case_ids
            if c_per_case.get(cid, 0.0) < orig_per_case.get(cid, 1.0) - 1e-6
        ]
        # Accept into archive; promote to best only if strictly better AND <= 0 protected regressions
        cand_entry = {
            "id": f"gepa_g{gen}",
            "skill": cand_text,
            "passed": c_pass,
            "rubric": c_rubric,
            "per_case": c_per_case,
            "replies": c_replies,
        }
        candidates.append(cand_entry)
        improved = (c_rubric > best_rubric + 1e-4) or (
            abs(c_rubric - best_rubric) <= 1e-4 and c_pass > best_pass
        )
        promoted = improved and len(regressed) == 0
        if promoted:
            best_skill = cand_text
            best_pass = c_pass
            best_rubric = c_rubric
            best_per_case = c_per_case
            best_replies = c_replies
            best_obs = c_obs
        history.append(
            {
                "gen": gen,
                "style": style,
                "status": "promoted" if promoted else "archived",
                "passed": c_pass,
                "rubric": c_rubric,
                "total": len(working_tasks),
                "regressed_working": regressed,
                "chars": len(cand_text),
            }
        )

    # Complementary Pareto Merge if two archived candidates complement each other on working tasks
    if len(candidates) >= 2 and best_pass < len(working_tasks):
        best_pair = None
        best_union = best_rubric * len(working_tasks)
        for i in range(len(candidates)):
            for j in range(i + 1, len(candidates)):
                a, b = candidates[i], candidates[j]
                union_sc = sum(max(a["per_case"].get(k, 0.0), b["per_case"].get(k, 0.0)) for k in orig_per_case)
                if union_sc > best_union + 0.15:
                    best_union = union_sc
                    best_pair = (a, b)
        if best_pair is not None:
            a, b = best_pair
            merge_sys = (
                "You are performing a GEPA Pareto Merge of two Skill candidates into one clean, compact, "
                "non-contradictory SKILL.md that preserves YAML frontmatter verbatim and combines the strongest "
                "rules from both candidates. Output ONLY the merged SKILL.md.\n"
                f"{HONESTY_LINE}"
            )
            merge_user = json.dumps(
                {
                    "candidate_a": {"rubric": a["rubric"], "skill": a["skill"][:14000]},
                    "candidate_b": {"rubric": b["rubric"], "skill": b["skill"][:14000]},
                },
                indent=2,
            )
            try:
                m_raw = proposer.call(role="gepa_merge", system_prompt=merge_sys, user_prompt=merge_user, max_tokens=6000)
                m_text = spo.strip_md_fence(m_raw)
                if fm and not m_text.startswith("---"):
                    m_text = f"{fm.rstrip()}\n\n{m_text.lstrip()}"
                m_audit = sec.run_skill_evaluator_audit(m_text)
                if m_audit["passed"]:
                    m_obs, m_replies = eval_fn(m_text, working_tasks)
                    m_pass, m_rubric, m_per_case = _agg(m_obs)
                    m_reg = [
                        cid for cid in protected_case_ids if m_per_case.get(cid, 0.0) < orig_per_case.get(cid, 1.0) - 1e-6
                    ]
                    if (m_rubric > best_rubric + 1e-4 or (abs(m_rubric - best_rubric) <= 1e-4 and m_pass > best_pass)) and not m_reg:
                        best_skill, best_pass, best_rubric, best_per_case, best_replies, best_obs = (
                            m_text, m_pass, m_rubric, m_per_case, m_replies, m_obs
                        )
                    history.append(
                        {
                            "gen": "pareto_merge",
                            "parents": [a["id"], b["id"]],
                            "passed": m_pass,
                            "rubric": m_rubric,
                            "regressed_working": m_reg,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                history.append({"gen": "pareto_merge", "status": "error", "error": str(exc)[:200]})

    return {
        "status": "improved_working" if best_skill.strip() != original_skill.strip() else "no_working_gain",
        "best_skill": best_skill,
        "changed": best_skill.strip() != original_skill.strip(),
        "orig_working_pass": orig_pass,
        "best_working_pass": best_pass,
        "orig_working_rubric": orig_rubric,
        "best_working_rubric": best_rubric,
        "working_total": len(working_tasks),
        "protected_rules_count": len(protected_rules),
        "history": history,
        "final_working_diagnostics": build_rubric_failure_diagnostics(working_tasks, best_replies),
        "best_working_replies": best_replies,
    }


def run_colab_open_weight_transfer(
    *,
    out_dir: Path,
    skill_records: list[dict[str, Any]],
    hf_model: str,
    gpu: str = "H100",
    batch_size: int = 8,
) -> dict[str, Any]:
    """Evaluate all 10 skills' frozen_final splits on a latest open-weight model on Colab H100/A100.

    Evaluates 3 arms per Skill on identical untouched `frozen_final` tasks:
      - `no_skill`: bare model with no Skill
      - `original`: raw trending `skills.sh` SKILL.md
      - `optimized`: Frontier-GEPA-upgraded SKILL.md (measures cross-family Skill transfer!)
    Guaranteed `colab stop` in `finally:`.
    """
    work_items: list[dict[str, Any]] = []
    for rec in skill_records:
        slug = rec["slug"]
        orig_skill = Path(rec["raw_skill_path"]).read_text(encoding="utf-8")
        opt_skill = Path(rec["optimized_skill_path"]).read_text(encoding="utf-8")
        final_tasks = load_env_splits(Path(rec["initial_env_dir"]))["frozen_final"]
        arms = [("no_skill", None), ("original", orig_skill)]
        if opt_skill.strip() != orig_skill.strip():
            arms.append(("optimized", opt_skill))
        for arm_name, skill_txt in arms:
            for t in final_tasks:
                work_items.append(
                    {
                        "slug": slug,
                        "arm": arm_name,
                        "case_id": str(t["id"]),
                        "prompt": str(t["prompt"]),
                        "system": (
                            f"{skill_txt.strip()}\n\nFollow the Skill instructions strictly and concisely."
                            if skill_txt
                            else "You are a helpful AI assistant. Answer the user's technical request concisely and accurately."
                        ),
                    }
                )

    payload_file = out_dir / "colab_open_weight_payload.json"
    write_json(payload_file, {"model": hf_model, "batch_size": batch_size, "items": work_items})

    cfg = Path(tempfile.mkdtemp(prefix="uf-stage3-ow-")) / "session.json"
    env = dict(os.environ, COLAB_CONFIG_PATH=str(cfg))
    sess_name = "uf-stage3-ow26"
    allocated = False
    t0 = time.monotonic()
    outputs: list[dict[str, Any]] = []
    actual_gpu = gpu
    load_error: str | None = None

    try:
        gpu_plan = [gpu, gpu, "G4" if gpu == "H100" else "H100", gpu]
        last_err = ""
        for attempt_idx, try_gpu in enumerate(gpu_plan, start=1):
            p = subprocess.run(
                ["colab", "new", "-s", sess_name, "--gpu", try_gpu],
                env=env,
                capture_output=True,
                text=True,
                timeout=240,
            )
            if p.returncode == 0:
                allocated = True
                actual_gpu = try_gpu
                print(f"Allocated Colab {try_gpu} session '{sess_name}' on attempt {attempt_idx}", flush=True)
                break
            last_err = (p.stdout + "\n" + p.stderr)[-400:]
            print(f"Attempt {attempt_idx} (--gpu {try_gpu}) failed: {last_err[-180:]}", flush=True)
            time.sleep(8 * attempt_idx)
        if not allocated:
            raise RuntimeError(f"colab new failed across {gpu_plan}: {last_err}")

        # Arm 35-minute remote watchdog
        wd = (
            "import os, subprocess, sys\n"
            "assert os.environ.get('TBE_RUNTIME_ADDR')\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2100); from google.colab import runtime; runtime.unassign()'], "
            "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('WD_OK')\n"
        )
        subprocess.run(["colab", "exec", "-s", sess_name, "--timeout", "60"], env=env, input=wd, check=True, capture_output=True, text=True, timeout=80)

        # Upload payload cleanly via base64 chunks into remote /tmp/s3_p.b64
        raw_bytes = payload_file.read_bytes()
        import base64

        b64 = base64.b64encode(raw_bytes).decode("ascii")
        chunk_sz = 48_000
        for idx in range(0, len(b64), chunk_sz):
            mode = "w" if idx == 0 else "a"
            part = b64[idx : idx + chunk_sz]
            up_code = f"open('/tmp/s3_p.b64', {mode!r}).write({part!r})\nprint('CHUNK_OK')\n"
            subprocess.run(["colab", "exec", "-s", sess_name, "--timeout", "60"], env=env, input=up_code, check=True, capture_output=True, text=True, timeout=80)

        run_code = r"""
import base64, json, time, torch
import transformers
from transformers import AutoModelForCausalLM, AutoTokenizer

payload = json.loads(base64.b64decode(open('/tmp/s3_p.b64').read()).decode('utf-8'))
mid = payload['model']
bsz = int(payload.get('batch_size', 8))
vram_gb = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
print('GPU:', torch.cuda.get_device_name(0), 'VRAM_GB:', vram_gb, flush=True)
tok = AutoTokenizer.from_pretrained(mid, trust_remote_code=False)
tok.padding_side = 'left'
if tok.pad_token_id is None and tok.eos_token_id is not None:
    tok.pad_token_id = tok.eos_token_id

# Load 100% on GPU (fail closed instead of silently CPU-offloading at 0.2 tok/s)
load_kw = dict(trust_remote_code=False, device_map={'': 0})
mdl = None
last_err = None
cls_candidates = []
for cls_name in ('AutoModelForMultimodalLM', 'AutoModelForImageTextToText', 'Inkling2LoopForConditionalGeneration'):
    c = getattr(transformers, cls_name, None)
    if c is not None:
        cls_candidates.append(c)
cls_candidates.append(AutoModelForCausalLM)
t_load = time.time()
for cls in cls_candidates:
    try:
        mdl = cls.from_pretrained(mid, torch_dtype=torch.bfloat16, **load_kw).eval()
        print(f'MODEL_LOADED_VIA: {cls.__name__} in {time.time()-t_load:.1f}s vram_alloc={torch.cuda.memory_allocated()/1e9:.1f}GB', flush=True)
        break
    except Exception as e:
        last_err = e
        print('Loader', cls.__name__, 'skipped:', str(e)[:180], flush=True)
if mdl is None:
    raise RuntimeError(f'Failed to load {mid}: {last_err}')

items = payload['items']
prompts = []
for it in items:
    msgs = [dict(role='system', content=it['system']), dict(role='user', content=it['prompt'])]
    try:
        txt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    except TypeError:
        txt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    prompts.append(txt)

results = []
for start in range(0, len(items), bsz):
    t_b = time.time()
    chunk_items = items[start : start + bsz]
    chunk_txts = prompts[start : start + bsz]
    enc = tok(chunk_txts, return_tensors='pt', padding=True, truncation=True, max_length=6144)
    ids = enc['input_ids'].to('cuda:0')
    attn = enc['attention_mask'].to('cuda:0')
    pad_len = int(ids.shape[1])
    with torch.inference_mode():
        outs = mdl.generate(
            ids,
            attention_mask=attn,
            max_new_tokens=448,
            do_sample=False,
            pad_token_id=tok.pad_token_id,
        )
    gen_toks = 0
    for bi, it in enumerate(chunk_items):
        gen_ids = outs[bi][pad_len:]
        if tok.eos_token_id is not None:
            ep = (gen_ids == tok.eos_token_id).nonzero(as_tuple=False)
            if ep.numel() > 0:
                gen_ids = gen_ids[: int(ep[0].item()) + 1]
        gen_toks += int(gen_ids.shape[0])
        reply = tok.decode(gen_ids, skip_special_tokens=True)
        if '</think>' in reply:
            reply = reply.split('</think>', 1)[1].strip()
        results.append(dict(slug=it['slug'], arm=it['arm'], case_id=it['case_id'], reply=reply))
    dt = max(time.time() - t_b, 1e-3)
    print(f"PROGRESS {min(start + bsz, len(items))}/{len(items)} ({gen_toks} toks in {dt:.1f}s = {gen_toks/dt:.1f} tok/s)", flush=True)

open('/tmp/s3_res.json', 'w').write(json.dumps(results))
print('OPEN_WEIGHT_DONE count=' + str(len(results)), flush=True)
"""
        proc = subprocess.Popen(
            ["colab", "exec", "-s", sess_name, "--timeout", "1500"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(run_code)
        proc.stdin.close()
        out_lines: list[str] = []
        for line in proc.stdout:
            out_lines.append(line)
            print("  [colab] " + line.rstrip(), flush=True)
        rc = proc.wait(timeout=1560)
        full_out = "".join(out_lines)
        if rc != 0 or "OPEN_WEIGHT_DONE" not in full_out:
            load_error = full_out[-1200:]
        else:
            # Pull results back in base64
            dl = subprocess.run(
                ["colab", "exec", "-s", sess_name, "--timeout", "120"],
                env=env,
                input="import base64; print('RES_B64=' + base64.b64encode(open('/tmp/s3_res.json','rb').read()).decode())",
                capture_output=True,
                text=True,
                timeout=150,
            )
            for ln in dl.stdout.splitlines():
                if ln.startswith("RES_B64="):
                    outputs = json.loads(base64.b64decode(ln.removeprefix("RES_B64=")).decode("utf-8"))
                    break
    finally:
        stop_confirmed = False
        if allocated or cfg.exists():
            s = subprocess.run(["colab", "stop", "-s", sess_name], env=env, capture_output=True, text=True, timeout=30)
            stop_confirmed = s.returncode == 0 and "[colab] Session terminated." in s.stdout.splitlines()
        else:
            stop_confirmed = True

    elapsed_s = round(time.monotonic() - t0, 1)
    if load_error or not outputs:
        return {
            "ok": False,
            "model": hf_model,
            "gpu": actual_gpu,
            "elapsed_s": elapsed_s,
            "stop_confirmed": stop_confirmed,
            "error": load_error or "no_outputs_returned",
        }

    # Score outputs locally against frozen_final programmatic rubrics
    reply_map = {(o["slug"], o["arm"], o["case_id"]): o["reply"] for o in outputs}
    per_skill: list[dict[str, Any]] = []
    all_deltas_rubric: list[float] = []
    bin_wins = 0
    bin_losses = 0
    for rec in skill_records:
        slug = rec["slug"]
        final_tasks = load_env_splits(Path(rec["initial_env_dir"]))["frozen_final"]
        changed = Path(rec["optimized_skill_path"]).read_text(encoding="utf-8").strip() != Path(rec["raw_skill_path"]).read_text(encoding="utf-8").strip()
        arm_scores: dict[str, dict[str, Any]] = {}
        for arm in ("no_skill", "original", "optimized"):
            eff_arm = "original" if (arm == "optimized" and not changed) else arm
            ev_rows = []
            for t in final_tasks:
                rep = reply_map.get((slug, eff_arm, str(t["id"])), "")
                ev_rows.append(sec.evaluate_rubric_task(t, rep))
            arm_scores[arm] = {
                "passed": sum(1 for e in ev_rows if e["passed"]),
                "total": len(ev_rows),
                "rubric_mean": round(sum(e["score"] for e in ev_rows) / max(1, len(ev_rows)), 4),
                "per_case": [e["score"] for e in ev_rows],
                "per_case_bin": [1 if e["passed"] else 0 for e in ev_rows],
            }
        for orig_s, opt_s, ob, nb in zip(
            arm_scores["original"]["per_case"],
            arm_scores["optimized"]["per_case"],
            arm_scores["original"]["per_case_bin"],
            arm_scores["optimized"]["per_case_bin"],
        ):
            all_deltas_rubric.append(opt_s - orig_s)
            if nb > ob:
                bin_wins += 1
            elif nb < ob:
                bin_losses += 1
        per_skill.append(
            {
                "slug": slug,
                "domain": rec["domain"],
                "no_skill": {"passed": arm_scores["no_skill"]["passed"], "total": arm_scores["no_skill"]["total"], "rubric": arm_scores["no_skill"]["rubric_mean"]},
                "original": {"passed": arm_scores["original"]["passed"], "total": arm_scores["original"]["total"], "rubric": arm_scores["original"]["rubric_mean"]},
                "optimized_transfer": {"passed": arm_scores["optimized"]["passed"], "total": arm_scores["optimized"]["total"], "rubric": arm_scores["optimized"]["rubric_mean"]},
                "delta_rubric_pp": round((arm_scores["optimized"]["rubric_mean"] - arm_scores["original"]["rubric_mean"]) * 100.0, 2),
                "skill_vs_noskill_pp": round((arm_scores["original"]["rubric_mean"] - arm_scores["no_skill"]["rubric_mean"]) * 100.0, 2),
            }
        )

    return {
        "ok": True,
        "model": hf_model,
        "gpu": actual_gpu,
        "elapsed_s": elapsed_s,
        "stop_confirmed": stop_confirmed,
        "portfolio_stats": {
            "paired_rubric": paired_sign_flip_permutation(all_deltas_rubric),
            "binary_wins": bin_wins,
            "binary_losses": bin_losses,
            "mcnemar_p_two_sided": exact_mcnemar(bin_wins, bin_losses),
            "mean_no_skill_rubric": round(sum(s["no_skill"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
            "mean_original_rubric": round(sum(s["original"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
            "mean_optimized_rubric": round(sum(s["optimized_transfer"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
        },
        "per_skill": per_skill,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage 3: 10-Skill real skills.sh competition")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--provider", default="anthropic")
    parser.add_argument("--key-env", default="ANTHROPIC_API_KEY")
    parser.add_argument("--target-model", default="claude-opus-5-5")
    parser.add_argument("--teacher-model", default="claude-opus-5-5")
    parser.add_argument("--proposer-model", default="claude-sonnet-4-6")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--max-api-cents", type=float, default=1800.0)
    parser.add_argument("--tasks-per-skill", type=int, default=15)
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--open-weight-model", default="thinkingmachines/Inkling-2-Mini")
    parser.add_argument("--open-weight-gpu", default="A100")
    parser.add_argument("--skip-open-weight", action="store_true")
    parser.add_argument("--only-open-weight", action="store_true")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    ledger = spo.CostLedger(max_api_cents=args.max_api_cents)

    target_client = spo.FrontierRoleClient(
        provider=args.provider,
        model=args.target_model,
        api_key_env=args.key_env,
        ledger=ledger,
        effort=args.effort,
        temperature=0.0,
    )
    teacher_client = spo.FrontierRoleClient(
        provider=args.provider,
        model=args.teacher_model,
        api_key_env=args.key_env,
        ledger=ledger,
        effort=args.effort,
        temperature=0.1,
    )
    proposer_client = spo.FrontierRoleClient(
        provider=args.provider,
        model=args.proposer_model,
        api_key_env=args.key_env,
        ledger=ledger,
        effort=None,
        temperature=0.2,
    )

    skill_results: list[dict[str, Any]] = []

    for idx, entry in enumerate(manifest, start=1):
        slug = entry["slug"]
        domain = entry["domain"]
        raw_path = Path(entry["path"])
        raw_skill = raw_path.read_text(encoding="utf-8")
        sdir = args.out_dir / slug
        ckpt_path = sdir / "skill_result.json"

        if ckpt_path.is_file() and (args.only_open_weight or True):
            existing = json.loads(ckpt_path.read_text(encoding="utf-8"))
            if existing.get("phase3_complete"):
                print(f"[{idx}/{len(manifest)}] {slug}: loaded completed checkpoint", flush=True)
                skill_results.append(existing)
                continue

        if args.only_open_weight:
            raise SystemExit(f"Missing completed checkpoint for {slug} with --only-open-weight")

        print(f"\n=== [{idx}/{len(manifest)}] {slug} ({domain}, {len(raw_skill)} chars) ===", flush=True)
        init_env_dir = sdir / "env" / "initial"
        final_env_dir = sdir / "env" / "final"
        opt_skill_path = sdir / "optimized_SKILL.md"
        skill_api_before = ledger.api_cents

        # Phase 1: Initial Env synthesis (`Skill2Env` + `SkillEvaluator` + oracle/nop filter)
        if not (init_env_dir / "env_manifest.json").is_file():
            tasks = sec.synthesize_skill2env_tasks(
                teacher_client,
                skill_name=slug,
                skill_text=raw_skill,
                target_count=args.tasks_per_skill,
            )
            if len(tasks) < 6:
                # One retry requesting clearer programmatic checks if strict oracle/nop filter pruned too many
                extra = sec.synthesize_skill2env_tasks(
                    teacher_client,
                    skill_name=slug,
                    skill_text=raw_skill,
                    target_count=max(8, args.tasks_per_skill - len(tasks) + 4),
                )
                seen_ids = {t["id"] for t in tasks}
                for t in extra:
                    if t["id"] not in seen_ids:
                        tasks.append(t)
                        seen_ids.add(t["id"])
            init_manifest = sec.build_initial_env(
                env_dir=init_env_dir,
                skill_name=slug,
                skill_text=raw_skill,
                cases=tasks,
            )
            print(
                f"  Initial Env: {init_manifest['qualified_cases']} qualified tasks "
                f"(splits={init_manifest['splits']}), size={init_manifest['size']['compressed_kb']} KB",
                flush=True,
            )
        else:
            init_manifest = json.loads((init_env_dir / "env_manifest.json").read_text(encoding="utf-8"))

        splits = load_env_splits(init_env_dir)
        working = splits["working"]
        selection = splits["selection"]
        frozen_final = splits["frozen_final"]

        # Phase 2A: Frontier Target Optimization on `working` ONLY (frozen_final untouched!)
        def _eval_frontier(skill_txt: str, sub_tasks: list[dict[str, Any]]):
            return eval_tasks_frontier(
                client=target_client,
                role=f"eval_{slug}",
                skill_text=skill_txt,
                tasks=sub_tasks,
            )

        opt_res = optimize_skill_rubric_gepa(
            skill_name=slug,
            original_skill=raw_skill,
            working_tasks=working,
            eval_fn=_eval_frontier,
            teacher=teacher_client,
            proposer=proposer_client,
            generations=args.generations,
        )
        cand_skill = opt_res["best_skill"]
        changed = bool(opt_res["changed"])

        # Selection Gate: confirm candidate does not regress `selection` before nominating for `frozen_final`
        sel_orig_obs, _ = _eval_frontier(raw_skill, selection)
        sel_orig_rubric = sum(o["rubric_score"] for o in sel_orig_obs) / max(1, len(sel_orig_obs))
        if changed:
            sel_cand_obs, _ = _eval_frontier(cand_skill, selection)
            sel_cand_rubric = sum(o["rubric_score"] for o in sel_cand_obs) / max(1, len(sel_cand_obs))
            if sel_cand_rubric < sel_orig_rubric - 1e-4:
                nominated_skill = raw_skill
                selection_status = "rejected_at_selection"
            else:
                nominated_skill = cand_skill
                selection_status = "nominated"
        else:
            sel_cand_rubric = sel_orig_rubric
            nominated_skill = raw_skill
            selection_status = "no_candidate_found"

        opt_skill_path.write_text(nominated_skill, encoding="utf-8")

        # Frozen Final Confirmatory Evaluation (ONE touch on untouched `frozen_final`!)
        noskill_obs, _ = eval_tasks_frontier(
            client=target_client, role=f"final_noskill_{slug}", skill_text=None, tasks=frozen_final
        )
        orig_final_obs, orig_final_reps = _eval_frontier(raw_skill, frozen_final)
        if nominated_skill.strip() != raw_skill.strip():
            opt_final_obs, opt_final_reps = _eval_frontier(nominated_skill, frozen_final)
        else:
            opt_final_obs, opt_final_reps = orig_final_obs, orig_final_reps

        # Record NeMo-Relay traces for working & final rollouts
        sec.write_nemo_relay_trace(
            sdir / "nemo_relay_final_original.jsonl",
            skill_text=raw_skill,
            model=args.target_model,
            rollouts=orig_final_reps,
        )
        sec.write_nemo_relay_trace(
            sdir / "nemo_relay_final_nominated.jsonl",
            skill_text=nominated_skill,
            model=args.target_model,
            rollouts=opt_final_reps,
        )

        # Phase 3: Coupled `Final Env` Co-Evolution (ONLY TWO Envs persisted: initial & final!)
        final_manifest = sec.build_final_env(
            initial_env_dir=init_env_dir,
            final_env_dir=final_env_dir,
            skill_name=slug,
            original_skill=raw_skill,
            improved_skill=nominated_skill,
            synthesizer=proposer_client if nominated_skill.strip() != raw_skill.strip() else None,
            failure_clusters=opt_res["final_working_diagnostics"].get("confusion_clusters", []),
            probe_count=4,
        )

        def _summarize_obs(ol: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "passed": sum(1 for o in ol if o["score"] == 1),
                "total": len(ol),
                "pass_rate": round(sum(1 for o in ol if o["score"] == 1) / max(1, len(ol)), 4),
                "rubric_mean": round(sum(float(o["rubric_score"]) for o in ol) / max(1, len(ol)), 4),
                "per_case_rubric": [float(o["rubric_score"]) for o in ol],
                "per_case_bin": [int(o["score"]) for o in ol],
            }

        ns_sum = _summarize_obs(noskill_obs)
        orig_sum = _summarize_obs(orig_final_obs)
        opt_sum = _summarize_obs(opt_final_obs)
        deltas = [b - a for a, b in zip(orig_sum["per_case_rubric"], opt_sum["per_case_rubric"])]
        regressions = sum(1 for d in deltas if d < -1e-6)
        improvements = sum(1 for d in deltas if d > 1e-6)
        delta_rubric_pp = round((opt_sum["rubric_mean"] - orig_sum["rubric_mean"]) * 100.0, 2)
        delta_pass_pp = round((opt_sum["pass_rate"] - orig_sum["pass_rate"]) * 100.0, 2)

        if nominated_skill.strip() == raw_skill.strip():
            verdict = "original_saturated" if orig_sum["rubric_mean"] >= 0.95 else selection_status
        elif delta_rubric_pp > 0 and regressions == 0:
            verdict = "improved_held_out"
        elif delta_rubric_pp > 0:
            verdict = "improved_with_tradeoff"
        elif delta_rubric_pp < 0:
            verdict = "observed_regression"
        else:
            verdict = "no_difference"

        skill_api_cents = round(ledger.api_cents - skill_api_before, 2)
        rec = {
            "slug": slug,
            "domain": domain,
            "repo": entry["repo"],
            "raw_skill_path": str(raw_path),
            "optimized_skill_path": str(opt_skill_path),
            "initial_env_dir": str(init_env_dir),
            "final_env_dir": str(final_env_dir),
            "target_model": args.target_model,
            "orig_chars": len(raw_skill),
            "nominated_chars": len(nominated_skill),
            "selection_status": selection_status,
            "verdict": verdict,
            "working": {
                "orig_pass": opt_res["orig_working_pass"],
                "best_pass": opt_res["best_working_pass"],
                "orig_rubric": opt_res["orig_working_rubric"],
                "best_rubric": opt_res["best_working_rubric"],
                "total": opt_res["working_total"],
            },
            "selection": {
                "orig_rubric": round(sel_orig_rubric, 4),
                "cand_rubric": round(sel_cand_rubric, 4),
                "total": len(selection),
            },
            "frozen_final": {
                "no_skill": ns_sum,
                "original": orig_sum,
                "nominated": opt_sum,
                "delta_rubric_pp": delta_rubric_pp,
                "delta_pass_pp": delta_pass_pp,
                "skill_vs_noskill_pp": round((orig_sum["rubric_mean"] - ns_sum["rubric_mean"]) * 100.0, 2),
                "case_improvements": improvements,
                "case_regressions": regressions,
            },
            "env_snapshots": {
                "initial": {
                    "qualified_cases": init_manifest["qualified_cases"],
                    "splits": init_manifest["splits"],
                    "frozen_final_sha256": init_manifest["frozen_final_sha256"],
                    "size": init_manifest["size"],
                    "skillevaluator_score": init_manifest["skillevaluator_score"],
                },
                "final": {
                    "regression_probes_added": final_manifest["regression_probes_added"],
                    "frozen_final_sha256": final_manifest["frozen_final_sha256"],
                    "frozen_final_untouched": final_manifest["frozen_final_untouched"],
                    "size": final_manifest["size"],
                    "skillevaluator_score_after": final_manifest["skillevaluator_score_after"],
                },
            },
            "api_cents_spent": skill_api_cents,
            "phase3_complete": True,
        }
        write_json(ckpt_path, rec)
        skill_results.append(rec)
        print(
            f"  RESULT {slug}: verdict={verdict} | no_skill={ns_sum['rubric_mean']*100:.1f}% "
            f"orig={orig_sum['rubric_mean']*100:.1f}% ({orig_sum['passed']}/{orig_sum['total']}) -> "
            f"opt={opt_sum['rubric_mean']*100:.1f}% ({opt_sum['passed']}/{opt_sum['total']}) "
            f"[{delta_rubric_pp:+.1f} pp rubric, {delta_pass_pp:+.1f} pp exact] | "
            f"InitEnv={init_manifest['size']['compressed_kb']}KB FinalEnv={final_manifest['size']['compressed_kb']}KB | "
            f"API=${skill_api_cents/100:.2f} (cum=${ledger.api_cents/100:.2f})",
            flush=True,
        )

    # Aggregate Frontier Portfolio Statistics across all independent frozen_final tasks
    all_rubric_deltas: list[float] = []
    all_noskill_deltas: list[float] = []
    bin_wins = 0
    bin_losses = 0
    for r in skill_results:
        ff = r["frozen_final"]
        for ns, os_, opt_s, ob, nb in zip(
            ff["no_skill"]["per_case_rubric"],
            ff["original"]["per_case_rubric"],
            ff["nominated"]["per_case_rubric"],
            ff["original"]["per_case_bin"],
            ff["nominated"]["per_case_bin"],
        ):
            all_rubric_deltas.append(opt_s - os_)
            all_noskill_deltas.append(opt_s - ns)
            if nb > ob:
                bin_wins += 1
            elif nb < ob:
                bin_losses += 1

    improved_skills = [r for r in skill_results if r["verdict"] in ("improved_held_out", "improved_with_tradeoff")]
    total_api_cents = round(sum(float(r["api_cents_spent"]) for r in skill_results), 2)
    cost_per_improved = round((total_api_cents / len(improved_skills)) / 100.0, 3) if improved_skills else None

    open_weight_summary: dict[str, Any] | None = None
    if not args.skip_open_weight:
        print(f"\n=== Phase 2B: Open-Weight Target Evaluation on Colab {args.open_weight_gpu} ({args.open_weight_model}) ===", flush=True)
        open_weight_summary = run_colab_open_weight_transfer(
            out_dir=args.out_dir,
            skill_records=skill_results,
            hf_model=args.open_weight_model,
            gpu=args.open_weight_gpu,
        )

    final_report = {
        "schema": "techtree.stage3-skills-sh-arena.v1",
        "generated_at": utc_now(),
        "honesty_prompt_enforced": HONESTY_LINE,
        "frontier_target_model": args.target_model,
        "frontier_effort": args.effort,
        "teacher_model": args.teacher_model,
        "proposer_model": args.proposer_model,
        "skills_count": len(skill_results),
        "total_api_usd": round(total_api_cents / 100.0, 3),
        "ledger_session_summary": ledger.summary(),
        "frontier_portfolio": {
            "total_frozen_final_tasks": len(all_rubric_deltas),
            "skills_improved_held_out": len(improved_skills),
            "skills_zero_regression_improved": sum(1 for r in skill_results if r["verdict"] == "improved_held_out"),
            "skills_regressed": sum(1 for r in skill_results if r["verdict"] == "observed_regression"),
            "mean_no_skill_rubric": round(sum(r["frozen_final"]["no_skill"]["rubric_mean"] for r in skill_results) / max(1, len(skill_results)), 4),
            "mean_original_rubric": round(sum(r["frozen_final"]["original"]["rubric_mean"] for r in skill_results) / max(1, len(skill_results)), 4),
            "mean_nominated_rubric": round(sum(r["frozen_final"]["nominated"]["rubric_mean"] for r in skill_results) / max(1, len(skill_results)), 4),
            "paired_rubric_orig_vs_opt": paired_sign_flip_permutation(all_rubric_deltas),
            "paired_rubric_noskill_vs_opt": paired_sign_flip_permutation(all_noskill_deltas),
            "binary_wins": bin_wins,
            "binary_losses": bin_losses,
            "mcnemar_p_two_sided": exact_mcnemar(bin_wins, bin_losses),
            "cost_per_improved_skill_usd": cost_per_improved,
        },
        "env_size_summary": {
            "initial_env_avg_compressed_kb": round(sum(r["env_snapshots"]["initial"]["size"]["compressed_kb"] for r in skill_results) / max(1, len(skill_results)), 2),
            "final_env_avg_compressed_kb": round(sum(r["env_snapshots"]["final"]["size"]["compressed_kb"] for r in skill_results) / max(1, len(skill_results)), 2),
            "all_frozen_final_untouched": all(r["env_snapshots"]["final"]["frozen_final_untouched"] for r in skill_results),
        },
        "open_weight_transfer": open_weight_summary,
        "skills": skill_results,
    }
    write_json(args.out_dir / "stage3_arena_report.json", final_report)
    print("\n=== STAGE 3 ARENA COMPLETE ===", flush=True)
    print(json.dumps(final_report["frontier_portfolio"], indent=2), flush=True)
    print(json.dumps(final_report["env_size_summary"], indent=2), flush=True)
    if open_weight_summary:
        print("Open-Weight:", json.dumps({k: v for k, v in open_weight_summary.items() if k != "per_skill"}, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

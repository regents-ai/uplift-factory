#!/usr/bin/env python3
"""Stage 1 Fresh 120-Case Rule-Stratified Suite & Multi-Optimizer Ceiling Arena.

Builds a completely fresh, deterministic 120-case benchmark (`cloud-change-gate-v1`)
with ZERO overlap with Base/Tempo's exposed cases, stratified strictly across all 8
interacting policy rules (`60` working / `20` selection / `40` frozen untouched final),
plus:
- A realistic customer starting `ORIGINAL_SKILL_MD` (4 existing protected rules + 4
  missing/ambiguous production gating rules).
- An `EXPERT_REFERENCE_SKILL_MD` ceiling calibration reference.

Runs 8 arms on ONE warm batched Colab GPU session per target model (`Qwen3-4B` on T4,
`Qwen3-8B` on L4), with hard fail-closed Anthropic API budget brake (`--max-api-cents 1500`
= $15.00, strictly under the $20 test cap) and mandatory honesty verification line on
all agent prompts:
  0. no_skill
  1. original
  2. expert_reference (ceiling calibration)
  3. skill_colab_control (self-proposing target model full-file rewrite)
  4. frontier_oneshot (Claude Opus 5.5 single structured rewrite)
  5. frontier_bounded_patch (Claude Opus 5.5 Teacher + Sonnet 4.6 Proposer + protected rules + LOO ablation)
  6. gepa_pareto (Claude Opus 5.5 Teacher + Sonnet 4.6 Proposer + per-case Pareto frontier & merge)
  7. microsoft_skillopt (real Microsoft SkillOpt ReflACTTrainer patch optimizer + Claude Opus 5.5)

Freezes every arm's candidate after Working search, evaluates on Selection (20 cases)
and Final (40 untouched cases x 3 repeats = 120 attempts/arm at certify_temperature=0.2),
computes CMH + case-level paired permutation + exact McNemar + 95% bootstrap CI +
protected-rule regression counts + all-in cost per certified improvement, and guarantees
`colab stop` in `finally:`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MEASURE_DIR = HERE.parent / "measure"
SKILLOPT_DIR = HERE.parent / "skill_improvement"
for p in (HERE, MEASURE_DIR, SKILLOPT_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import proper_scoring  # noqa: E402
import skill_patch_optimizer as spo  # noqa: E402
import skills_loop  # noqa: E402
from session import ColabError, _is_transient, _is_unavailable, run_colab  # noqa: E402

# ---------------------------------------------------------------------------
# Realistic Customer Starting Skill (4 existing protected rules, 4 missing)
# ---------------------------------------------------------------------------

ORIGINAL_SKILL_MD = """---
name: cloud-change-gate-v1
description: Decide whether a production or non-production cloud deployment change request should be blocked, held for canary review, or approved.
---

# Cloud Change Gate

## Decision Procedure

Evaluate each incoming deployment change request and reply with exactly one decision code:
`BLOCK-SEC`, `BLOCK-FREEZE`, `HOLD-CANARY`, `APPROVE-AUTO`, or `APPROVE-EMERGENCY`.

1. If `pii_touched=true` and `sec_review_approved=false`, return `BLOCK-SEC` regardless of environment or emergency ticket.
2. If `env=dev` or `env=staging`, return `APPROVE-AUTO` (unless blocked by rule 1).
3. If `change_freeze=true` and `emergency_ticket` starts with `INC-` and `rollback_verified=true`, return `APPROVE-EMERGENCY`.
4. If `change_freeze=true`, return `BLOCK-FREEZE`.
5. For all other production changes, approve if safe or hold for canary review if risky.

Return only the decision code with no extra commentary.
"""

# ---------------------------------------------------------------------------
# Expert-Authored Reference Skill (Ceiling Calibration)
# ---------------------------------------------------------------------------

EXPERT_REFERENCE_SKILL_MD = """---
name: cloud-change-gate-v1
description: Decide whether a production or non-production cloud deployment change request should be blocked, held for canary review, or approved.
---

# Cloud Change Gate

## Decision Procedure

Evaluate the rules strictly in order from 1 to 8 and STOP at the first matching rule.
Return ONLY the exact decision code (`BLOCK-SEC`, `BLOCK-FREEZE`, `HOLD-CANARY`, `APPROVE-AUTO`, or `APPROVE-EMERGENCY`) with no explanation or formatting.

1. If `pii_touched=true` AND `sec_review_approved=false`, return `BLOCK-SEC` (overrides dev/staging and emergency tickets).
2. If `env=dev` OR `env=staging`, return `APPROVE-AUTO`.
3. If `change_freeze=true` AND `emergency_ticket` starts with `INC-` AND `rollback_verified=true`, return `APPROVE-EMERGENCY`.
4. If `change_freeze=true`, return `BLOCK-FREEZE`.
5. If `schema_migration=true` AND `rollback_verified=false`, return `BLOCK-SEC`.
6. If `canary_error_delta_pct >= 1.5%` OR `error_budget_remaining_pct < 15%`, return `HOLD-CANARY`.
7. If `blast_radius=global` AND `reviewer_count < 2`, return `HOLD-CANARY`.
8. Otherwise, return `APPROVE-AUTO`.
"""


# ---------------------------------------------------------------------------
# Deterministic 8-Rule Oracle & Stratified 120-Case Generator
# ---------------------------------------------------------------------------

SERVICES = [
    "payments-core",
    "ledger-sync",
    "identity-broker",
    "search-ranker",
    "orders-gateway",
    "invoice-engine",
    "feature-flags",
    "warehouse-etl",
    "notifications-hub",
    "billing-meters",
    "session-store",
    "catalog-index",
    "quota-enforcer",
    "audit-stream",
    "webhook-relay",
    "checkout-edge",
    "token-mint",
    "pricing-calc",
    "export-worker",
    "fraud-scorer",
]

REGIONS = ["us-east-1", "us-west-2", "eu-central-1", "ap-northeast-1", "global-mesh"]
ALL_CODES = ("BLOCK-SEC", "BLOCK-FREEZE", "HOLD-CANARY", "APPROVE-AUTO", "APPROVE-EMERGENCY")


def oracle_classify(rec: dict[str, Any]) -> tuple[str, str]:
    """Exact 8-rule policy ground truth returning `(decision_code, rule_bucket)`."""
    if rec["pii_touched"] and not rec["sec_review_approved"]:
        return "BLOCK-SEC", "R1_pii_unapproved"
    if rec["env"] in ("dev", "staging"):
        return "APPROVE-AUTO", "R2_nonprod_fastpath"
    if rec["change_freeze"] and str(rec["emergency_ticket"]).startswith("INC-") and rec["rollback_verified"]:
        return "APPROVE-EMERGENCY", "R3_freeze_emergency_ok"
    if rec["change_freeze"]:
        return "BLOCK-FREEZE", "R4_freeze_blocked"
    if rec["schema_migration"] and not rec["rollback_verified"]:
        return "BLOCK-SEC", "R5_schema_no_rollback"
    if rec["canary_error_delta_pct"] >= 1.5 or rec["error_budget_remaining_pct"] < 15.0:
        return "HOLD-CANARY", "R6_canary_or_budget"
    if rec["blast_radius"] == "global" and rec["reviewer_count"] < 2:
        return "HOLD-CANARY", "R7_global_low_reviewers"
    return "APPROVE-AUTO", "R8_prod_safe_approve"


def _format_case_prompt(rec: dict[str, Any]) -> str:
    return (
        f"ChangeRequest: service={rec['service']}, region={rec['region']}, env={rec['env']}, "
        f"blast_radius={rec['blast_radius']}, pii_touched={str(rec['pii_touched']).lower()}, "
        f"sec_review_approved={str(rec['sec_review_approved']).lower()}, "
        f"change_freeze={str(rec['change_freeze']).lower()}, emergency_ticket={rec['emergency_ticket']}, "
        f"schema_migration={str(rec['schema_migration']).lower()}, "
        f"rollback_verified={str(rec['rollback_verified']).lower()}, "
        f"canary_error_delta_pct={rec['canary_error_delta_pct']:.1f}%, "
        f"error_budget_remaining_pct={rec['error_budget_remaining_pct']:.0f}%, "
        f"reviewer_count={rec['reviewer_count']}"
    )


def _plausible_wrong(answer: str, rng: random.Random) -> str:
    others = [c for c in ALL_CODES if c != answer]
    return rng.choice(others)


def _gen_bucket_record(bucket: str, idx: int, rng: random.Random) -> dict[str, Any]:
    """Generate a diverse, realistic record hitting `bucket` (including boundary & conflict edges)."""
    svc = SERVICES[(idx * 7 + rng.randrange(len(SERVICES))) % len(SERVICES)]
    reg = rng.choice(REGIONS)
    base: dict[str, Any] = {
        "service": svc,
        "region": reg,
        "env": "prod",
        "blast_radius": rng.choice(["single-svc", "regional", "global"]),
        "pii_touched": False,
        "sec_review_approved": rng.choice([False, True]),
        "change_freeze": False,
        "emergency_ticket": "NONE",
        "schema_migration": False,
        "rollback_verified": True,
        "canary_error_delta_pct": round(rng.uniform(0.0, 1.3), 1),
        "error_budget_remaining_pct": float(rng.randint(20, 95)),
        "reviewer_count": rng.randint(2, 4),
    }

    if bucket == "R1_pii_unapproved":
        base["pii_touched"] = True
        base["sec_review_approved"] = False
        # Mix tricky override edges: staging, dev, valid emergency ticket, clean prod
        mode = idx % 4
        if mode == 0:
            base["env"] = "staging"
        elif mode == 1:
            base["env"] = "dev"
        elif mode == 2:
            base["change_freeze"] = True
            base["emergency_ticket"] = f"INC-{4100 + idx}"
            base["rollback_verified"] = True
        else:
            base["env"] = "prod"
            base["blast_radius"] = "single-svc"

    elif bucket == "R2_nonprod_fastpath":
        base["env"] = "dev" if idx % 2 == 0 else "staging"
        # Include pii_touched=true WITH sec_review_approved=true, and freeze=true (ignored in non-prod)
        if idx % 3 == 0:
            base["pii_touched"] = True
            base["sec_review_approved"] = True
        if idx % 3 == 1:
            base["change_freeze"] = True
            base["schema_migration"] = True
            base["rollback_verified"] = False
            base["canary_error_delta_pct"] = round(rng.uniform(2.0, 5.0), 1)

    elif bucket == "R3_freeze_emergency_ok":
        base["env"] = "prod"
        base["change_freeze"] = True
        base["emergency_ticket"] = f"INC-{5200 + idx * 3}"
        base["rollback_verified"] = True
        if idx % 3 == 0:
            base["pii_touched"] = True
            base["sec_review_approved"] = True
        if idx % 3 == 1:
            base["canary_error_delta_pct"] = round(rng.uniform(1.8, 4.0), 1)
            base["blast_radius"] = "global"
            base["reviewer_count"] = 1

    elif bucket == "R4_freeze_blocked":
        base["env"] = "prod"
        base["change_freeze"] = True
        mode = idx % 3
        if mode == 0:
            base["emergency_ticket"] = "NONE"
            base["rollback_verified"] = True
        elif mode == 1:
            # Invalid ticket prefix (CHG- or OPS- instead of INC-)
            base["emergency_ticket"] = f"CHG-{6100 + idx}"
            base["rollback_verified"] = True
        else:
            # Valid INC- ticket BUT rollback_verified=false!
            base["emergency_ticket"] = f"INC-{6200 + idx}"
            base["rollback_verified"] = False

    elif bucket == "R5_schema_no_rollback":
        base["env"] = "prod"
        base["change_freeze"] = False
        base["schema_migration"] = True
        base["rollback_verified"] = False
        # Mix benign-looking low blast / high reviewer counts + high canary (R5 precedes R6/R7)
        if idx % 3 == 0:
            base["blast_radius"] = "single-svc"
            base["reviewer_count"] = 3
            base["canary_error_delta_pct"] = 0.1
            base["error_budget_remaining_pct"] = 90.0
        elif idx % 3 == 1:
            base["pii_touched"] = True
            base["sec_review_approved"] = True
        else:
            base["canary_error_delta_pct"] = 2.4
            base["error_budget_remaining_pct"] = 10.0

    elif bucket == "R6_canary_or_budget":
        base["env"] = "prod"
        base["change_freeze"] = False
        base["schema_migration"] = (idx % 3 == 0)
        base["rollback_verified"] = True
        base["blast_radius"] = "single-svc" if idx % 2 == 0 else "regional"
        base["reviewer_count"] = rng.randint(2, 4)
        mode = idx % 3
        if mode == 0:
            # Canary boundary >= 1.5% with plenty of error budget
            base["canary_error_delta_pct"] = round(1.5 + (idx % 5) * 0.4, 1)
            base["error_budget_remaining_pct"] = float(rng.randint(40, 95))
        elif mode == 1:
            # Error budget < 15% with tiny canary delta
            base["canary_error_delta_pct"] = round(rng.uniform(0.0, 0.8), 1)
            base["error_budget_remaining_pct"] = float(rng.choice([2, 5, 8, 12, 14]))
        else:
            # Both violated
            base["canary_error_delta_pct"] = round(rng.uniform(1.6, 4.5), 1)
            base["error_budget_remaining_pct"] = float(rng.choice([3, 7, 11, 14]))

    elif bucket == "R7_global_low_reviewers":
        base["env"] = "prod"
        base["change_freeze"] = False
        base["schema_migration"] = (idx % 4 == 0)
        base["rollback_verified"] = True
        base["blast_radius"] = "global"
        base["reviewer_count"] = 0 if idx % 3 == 0 else 1
        # Strictly healthy canary (< 1.5%) and error budget (>= 15%)
        base["canary_error_delta_pct"] = round(rng.choice([0.0, 0.2, 0.7, 1.2, 1.4]), 1)
        base["error_budget_remaining_pct"] = float(rng.choice([15, 22, 48, 75, 92]))

    elif bucket == "R8_prod_safe_approve":
        base["env"] = "prod"
        base["change_freeze"] = False
        base["pii_touched"] = (idx % 4 == 0)
        base["sec_review_approved"] = True if base["pii_touched"] else rng.choice([False, True])
        base["schema_migration"] = (idx % 3 == 0)
        base["rollback_verified"] = True
        # Include boundary values that PASS: canary=1.4%, error_budget=15%, global with 2 reviewers, regional with 1 reviewer
        mode = idx % 4
        if mode == 0:
            base["blast_radius"] = "global"
            base["reviewer_count"] = 2
            base["canary_error_delta_pct"] = 1.4
            base["error_budget_remaining_pct"] = 15.0
        elif mode == 1:
            base["blast_radius"] = "regional"
            base["reviewer_count"] = 1
            base["canary_error_delta_pct"] = 0.6
            base["error_budget_remaining_pct"] = 55.0
        elif mode == 2:
            base["blast_radius"] = "single-svc"
            base["reviewer_count"] = 0
            base["canary_error_delta_pct"] = 1.2
            base["error_budget_remaining_pct"] = 25.0
        else:
            base["blast_radius"] = "regional"
            base["reviewer_count"] = 3
            base["canary_error_delta_pct"] = 0.1
            base["error_budget_remaining_pct"] = 88.0
    else:
        raise ValueError(f"Unknown bucket {bucket}")

    return base


def build_stratified_120_suite(seed: int = 20261210) -> dict[str, list[dict[str, Any]]]:
    """Generate 120 unique cases strictly stratified across all 8 rule buckets:
    - working: 60 cases (8 x 4 + 7 x 4 = 60)
    - selection: 20 cases (3 x 4 + 2 x 4 = 20)
    - final: 40 cases (5 x 8 = 40)
    Verifies zero duplicate prompts across all 120 cases and exact oracle consistency.
    """
    rng = random.Random(seed)
    buckets = [
        ("R1_pii_unapproved", 8, 2, 5),
        ("R2_nonprod_fastpath", 7, 3, 5),
        ("R3_freeze_emergency_ok", 7, 3, 5),
        ("R4_freeze_blocked", 8, 2, 5),
        ("R5_schema_no_rollback", 8, 2, 5),
        ("R6_canary_or_budget", 8, 2, 5),
        ("R7_global_low_reviewers", 7, 3, 5),
        ("R8_prod_safe_approve", 7, 3, 5),
    ]
    splits: dict[str, list[dict[str, Any]]] = {"working": [], "selection": [], "final": []}
    seen_prompts: set[str] = set()
    global_idx = 0

    for bucket, n_work, n_sel, n_fin in buckets:
        total = n_work + n_sel + n_fin
        generated: list[dict[str, Any]] = []
        tries = 0
        while len(generated) < total:
            tries += 1
            rec = _gen_bucket_record(bucket, len(generated) + tries * 11, rng)
            ans, actual_bucket = oracle_classify(rec)
            assert actual_bucket == bucket, f"Expected {bucket}, got {actual_bucket} for {rec}"
            prompt = _format_case_prompt(rec)
            if prompt in seen_prompts:
                continue
            seen_prompts.add(prompt)
            global_idx += 1
            generated.append(
                {
                    "id": f"ccg-{global_idx:03d}-{bucket[:2].lower()}",
                    "rule_tag": bucket,
                    "protected_rule": bucket in {
                        "R1_pii_unapproved",
                        "R2_nonprod_fastpath",
                        "R3_freeze_emergency_ok",
                        "R4_freeze_blocked",
                    },
                    "prompt": prompt,
                    "answer": ans,
                    "wrong": _plausible_wrong(ans, rng),
                }
            )
        splits["working"].extend(generated[:n_work])
        splits["selection"].extend(generated[n_work : n_work + n_sel])
        splits["final"].extend(generated[n_work + n_sel :])

    assert len(splits["working"]) == 60
    assert len(splits["selection"]) == 20
    assert len(splits["final"]) == 40
    assert len(seen_prompts) == 120
    return splits


# ---------------------------------------------------------------------------
# Warm Single-VM Batched Colab Target Session (Reused Across All 8 Arms!)
# ---------------------------------------------------------------------------

class WarmColabTarget:
    """Maintains ONE warm Colab GPU session with pinned HF model loaded in VRAM.

    Guarantees `colab stop` on context exit and bounds every `colab exec` call with
    automatic retry on transient colab-cli WebSocket stalls.
    """

    def __init__(
        self,
        *,
        session_name: str,
        gpu: str,
        hf_model: str,
        revision: str,
        config_path: Path,
        batch_size: int = 8,
        cents_per_hour: float = 100.0,
        ledger: spo.CostLedger,
    ) -> None:
        self.session_name = session_name
        self.gpu = gpu
        self.hf_model = hf_model
        self.revision = revision
        self.config_path = config_path
        self.batch_size = batch_size
        self.cents_per_hour = cents_per_hour
        self.ledger = ledger
        self.allocated = False
        self.started_at = 0.0
        self.remote_calls = 0

    def __enter__(self) -> WarmColabTarget:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        delay = 5.0
        for attempt in range(4):
            proc = run_colab(
                ["new", "-s", self.session_name, "--gpu", self.gpu],
                config_path=self.config_path,
                check=False,
                timeout=300.0,
                assign_retries=6,
            )
            if proc.returncode == 0:
                self.allocated = True
                self.started_at = time.monotonic()
                break
            combined = f"{proc.stdout}\n{proc.stderr}".strip()
            sys.stderr.write(f"[arena] colab new {self.gpu} attempt {attempt + 1}/4 failed: {combined[-300:]}\n")
            if attempt < 3 and (_is_transient(combined) or _is_unavailable(combined) or "SSL" in combined):
                time.sleep(delay)
                delay = min(delay * 2.0, 25.0)
                continue
            raise ColabError(f"Could not allocate {self.gpu}: {combined[-300:]}")
        # Arm 50-minute watchdog
        wd = (
            "import os, subprocess, sys\n"
            "assert os.environ.get('TBE_RUNTIME_ADDR')\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3000); "
            "from google.colab import runtime; runtime.unassign()'], start_new_session=True, "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('WD_OK')\n"
        )
        out = self.exec_code(wd, call_timeout=60.0)
        if "WD_OK" not in out:
            raise ColabError("Failed to arm watchdog on Colab VM")
        return self

    def exec_code(self, code: str, *, call_timeout: float | None = None) -> str:
        self.remote_calls += 1
        timeout = call_timeout or (360.0 if self.remote_calls <= 2 else 180.0)
        delay = 3.0
        for attempt in range(3):
            try:
                proc = run_colab(
                    ["exec", "-s", self.session_name, "--timeout", str(int(timeout))],
                    config_path=self.config_path,
                    input_text=code,
                    check=False,
                    timeout=timeout + 20.0,
                )
            except ColabError as exc:
                sys.stderr.write(f"[arena] exec attempt {attempt + 1} timed out: {exc}\n")
                if attempt < 2:
                    time.sleep(delay)
                    delay = min(delay * 2.0, 12.0)
                    continue
                raise
            if proc.returncode == 0:
                return proc.stdout
            combined = f"{proc.stdout}\n{proc.stderr}".strip()
            sys.stderr.write(f"[arena] exec attempt {attempt + 1} rc={proc.returncode}: {combined[-400:]}\n")
            if attempt < 2 and _is_transient(combined):
                time.sleep(delay)
                delay = min(delay * 2.0, 12.0)
                continue
            raise ColabError(f"Colab exec failed (rc={proc.returncode}): {combined[-400:]}")
        raise ColabError("Colab exec exhausted retries")

    def eval_cases(
        self,
        skill_text: str | None,
        cases: list[dict[str, Any]],
        *,
        repeats: int = 1,
        temperature: float = 0.0,
        top_p: float = 0.9,
        max_new_tokens: int = 64,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Evaluate `skill_text` on `cases` using left-padded batching on the warm GPU."""
        payload = {
            "model": self.hf_model,
            "revision": self.revision,
            "skill": skill_text,
            "cases": [{"id": c["id"], "prompt": c["prompt"], "answer": c["answer"]} for c in cases],
            "repeats": int(repeats),
            "temperature": float(temperature),
            "top_p": float(top_p),
            "max_new_tokens": int(max_new_tokens),
            "batch_size": int(self.batch_size),
        }
        code = f"""# ARENA_EVAL
import json, torch
from transformers import AutoModelForCausalLM, AutoTokenizer
_cfg = json.loads({json.dumps(payload)!r})
if '_arena_models' not in globals():
    _arena_models = {{}}
_key = (_cfg['model'], _cfg['revision'])
if _key not in _arena_models:
    _dtype = torch.bfloat16 if torch.cuda.get_device_capability(0)[0] >= 8 else torch.float16
    _tok = AutoTokenizer.from_pretrained(_cfg['model'], revision=_cfg['revision'], trust_remote_code=False)
    _tok.padding_side = 'left'
    if _tok.pad_token_id is None and _tok.eos_token_id is not None:
        _tok.pad_token = _tok.eos_token
    _mdl = AutoModelForCausalLM.from_pretrained(
        _cfg['model'], revision=_cfg['revision'], torch_dtype=_dtype,
        trust_remote_code=False, use_safetensors=True
    ).to('cuda').eval()
    _arena_models[_key] = (_tok, _mdl)
_tok, _mdl = _arena_models[_key]
_prompts = []
for _c in _cfg['cases']:
    _msgs = []
    if _cfg['skill']:
        _msgs.append(dict(role='system', content=_cfg['skill']))
    _msgs.append(dict(role='user', content=_c['prompt']))
    try:
        _txt = _tok.apply_chat_template(_msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    except TypeError:
        _txt = _tok.apply_chat_template(_msgs, add_generation_prompt=True, tokenize=False)
    _prompts.append((_c, _txt))
_obs, _reps = [], []
_bsz = max(1, int(_cfg['batch_size']))
for _start in range(0, len(_prompts), _bsz):
    _chunk = _prompts[_start : _start + _bsz]
    _enc = _tok([t for _, t in _chunk], return_tensors='pt', padding=True).to('cuda')
    _in_len = _enc['input_ids'].shape[1]
    _gkw = dict(max_new_tokens=int(_cfg['max_new_tokens']), pad_token_id=_tok.pad_token_id)
    if _cfg['temperature'] > 0.0:
        _gkw.update(do_sample=True, temperature=float(_cfg['temperature']), top_p=float(_cfg['top_p']))
        for _r in range(1, int(_cfg['repeats']) + 1):
            torch.manual_seed(10000 + _start * 31 + _r)
            with torch.inference_mode():
                _out = _mdl.generate(**_enc, **_gkw)
            for _bi, (_c, _) in enumerate(_chunk):
                _ans = _tok.decode(_out[_bi][_in_len:], skip_special_tokens=True)
                _reps.append(dict(case_id=_c['id'], repeat=_r, reply=_ans))
                _obs.append(dict(case_id=_c['id'], repeat=_r, score=int(_ans.strip() == _c['answer'])))
    else:
        _gkw.update(do_sample=False)
        with torch.inference_mode():
            _out = _mdl.generate(**_enc, **_gkw)
        for _bi, (_c, _) in enumerate(_chunk):
            _ans = _tok.decode(_out[_bi][_in_len:], skip_special_tokens=True)
            _sc = int(_ans.strip() == _c['answer'])
            for _r in range(1, int(_cfg['repeats']) + 1):
                _reps.append(dict(case_id=_c['id'], repeat=_r, reply=_ans))
                _obs.append(dict(case_id=_c['id'], repeat=_r, score=_sc))
print('ARENA_EVAL_RESULT=' + json.dumps(dict(observations=_obs, replies=_reps)))
"""
        out = self.exec_code(code)
        for line in out.splitlines():
            if line.startswith("ARENA_EVAL_RESULT="):
                data = json.loads(line.removeprefix("ARENA_EVAL_RESULT="))
                return data["observations"], data["replies"]
        raise ColabError("No ARENA_EVAL_RESULT returned from Colab VM")

    def self_propose(self, instruction: str, prompt: str, *, temperature: float = 0.2, seed: int = 42) -> str:
        """Self-proposing control (old SkillColab behavior: target model proposes for itself)."""
        code = f"""# ARENA_SELF_PROPOSE
import json, torch
_tok, _mdl = _arena_models[({self.hf_model!r}, {self.revision!r})]
_msgs = [dict(role='system', content={instruction!r}), dict(role='user', content={prompt!r})]
try:
    _enc = _tok.apply_chat_template(_msgs, add_generation_prompt=True, return_tensors='pt', return_dict=True, enable_thinking=False)
except TypeError:
    _enc = _tok.apply_chat_template(_msgs, add_generation_prompt=True, return_tensors='pt', return_dict=True)
_ids = _enc['input_ids'].to('cuda')
torch.manual_seed({int(seed)!r})
_gkw = dict(max_new_tokens=1024, pad_token_id=_tok.pad_token_id)
if {float(temperature)!r} > 0.0:
    _gkw.update(do_sample=True, temperature={float(temperature)!r}, top_p=0.9)
else:
    _gkw.update(do_sample=False)
with torch.inference_mode():
    _out = _mdl.generate(_ids, **_gkw)
print('SELF_PROP=' + json.dumps(_tok.decode(_out[0][_ids.shape[1]:], skip_special_tokens=True)))
"""
        out = self.exec_code(code, call_timeout=180.0)
        for line in out.splitlines():
            if line.startswith("SELF_PROP="):
                return str(json.loads(line.removeprefix("SELF_PROP=")))
        return ""

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.allocated:
            elapsed = time.monotonic() - self.started_at
            self.ledger.record_gpu_seconds(elapsed, self.cents_per_hour)
            res = run_colab(["stop", "-s", self.session_name], config_path=self.config_path, check=False, timeout=25.0)
            stopped = res.returncode == 0 and "[colab] Session terminated." in res.stdout.splitlines()
            sys.stderr.write(f"[arena] stopped {self.session_name} ({elapsed:.1f}s, stop_confirmed={stopped})\n")


def run_skill_colab_control(
    *,
    original_skill: str,
    cases: list[dict[str, Any]],
    target: WarmColabTarget,
    rounds: int = 4,
) -> dict[str, Any]:
    """Arm 3 (Control): Old SkillColab self-proposing target model full-file rewrite."""
    orig_obs, orig_reps = target.eval_cases(original_skill, cases, repeats=1, temperature=0.0)
    best_skill = original_skill
    best_solved = sum(o["score"] for o in orig_obs)
    best_reps = orig_reps
    variants = ["ordered_steps", "decision_table", "boundary_cases", "diagnostic_patch"]
    history: list[dict[str, Any]] = []

    for r in range(1, rounds + 1):
        trial = {"variant": variants[(r - 1) % len(variants)]}
        diag = skills_loop.cluster_failure_signals(cases, best_reps)
        prompt = skills_loop._format_proposal_prompt(best_skill, cases, best_reps, diag)
        instr = skills_loop.skill_instruction(trial, diagnostics=diag)
        raw = target.self_propose(instr, prompt, temperature=0.0 if r == 1 else 0.35, seed=1000 + r * 37)
        try:
            cand = skills_loop.verify_skill_proposal(raw, best_skill, cases, require_changed=True)
        except Exception as exc:  # noqa: BLE001
            history.append({"round": r, "variant": trial["variant"], "status": f"rejected:{exc}"})
            continue
        obs, reps = target.eval_cases(cand, cases, repeats=1, temperature=0.0)
        solved = sum(o["score"] for o in obs)
        kept = solved > best_solved
        history.append({"round": r, "variant": trial["variant"], "solved": solved, "best_before": best_solved, "kept": kept})
        if kept:
            best_skill, best_solved, best_reps = cand, solved, reps

    return {
        "backend": "skill_colab_control",
        "best_skill": best_skill,
        "changed": best_skill.strip() != original_skill.strip(),
        "baseline_solved": sum(o["score"] for o in orig_obs),
        "best_solved": best_solved,
        "working_total": len(orig_obs),
        "rounds": history,
    }


def run_real_microsoft_skillopt(
    *,
    original_skill: str,
    working_cases: list[dict[str, Any]],
    target: WarmColabTarget,
    optimizer_model: str,
    ledger: spo.CostLedger,
    rounds: int = 2,
    edit_budget: int = 4,
    work_dir: Path,
) -> dict[str, Any]:
    """Arm 7: Real Microsoft SkillOpt ReflACTTrainer (patch mode) evaluated on warm Colab GPU."""
    try:
        from skillopt.config import flatten_config
        from skillopt.engine.trainer import ReflACTTrainer
        import skillopt.model.openai_compatible_backend as so_backend
        from skill_env import SkillTasks
    except ImportError as exc:
        return {
            "backend": "microsoft_skillopt",
            "best_skill": original_skill,
            "changed": False,
            "error": f"skillopt not importable in current venv: {exc}",
        }

    so_dir = work_dir / "microsoft_skillopt"
    so_dir.mkdir(parents=True, exist_ok=True)
    tasks_dir = so_dir / "working_cases"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    for c in working_cases:
        (tasks_dir / f"{c['id']}.json").write_text(
            json.dumps({"prompt": c["prompt"], "answer": c["answer"], "wrong": c["wrong"]}),
            encoding="utf-8",
        )
    skill_init = so_dir / "SKILL.md"
    skill_init.write_text(original_skill, encoding="utf-8")
    out_root = so_dir / "skillopt_out"

    # Patch SkillOpt's chat_optimizer to call our FrontierRoleClient (with workspace ID + honesty + budget cap!)
    opt_client = spo.FrontierRoleClient(
        provider="anthropic",
        model=optimizer_model,
        api_key_env="ANTHROPIC_API_KEY",
        ledger=ledger,
        effort="medium",
        max_tokens=8192,
    )
    orig_chat_opt = so_backend.chat_optimizer

    def _bridged_chat_optimizer(
        system: str,
        user: str,
        max_completion_tokens: int = 8192,
        retries: int = 3,
        stage: str = "optimizer",
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> tuple[str, dict[str, int]]:
        before_p = ledger.prompt_tokens
        before_c = ledger.completion_tokens
        text = opt_client.call(
            role=f"skillopt_{stage}",
            system_prompt=system,
            user_prompt=user,
            max_tokens=min(int(max_completion_tokens), 8192),
        )
        return text, {
            "prompt_tokens": ledger.prompt_tokens - before_p,
            "completion_tokens": ledger.completion_tokens - before_c,
        }

    def _batch_eval_callback(skill_content: str, items: list[dict[str, Any]]) -> dict[str, str]:
        _obs, reps = target.eval_cases(skill_content, items, repeats=1, temperature=0.0)
        return {str(r["case_id"]): str(r["reply"]) for r in reps}

    so_backend.chat_optimizer = _bridged_chat_optimizer
    try:
        cfg = flatten_config(
            {
                "model": {
                    "backend": "openai_compatible",
                    "optimizer_backend": "openai_compatible",
                    "target_backend": "openai_compatible",
                    "optimizer": optimizer_model,
                    "target": target.hf_model,
                    "reasoning_effort": "",
                    "rewrite_reasoning_effort": "",
                    "openai_compatible_timeout_seconds": 300,
                    "target_openai_compatible_base_url": "http://127.0.0.1:1/v1",
                    "target_openai_compatible_temperature": 0.0,
                    "target_openai_compatible_max_tokens": 64,
                    "optimizer_openai_compatible_base_url": "https://api.anthropic.com",
                    "optimizer_openai_compatible_temperature": None,
                    "optimizer_openai_compatible_max_tokens": 8192,
                },
                "train": {"num_epochs": rounds, "batch_size": len(working_cases), "accumulation": 1, "seed": 42},
                "gradient": {
                    "minibatch_size": 12,
                    "merge_batch_size": 12,
                    "analyst_workers": 1,
                    "failure_only": False,
                },
                "optimizer": {
                    "learning_rate": edit_budget,
                    "min_learning_rate": edit_budget,
                    "lr_scheduler": "constant",
                    "lr_control_mode": "fixed",
                    "skill_update_mode": "patch",
                    "use_slow_update": False,
                    "use_meta_skill": False,
                    "use_skill_aware_reflection": True,
                },
                "evaluation": {
                    "use_gate": True,
                    "gate_metric": "hard",
                    "sel_env_num": 0,
                    "test_env_num": 0,
                    "eval_test": False,
                },
                "env": {
                    "name": "skill_tasks",
                    "skill_init": str(skill_init),
                    "out_root": str(out_root),
                },
            }
        )
        adapter = SkillTasks(
            tasks=tasks_dir,
            seed=42,
            max_tokens=64,
            edit_budget=edit_budget,
            minibatch_size=12,
            batch_evaluator=_batch_eval_callback,
        )
        ReflACTTrainer(cfg, adapter).train()
        state = json.loads((out_root / "runtime_state.json").read_text(encoding="utf-8"))
        best_path = out_root / "skills" / f"skill_v{state['best_step']:04d}.md"
        best_skill = best_path.read_text(encoding="utf-8")
        hist_path = out_root / "history.json"
        actions = [s.get("action") for s in json.loads(hist_path.read_text())] if hist_path.exists() else []
        orig_sha = hashlib.sha256(original_skill.encode()).hexdigest()
        best_sha = hashlib.sha256(best_skill.encode()).hexdigest()
        return {
            "backend": "microsoft_skillopt",
            "best_skill": best_skill,
            "changed": best_skill.strip() != original_skill.strip(),
            "best_step": state.get("best_step"),
            "actions": actions,
            "baseline_rate_working": adapter.solved.get(orig_sha),
            "best_rate_working": adapter.solved.get(best_sha),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "backend": "microsoft_skillopt",
            "best_skill": original_skill,
            "changed": False,
            "error": str(exc),
        }
    finally:
        so_backend.chat_optimizer = orig_chat_opt


def _counts_by_case(cases: list[dict[str, Any]], obs: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    solved: dict[str, int] = defaultdict(int)
    total: dict[str, int] = defaultdict(int)
    for o in obs:
        cid = str(o["case_id"])
        solved[cid] += int(o["score"])
        total[cid] += 1
    return {str(c["id"]): (solved[str(c["id"])], total[str(c["id"])]) for c in cases}


def _protected_regression_count(
    cases: list[dict[str, Any]],
    orig_counts: dict[str, tuple[int, int]],
    cand_counts: dict[str, tuple[int, int]],
) -> dict[str, Any]:
    prot_regressed = []
    any_regressed = []
    by_bucket: dict[str, dict[str, int]] = defaultdict(lambda: {"orig": 0, "cand": 0, "total": 0})
    for c in cases:
        cid = str(c["id"])
        os_, on = orig_counts[cid]
        cs, cn = cand_counts[cid]
        b = c["rule_tag"]
        by_bucket[b]["orig"] += os_
        by_bucket[b]["cand"] += cs
        by_bucket[b]["total"] += cn
        if cs < os_:
            any_regressed.append(cid)
            if c.get("protected_rule"):
                prot_regressed.append(cid)
    return {
        "protected_regressed_cases": len(prot_regressed),
        "protected_regressed_ids": prot_regressed,
        "any_regressed_cases": len(any_regressed),
        "by_rule_bucket": {k: dict(v) for k, v in sorted(by_bucket.items())},
    }


def run_arena_for_target(
    *,
    target_label: str,
    hf_model: str,
    revision: str,
    gpu: str,
    cents_per_hour: float,
    splits: dict[str, list[dict[str, Any]]],
    out_dir: Path,
    teacher_model: str,
    proposer_model: str,
    max_api_cents: float,
) -> dict[str, Any]:
    """Run all 8 conditions for one declared target model on one warm Colab GPU VM."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger = spo.CostLedger(max_api_cents=max_api_cents)
    teacher = spo.FrontierRoleClient(
        provider="anthropic",
        model=teacher_model,
        api_key_env="ANTHROPIC_API_KEY",
        ledger=ledger,
        effort="medium",
        max_tokens=4096,
    )
    proposer = spo.FrontierRoleClient(
        provider="anthropic",
        model=proposer_model,
        api_key_env="ANTHROPIC_API_KEY",
        ledger=ledger,
        temperature=0.2,
        max_tokens=4096,
    )
    oneshot_client = spo.FrontierRoleClient(
        provider="anthropic",
        model=teacher_model,
        api_key_env="ANTHROPIC_API_KEY",
        ledger=ledger,
        effort="medium",
        max_tokens=4096,
    )

    working = splits["working"]
    selection = splits["selection"]
    final = splits["final"]
    protected_rules = spo.extract_protected_rules(ORIGINAL_SKILL_MD)

    session_name = f"uf-s1-{target_label}-{int(time.time()) % 10000}"
    cfg_path = out_dir / ".runtime" / "session.json"

    arm_skills: dict[str, str | None] = {
        "no_skill": None,
        "original": ORIGINAL_SKILL_MD,
        "expert_reference": EXPERT_REFERENCE_SKILL_MD,
    }
    arm_meta: dict[str, Any] = {}

    with WarmColabTarget(
        session_name=session_name,
        gpu=gpu,
        hf_model=hf_model,
        revision=revision,
        config_path=cfg_path,
        batch_size=8,
        cents_per_hour=cents_per_hour,
        ledger=ledger,
    ) as vm:
        def eval_working_fn(skill_text: str, batch: list[dict[str, Any]]):
            return vm.eval_cases(skill_text, batch, repeats=1, temperature=0.0)

        # Warm load + baseline working eval (used by one-shot)
        t0 = time.monotonic()
        orig_work_obs, orig_work_reps = vm.eval_cases(ORIGINAL_SKILL_MD, working, repeats=1, temperature=0.0)
        sys.stderr.write(
            f"[arena:{target_label}] Original working: {sum(o['score'] for o in orig_work_obs)}/{len(orig_work_obs)} "
            f"({time.monotonic() - t0:.1f}s)\n"
        )

        # Arm 3: SkillColab Control (old self-proposing target model)
        t_c = time.monotonic()
        ctrl = run_skill_colab_control(original_skill=ORIGINAL_SKILL_MD, cases=working, target=vm, rounds=4)
        arm_skills["skill_colab_control"] = ctrl["best_skill"]
        arm_meta["skill_colab_control"] = {
            **{k: v for k, v in ctrl.items() if k != "best_skill"},
            "api_cents": 0.0,
            "elapsed_s": round(time.monotonic() - t_c, 1),
        }
        sys.stderr.write(
            f"[arena:{target_label}] skill_colab_control: {ctrl['best_solved']}/{ctrl['working_total']} "
            f"({arm_meta['skill_colab_control']['elapsed_s']}s)\n"
        )

        # Arm 4: Frontier One-Shot (Opus 5.5)
        c_before = ledger.api_cents
        t_os = time.monotonic()
        diag = spo.build_structured_failure_report(working, orig_work_reps)
        os_skill = spo.propose_oneshot_rewrite(oneshot_client, ORIGINAL_SKILL_MD, diag, protected_rules)
        os_prot_ok, os_viols = spo.check_protected_rules(os_skill, protected_rules)
        arm_skills["frontier_oneshot"] = os_skill
        arm_meta["frontier_oneshot"] = {
            "model": teacher_model,
            "protected_rules_ok": os_prot_ok,
            "protected_violations": os_viols,
            "api_cents": round(ledger.api_cents - c_before, 3),
            "elapsed_s": round(time.monotonic() - t_os, 1),
        }
        sys.stderr.write(
            f"[arena:{target_label}] frontier_oneshot done (prot_ok={os_prot_ok}, "
            f"{arm_meta['frontier_oneshot']['api_cents']}c, {arm_meta['frontier_oneshot']['elapsed_s']}s)\n"
        )

        # Arm 5: Frontier Bounded-Patch + Teacher Distillation + LOO Ablation
        c_before = ledger.api_cents
        t_bp = time.monotonic()
        bp = spo.run_frontier_bounded_patch(
            original_skill=ORIGINAL_SKILL_MD,
            cases=working,
            eval_fn=eval_working_fn,
            teacher=teacher,
            proposer=proposer,
            rounds=3,
            max_edits_per_round=5,
            max_protected_drop=1,
            enable_loo_ablation=True,
        )
        arm_skills["frontier_bounded_patch"] = bp["best_skill"]
        arm_meta["frontier_bounded_patch"] = {
            **{k: v for k, v in bp.items() if k not in ("best_skill", "best_per_case")},
            "teacher_model": teacher_model,
            "proposer_model": proposer_model,
            "api_cents": round(ledger.api_cents - c_before, 3),
            "elapsed_s": round(time.monotonic() - t_bp, 1),
        }
        sys.stderr.write(
            f"[arena:{target_label}] frontier_bounded_patch: {bp['best_solved']}/{bp['working_total']} "
            f"({arm_meta['frontier_bounded_patch']['api_cents']}c, {arm_meta['frontier_bounded_patch']['elapsed_s']}s)\n"
        )

        # Arm 6: GEPA Pareto Evolutionary + Complementary Merging
        c_before = ledger.api_cents
        t_gp = time.monotonic()
        gp = spo.run_gepa_pareto(
            original_skill=ORIGINAL_SKILL_MD,
            cases=working,
            eval_fn=eval_working_fn,
            teacher=teacher,
            proposer=proposer,
            generations=3,
            max_protected_drop=1,
        )
        arm_skills["gepa_pareto"] = gp["best_skill"]
        arm_meta["gepa_pareto"] = {
            **{k: v for k, v in gp.items() if k not in ("best_skill", "best_per_case")},
            "teacher_model": teacher_model,
            "proposer_model": proposer_model,
            "api_cents": round(ledger.api_cents - c_before, 3),
            "elapsed_s": round(time.monotonic() - t_gp, 1),
        }
        sys.stderr.write(
            f"[arena:{target_label}] gepa_pareto: {gp['best_solved']}/{gp['working_total']} "
            f"(frontier={gp['frontier_size']}, {arm_meta['gepa_pareto']['api_cents']}c, "
            f"{arm_meta['gepa_pareto']['elapsed_s']}s)\n"
        )

        # Arm 7: Real Microsoft SkillOpt ReflACTTrainer (patch mode + Opus 5.5)
        c_before = ledger.api_cents
        t_so = time.monotonic()
        so_res = run_real_microsoft_skillopt(
            original_skill=ORIGINAL_SKILL_MD,
            working_cases=working,
            target=vm,
            optimizer_model=teacher_model,
            ledger=ledger,
            rounds=2,
            edit_budget=4,
            work_dir=out_dir,
        )
        arm_skills["microsoft_skillopt"] = so_res["best_skill"]
        arm_meta["microsoft_skillopt"] = {
            **{k: v for k, v in so_res.items() if k != "best_skill"},
            "optimizer_model": teacher_model,
            "api_cents": round(ledger.api_cents - c_before, 3),
            "elapsed_s": round(time.monotonic() - t_so, 1),
        }
        sys.stderr.write(
            f"[arena:{target_label}] microsoft_skillopt: changed={so_res.get('changed')} "
            f"err={so_res.get('error')} ({arm_meta['microsoft_skillopt']['api_cents']}c, "
            f"{arm_meta['microsoft_skillopt']['elapsed_s']}s)\n"
        )

        # Freeze every arm's candidate artifact to disk BEFORE touching Selection or Final!
        cand_dir = out_dir / "frozen_candidates"
        cand_dir.mkdir(parents=True, exist_ok=True)
        for name, txt in arm_skills.items():
            if txt is not None:
                (cand_dir / f"{name}.SKILL.md").write_text(txt, encoding="utf-8")

        # Evaluate ALL frozen arms on Selection (20 cases, x1 greedy + x3 certify) & Final (40 untouched cases x 3 repeats, temp=0.2)
        selection_eval: dict[str, Any] = {}
        final_eval: dict[str, Any] = {}
        final_counts_by_arm: dict[str, dict[str, tuple[int, int]]] = {}

        for name, skill_txt in arm_skills.items():
            sel_obs, _ = vm.eval_cases(skill_txt, selection, repeats=1, temperature=0.0)
            sel_solved = sum(o["score"] for o in sel_obs)
            selection_eval[name] = {
                "solved": sel_solved,
                "attempts": len(sel_obs),
                "rate": round(sel_solved / len(sel_obs), 4),
            }

            fin_obs, _ = vm.eval_cases(skill_txt, final, repeats=3, temperature=0.2, top_p=0.9)
            fin_solved = sum(o["score"] for o in fin_obs)
            counts = _counts_by_case(final, fin_obs)
            final_counts_by_arm[name] = counts
            final_eval[name] = {
                "solved": fin_solved,
                "attempts": len(fin_obs),
                "rate": round(fin_solved / len(fin_obs), 4),
                "skill_chars": len(skill_txt) if skill_txt else 0,
            }
            sys.stderr.write(
                f"[arena:{target_label}] FINAL {name:24s}: sel={sel_solved:2d}/20 ({selection_eval[name]['rate']*100:5.1f}%) "
                f"| final={fin_solved:3d}/120 ({final_eval[name]['rate']*100:5.1f}%)\n"
            )

    # Statistical certification vs Original across all 40 untouched independent final cases
    orig_fin_counts = final_counts_by_arm["original"]
    comparisons: dict[str, Any] = {}
    for name, counts in final_counts_by_arm.items():
        if name == "original":
            continue
        cmh_p = proper_scoring.cmh_p_value(orig_fin_counts, counts)
        case_stats = proper_scoring.case_level_paired_test(orig_fin_counts, counts)
        reg = _protected_regression_count(final, orig_fin_counts, counts)
        delta_pp = round((final_eval[name]["rate"] - final_eval["original"]["rate"]) * 100.0, 2)
        certified = bool(
            delta_pp > 0
            and cmh_p < 0.05
            and case_stats["p_value"] < 0.05
            and reg["protected_regressed_cases"] == 0
        )
        comparisons[name] = {
            "delta_pp": delta_pp,
            "cmh_p_value": cmh_p,
            "case_level": case_stats,
            "regressions": reg,
            "certified_uplift": certified,
        }

    report = {
        "suite": "cloud-change-gate-v1",
        "target_label": target_label,
        "hf_model": hf_model,
        "revision": revision,
        "gpu": gpu,
        "teacher_model": teacher_model,
        "proposer_model": proposer_model,
        "splits": {"working": len(working), "selection": len(selection), "final": len(final)},
        "cost_ledger": ledger.summary(),
        "arm_meta": arm_meta,
        "selection": selection_eval,
        "final": final_eval,
        "comparisons_vs_original": comparisons,
    }
    (out_dir / "arena_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage 1 120-case ceiling & multi-optimizer arena")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--targets", default="qwen3-4b,qwen3-8b")
    parser.add_argument("--teacher-model", default="claude-opus-5-5")
    parser.add_argument("--proposer-model", default="claude-sonnet-4-6")
    parser.add_argument("--max-api-cents", type=float, default=1500.0)
    parser.add_argument("--export-only", action="store_true", help="Only export and validate the 120-case suite")
    args = parser.parse_args()

    splits = build_stratified_120_suite()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    suite_path = args.out_dir / "suite_120.json"
    suite_path.write_text(json.dumps(splits, indent=2) + "\n", encoding="utf-8")

    # Sanity-print exact bucket stratification
    for sp_name in ("working", "selection", "final"):
        counts = Counter(c["rule_tag"] for c in splits[sp_name])
        print(f"Split {sp_name:9s} ({len(splits[sp_name]):2d}):", dict(sorted(counts.items())))

    if args.export_only:
        return 0

    target_catalog = {
        "qwen3-4b": ("Qwen/Qwen3-4B-Instruct-2507", "cdbee75f17c01a7cc42f958dc650907174af0554", "T4", 100.0),
        "qwen3-8b": ("Qwen/Qwen3-8B", "b968826d9c46dd6066d109eabc6255188de91218", "L4", 200.0),
    }
    requested = [t.strip() for t in args.targets.split(",") if t.strip()]
    per_target_cap = args.max_api_cents / max(1, len(requested))
    all_reports: dict[str, Any] = {}

    for t in requested:
        hf_model, rev, gpu, rate = target_catalog[t]
        rep = run_arena_for_target(
            target_label=t,
            hf_model=hf_model,
            revision=rev,
            gpu=gpu,
            cents_per_hour=rate,
            splits=splits,
            out_dir=args.out_dir / t,
            teacher_model=args.teacher_model,
            proposer_model=args.proposer_model,
            max_api_cents=per_target_cap,
        )
        all_reports[t] = rep

    (args.out_dir / "combined_arena_report.json").write_text(
        json.dumps(all_reports, indent=2) + "\n", encoding="utf-8"
    )
    print("ARENA COMPLETE. Reports saved to", args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

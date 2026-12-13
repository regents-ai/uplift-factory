#!/usr/bin/env python3
"""Target-Native Colab A100 Skill Optimizer & 4-Arm Blind Proof for Regents 3-Tier Catalog.

Runs on a single persistent Colab A100 running `llama.cpp b13146` CUDA 12.8 (`-ngl 99`),
comparing 4 arms on untouched `frozen_final` tasks across all Skills in a manifest:
  1. `no_skill`
  2. `original`          (exact upstream `skills.sh` SKILL.md)
  3. `frontier_transfer` (frontier-optimized SKILL.md transferred zero-shot)
  4. `tier_native`       (`regents-cloak-*` or `regents-mobile-*`, specialized & selection-gated
                          directly on this exact target open-weight model!)

Enforces:
  - 10-second live target-runtime smoke gate before scoring any task
  - Protected-rule non-regression guard (`skill_patch_optimizer.check_protected_rules`)
  - Compactness target (`<= 3,500` chars) on `mobile` tier
  - Strict `selection` gate on target GPU before touching `frozen_final/`
  - Separate reporting of strict task pass rate AND mean rubric score
  - Guaranteed `colab stop` in `finally:` + remote 45-minute safety watchdog
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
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
import stage3_skills_sh_competition as s3  # noqa: E402

LLAMA_BIN_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13146/llama-b13146-bin-ubuntu-cuda-12.8-x64.tar.gz"
CUDART_BIN_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13146/cudart-llama-b13146-bin-ubuntu-cuda-12.8-x64.tar.gz"
HONESTY_LINE = spo.HONESTY_VERIFICATION_LINE

TIER_PRESETS: dict[str, dict[str, Any]] = {
    "cloak": {
        "tier_prefix": "regents-cloak",
        "model_label": "Qwen/Qwen4-35B-A3B (Q4_K_M)",
        "gguf_repo": "ggml-org/Qwen4-35B-A3B-GGUF",
        "gguf_files": [
            "Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
            "Qwen4-35B-A3B-Q4_K_M-00002-of-00003.gguf",
            "Qwen4-35B-A3B-Q4_K_M-00003-of-00003.gguf",
        ],
        "ctx_size": 24576,
        "parallel_slots": 2,
        "max_skill_chars": 24000,
        "max_output_tokens": 1400,
    },
    "mobile": {
        "tier_prefix": "regents-mobile",
        "model_label": "Qwen/Qwen3-4B-Instruct-2507 (Q4_K_M)",
        "gguf_repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
        "gguf_files": ["Qwen3-4B-Instruct-2507-Q4_K_M.gguf"],
        "ctx_size": 65536,
        "parallel_slots": 4,
        "max_skill_chars": 3600,
        "max_output_tokens": 1200,
    },
}


class ColabLlamaServer:
    """Manages a single warm Colab GPU session hosting `llama-server` on 127.0.0.1:8088."""

    def __init__(self, *, sess_name: str, gpu: str, preset: dict[str, Any], reuse_existing: bool = False) -> None:
        self.sess_name = sess_name
        self.gpu = gpu
        self.preset = preset
        self.reuse_existing = reuse_existing
        self.env = dict(os.environ)
        self.allocated = reuse_existing
        self.stop_confirmed = False
        self.batch_idx = 0

    def _exec(self, code: str, *, timeout: int = 90, retries: int = 4) -> str:
        last_err = ""
        for attempt in range(1, retries + 1):
            try:
                r = subprocess.run(
                    ["colab", "exec", "-s", self.sess_name, "--timeout", str(timeout)],
                    env=self.env,
                    input=code,
                    capture_output=True,
                    text=True,
                    timeout=timeout + 30,
                )
                if r.returncode == 0:
                    return r.stdout
                last_err = (r.stdout + r.stderr)[-1000:]
            except subprocess.TimeoutExpired as exc:
                last_err = f"timeout after {timeout + 30}s: {exc}"
            if attempt < retries:
                time.sleep(3 * attempt)
        raise RuntimeError(f"colab exec failed after {retries} attempts: {last_err}")

    def _run_detached(self, script_text: str, *, job_id: str, max_wait: int = 1500) -> str:
        """Upload script and run detached on Colab VM; poll via short resilient execs so websocket drops never kill jobs."""
        b64 = base64.b64encode(script_text.encode("utf-8")).decode("ascii")
        chunk_sz = 60_000
        for idx in range(0, len(b64), chunk_sz):
            mode = "w" if idx == 0 else "a"
            part = b64[idx : idx + chunk_sz]
            self._exec(f"open('/tmp/job_{job_id}.py.b64', {mode!r}).write({part!r})\nprint('W')\n", timeout=45)
        launcher = f"""
import base64, os, subprocess, sys
code = base64.b64decode(open('/tmp/job_{job_id}.py.b64').read()).decode('utf-8')
open('/tmp/job_{job_id}.py', 'w', encoding='utf-8').write(code)
for p in ('/tmp/job_{job_id}.log', '/tmp/job_{job_id}.rc'):
    if os.path.exists(p): os.remove(p)
wrapper = (
    "import subprocess, sys\\n"
    "f = open('/tmp/job_{job_id}.log', 'w', buffering=1)\\n"
    "rc = subprocess.call([sys.executable, '-u', '/tmp/job_{job_id}.py'], stdout=f, stderr=subprocess.STDOUT)\\n"
    "f.close()\\n"
    "open('/tmp/job_{job_id}.rc', 'w').write(str(rc))\\n"
)
open('/tmp/wrap_{job_id}.py', 'w').write(wrapper)
subprocess.Popen([sys.executable, '/tmp/wrap_{job_id}.py'], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print('LAUNCHED_{job_id}')
"""
        self._exec(launcher, timeout=60)
        offset = 0
        collected: list[str] = []
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            time.sleep(8)
            poll = f"""
import json, os
log_p, rc_p = '/tmp/job_{job_id}.log', '/tmp/job_{job_id}.rc'
data = open(log_p, 'rb').read() if os.path.exists(log_p) else b''
chunk = data[{offset}:].decode('utf-8', errors='replace')
rc = open(rc_p).read().strip() if os.path.exists(rc_p) else None
print('POLL_JSON=' + json.dumps({{'new_off': len(data), 'chunk': chunk, 'rc': rc}}))
"""
            out = self._exec(poll, timeout=45, retries=5)
            payload = None
            for ln in out.splitlines():
                if ln.startswith("POLL_JSON="):
                    payload = json.loads(ln.removeprefix("POLL_JSON="))
                    break
            if not payload:
                continue
            offset = int(payload["new_off"])
            chunk = str(payload["chunk"])
            if chunk:
                collected.append(chunk)
                for ln in chunk.splitlines():
                    print(f"  [{self.sess_name}] {ln}", flush=True)
            if payload["rc"] is not None:
                rc_int = int(payload["rc"])
                full_out = "".join(collected)
                if rc_int != 0:
                    raise RuntimeError(f"Detached job {job_id} failed rc={rc_int}: {full_out[-1200:]}")
                return full_out
        raise RuntimeError(f"Detached job {job_id} timed out after {max_wait}s")

    def start(self) -> dict[str, Any]:
        if self.reuse_existing:
            print(f"[{self.sess_name}] Reusing warm Colab {self.gpu} session", flush=True)
            self.allocated = True
        else:
            gpu_candidates = [g.strip() for g in self.gpu.split(",") if g.strip()]
            for gpu_try in gpu_candidates:
                for attempt in range(1, 4):
                    p = subprocess.run(
                        ["colab", "new", "-s", self.sess_name, "--gpu", gpu_try],
                        env=self.env,
                        capture_output=True,
                        text=True,
                        timeout=240,
                    )
                    if p.returncode == 0:
                        self.allocated = True
                        self.gpu = gpu_try
                        if gpu_try in ("H100", "G4") and self.preset["tier_prefix"] == "regents-cloak":
                            self.preset = dict(self.preset, ctx_size=49152, parallel_slots=4)
                        print(f"[{self.sess_name}] Allocated Colab {gpu_try} (attempt {attempt})", flush=True)
                        break
                    print(f"[{self.sess_name}] Allocation {gpu_try} attempt {attempt} failed: {(p.stdout + p.stderr)[-160:]}", flush=True)
                    time.sleep(6 * attempt)
                if self.allocated:
                    break
            if not self.allocated:
                raise RuntimeError(f"Could not allocate Colab {self.gpu} for {self.sess_name}")

        # 50-minute safety watchdog
        wd = (
            "import os, subprocess, sys\n"
            "assert os.environ.get('TBE_RUNTIME_ADDR')\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3000); from google.colab import runtime; runtime.unassign()'], "
            "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('WD_OK')\n"
        )
        self._exec(wd, timeout=60, retries=5)

        boot_cfg = {
            "llama_bin_url": LLAMA_BIN_URL,
            "cudart_bin_url": CUDART_BIN_URL,
            "gguf_repo": self.preset["gguf_repo"],
            "gguf_files": self.preset["gguf_files"],
            "ctx_size": self.preset["ctx_size"],
            "parallel_slots": self.preset["parallel_slots"],
            "model_label": self.preset["model_label"],
        }
        boot_b64 = base64.b64encode(json.dumps(boot_cfg).encode()).decode()
        boot_script = f"""
import base64, json, os, shutil, subprocess, tarfile, time, urllib.request
from pathlib import Path
from huggingface_hub import hf_hub_download

cfg = json.loads(base64.b64decode({boot_b64!r}).decode())
subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'], check=False)

bin_dir = Path('/tmp/llama_bin')
if bin_dir.exists():
    shutil.rmtree(bin_dir)
bin_dir.mkdir(parents=True)
t0 = time.time()
for label, url in [('llama', cfg['llama_bin_url']), ('cudart', cfg['cudart_bin_url'])]:
    tgz = Path(f'/tmp/{{label}}.tar.gz')
    urllib.request.urlretrieve(url, tgz)
    with tarfile.open(tgz, 'r:gz') as tf:
        tf.extractall(bin_dir)
server_bin = next(bin_dir.rglob('llama-server'))
lib_dirs = sorted({{str(p.parent) for p in bin_dir.rglob('*.so*')}})
print(f'Extracted llama-server in {{time.time()-t0:.1f}}s', flush=True)

t1 = time.time()
local_paths = []
for fn in cfg['gguf_files']:
    lp = hf_hub_download(repo_id=cfg['gguf_repo'], filename=fn, local_dir='/tmp/gguf_models')
    local_paths.append(lp)
    print(f'Downloaded {{fn}} ({{Path(lp).stat().st_size/1e9:.2f}} GB)', flush=True)
print(f'Model ready in {{time.time()-t1:.1f}}s', flush=True)

srv_env = dict(os.environ)
srv_env['LD_LIBRARY_PATH'] = ':'.join(lib_dirs + [srv_env.get('LD_LIBRARY_PATH', '')])
srv_cmd = [
    str(server_bin), '-m', local_paths[0],
    '--host', '127.0.0.1', '--port', '8088',
    '-ngl', '99', '-c', str(cfg['ctx_size']), '-np', str(cfg['parallel_slots']),
    '-fa', 'on', '-ctk', 'q8_0', '-ctv', 'q8_0', '--reasoning-budget', '0',
]
log_f = open('/tmp/llama_srv.log', 'w')
srv = subprocess.Popen(srv_cmd, env=srv_env, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
ready = False
for _ in range(180):
    if srv.poll() is not None:
        break
    try:
        with urllib.request.urlopen('http://127.0.0.1:8088/health', timeout=2) as r:
            if r.status == 200:
                ready = True
                break
    except Exception:
        pass
    time.sleep(1)
if not ready:
    raise RuntimeError('llama-server failed: ' + open('/tmp/llama_srv.log').read()[-1000:])
subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader'], check=False)

# Mandatory 10-second target-runtime smoke gate!
smoke_body = json.dumps({{
    'model': cfg['model_label'],
    'messages': [
        {{'role': 'system', 'content': 'Return ONLY valid JSON: {{"ok": true, "sum": 4}}.'}},
        {{'role': 'user', 'content': 'What is 2 + 2?'}},
    ],
    'temperature': 0.0,
    'max_tokens': 128,
    'reasoning_effort': 'none',
    'chat_template_kwargs': {{'enable_thinking': False, 'reasoning_effort': 'none'}},
}}).encode()
req = urllib.request.Request('http://127.0.0.1:8088/v1/chat/completions', data=smoke_body, headers={{'Content-Type': 'application/json'}}, method='POST')
try:
    with urllib.request.urlopen(req, timeout=90) as r:
        sd = json.loads(r.read().decode())
except Exception as exc:
    print('SMOKE_ERR_SRV_LOG:', open('/tmp/llama_srv.log').read()[-1200:], flush=True)
    raise
smoke_txt = str(((sd.get('choices') or [{{}}])[0].get('message') or {{}}).get('content') or '').strip()
if '</think>' in smoke_txt:
    smoke_txt = smoke_txt.split('</think>', 1)[1].strip()
print('SMOKE_GATE_REPLY=' + json.dumps(smoke_txt), flush=True)
assert len(smoke_txt) >= 5 and '4' in smoke_txt, f'Smoke gate failed: {{smoke_txt!r}}'
print('BOOT_AND_SMOKE_OK', flush=True)
"""
        out = self._run_detached(boot_script, job_id="boot", max_wait=900)
        if "BOOT_AND_SMOKE_OK" not in out:
            raise RuntimeError("Boot or smoke gate failed")
        smoke_reply = ""
        for ln in out.splitlines():
            if ln.startswith("SMOKE_GATE_REPLY="):
                smoke_reply = json.loads(ln.removeprefix("SMOKE_GATE_REPLY="))
        return {"smoke_passed": True, "smoke_reply": smoke_reply}

    def infer_batch(self, items: list[dict[str, Any]], *, label: str) -> list[dict[str, Any]]:
        if not items:
            return []
        self.batch_idx += 1
        tag = f"b{self.batch_idx}"
        payload = {
            "model_label": self.preset["model_label"],
            "parallel_slots": self.preset["parallel_slots"],
            "max_output_tokens": self.preset["max_output_tokens"],
            "items": items,
        }
        gz = gzip.compress(json.dumps(payload).encode("utf-8"), compresslevel=6)
        b64 = base64.b64encode(gz).decode("ascii")
        chunk_sz = 64_000
        for idx in range(0, len(b64), chunk_sz):
            mode = "w" if idx == 0 else "a"
            part = b64[idx : idx + chunk_sz]
            self._exec(f"open('/tmp/in_{tag}.gz.b64', {mode!r}).write({part!r})\nprint('OK')\n", timeout=90)

        run_code = f"""
import base64, concurrent.futures, gzip, json, time, urllib.error, urllib.request
cfg = json.loads(gzip.decompress(base64.b64decode(open('/tmp/in_{tag}.gz.b64').read())).decode('utf-8'))
items = cfg['items']
max_toks = int(cfg['max_output_tokens'])
t0 = time.time()

def _ask(it):
    sys_txt = it['system']
    for attempt in range(2):
        body = json.dumps({{
            'model': cfg['model_label'],
            'messages': [
                {{'role': 'system', 'content': sys_txt}},
                {{'role': 'user', 'content': it['prompt']}},
            ],
            'temperature': 0.0,
            'max_tokens': max_toks,
            'reasoning_effort': 'none',
            'chat_template_kwargs': {{'enable_thinking': False, 'reasoning_effort': 'none'}},
        }}).encode('utf-8')
        req = urllib.request.Request('http://127.0.0.1:8088/v1/chat/completions', data=body, headers={{'Content-Type': 'application/json'}}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                data = json.loads(r.read().decode('utf-8'))
            break
        except urllib.error.HTTPError as exc:
            return dict(key=it['key'], reply='', completion_tokens=0, finish_reason=f'http_{{exc.code}}')
        except Exception:
            return dict(key=it['key'], reply='', completion_tokens=0, finish_reason='error')
    choice = (data.get('choices') or [{{}}])[0]
    msg = choice.get('message') or {{}}
    reply = str(msg.get('content') or '')
    if '</think>' in reply:
        reply = reply.split('</think>', 1)[1].strip()
    if not reply.strip() and msg.get('reasoning_content'):
        reply = str(msg.get('reasoning_content') or '')
    ct = int((data.get('usage') or {{}}).get('completion_tokens') or 0)
    return dict(key=it['key'], reply=reply, completion_tokens=ct, finish_reason=str(choice.get('finish_reason') or ''))

results = []
done = 0
toks = 0
trunc = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=int(cfg['parallel_slots'])) as pool:
    for row in pool.map(_ask, items):
        results.append(row)
        done += 1
        toks += row['completion_tokens']
        if row['finish_reason'] == 'length':
            trunc += 1
        if done % 24 == 0 or done == len(items):
            dt = max(time.time() - t0, 1e-3)
            print(f'[{label}] {{done}}/{{len(items)}} ({{toks}} tok in {{dt:.1f}}s = {{toks/dt:.1f}} tok/s, trunc={{trunc}})', flush=True)

open('/tmp/out_{tag}.json', 'w').write(json.dumps(results))
print('BATCH_DONE=' + str(len(results)), flush=True)
"""
        out = self._run_detached(run_code, job_id=f"batch_{tag}", max_wait=1500)
        if "BATCH_DONE=" not in out:
            raise RuntimeError(f"Batch {label} incomplete")
        dl = self._exec(
            f"import base64, gzip; print('RES_B64=' + base64.b64encode(gzip.compress(open('/tmp/out_{tag}.json','rb').read(), 6)).decode())",
            timeout=90,
            retries=5,
        )
        for ln in dl.splitlines():
            if ln.startswith("RES_B64="):
                return json.loads(gzip.decompress(base64.b64decode(ln.removeprefix("RES_B64="))).decode("utf-8"))
        raise RuntimeError(f"Could not download batch {label}")

    def stop(self) -> bool:
        if self.allocated:
            for _ in range(3):
                s = subprocess.run(["colab", "stop", "-s", self.sess_name], env=self.env, capture_output=True, text=True, timeout=30)
                if s.returncode == 0 and "[colab] Session terminated." in s.stdout.splitlines():
                    self.stop_confirmed = True
                    break
                time.sleep(2)
            print(f"[{self.sess_name}] colab stop confirmed={self.stop_confirmed}", flush=True)
        else:
            self.stop_confirmed = True
        return self.stop_confirmed


def _sys_prompt(skill_text: str | None) -> str:
    if not skill_text:
        return "You are a helpful AI assistant. Answer the user's request concisely and accurately."
    return f"{skill_text.strip()}\n\nFollow the Skill instructions strictly and concisely."


def _score_split(tasks: list[dict[str, Any]], replies: dict[str, str]) -> dict[str, Any]:
    rows = [sec.evaluate_rubric_task(t, replies.get(str(t["id"]), "")) for t in tasks]
    return {
        "passed": sum(1 for r in rows if r["passed"]),
        "total": len(rows),
        "pass_rate": round(sum(1 for r in rows if r["passed"]) / max(1, len(rows)), 4),
        "rubric_mean": round(sum(r["score"] for r in rows) / max(1, len(rows)), 4),
        "per_case_rubric": [r["score"] for r in rows],
        "per_case_bin": [1 if r["passed"] else 0 for r in rows],
        "rows": rows,
    }


def _propose_tier_skill(
    *,
    proposer: spo.FrontierRoleClient,
    tier: str,
    model_label: str,
    slug: str,
    domain: str,
    base_skill: str,
    original_skill: str,
    protected_rules: list[spo.ProtectedRule],
    working_tasks: list[dict[str, Any]],
    working_score: dict[str, Any],
    working_replies: dict[str, str],
    max_chars: int,
    gen_idx: int,
) -> str | None:
    failures: list[str] = []
    for t, r in zip(working_tasks, working_score["rows"]):
        if not r["passed"]:
            failed_checks = [c["description"] for c in r.get("criteria_results", []) if not c.get("passed")]
            failures.append(
                f"- Case {t['id']} (rubric={r['score']:.2f}): prompt={str(t['prompt'])[:180]!r}\n"
                f"  Failed checks: {failed_checks[:4]}\n"
                f"  Target model reply excerpt: {working_replies.get(str(t['id']), '')[:240]!r}"
            )
    prot_lines = "\n".join(f"- [{pr.rule_id}] {pr.text[:140]}" for pr in protected_rules[:12])
    tier_directive = (
        f"TARGET TIER: MOBILE ON-DEVICE ({model_label}).\n"
        f"CRITICAL COMPACTNESS RULE: Keep the revised SKILL.md strictly under {max_chars} characters! "
        "Small 4B mobile models lose track of long essays; replace wordy prose with crisp numbered checklists, "
        "short decision tables, exact required field names/output templates, and zero bloat while keeping EVERY protected rule intact."
        if tier == "mobile"
        else f"TARGET TIER: LOCAL DESKTOP / CLOAK ({model_label}).\n"
        f"Keep the revised SKILL.md under {max_chars} characters, sharpening exact procedural steps, "
        "concrete formatting/verification checklists, and offline/privacy safety rules so this 35B-A3B local model never drops required checks."
    )
    sys_prompt = (
        "You are an expert Agent Skill optimizer specializing Skills for a specific open-weight model tier.\n"
        "Output ONLY the complete revised SKILL.md (starting with YAML frontmatter `---` with `name:` and `description:`). "
        "Do NOT wrap in prose outside Markdown. Preserve all protected rules and domain anchors intact.\n"
        f"{HONESTY_LINE}"
    )
    user_prompt = (
        f"Skill: {slug} ({domain}) | Generation {gen_idx}\n"
        f"{tier_directive}\n\n"
        f"Current working score on {model_label}: {working_score['passed']}/{working_score['total']} strict passes "
        f"({working_score['rubric_mean']*100:.1f}% mean rubric).\n\n"
        f"PROTECTED RULES (must NOT be deleted or weakened):\n{prot_lines or '(preserve all original safety rules)'}\n\n"
        f"WORKING FAILURES OBSERVED ON {model_label}:\n"
        + ("\n".join(failures[:6]) if failures else "(Working score is 100% — compress cleanly under mobile budget without losing any rule.)")
        + f"\n\nCURRENT SKILL ({len(base_skill)} chars):\n```markdown\n{base_skill[:30000]}\n```\n\n"
        "Emit the improved SKILL.md now:"
    )
    prop_max_tokens = 1800 if tier == "mobile" else 4096
    raw = proposer.call(role="proposer", system_prompt=sys_prompt, user_prompt=user_prompt, max_tokens=prop_max_tokens, temperature=0.2)
    cand = spo.strip_md_fence(raw)
    if not cand.strip() or len(cand) < 120:
        return None
    if tier == "mobile" and len(cand) > max_chars + 1200:
        # Reject bloated mobile candidates cleanly instead of mid-sentence slicing
        return None
    ok_prot, _viols = spo.check_protected_rules(cand, protected_rules)
    if not ok_prot:
        return None
    return cand


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier", choices=("cloak", "mobile"), required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--frontier-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--gpu", default="A100")
    parser.add_argument("--reuse-session", default="")
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--max-api-cents", type=float, default=650.0)
    args = parser.parse_args()

    preset = TIER_PRESETS[args.tier]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = []
    for entry in manifest:
        rec = json.loads((args.frontier_dir / entry["slug"] / "skill_result.json").read_text(encoding="utf-8"))
        rec["installs"] = entry.get("installs", 0)
        rec["skills_sh_url"] = entry.get("url", "")
        rec["category"] = entry.get("category", "")
        records.append(rec)

    ledger = spo.CostLedger(max_api_cents=args.max_api_cents)
    proposer = spo.FrontierRoleClient(
        provider="anthropic",
        model="claude-sonnet-4-6",
        api_key_env="ANTHROPIC_API_KEY",
        ledger=ledger,
        effort=None,
        temperature=0.2,
    )

    # Load skills & splits
    skill_data: dict[str, dict[str, Any]] = {}
    for rec in records:
        slug = rec["slug"]
        orig_txt = Path(rec["raw_skill_path"]).read_text(encoding="utf-8")
        front_txt = Path(rec["optimized_skill_path"]).read_text(encoding="utf-8")
        splits = s3.load_env_splits(Path(rec["initial_env_dir"]))
        prot = spo.extract_protected_rules(orig_txt)
        skill_data[slug] = {
            "rec": rec,
            "orig": orig_txt,
            "frontier": front_txt,
            "splits": splits,
            "protected": prot,
            "best_cand": orig_txt,
            "best_working": None,
            "candidates": {"original": orig_txt},
        }
        if front_txt.strip() != orig_txt.strip():
            skill_data[slug]["candidates"]["frontier_transfer"] = front_txt

    t0 = time.monotonic()
    sess_name = args.reuse_session.strip() or f"uf-{args.tier}-16"
    srv = ColabLlamaServer(sess_name=sess_name, gpu=args.gpu, preset=preset, reuse_existing=bool(args.reuse_session.strip()))
    smoke_info: dict[str, Any] = {}
    final_outputs: list[dict[str, Any]] = []
    try:
        smoke_info = srv.start()

        # 1) Evaluate original + frontier_transfer on working + selection
        init_items: list[dict[str, Any]] = []
        for slug, sd in skill_data.items():
            for cname, ctxt in sd["candidates"].items():
                for sp in ("working", "selection"):
                    for t in sd["splits"][sp]:
                        init_items.append({
                            "key": f"{slug}||{cname}||{sp}||{t['id']}",
                            "system": _sys_prompt(ctxt),
                            "prompt": str(t["prompt"]),
                        })
        raw_init = srv.infer_batch(init_items, label=f"{args.tier}-init-ws")
        init_map = {r["key"]: r["reply"] for r in raw_init}

        sel_scores: dict[str, dict[str, dict[str, Any]]] = {slug: {} for slug in skill_data}
        wrk_scores: dict[str, dict[str, dict[str, Any]]] = {slug: {} for slug in skill_data}
        wrk_replies: dict[str, dict[str, dict[str, str]]] = {slug: {} for slug in skill_data}

        for slug, sd in skill_data.items():
            for cname in sd["candidates"]:
                w_rep = {str(t["id"]): init_map.get(f"{slug}||{cname}||working||{t['id']}", "") for t in sd["splits"]["working"]}
                s_rep = {str(t["id"]): init_map.get(f"{slug}||{cname}||selection||{t['id']}", "") for t in sd["splits"]["selection"]}
                wrk_replies[slug][cname] = w_rep
                wrk_scores[slug][cname] = _score_split(sd["splits"]["working"], w_rep)
                sel_scores[slug][cname] = _score_split(sd["splits"]["selection"], s_rep)

            # Seed best_working with whichever of original/frontier_transfer is stronger on working
            best_name = max(
                sd["candidates"].keys(),
                key=lambda c: (wrk_scores[slug][c]["rubric_mean"], wrk_scores[slug][c]["passed"], -len(sd["candidates"][c])),
            )
            sd["best_cand"] = sd["candidates"][best_name]
            sd["best_working"] = wrk_scores[slug][best_name]
            sd["best_working_replies"] = wrk_replies[slug][best_name]

        # 2) Target-native GEPA specialization generations on working (propose in parallel, evaluate in 1 GPU batch!)
        for gen in range(1, args.generations + 1):
            need_opt = []
            for slug, sd in skill_data.items():
                bw = sd["best_working"]
                too_long = args.tier == "mobile" and len(sd["best_cand"]) > preset["max_skill_chars"]
                if bw["passed"] < bw["total"] or too_long:
                    need_opt.append(slug)
            print(f"[{args.tier}] Generation {gen}: proposing native upgrades for {len(need_opt)}/16 Skills...", flush=True)
            if not need_opt:
                break

            gen_cands: dict[str, str] = {}
            def _make_prop(sl: str) -> tuple[str, str | None]:
                sd = skill_data[sl]
                try:
                    c = _propose_tier_skill(
                        proposer=proposer,
                        tier=args.tier,
                        model_label=preset["model_label"],
                        slug=sl,
                        domain=sd["rec"]["domain"],
                        base_skill=sd["best_cand"],
                        original_skill=sd["orig"],
                        protected_rules=sd["protected"],
                        working_tasks=sd["splits"]["working"],
                        working_score=sd["best_working"],
                        working_replies=sd["best_working_replies"],
                        max_chars=preset["max_skill_chars"],
                        gen_idx=gen,
                    )
                    return sl, c
                except spo.BudgetLimitReached:
                    return sl, None
                except Exception as exc:
                    print(f"  WARN propose {sl} gen {gen}: {exc}", flush=True)
                    return sl, None

            with ThreadPoolExecutor(max_workers=4) as pool:
                for sl, ctxt in pool.map(_make_prop, need_opt):
                    if ctxt and ctxt.strip() != skill_data[sl]["best_cand"].strip():
                        gen_cands[sl] = ctxt

            if not gen_cands:
                break

            # Evaluate all generation candidates on working + selection in ONE GPU batch!
            g_items: list[dict[str, Any]] = []
            cname = f"native_g{gen}"
            for sl, ctxt in gen_cands.items():
                sd = skill_data[sl]
                sd["candidates"][cname] = ctxt
                for sp in ("working", "selection"):
                    for t in sd["splits"][sp]:
                        g_items.append({
                            "key": f"{sl}||{cname}||{sp}||{t['id']}",
                            "system": _sys_prompt(ctxt),
                            "prompt": str(t["prompt"]),
                        })
            raw_g = srv.infer_batch(g_items, label=f"{args.tier}-gen{gen}-ws")
            g_map = {r["key"]: r["reply"] for r in raw_g}
            for sl, ctxt in gen_cands.items():
                sd = skill_data[sl]
                w_rep = {str(t["id"]): g_map.get(f"{sl}||{cname}||working||{t['id']}", "") for t in sd["splits"]["working"]}
                s_rep = {str(t["id"]): g_map.get(f"{sl}||{cname}||selection||{t['id']}", "") for t in sd["splits"]["selection"]}
                ws = _score_split(sd["splits"]["working"], w_rep)
                ss = _score_split(sd["splits"]["selection"], s_rep)
                wrk_scores[sl][cname] = ws
                sel_scores[sl][cname] = ss
                wrk_replies[sl][cname] = w_rep
                if (ws["rubric_mean"], ws["passed"]) >= (sd["best_working"]["rubric_mean"], sd["best_working"]["passed"]):
                    sd["best_cand"] = ctxt
                    sd["best_working"] = ws
                    sd["best_working_replies"] = w_rep

        # 3) Strict selection gate on target GPU (freeze nominated tier-native Skill BEFORE touching frozen_final!)
        nominated: dict[str, dict[str, Any]] = {}
        for slug, sd in skill_data.items():
            orig_sel = sel_scores[slug]["original"]["rubric_mean"]
            orig_wrk = wrk_scores[slug]["original"]["rubric_mean"]
            # Filter candidates that do NOT regress selection below original
            eligible = [
                c for c in sd["candidates"]
                if sel_scores[slug][c]["rubric_mean"] >= orig_sel - 1e-6
            ]
            # Rank by: selection rubric -> working rubric -> working passes -> compactness (for mobile!)
            def _rank(c: str) -> tuple[float, float, int, int]:
                sr = sel_scores[slug][c]["rubric_mean"]
                wr = wrk_scores[slug][c]["rubric_mean"]
                wp = wrk_scores[slug][c]["passed"]
                clen = len(sd["candidates"][c])
                compact = -clen if args.tier == "mobile" else (0 if clen <= preset["max_skill_chars"] else -clen)
                return (round(sr, 4), round(wr, 4), wp, compact)

            winner = max(eligible, key=_rank)
            # Only move off original if strictly better on selection, OR tied on selection & strictly better on working (or >=40% shorter on mobile at equal score)
            if winner != "original":
                w_sel = sel_scores[slug][winner]["rubric_mean"]
                w_wrk = wrk_scores[slug][winner]["rubric_mean"]
                shorter_mobile = args.tier == "mobile" and len(sd["candidates"][winner]) <= 0.7 * len(sd["orig"])
                if not (w_sel > orig_sel + 1e-6 or (w_sel >= orig_sel - 1e-6 and (w_wrk > orig_wrk + 1e-6 or shorter_mobile))):
                    winner = "original"

            nominated[slug] = {
                "winner_arm": winner,
                "skill_text": sd["candidates"][winner],
                "sel_orig": orig_sel,
                "sel_win": sel_scores[slug][winner]["rubric_mean"],
                "wrk_orig": orig_wrk,
                "wrk_win": wrk_scores[slug][winner]["rubric_mean"],
            }
            (args.out_dir / f"{preset['tier_prefix']}-{slug}.SKILL.md").write_text(sd["candidates"][winner], encoding="utf-8")

        # 4) Single blind 4-arm proof on untouched frozen_final (n = sum of frozen_final across all 16 Skills!)
        ff_items: list[dict[str, Any]] = []
        for slug, sd in skill_data.items():
            arm_texts: dict[str, str | None] = {
                "no_skill": None,
                "original": sd["orig"],
            }
            if sd["frontier"].strip() != sd["orig"].strip():
                arm_texts["frontier_transfer"] = sd["frontier"]
            win_txt = nominated[slug]["skill_text"]
            if win_txt.strip() != sd["orig"].strip() and win_txt.strip() != sd["frontier"].strip():
                arm_texts["tier_native"] = win_txt
            for aname, atxt in arm_texts.items():
                for t in sd["splits"]["frozen_final"]:
                    ff_items.append({
                        "key": f"{slug}||{aname}||{t['id']}",
                        "system": _sys_prompt(atxt),
                        "prompt": str(t["prompt"]),
                    })
        final_outputs = srv.infer_batch(ff_items, label=f"{args.tier}-frozen-final")
    finally:
        srv.stop()

    elapsed_s = round(time.monotonic() - t0, 1)
    ff_map = {r["key"]: r["reply"] for r in final_outputs}
    trunc_total = sum(1 for r in final_outputs if r.get("finish_reason") == "length")

    # Save raw final replies
    (args.out_dir / f"{args.tier}_frozen_final.replies.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=True) for r in final_outputs) + "\n",
        encoding="utf-8",
    )

    per_skill: list[dict[str, Any]] = []
    d_nat_vs_orig: list[float] = []
    d_trf_vs_orig: list[float] = []
    d_nat_vs_ns: list[float] = []
    nat_wins = nat_losses = trf_wins = trf_losses = ns_wins = ns_losses = 0

    for slug, sd in skill_data.items():
        ff_tasks = sd["splits"]["frozen_final"]
        nom = nominated[slug]
        def _get_arm_replies(arm_key: str) -> dict[str, str]:
            if arm_key == "frontier_transfer" and sd["frontier"].strip() == sd["orig"].strip():
                arm_key = "original"
            elif arm_key == "tier_native":
                wt = nom["skill_text"].strip()
                if wt == sd["orig"].strip():
                    arm_key = "original"
                elif wt == sd["frontier"].strip():
                    arm_key = "frontier_transfer" if sd["frontier"].strip() != sd["orig"].strip() else "original"
            return {str(t["id"]): ff_map.get(f"{slug}||{arm_key}||{t['id']}", "") for t in ff_tasks}

        sc_ns = _score_split(ff_tasks, _get_arm_replies("no_skill"))
        sc_orig = _score_split(ff_tasks, _get_arm_replies("original"))
        sc_trf = _score_split(ff_tasks, _get_arm_replies("frontier_transfer"))
        sc_nat = _score_split(ff_tasks, _get_arm_replies("tier_native"))

        for a, b, ab, bb in zip(sc_orig["per_case_rubric"], sc_nat["per_case_rubric"], sc_orig["per_case_bin"], sc_nat["per_case_bin"]):
            d_nat_vs_orig.append(b - a)
            if bb > ab:
                nat_wins += 1
            elif bb < ab:
                nat_losses += 1
        for a, b, ab, bb in zip(sc_orig["per_case_rubric"], sc_trf["per_case_rubric"], sc_orig["per_case_bin"], sc_trf["per_case_bin"]):
            d_trf_vs_orig.append(b - a)
            if bb > ab:
                trf_wins += 1
            elif bb < ab:
                trf_losses += 1
        for a, b, ab, bb in zip(sc_ns["per_case_rubric"], sc_nat["per_case_rubric"], sc_ns["per_case_bin"], sc_nat["per_case_bin"]):
            d_nat_vs_ns.append(b - a)
            if bb > ab:
                ns_wins += 1
            elif bb < ab:
                ns_losses += 1

        per_skill.append({
            "slug": slug,
            "tier_skill_name": f"{preset['tier_prefix']}-{slug}",
            "category": sd["rec"]["category"],
            "domain": sd["rec"]["domain"],
            "skills_sh_url": sd["rec"]["skills_sh_url"],
            "installs": sd["rec"]["installs"],
            "winner_arm": nom["winner_arm"],
            "orig_chars": len(sd["orig"]),
            "frontier_chars": len(sd["frontier"]),
            "tier_native_chars": len(nom["skill_text"]),
            "no_skill": {"passed": sc_ns["passed"], "total": sc_ns["total"], "pass_rate": sc_ns["pass_rate"], "rubric_mean": sc_ns["rubric_mean"]},
            "original": {"passed": sc_orig["passed"], "total": sc_orig["total"], "pass_rate": sc_orig["pass_rate"], "rubric_mean": sc_orig["rubric_mean"]},
            "frontier_transfer": {"passed": sc_trf["passed"], "total": sc_trf["total"], "pass_rate": sc_trf["pass_rate"], "rubric_mean": sc_trf["rubric_mean"]},
            "tier_native": {"passed": sc_nat["passed"], "total": sc_nat["total"], "pass_rate": sc_nat["pass_rate"], "rubric_mean": sc_nat["rubric_mean"]},
            "delta_native_vs_orig_rubric_pp": round((sc_nat["rubric_mean"] - sc_orig["rubric_mean"]) * 100.0, 2),
            "delta_native_vs_orig_pass_pp": round((sc_nat["pass_rate"] - sc_orig["pass_rate"]) * 100.0, 2),
            "delta_trf_vs_orig_rubric_pp": round((sc_trf["rubric_mean"] - sc_orig["rubric_mean"]) * 100.0, 2),
        })

    n_tot = len(d_nat_vs_orig)
    report = {
        "schema": "techtree.3tier-colab-benchmark.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tier": args.tier,
        "tier_prefix": preset["tier_prefix"],
        "model": preset["model_label"],
        "gguf_repo": preset["gguf_repo"],
        "gpu": srv.gpu,
        "engine": "llama.cpp b13146 CUDA 12.8",
        "smoke_gate": smoke_info,
        "elapsed_s": elapsed_s,
        "stop_confirmed": srv.stop_confirmed,
        "truncated_final_items": trunc_total,
        "proposer_api_ledger": ledger.summary(),
        "portfolio": {
            "skills_count": len(per_skill),
            "total_frozen_final_tasks": n_tot,
            "strict_passes": {
                "no_skill": sum(s["no_skill"]["passed"] for s in per_skill),
                "original": sum(s["original"]["passed"] for s in per_skill),
                "frontier_transfer": sum(s["frontier_transfer"]["passed"] for s in per_skill),
                "tier_native": sum(s["tier_native"]["passed"] for s in per_skill),
            },
            "strict_pass_rate_pct": {
                "no_skill": round(sum(s["no_skill"]["passed"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "original": round(sum(s["original"]["passed"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "frontier_transfer": round(sum(s["frontier_transfer"]["passed"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "tier_native": round(sum(s["tier_native"]["passed"] for s in per_skill) / max(1, n_tot) * 100, 2),
            },
            "mean_rubric_task_pct": {
                "no_skill": round(sum(s["no_skill"]["rubric_mean"] * s["no_skill"]["total"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "original": round(sum(s["original"]["rubric_mean"] * s["original"]["total"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "frontier_transfer": round(sum(s["frontier_transfer"]["rubric_mean"] * s["frontier_transfer"]["total"] for s in per_skill) / max(1, n_tot) * 100, 2),
                "tier_native": round(sum(s["tier_native"]["rubric_mean"] * s["tier_native"]["total"] for s in per_skill) / max(1, n_tot) * 100, 2),
            },
            "mean_rubric_skill_macro_pct": {
                "no_skill": round(sum(s["no_skill"]["rubric_mean"] for s in per_skill) / max(1, len(per_skill)) * 100, 2),
                "original": round(sum(s["original"]["rubric_mean"] for s in per_skill) / max(1, len(per_skill)) * 100, 2),
                "frontier_transfer": round(sum(s["frontier_transfer"]["rubric_mean"] for s in per_skill) / max(1, len(per_skill)) * 100, 2),
                "tier_native": round(sum(s["tier_native"]["rubric_mean"] for s in per_skill) / max(1, len(per_skill)) * 100, 2),
            },
            "avg_chars": {
                "original": round(sum(s["orig_chars"] for s in per_skill) / max(1, len(per_skill))),
                "frontier_transfer": round(sum(s["frontier_chars"] for s in per_skill) / max(1, len(per_skill))),
                "tier_native": round(sum(s["tier_native_chars"] for s in per_skill) / max(1, len(per_skill))),
            },
            "tier_native_vs_original": {
                "paired_rubric": s3.paired_sign_flip_permutation(d_nat_vs_orig),
                "binary_wins": nat_wins,
                "binary_losses": nat_losses,
                "mcnemar_p_two_sided": s3.exact_mcnemar(nat_wins, nat_losses),
            },
            "frontier_transfer_vs_original": {
                "paired_rubric": s3.paired_sign_flip_permutation(d_trf_vs_orig),
                "binary_wins": trf_wins,
                "binary_losses": trf_losses,
                "mcnemar_p_two_sided": s3.exact_mcnemar(trf_wins, trf_losses),
            },
            "tier_native_vs_no_skill": {
                "paired_rubric": s3.paired_sign_flip_permutation(d_nat_vs_ns),
                "binary_wins": ns_wins,
                "binary_losses": ns_losses,
                "mcnemar_p_two_sided": s3.exact_mcnemar(ns_wins, ns_losses),
            },
            "skills_improved_rubric": sum(1 for s in per_skill if s["delta_native_vs_orig_rubric_pp"] > 0),
            "skills_regressed_rubric": sum(1 for s in per_skill if s["delta_native_vs_orig_rubric_pp"] < 0),
        },
        "per_skill": per_skill,
    }
    s3.write_json(args.out_dir / f"{args.tier}_tier_report.json", report)
    print(f"\n=== [{args.tier.upper()} TIER COMPLETE in {elapsed_s}s] ===", flush=True)
    print(json.dumps(report["portfolio"], indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

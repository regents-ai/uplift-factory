#!/usr/bin/env python3
"""Fast CUDA llama-server evaluator on Colab A100 for 2026 open-weight MoE models
(`thinkingmachines/Inkling-2-Mini` Q8_0 and `Qwen/Qwen4-35B-A3B` Q4_K_M).

Downloads prebuilt `llama.cpp` CUDA 12.8 binaries (~5s), pulls the official GGUF from HF Hub,
loads 100% on GPU (`-ngl 99`, zero CPU offload), runs 4 parallel slots against all 10 trending
`skills.sh` frozen_final tasks (`no_skill`, `original`, `optimized`), streams live progress,
scores locally against deterministic Skill2Env rubrics, and guarantees `colab stop` in `finally:`.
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
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_env_coevolution as sec  # noqa: E402
import stage3_skills_sh_competition as s3  # noqa: E402

LLAMA_BIN_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13146/llama-b13146-bin-ubuntu-cuda-12.8-x64.tar.gz"
CUDART_BIN_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13146/cudart-llama-b13146-bin-ubuntu-cuda-12.8-x64.tar.gz"


def run_eval_on_colab_a100(
    *,
    run_dir: Path,
    manifest_path: Path,
    model_label: str,
    gguf_repo: str,
    gguf_files: list[str],
    out_json: Path,
    gpu: str = "A100",
    ctx_size: int = 24576,
    parallel_slots: int = 4,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    skill_records = [
        json.loads((run_dir / entry["slug"] / "skill_result.json").read_text(encoding="utf-8"))
        for entry in manifest
    ]

    work_items: list[dict[str, Any]] = []
    for rec in skill_records:
        slug = rec["slug"]
        orig_skill = Path(rec["raw_skill_path"]).read_text(encoding="utf-8")
        opt_skill = Path(rec["optimized_skill_path"]).read_text(encoding="utf-8")
        final_tasks = s3.load_env_splits(Path(rec["initial_env_dir"]))["frozen_final"]
        arms: list[tuple[str, str | None]] = [("no_skill", None), ("original", orig_skill)]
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

    payload = {
        "model_label": model_label,
        "gguf_repo": gguf_repo,
        "gguf_files": gguf_files,
        "ctx_size": ctx_size,
        "parallel_slots": parallel_slots,
        "llama_bin_url": LLAMA_BIN_URL,
        "cudart_bin_url": CUDART_BIN_URL,
        "items": work_items,
    }
    payload_bytes = json.dumps(payload).encode("utf-8")

    cfg = Path(tempfile.mkdtemp(prefix="uf-llamacpp-")) / "session.json"
    env = dict(os.environ, COLAB_CONFIG_PATH=str(cfg))
    slug_tag = "".join(c for c in model_label.lower() if c.isalnum())[:10]
    sess_name = f"uf-s3-{slug_tag}"
    allocated = False
    t0 = time.monotonic()
    outputs: list[dict[str, Any]] = []
    err_msg: str | None = None

    try:
        for attempt in range(1, 5):
            p = subprocess.run(
                ["colab", "new", "-s", sess_name, "--gpu", gpu],
                env=env,
                capture_output=True,
                text=True,
                timeout=240,
            )
            if p.returncode == 0:
                allocated = True
                print(f"[{model_label}] Allocated Colab {gpu} session '{sess_name}' (attempt {attempt})", flush=True)
                break
            print(f"[{model_label}] Attempt {attempt} failed: {(p.stdout + p.stderr)[-180:]}", flush=True)
            time.sleep(8 * attempt)
        if not allocated:
            raise RuntimeError(f"Could not allocate Colab {gpu} for {model_label}")

        # Arm 35-minute remote watchdog (with startup retry for freshly booted Colab kernels)
        wd = (
            "import os, subprocess, sys\n"
            "assert os.environ.get('TBE_RUNTIME_ADDR')\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2100); from google.colab import runtime; runtime.unassign()'], "
            "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('WD_OK')\n"
        )
        for wd_try in range(4):
            try:
                subprocess.run(["colab", "exec", "-s", sess_name, "--timeout", "60"], env=env, input=wd, check=True, capture_output=True, text=True, timeout=80)
                break
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                if wd_try == 3:
                    raise
                time.sleep(4)

        # Upload gzip-compressed payload in 1-2 tiny chunks with retry (30x smaller!)
        gz_bytes = gzip.compress(payload_bytes, compresslevel=6)
        b64 = base64.b64encode(gz_bytes).decode("ascii")
        chunk_sz = 64_000
        for idx in range(0, len(b64), chunk_sz):
            mode = "w" if idx == 0 else "a"
            part = b64[idx : idx + chunk_sz]
            up_code = f"open('/tmp/s3_llama.gz.b64', {mode!r}).write({part!r})\nprint('CHUNK_OK')\n"
            for up_try in range(3):
                try:
                    subprocess.run(
                        ["colab", "exec", "-s", sess_name, "--timeout", "90"],
                        env=env,
                        input=up_code,
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=110,
                    )
                    break
                except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                    if up_try == 2:
                        raise
                    time.sleep(3)

        remote_code = r"""
import base64, concurrent.futures, gzip, json, os, shutil, subprocess, tarfile, time, urllib.error, urllib.request
from pathlib import Path
from huggingface_hub import hf_hub_download

cfg = json.loads(gzip.decompress(base64.b64decode(open('/tmp/s3_llama.gz.b64').read())).decode('utf-8'))
print('=== GPU ===', flush=True)
subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'], check=False)

bin_dir = Path('/tmp/llama_bin')
if bin_dir.exists():
    shutil.rmtree(bin_dir)
bin_dir.mkdir(parents=True)

t_dl = time.time()
for label, url in [('llama', cfg['llama_bin_url']), ('cudart', cfg['cudart_bin_url'])]:
    tgz = Path(f'/tmp/{label}.tar.gz')
    urllib.request.urlretrieve(url, tgz)
    with tarfile.open(tgz, 'r:gz') as tf:
        tf.extractall(bin_dir)

server_bin = next(bin_dir.rglob('llama-server'))
lib_dirs = sorted({str(p.parent) for p in bin_dir.rglob('*.so*')})
print(f'Extracted {server_bin} in {time.time()-t_dl:.1f}s (libs={len(lib_dirs)})', flush=True)

t_m = time.time()
local_paths = []
for fn in cfg['gguf_files']:
    lp = hf_hub_download(repo_id=cfg['gguf_repo'], filename=fn, local_dir='/tmp/gguf_models')
    local_paths.append(lp)
    print(f'Downloaded {fn} -> {lp} ({Path(lp).stat().st_size/1e9:.2f} GB)', flush=True)
print(f'All GGUF files ready in {time.time()-t_m:.1f}s', flush=True)

srv_env = dict(os.environ)
srv_env['LD_LIBRARY_PATH'] = ':'.join(lib_dirs + [srv_env.get('LD_LIBRARY_PATH', '')])
srv_cmd = [
    str(server_bin),
    '-m', local_paths[0],
    '--host', '127.0.0.1',
    '--port', '8088',
    '-ngl', '99',
    '-c', str(cfg['ctx_size']),
    '-np', str(cfg['parallel_slots']),
    '-fa', 'on',
    '-ctk', 'q8_0',
    '-ctv', 'q8_0',
    '--reasoning-budget', '0',
]
srv_log = open('/tmp/llama_srv.log', 'w')
srv = subprocess.Popen(srv_cmd, env=srv_env, stdout=srv_log, stderr=subprocess.STDOUT)

ready = False
for i in range(180):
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
    srv.terminate()
    srv_log.close()
    print('SERVER_FAILED_LOG:', open('/tmp/llama_srv.log').read()[-1500:], flush=True)
    raise RuntimeError('llama-server failed to start')
print('LLAMA_SERVER_READY', flush=True)

items = cfg['items']
t_gen = time.time()
done_cnt = 0
total_toks = 0

def _ask(it):
    sys_txt = it['system']
    max_toks = 1536
    for attempt in range(2):
        body = json.dumps({
            'model': cfg['model_label'],
            'messages': [
                {'role': 'system', 'content': sys_txt},
                {'role': 'user', 'content': it['prompt']},
            ],
            'temperature': 0.0,
            'max_tokens': max_toks,
            'reasoning_effort': 'none',
            'chat_template_kwargs': {'enable_thinking': False, 'reasoning_effort': 'none'},
        }).encode('utf-8')
        req = urllib.request.Request(
            'http://127.0.0.1:8088/v1/chat/completions',
            data=body,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                data = json.loads(r.read().decode('utf-8'))
            break
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode('utf-8', errors='replace')[:300]
            if exc.code == 400 and attempt == 0 and len(sys_txt) > 12000:
                print(f"  WARN 400 on {it['slug']}/{it['case_id']} ({err_body[:120]}), retrying truncated system prompt", flush=True)
                sys_txt = sys_txt[:12000]
                continue
            print(f"  ERR HTTP {exc.code} on {it['slug']}/{it['case_id']}: {err_body}", flush=True)
            return dict(slug=it['slug'], arm=it['arm'], case_id=it['case_id'], reply='', completion_tokens=0, finish_reason='error')
    choice = (data.get('choices') or [{}])[0]
    msg = choice.get('message') or {}
    finish_reason = str(choice.get('finish_reason') or '')
    reply = str(msg.get('content') or '')
    if '</think>' in reply:
        reply = reply.split('</think>', 1)[1].strip()
    if not reply.strip() and msg.get('reasoning_content'):
        reply = str(msg.get('reasoning_content') or '')
    ct = int((data.get('usage') or {}).get('completion_tokens') or 0)
    return dict(slug=it['slug'], arm=it['arm'], case_id=it['case_id'], reply=reply, completion_tokens=ct, finish_reason=finish_reason)

results = []
truncated_cnt = 0
with concurrent.futures.ThreadPoolExecutor(max_workers=int(cfg['parallel_slots'])) as pool:
    futs = [pool.submit(_ask, it) for it in items]
    for fut in concurrent.futures.as_completed(futs):
        row = fut.result()
        results.append(row)
        done_cnt += 1
        total_toks += row['completion_tokens']
        if row.get('finish_reason') == 'length':
            truncated_cnt += 1
        if done_cnt % 10 == 0 or done_cnt == len(items):
            dt = max(time.time() - t_gen, 1e-3)
            print(f'PROGRESS {done_cnt}/{len(items)} ({total_toks} toks in {dt:.1f}s = {total_toks/dt:.1f} agg tok/s, truncated={truncated_cnt})', flush=True)

srv.terminate()
srv.wait(timeout=15)
open('/tmp/s3_llama_res.json', 'w').write(json.dumps(results))
print('LLAMA_DONE count=' + str(len(results)), flush=True)
"""
        proc = subprocess.Popen(
            ["colab", "exec", "-s", sess_name, "--timeout", "1200"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(remote_code)
        proc.stdin.close()
        out_lines: list[str] = []
        for line in proc.stdout:
            out_lines.append(line)
            print(f"  [{model_label}] " + line.rstrip(), flush=True)
        rc = proc.wait(timeout=1260)
        full_out = "".join(out_lines)
        if rc != 0 or "LLAMA_DONE" not in full_out:
            err_msg = full_out[-1500:]
        else:
            dl = subprocess.run(
                ["colab", "exec", "-s", sess_name, "--timeout", "120"],
                env=env,
                input="import base64; print('RES_B64=' + base64.b64encode(open('/tmp/s3_llama_res.json','rb').read()).decode())",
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
            print(f"[{model_label}] colab stop confirmed={stop_confirmed}", flush=True)
        else:
            stop_confirmed = True

    elapsed_s = round(time.monotonic() - t0, 1)
    if err_msg or not outputs:
        res = {
            "ok": False,
            "model": model_label,
            "gguf_repo": gguf_repo,
            "gpu": gpu,
            "elapsed_s": elapsed_s,
            "stop_confirmed": stop_confirmed,
            "error": err_msg or "no_outputs",
        }
        s3.write_json(out_json, res)
        return res

    # Persist raw replies for trajectory auditability
    replies_path = out_json.with_suffix(".replies.jsonl")
    replies_path.write_text("\n".join(json.dumps(o, ensure_ascii=True) for o in outputs) + "\n", encoding="utf-8")
    truncated_total = sum(1 for o in outputs if o.get("finish_reason") == "length")

    # Score outputs locally against frozen_final programmatic rubrics
    reply_map = {(o["slug"], o["arm"], o["case_id"]): o["reply"] for o in outputs}
    per_skill: list[dict[str, Any]] = []
    deltas_opt_vs_orig: list[float] = []
    deltas_opt_vs_noskill: list[float] = []
    bin_wins = 0
    bin_losses = 0

    for rec in skill_records:
        slug = rec["slug"]
        final_tasks = s3.load_env_splits(Path(rec["initial_env_dir"]))["frozen_final"]
        changed = Path(rec["optimized_skill_path"]).read_text(encoding="utf-8").strip() != Path(rec["raw_skill_path"]).read_text(encoding="utf-8").strip()
        arm_scores: dict[str, dict[str, Any]] = {}
        for arm in ("no_skill", "original", "optimized"):
            eff_arm = "original" if (arm == "optimized" and not changed) else arm
            ev_rows = [sec.evaluate_rubric_task(t, reply_map.get((slug, eff_arm, str(t["id"])), "")) for t in final_tasks]
            arm_scores[arm] = {
                "passed": sum(1 for e in ev_rows if e["passed"]),
                "total": len(ev_rows),
                "rubric_mean": round(sum(e["score"] for e in ev_rows) / max(1, len(ev_rows)), 4),
                "per_case": [e["score"] for e in ev_rows],
                "per_case_bin": [1 if e["passed"] else 0 for e in ev_rows],
            }
        for ns, os_, opt_s, ob, nb in zip(
            arm_scores["no_skill"]["per_case"],
            arm_scores["original"]["per_case"],
            arm_scores["optimized"]["per_case"],
            arm_scores["original"]["per_case_bin"],
            arm_scores["optimized"]["per_case_bin"],
        ):
            deltas_opt_vs_orig.append(opt_s - os_)
            deltas_opt_vs_noskill.append(opt_s - ns)
            if nb > ob:
                bin_wins += 1
            elif nb < ob:
                bin_losses += 1
        per_skill.append(
            {
                "slug": slug,
                "domain": rec["domain"],
                "changed": changed,
                "no_skill": {"passed": arm_scores["no_skill"]["passed"], "total": arm_scores["no_skill"]["total"], "rubric": arm_scores["no_skill"]["rubric_mean"]},
                "original": {"passed": arm_scores["original"]["passed"], "total": arm_scores["original"]["total"], "rubric": arm_scores["original"]["rubric_mean"]},
                "optimized_transfer": {"passed": arm_scores["optimized"]["passed"], "total": arm_scores["optimized"]["total"], "rubric": arm_scores["optimized"]["rubric_mean"]},
                "delta_rubric_pp": round((arm_scores["optimized"]["rubric_mean"] - arm_scores["original"]["rubric_mean"]) * 100.0, 2),
                "skill_vs_noskill_pp": round((arm_scores["original"]["rubric_mean"] - arm_scores["no_skill"]["rubric_mean"]) * 100.0, 2),
            }
        )

    res = {
        "ok": True,
        "model": model_label,
        "gguf_repo": gguf_repo,
        "gguf_files": gguf_files,
        "engine": "llama.cpp b13146 CUDA 12.8",
        "gpu": gpu,
        "elapsed_s": elapsed_s,
        "stop_confirmed": stop_confirmed,
        "truncated_count": truncated_total,
        "total_items": len(outputs),
        "portfolio_stats": {
            "mean_no_skill_rubric": round(sum(s["no_skill"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
            "mean_original_rubric": round(sum(s["original"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
            "mean_optimized_rubric": round(sum(s["optimized_transfer"]["rubric"] for s in per_skill) / max(1, len(per_skill)), 4),
            "paired_rubric_orig_vs_opt": s3.paired_sign_flip_permutation(deltas_opt_vs_orig),
            "paired_rubric_noskill_vs_opt": s3.paired_sign_flip_permutation(deltas_opt_vs_noskill),
            "binary_wins": bin_wins,
            "binary_losses": bin_losses,
            "mcnemar_p_two_sided": s3.exact_mcnemar(bin_wins, bin_losses),
        },
        "per_skill": per_skill,
    }
    s3.write_json(out_json, res)
    print(f"\n=== [{model_label}] COMPLETE ({elapsed_s}s) ===", flush=True)
    print(json.dumps(res["portfolio_stats"], indent=2), flush=True)
    for row in per_skill:
        print(
            f"  {row['slug']:28s} ns={row['no_skill']['rubric']*100:5.1f}% "
            f"orig={row['original']['rubric']*100:5.1f}% ({row['original']['passed']}/{row['original']['total']}) -> "
            f"opt={row['optimized_transfer']['rubric']*100:5.1f}% ({row['optimized_transfer']['passed']}/{row['optimized_transfer']['total']}) "
            f"[{row['delta_rubric_pp']:+5.1f} pp]",
            flush=True,
        )
    return res


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--model", choices=("inkling2-mini", "qwen4-35b-a3b", "both"), default="both")
    args = parser.parse_args()

    rc = 0
    if args.model in ("inkling2-mini", "both"):
        r1 = run_eval_on_colab_a100(
            run_dir=args.run_dir,
            manifest_path=args.manifest,
            model_label="thinkingmachines/Inkling-2-Mini (Q8_0)",
            gguf_repo="ggml-org/Inkling-2-Mini-GGUF",
            gguf_files=["Inkling-2-Mini-Q8_0.gguf"],
            out_json=args.run_dir / "open_weight_inkling2_mini.json",
            gpu="A100",
            ctx_size=32768,
            parallel_slots=2,
        )
        if not r1.get("ok"):
            rc = 1

    if args.model in ("qwen4-35b-a3b", "both"):
        r2 = run_eval_on_colab_a100(
            run_dir=args.run_dir,
            manifest_path=args.manifest,
            model_label="Qwen/Qwen4-35B-A3B (Q4_K_M)",
            gguf_repo="ggml-org/Qwen4-35B-A3B-GGUF",
            gguf_files=[
                "Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
                "Qwen4-35B-A3B-Q4_K_M-00002-of-00003.gguf",
                "Qwen4-35B-A3B-Q4_K_M-00003-of-00003.gguf",
            ],
            out_json=args.run_dir / "open_weight_qwen4_35b_a3b.json",
            gpu="A100",
            ctx_size=32768,
            parallel_slots=2,
        )
        if not r2.get("ok"):
            rc = 1

    return rc


if __name__ == "__main__":
    sys.exit(main())

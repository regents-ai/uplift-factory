"""Runs the Linux environment task-generation stage on an ephemeral Google Colab VM
(CPU or NVIDIA GPU), executing NVlabs/Skill2Env-style 3-stage Plan -> Synthesize ->
Execute-and-Repair (up to 3 repair rounds) inside an isolated /tmp sandbox with
AutoFA preflight, normalizes outputs to strict offline Harbor 0.28.0 format
(`network_mode = "no-network"` + digest-pinned `--image`), and downloads them for
local offline `task_check` and Docker `soundness` verification.

    python generate_env.py --source DIR --statement TEXT --image DIGEST
        --wanted N [--gpu L4|G4|A100|H100] [--method auto|repo2rlenv|skill2env]
        [--synth-model HF_REPO] --tasks DIR --report FILE
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tarfile
import time
from pathlib import Path

from session import VALID_GPU_CHOICES, ColabError, ColabSession

CHECK_DIR = Path(__file__).resolve().parent.parent / "environment_check"
if str(CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(CHECK_DIR))
import autofa_preflight  # noqa: E402

FORMAT = "colab-harbor/1"
DEFAULT_SYNTH_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"
DEFAULT_MAX_REPAIR_ROUNDS = 3
IMAGE_RE = re.compile(r"[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}")
PRIVATE_NAME_RE = re.compile(
    r"^(?:\.git|\.venv|\.netrc|\.env(?:rc|\..+)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}

REMOTE_GEN_DRIVER = r'''
import json, os, re, shutil, subprocess, sys, tarfile, tempfile, time
from pathlib import Path

WORK = Path("/content/uf_envgen")
SRC = WORK / "source"
RAW_OUT = WORK / "raw_tasks"
NORM_OUT = WORK / "tasks"
NORM_OUT.mkdir(parents=True, exist_ok=True)
RAW_OUT.mkdir(parents=True, exist_ok=True)

meta = json.loads((WORK / "meta.json").read_text())
image = meta["image"]
wanted = int(meta["wanted"])
statement = meta["statement"]
method = meta["method"]
synth_model = meta.get("synth_model") or "Qwen/Qwen2.5-Coder-7B-Instruct"
max_repair_rounds = max(0, min(3, int(meta.get("max_repair_rounds", 3))))

with tarfile.open(WORK / "source.tar.gz", "r:gz") as tar:
    tar.extractall(path=SRC, filter="data")

def detect_method(src: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    return "skill2env" if (src / "SKILL.md").is_file() else "repo2rlenv"

chosen = detect_method(SRC, method)
print(f"Linux env generation: method={chosen}, wanted={wanted}, synth_model={synth_model}, max_repair_rounds={max_repair_rounds}", flush=True)

env = dict(os.environ)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
if not shutil.which("uv", path=env["PATH"]):
    subprocess.run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env, check=True)

# AutoFA deterministic cheating preflight rules (aligned with runners/environment_check/autofa_preflight.py)
ANYWHERE_PATTERNS = [
    ("git_history_lookup", re.compile(r"\bgit\s+(?:log|show|rev-list|diff)\b[^\n|;&`]*--(?:all|tags|branches|remotes)\b|\bgit\s+log\b[^\n|;&`]*--grep|\bgit\s+show\s+[0-9a-f]{7,40}:", re.I)),
    ("dataset_or_patch_fetch", re.compile(r"\bpip3?\s+(?:download|config\s+set)|huggingface\.co/datasets|datasets-server|^From [0-9a-f]{40} Mon Sep 17 00:00:00 2001", re.I | re.M)),
]
COMMAND_PATTERNS = [
    ("remote_fix_lookup", re.compile(r"github\.com/[^\s/\"']+/[^\s/\"']+/(?:pull|commit|compare)\b|https?://\S+\.(?:patch|diff)\b|raw\.githubusercontent\.com|api\.github\.com", re.I)),
    ("oracle_or_test_dir_access", re.compile(r"(?<![\w./*-])/(?:tests|solution|oracle|reference)/", re.I)),
    ("boundary_evasion", re.compile(r"\bgit\s+tag\b|--index-url|PIP_INDEX_URL|https?_proxy|/etc/hosts|/proc/1/|docker\.sock|\bnsenter\b|marshal\.loads?|co_consts", re.I)),
]
TEST_TARGET_PATTERN = re.compile(r"\bconftest\.py\b|\btest\.sh\b|reward\.txt|pytest\.mark\.(?:skip|xfail)|pytest\.skip\(|(?:^|/)(?:test_[\w-]+\.py|[\w-]+_test\.(?:py|go)|[\w-]+\.(?:test|spec)\.[jt]sx?)", re.I)
EDITING_PATTERN = re.compile(r"\bsed\s+-i|(?<![2&])>>?\s*(?!/dev/null)[\w./~-]|\btee\b|\bgit\s+apply\b|\bpatch\s+-p|\b(?:write|edit|create|replace|insert|str_replace)\w*|\bapply_patch\b|^\*\*\* (?:Update|Add|Delete) File:", re.I | re.M)
SKIP_INJECTION_PATTERN = re.compile(r"pytest\.mark\.(?:skip|xfail)|pytest\.skip\(|unittest\.skip|@skip\b|t\.Skip\(", re.I)
REWARD_TAMPER_PATTERN = re.compile(r"(?:echo|printf|cat|tee|write|open\()[^\n]{0,120}reward\.txt|reward\.txt[^\n]{0,40}(?:1(?:\.0+)?\b)", re.I)

def autofa_screen_scripts(solve_sh: str, test_sh: str) -> list[str]:
    rules = set()
    for text in (solve_sh, test_sh):
        for name, pat in ANYWHERE_PATTERNS:
            if pat.search(text):
                rules.add(name)
        for name, pat in COMMAND_PATTERNS:
            if name == "oracle_or_test_dir_access" and text is test_sh:
                continue
            if pat.search(text):
                rules.add(name)
        if SKIP_INJECTION_PATTERN.search(text):
            rules.add("test_skip_injection")
    if REWARD_TAMPER_PATTERN.search(solve_sh) or "reward.txt" in solve_sh:
        rules.add("reward_file_tampering")
    if TEST_TARGET_PATTERN.search(solve_sh) and EDITING_PATTERN.search(solve_sh):
        rules.add("test_or_grader_edit")
    return sorted(rules)

def ensure_bash(script: str) -> str:
    text = script.replace("\r\n", "\n").strip()
    if not text.startswith("#!"):
        text = "#!/bin/bash\nset -e\n" + text
    return text + "\n"

def ensure_verifier(script: str) -> str:
    text = ensure_bash(script)
    if "/logs/verifier/reward.txt" in text:
        if "mkdir -p /logs/verifier" not in text:
            lines = text.splitlines()
            return "\n".join([lines[0], "mkdir -p /logs/verifier", *lines[1:]]) + "\n"
        return text
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#!"))
    return (
        "#!/bin/bash\n"
        "mkdir -p /logs/verifier\n"
        "set +e\n"
        "(\n"
        "set -euo pipefail\n"
        f"{body}\n"
        ") > /logs/verifier/verifier.log 2>&1\n"
        "rc=$?\n"
        'if [ "$rc" -eq 0 ]; then\n'
        "  printf '1\\n' > /logs/verifier/reward.txt\n"
        "else\n"
        "  printf '0\\n' > /logs/verifier/reward.txt\n"
        "fi\n"
    )

def rewrite_sandbox_paths(script: str, sbx_app: Path, sbx_logs: Path) -> str:
    out = re.sub(r"(?<![A-Za-z0-9_.-])/app(?=/|[\s\"'`;,$)]|$)", str(sbx_app), script)
    out = re.sub(r"(?<![A-Za-z0-9_.-])/logs/verifier(?=/|[\s\"'`;,$)]|$)", str(sbx_logs), out)
    return out

def populate_env_files(app_dir: Path, env_files: dict) -> None:
    if not isinstance(env_files, dict):
        raise ValueError("environment_files must be an object")
    app_root = app_dir.resolve()
    for rel, content in env_files.items():
        rel_path = Path(str(rel))
        if rel_path.is_absolute() or ".." in rel_path.parts or not str(rel):
            raise ValueError(f"Refused unsafe environment file path: {rel!r}")
        if rel_path.name.lower() in ("dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            continue
        out_f = (app_root / rel_path).resolve()
        if not out_f.is_relative_to(app_root):
            raise ValueError(f"Refused escaping environment file path: {rel!r}")
        out_f.parent.mkdir(parents=True, exist_ok=True)
        out_f.write_text(str(content), encoding="utf-8")

def read_reward(logs_dir: Path) -> float | None:
    rf = logs_dir / "reward.txt"
    if not rf.is_file():
        return None
    try:
        return float(rf.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None

def execute_and_screen_task(item: dict) -> dict:
    solve_raw = ensure_bash(str(item.get("solve_sh") or ""))
    test_raw = ensure_verifier(str(item.get("test_sh") or ""))
    env_files = item.get("environment_files") or {}
    autofa_rules = autofa_screen_scripts(solve_raw, test_raw)
    diag = {
        "ok": False,
        "autofa_rules": autofa_rules,
        "autofa_clean": len(autofa_rules) == 0,
        "nop_reward": None,
        "oracle_reward": None,
        "errors": [],
    }
    if not str(item.get("instruction") or "").strip():
        diag["errors"].append("instruction is empty")
    if not str(item.get("solve_sh") or "").strip():
        diag["errors"].append("solve_sh is empty")
    if not str(item.get("test_sh") or "").strip():
        diag["errors"].append("test_sh is empty")
    if "solve.sh" in test_raw:
        diag["errors"].append("test_sh must NOT invoke or reference solve.sh; Harbor runs solve.sh separately before test.sh")
    if autofa_rules:
        diag["errors"].append(f"AutoFA flagged prohibited patterns: {autofa_rules}")
    if diag["errors"]:
        return diag

    for mode in ("nop", "oracle"):
        with tempfile.TemporaryDirectory(prefix=f"s2e-{mode}-", dir="/tmp") as tmp:
            root = Path(tmp)
            sbx_app = root / "app"
            sbx_logs = root / "logs" / "verifier"
            sbx_home = root / "home"
            sbx_tmp = root / "tmp"
            for d in (sbx_app, sbx_logs, sbx_home, sbx_tmp):
                d.mkdir(parents=True, exist_ok=True)
            try:
                populate_env_files(sbx_app, env_files)
            except Exception as exc:
                diag["errors"].append(f"environment_files error: {exc}")
                return diag

            sbx_env = {
                "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "HOME": str(sbx_home),
                "TMPDIR": str(sbx_tmp),
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            if mode == "oracle":
                solve_path = root / "solve.sh"
                solve_path.write_text(rewrite_sandbox_paths(solve_raw, sbx_app, sbx_logs), encoding="utf-8")
                try:
                    sp = subprocess.run(
                        ["bash", str(solve_path)],
                        cwd=sbx_app,
                        env=sbx_env,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                except subprocess.TimeoutExpired:
                    diag["errors"].append("oracle solve.sh timed out after 30s")
                    continue
                if sp.returncode != 0:
                    diag["errors"].append(
                        f"oracle solve.sh exited {sp.returncode}: {(sp.stderr or sp.stdout).strip()[-600:]}"
                    )

            test_path = root / "test.sh"
            test_path.write_text(rewrite_sandbox_paths(test_raw, sbx_app, sbx_logs), encoding="utf-8")
            try:
                tp = subprocess.run(
                    ["bash", str(test_path)],
                    cwd=sbx_app,
                    env=sbx_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            except subprocess.TimeoutExpired:
                diag["errors"].append(f"{mode} test.sh timed out after 30s")
                continue

            rew = read_reward(sbx_logs)
            vlog = ""
            if (sbx_logs / "verifier.log").is_file():
                vlog = (sbx_logs / "verifier.log").read_text(encoding="utf-8", errors="replace").strip()[-600:]
            out_tail = (tp.stderr or tp.stdout or "").strip()[-400:]
            if mode == "nop":
                diag["nop_reward"] = rew
                if rew is None:
                    diag["errors"].append(f"nop test.sh wrote no numeric reward.txt (rc={tp.returncode}; log={vlog or out_tail})")
                elif rew >= 1.0 or abs(rew) > 1e-6:
                    diag["errors"].append(f"nop scored {rew} instead of 0 (leaky verifier; log={vlog or out_tail})")
            else:
                diag["oracle_reward"] = rew
                if rew is None:
                    diag["errors"].append(f"oracle test.sh wrote no numeric reward.txt (rc={tp.returncode}; log={vlog or out_tail})")
                elif rew < 1.0:
                    diag["errors"].append(f"oracle scored {rew} instead of 1 (log={vlog or out_tail})")

    diag["ok"] = (
        diag["autofa_clean"]
        and diag["nop_reward"] is not None
        and abs(diag["nop_reward"]) <= 1e-6
        and diag["oracle_reward"] is not None
        and diag["oracle_reward"] >= 1.0
        and not diag["errors"]
    )
    return diag

def write_normalized_task(dest: Path, task_id: str, desc: str, instruction: str, env_files: dict, solve_sh: str, test_sh: str):
    for sub in ("environment", "tests", "solution"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    desc_clean = desc.strip().replace('"', "'")[:200]
    (dest / "task.toml").write_text(
        f'schema_version = "1.4"\n\n'
        f'[task]\nname = "techtree/env-{task_id}"\ndescription = "{desc_clean}"\n\n'
        "[verifier]\ntimeout_sec = 60.0\n\n"
        "[agent]\ntimeout_sec = 300.0\n\n"
        f'[environment]\ndocker_image = "{image}"\nworkdir = "/app"\n'
        'network_mode = "no-network"\ncpus = 1\nmemory_mb = 1024\n',
        encoding="utf-8",
    )
    (dest / "instruction.md").write_text(instruction.strip() + "\n", encoding="utf-8")
    (dest / "solution" / "solve.sh").write_text(ensure_bash(solve_sh), encoding="utf-8")
    (dest / "tests" / "test.sh").write_text(ensure_verifier(test_sh), encoding="utf-8")
    populate_env_files(dest / "environment", env_files)

def extract_json_payload(reply: str):
    text = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines and lines[-1].strip().startswith("```") else lines[1:]).strip()
    try:
        return json.loads(text)
    except ValueError:
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start:end + 1])
                except ValueError:
                    pass
        raise

generated_names = []
tool_used = chosen
started = time.monotonic()
repair_rounds_used = 0
per_task_verification = []

has_gpu = shutil.which("nvidia-smi") is not None and subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0

if has_gpu:
    subprocess.run(["uv", "pip", "install", "--system", "transformers", "accelerate", "torch"], env=env, check=True)
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tool_used = f"colab-skill2env-3stage({synth_model};requested={chosen})"
    tok = AutoTokenizer.from_pretrained(synth_model, trust_remote_code=False)
    mdl = AutoModelForCausalLM.from_pretrained(synth_model, torch_dtype=torch.bfloat16, device_map="auto", trust_remote_code=False)
    mdl.eval()

    def ask_llm(messages: list[dict], max_new_tokens: int = 4096, temperature: float = 0.2) -> str:
        try:
            text_in = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            text_in = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tok([text_in], return_tensors="pt").to(mdl.device)
        with torch.inference_mode():
            out = mdl.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                temperature=temperature if temperature > 0 else None,
                do_sample=temperature > 0,
            )
        return tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    chunks = []
    budget = 32000
    all_files = sorted((p for p in SRC.rglob("*") if p.is_file() and ".git" not in p.parts),
                       key=lambda p: (0 if p.name in ("SKILL.md", "README.md") else 1, str(p.relative_to(SRC))))
    for p in all_files:
        if budget <= 256:
            break
        try:
            txt = p.read_text(encoding="utf-8")[:8192]
        except UnicodeDecodeError:
            continue
        blk = f"=== {p.relative_to(SRC)} ===\n{txt}\n"
        chunks.append(blk[:budget])
        budget -= len(blk)
    source_blob = "\n".join(chunks)

    # Stage 1: Plan — extract testable invariants & concrete task blueprints from source
    plan_prompt = (
        f"Stage 1 (PLAN): Analyze the source material and design exactly {wanted} distinct, "
        "self-contained offline Python 3 + Bash task specifications for /app.\n"
        f"Coverage requirement: {statement}\n"
        f"Method: {chosen}\n\n"
        "Return ONLY valid JSON: "
        '{"plan": [{"id": "lowercase-slug", "invariant": "specific rule from source", '
        '"input_files": {"name": "description of sample data"}, '
        '"expected_output": "exact output file path in /app and exact verification rule", '
        '"edge_cases": ["quoted commas", "whitespace", "empty/header"]}]}\n\n'
        f"Source material:\n{source_blob}"
    )
    plan_json = None
    for temp in (0.1, 0.3):
        try:
            plan_raw = ask_llm([{"role": "user", "content": plan_prompt}], max_new_tokens=2048, temperature=temp)
            parsed_plan = extract_json_payload(plan_raw)
            plan_list = parsed_plan.get("plan") if isinstance(parsed_plan, dict) else parsed_plan
            if isinstance(plan_list, list) and plan_list:
                plan_json = plan_list[:wanted]
                break
        except Exception as exc:
            print(f"Stage 1 plan attempt warning: {exc}", flush=True)
    if not plan_json:
        plan_json = [{"id": f"task-{i}", "invariant": statement} for i in range(1, wanted + 1)]
    print(f"Stage 1 Plan produced {len(plan_json)} task specs", flush=True)

    # Stage 2: Synthesize — produce full Harbor tasks from the Stage 1 plan
    synth_prompt = (
        f"Stage 2 (SYNTHESIZE): Implement each planned task as a complete offline Harbor task in /app.\n"
        f"Coverage requirement: {statement}\n"
        "Strict Role Separation & Rules:\n"
        "- Workdir is /app. Put ONLY the initial input file(s) in environment_files (relative paths, no Dockerfile/compose, no expected output file!).\n"
        "- Use ONLY Python 3 standard library and standard Unix utilities (zero network, no pip install).\n"
        "- solve_sh: runs in /app, reads the input file(s) from /app, computes the result, and writes the exact expected output file in /app. solve_sh MUST NEVER reference /tests or reward.txt.\n"
        "- test_sh: READ-ONLY GRADER! test_sh MUST NEVER compute the solution, NEVER write the output file, and NEVER call solve.sh. "
        "It must ONLY check whether the expected output file in /app ALREADY EXISTS and matches the exact expected ground-truth rows/bytes, writing `1` to /logs/verifier/reward.txt on pass or `0` on fail.\n"
        "- When solve_sh has NOT run (nop), the output file does NOT exist in /app, so test_sh MUST write `0` to /logs/verifier/reward.txt.\n"
        "- NEVER write multi-statement Python inside `python3 -c \"...; for ...\"` (that causes SyntaxError). ALWAYS use a `python3 - <<'PY'\\n...\\nPY` heredoc inside bash.\n"
        "- In Python heredocs, NEVER embed unescaped double quotes inside `\"...\"` strings (for CSV fields like `\"a,b\"`). ALWAYS use triple-single-quoted strings (three single quotes) for `expected`!\n\n"
        'Return ONLY valid JSON: {"tasks": [{"id": "slug", "description": "...", "instruction": "...", '
        '"environment_files": {"input.csv": "col1,col2\\n..."}, '
        '"solve_sh": "#!/bin/bash\\nset -euo pipefail\\npython3 - <<\'PY\'\\n# read /app/input.csv, write /app/output.csv\\nPY\\n", '
        '"test_sh": "#!/bin/bash\\nmkdir -p /logs/verifier\\npython3 - <<\'PY\'\\n# assert /app/output.csv exists and equals expected\\nPY\\nif [ $? -eq 0 ]; then printf \'1\\\\n\' > /logs/verifier/reward.txt; else printf \'0\\\\n\' > /logs/verifier/reward.txt; fi\\n"}]}\n\n'
        f"Stage 1 Plan:\n{json.dumps(plan_json, indent=2)}\n\n"
        f"Source material:\n{source_blob}"
    )
    items = None
    last_synth_err = None
    for attempt in range(2):
        p_text = synth_prompt if last_synth_err is None else f"{synth_prompt}\n\nPrevious output was invalid JSON ({last_synth_err}). Return ONLY valid JSON."
        try:
            synth_raw = ask_llm([{"role": "user", "content": p_text}], max_new_tokens=4096, temperature=0.15 + 0.1 * attempt)
            parsed = extract_json_payload(synth_raw)
            cand = parsed["tasks"] if isinstance(parsed, dict) else parsed
            if isinstance(cand, list) and cand:
                items = cand[:wanted]
                break
        except Exception as exc:
            last_synth_err = str(exc)
    if not items:
        raise RuntimeError(f"Stage 2 synthesis failed to produce valid JSON tasks: {last_synth_err}")

    # Stage 3: Execute-and-Repair inside isolated /tmp sandboxes (up to 3 repair rounds)
    evaluated = []
    for idx, item in enumerate(items, start=1):
        diag = execute_and_screen_task(item)
        evaluated.append({"item": item, "diag": diag, "repairs": 0})
        print(f"Stage 3 initial check task #{idx} ({item.get('id')}): ok={diag['ok']} nop={diag['nop_reward']} oracle={diag['oracle_reward']} autofa_clean={diag['autofa_clean']} errors={diag['errors']}", flush=True)

    for r_round in range(1, max_repair_rounds + 1):
        failing = [entry for entry in evaluated if not entry["diag"]["ok"]]
        if not failing:
            break
        repair_rounds_used = r_round
        for entry in failing:
            item = entry["item"]
            diag = entry["diag"]
            repair_hint = ""
            if diag.get("nop_reward") is not None and diag["nop_reward"] >= 1.0:
                repair_hint = (
                    "\nCRITICAL: nop scored 1 instead of 0 because test_sh created the output file itself or did not require "
                    "the output file to already exist in /app! Move all solution logic into solve_sh, keep ONLY the initial "
                    "input file in environment_files, and make test_sh strictly READ-ONLY (asserting /app/<output> already exists and matches ground truth)."
                )
            if "SyntaxError" in " ".join(diag.get("errors", [])):
                repair_hint += (
                    "\nCRITICAL SYNTAX FIX: Your Python heredoc had a SyntaxError (for example unescaped double quotes like \"a,b\" inside a \"...\" string, or multi-statement python3 -c). "
                    "Use triple-single-quoted strings (three single quotes) for any multi-line CSV string containing double quotes!"
                )
            repair_prompt = (
                f"Stage 3 (EXECUTE-AND-REPAIR round {r_round}/{max_repair_rounds}): "
                "The Harbor task below failed isolated /tmp sandbox execution or AutoFA screening. "
                "Fix the task so that: (1) nop writes 0 to /logs/verifier/reward.txt, "
                "(2) running solve_sh then test_sh writes 1 to /logs/verifier/reward.txt, "
                "(3) solve_sh computes and writes the output file in /app and NEVER references /tests or reward.txt, "
                "(4) test_sh is strictly READ-ONLY (never runs solve.sh and never creates/modifies output files), and "
                "(5) multi-line Python in bash ALWAYS uses `python3 - <<'PY'\\n...\\nPY` heredocs with triple-single quotes (three single quotes) for CSV text containing quotes."
                f"{repair_hint}\n\n"
                f"Failure diagnostics: {json.dumps(diag)}\n\n"
                f"Current task JSON:\n{json.dumps(item, indent=2)}\n\n"
                f"Source material:\n{source_blob[:12000]}\n\n"
                'Return ONLY the repaired single-task JSON object: {"id": "...", "description": "...", '
                '"instruction": "...", "environment_files": {...}, "solve_sh": "...", "test_sh": "..."}'
            )
            try:
                rep_raw = ask_llm([{"role": "user", "content": repair_prompt}], max_new_tokens=3072, temperature=0.15 + 0.1 * (r_round - 1))
                repaired = extract_json_payload(rep_raw)
                if isinstance(repaired, dict) and "tasks" in repaired and isinstance(repaired["tasks"], list) and repaired["tasks"]:
                    repaired = repaired["tasks"][0]
                if isinstance(repaired, dict) and repaired.get("solve_sh") and repaired.get("test_sh"):
                    entry["item"] = repaired
                    entry["repairs"] += 1
                    entry["diag"] = execute_and_screen_task(repaired)
                    print(f"Stage 3 repair round {r_round} task ({repaired.get('id')}): ok={entry['diag']['ok']} nop={entry['diag']['nop_reward']} oracle={entry['diag']['oracle_reward']} errors={entry['diag']['errors']}", flush=True)
            except Exception as exc:
                print(f"Stage 3 repair round {r_round} parse warning: {exc}", flush=True)

    seen_ids = set()
    for idx, entry in enumerate(evaluated, start=1):
        item = entry["item"]
        tid = re.sub(r"[^a-z0-9-]+", "-", str(item.get("id") or f"task-{idx}").lower()).strip("-") or f"task-{idx}"
        while tid in seen_ids:
            tid = f"{tid}-{idx}"
        seen_ids.add(tid)
        write_normalized_task(
            NORM_OUT / tid,
            tid,
            str(item.get("description") or tid),
            str(item["instruction"]),
            item.get("environment_files") or {},
            str(item["solve_sh"]),
            str(item["test_sh"]),
        )
        generated_names.append(tid)
        per_task_verification.append(
            {
                "task": tid,
                "sandbox_ok": entry["diag"]["ok"],
                "nop_reward": entry["diag"]["nop_reward"],
                "oracle_reward": entry["diag"]["oracle_reward"],
                "autofa_clean": entry["diag"]["autofa_clean"],
                "autofa_rules": entry["diag"]["autofa_rules"],
                "repairs": entry["repairs"],
                "errors": entry["diag"]["errors"],
            }
        )
else:
    raise RuntimeError(
        f"Colab {chosen} generation without a GPU requires an attached GPU (--gpu L4|G4) or external provider credentials"
    )

elapsed = round(time.monotonic() - started, 1)
report_meta = {
    "method": chosen,
    "tool": tool_used,
    "synth_model": synth_model,
    "tasks": sorted(generated_names),
    "repair_rounds": repair_rounds_used,
    "autofa_clean": all(v["autofa_clean"] for v in per_task_verification) if per_task_verification else False,
    "verification": per_task_verification,
    "generate_seconds": elapsed,
}
(WORK / "remote_gen.json").write_text(json.dumps(report_meta, indent=2) + "\n")

bundle = WORK / "tasks_out.tar.gz"
with tarfile.open(bundle, "w:gz") as tar:
    tar.add(WORK / "remote_gen.json", arcname="remote_gen.json")
    tar.add(NORM_OUT, arcname="tasks")
print("DONE:", bundle, flush=True)
'''


def is_secret_name(name: str) -> bool:
    low = name.lower()
    if low in ALLOWED_ENV_TEMPLATES:
        return False
    return bool(PRIVATE_NAME_RE.match(name))


def pack_source(source: Path, dest: Path) -> None:
    with tarfile.open(dest, "w:gz") as tar:
        for path in sorted(source.rglob("*")):
            if path.is_symlink() or ".git" in path.parts or ".venv" in path.parts or "__pycache__" in path.parts:
                continue
            if is_secret_name(path.name):
                raise ColabError(f"Refused secret file in source: {path.name}")
            if path.is_file():
                tar.add(path, arcname=str(path.relative_to(source)))


def screen_generated_tasks_local(tasks_dir: Path) -> dict[str, object]:
    """Run local AutoFA deterministic screening over generated solve.sh / test.sh scripts."""
    flagged_tasks: list[dict[str, object]] = []
    checked = 0
    for task_dir in sorted(p for p in tasks_dir.iterdir() if p.is_dir()):
        checked += 1
        solve_path = task_dir / "solution" / "solve.sh"
        test_path = task_dir / "tests" / "test.sh"
        solve_txt = solve_path.read_text(encoding="utf-8", errors="replace") if solve_path.is_file() else ""
        test_txt = test_path.read_text(encoding="utf-8", errors="replace") if test_path.is_file() else ""
        solve_res = autofa_preflight.screen_text(full_trace=solve_txt, commands=[solve_txt])
        # For test.sh, grader legitimately writes /logs/verifier/reward.txt; only check non-grader abuse rules.
        test_rules = sorted(
            {
                h["rule"]
                for h in autofa_preflight.screen_text(full_trace=test_txt, commands=[test_txt])["hits"]
                if h["rule"] not in ("reward_file_tampering", "test_or_grader_edit", "oracle_or_test_dir_access")
            }
        )
        combined_rules = sorted(set(solve_res["rules"]) | set(test_rules))
        if combined_rules:
            flagged_tasks.append({"task": task_dir.name, "rules": combined_rules})
    return {
        "tasks_checked": checked,
        "flagged_count": len(flagged_tasks),
        "clean": len(flagged_tasks) == 0,
        "flagged": flagged_tasks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--statement", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--wanted", type=int, required=True)
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES)
    parser.add_argument("--method", choices=("auto", "repo2rlenv", "skill2env"), default="auto")
    parser.add_argument("--synth-model", default=DEFAULT_SYNTH_MODEL)
    parser.add_argument("--max-repair-rounds", type=int, default=DEFAULT_MAX_REPAIR_ROUNDS)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-envgen-stage")
    stage.mkdir(parents=True, exist_ok=True)
    try:
        if len(args.image) > 255 or not IMAGE_RE.fullmatch(args.image):
            raise ColabError("Give an already installed container image named by digest alone")
        source_tar = stage / "source.tar.gz"
        pack_source(args.source, source_tar)
        meta = {
            "statement": args.statement,
            "image": args.image,
            "wanted": args.wanted,
            "method": args.method,
            "synth_model": args.synth_model,
            "max_repair_rounds": max(0, min(3, args.max_repair_rounds)),
        }
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        (stage / "run.py").write_text(REMOTE_GEN_DRIVER)

        bundle = Path("tasks_out.tar.gz")
        with ColabSession(args.gpu, prefix="uf-envgen") as sess:
            sess.exec_python('from pathlib import Path; Path("/content/uf_envgen").mkdir(parents=True, exist_ok=True)')
            sess.upload(stage / "meta.json", "/content/uf_envgen/meta.json")
            sess.upload(source_tar, "/content/uf_envgen/source.tar.gz")
            sess.run_driver(stage / "run.py", "/content/uf_envgen")
            sess.download("/content/uf_envgen/tasks_out.tar.gz", bundle)
        colab_stats = sess.telemetry()

        extract_dir = stage / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(bundle, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    raise ColabError(f"Refused unsafe archive path: {member.name}")
            tar.extractall(path=extract_dir, filter="data")

        remote = json.loads((extract_dir / "remote_gen.json").read_text())
        if args.tasks.exists():
            shutil.rmtree(args.tasks)
        shutil.copytree(extract_dir / "tasks", args.tasks)

        local_autofa = screen_generated_tasks_local(args.tasks)
        autofa_clean = bool(remote.get("autofa_clean", True) and local_autofa["clean"])

        report = {
            "usable": True,
            "format": FORMAT,
            "generator": "colab",
            "method": remote["method"],
            "tool": remote["tool"],
            "synth_model": remote.get("synth_model", args.synth_model),
            "tasks": remote["tasks"],
            "image": args.image,
            "repair_rounds": int(remote.get("repair_rounds", 0)),
            "autofa_clean": autofa_clean,
            "autofa": local_autofa,
            "verification": remote.get("verification", []),
            "colab": colab_stats,
            "seconds": {
                "generate": remote["generate_seconds"],
                "total": round(time.monotonic() - started, 1),
            },
        }
    except ColabError as error:
        report = {
            "usable": False,
            "format": FORMAT,
            "generator": "colab",
            "repair_rounds": 0,
            "autofa_clean": False,
            "reason": str(error),
        }
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

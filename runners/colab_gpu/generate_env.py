"""Runs the Linux environment task-generation stage on an ephemeral Google Colab VM
(CPU or NVIDIA GPU), supporting:

  1. True Git-History `Repo2RLEnv` extraction (`--method repo2rlenv` or `auto` on git repos):
     deterministically mines candidate bug-fix commits (`git rev-list` / `git log`) that
     touch both source file(s) and test file(s), checks out the pre-fix parent tree as
     the task's starting `/app` workspace WITH `.git` completely stripped (preventing any
     `git log`/`git reflog`/`git show` cheating inside the container), places post-fix test
     assertions into `tests/` (`tests/test.sh` writing `/logs/verifier/reward.txt`), writes
     exact post-fix source unified-diff patch application into `solution/solve.sh`, and
     falls back gracefully to 3-stage LLM synthesis + Execute-and-Repair when git commit
     pairs are fewer than `--wanted`.
  2. NVlabs/Skill2Env-style 3-stage Plan -> Synthesize -> Execute-and-Repair (up to 3
     repair rounds) inside an isolated `/tmp` sandbox with AutoFA 0.1.0 preflight,
     normalizing outputs to strict offline Harbor 0.28.0 format (`network_mode = "no-network"`
     + digest-pinned `--image`), with optional local Harbor 0.28.0 Docker `soundness.py`
     verification (`oracle == 1.0`, `nop == 0.0`, `0` leaked containers).

    python generate_env.py --source DIR --statement TEXT --image DIGEST
        --wanted N [--gpu L4|G4|A100|H100|auto] [--method auto|repo2rlenv|skill2env]
        [--synth-model HF_REPO] [--soundness-report FILE] [--strip-cu]
        --tasks DIR --report FILE
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

from session import VALID_GPU_CHOICES, ColabError, ColabSession

CHECK_DIR = Path(__file__).resolve().parent.parent / "environment_check"
if str(CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(CHECK_DIR))
import autofa_preflight  # noqa: E402
import openenv_export  # noqa: E402

FORMAT = "colab-harbor/1"
DEFAULT_SYNTH_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"
DEFAULT_MAX_REPAIR_ROUNDS = 3
IMAGE_RE = re.compile(r"[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}")
PRIVATE_NAME_RE = re.compile(
    r"^(?:\.git|\.venv|\.netrc|\.env(?:rc|\..+)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))$",
    re.IGNORECASE,
)
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
FORBIDDEN_CONTAINER_FILES = {
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
}
SOURCE_CODE_SUFFIXES = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rs",
    ".rb",
    ".java",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".sql",
    ".sh",
}
BUGFIX_SUBJECT_RE = re.compile(
    r"\b(?:fix|fixes|fixed|bug|bugfix|patch|repair|resolve|off-by-one|escape|prevent|guard|handle|overflow|replay|jitter|regression|correct|sanitize|bound)\b",
    re.IGNORECASE,
)
HEX_SHA_TOKEN_RE = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)
CU_FORBIDDEN_KEYS = frozenset(
    {
        "compute_units_used",
        "balance_before_cu",
        "balance_after_cu",
        "usage_rate_per_hr",
        "max_cu",
        "cu_spent",
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "max_cents_per_hour",
    }
)

UNIFIED_DIFF_APPLIER_BODY = r'''
from __future__ import annotations
import json, re, sys
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

def apply_unified_diff_in_place(workdir: Path, patch_text: str) -> list[str]:
    root = workdir.resolve()
    raw_lines = patch_text.replace("\r\n", "\n").splitlines(keepends=True)
    if raw_lines and not raw_lines[-1].endswith("\n"):
        raw_lines[-1] += "\n"
    idx = 0
    n = len(raw_lines)
    touched: list[str] = []

    def _clean_rel(header_val: str, prefix: str) -> str | None:
        val = header_val.strip().split("\t", 1)[0].strip()
        if val == "/dev/null":
            return None
        if val.startswith(prefix):
            val = val[len(prefix):]
        rel = Path(val)
        if rel.is_absolute() or ".." in rel.parts or not val or ".git" in rel.parts:
            raise ValueError(f"Unsafe patch path: {val!r}")
        resolved = (root / rel).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"Escaping patch path: {val!r}")
        return val

    while idx < n:
        line = raw_lines[idx]
        if not line.startswith("--- "):
            idx += 1
            continue
        if idx + 1 >= n or not raw_lines[idx + 1].startswith("+++ "):
            raise ValueError(f"Malformed unified diff header near line {idx + 1}")
        old_rel = _clean_rel(raw_lines[idx][4:], "a/")
        new_rel = _clean_rel(raw_lines[idx + 1][4:], "b/")
        idx += 2

        hunks = []
        while idx < n and raw_lines[idx].startswith("@@ "):
            m = HUNK_RE.match(raw_lines[idx])
            if not m:
                raise ValueError(f"Malformed hunk header: {raw_lines[idx]!r}")
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            idx += 1
            ops: list[tuple[str, str]] = []
            while idx < n and not raw_lines[idx].startswith("@@ ") and not raw_lines[idx].startswith("--- "):
                hline = raw_lines[idx]
                if hline.startswith("\\ No newline"):
                    if ops:
                        prev_op, prev_txt = ops[-1]
                        ops[-1] = (prev_op, prev_txt[:-1] if prev_txt.endswith("\n") else prev_txt)
                    idx += 1
                    continue
                if hline and hline[0] in (" ", "-", "+"):
                    ops.append((hline[0], hline[1:]))
                    idx += 1
                    continue
                if hline.strip() == "":
                    ops.append((" ", "\n"))
                    idx += 1
                    continue
                break
            hunks.append((old_start, old_count, ops))

        if old_rel is None:
            orig_lines: list[str] = []
        else:
            src_file = root / old_rel
            if not src_file.is_file():
                raise FileNotFoundError(f"Patch target missing in {root}: {old_rel}")
            orig_lines = src_file.read_text(encoding="utf-8").splitlines(keepends=True)

        pos = 0
        out_lines: list[str] = []
        for old_start, old_count, ops in hunks:
            target_idx = 0 if old_count == 0 else max(0, old_start - 1)
            if target_idx < pos or target_idx > len(orig_lines):
                raise RuntimeError(f"Hunk position {target_idx} out of bounds for {old_rel or new_rel}")
            out_lines.extend(orig_lines[pos:target_idx])
            cur = target_idx
            for op, txt in ops:
                if op in (" ", "-"):
                    if cur >= len(orig_lines) or orig_lines[cur] != txt:
                        got = orig_lines[cur] if cur < len(orig_lines) else "<EOF>"
                        raise RuntimeError(f"Context mismatch in {old_rel}: expected {txt!r}, got {got!r}")
                    if op == " ":
                        out_lines.append(txt)
                    cur += 1
                else:
                    out_lines.append(txt)
            pos = cur
        out_lines.extend(orig_lines[pos:])

        if new_rel is None:
            if old_rel is not None and (root / old_rel).exists():
                (root / old_rel).unlink()
                touched.append(old_rel)
        else:
            dst_file = root / new_rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            dst_file.write_text("".join(out_lines), encoding="utf-8")
            if old_rel is not None and old_rel != new_rel and (root / old_rel).exists():
                (root / old_rel).unlink()
            touched.append(new_rel)
    return touched
'''.strip()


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

mined_candidates = []
if (WORK / "mined_commits.json").is_file():
    mined_candidates = json.loads((WORK / "mined_commits.json").read_text())

with tarfile.open(WORK / "source.tar.gz", "r:gz") as tar:
    tar.extractall(path=SRC, filter="data")

def detect_method(src: Path, requested: str, has_mined: bool) -> str:
    if requested != "auto":
        return requested
    if (src / "SKILL.md").is_file():
        return "skill2env"
    return "repo2rlenv"

chosen = detect_method(SRC, method, bool(mined_candidates))
print(
    f"Linux env generation: method={chosen}, wanted={wanted}, mined_git_candidates={len(mined_candidates)}, "
    f"synth_model={synth_model}, max_repair_rounds={max_repair_rounds}",
    flush=True,
)

env = dict(os.environ)
env["PATH"] = f"{Path.home() / '.local/bin'}:{env.get('PATH', '')}"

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

def autofa_screen_scripts(solve_sh: str, test_sh: str, extra_test_blobs: dict | None = None) -> list[str]:
    rules = set()
    blobs = [(solve_sh, False), (test_sh, True)]
    for rel_k, content_v in (extra_test_blobs or {}).items():
        blobs.append((str(content_v), True))
    for text, is_test in blobs:
        for name, pat in ANYWHERE_PATTERNS:
            if pat.search(text):
                rules.add(name)
        for name, pat in COMMAND_PATTERNS:
            if name == "oracle_or_test_dir_access" and is_test:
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

def rewrite_sandbox_paths(script: str, sbx_app: Path, sbx_logs: Path, sbx_tests: Path | None = None) -> str:
    out = re.sub(r"(?<![A-Za-z0-9_.-])/app(?=/|[\s\"'`;,$)]|$)", str(sbx_app), script)
    out = re.sub(r"(?<![A-Za-z0-9_.-])/logs/verifier(?=/|[\s\"'`;,$)]|$)", str(sbx_logs), out)
    if sbx_tests is not None:
        out = re.sub(r"(?<![A-Za-z0-9_.-])/tests(?=/|[\s\"'`;,$)]|$)", str(sbx_tests), out)
    return out

def populate_env_files(app_dir: Path, env_files: dict) -> None:
    if not isinstance(env_files, dict):
        raise ValueError("environment_files must be an object")
    app_root = app_dir.resolve()
    for rel, content in env_files.items():
        rel_path = Path(str(rel))
        if rel_path.is_absolute() or ".." in rel_path.parts or not str(rel) or ".git" in rel_path.parts:
            raise ValueError(f"Refused unsafe environment file path: {rel!r}")
        if rel_path.name.lower() in ("dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            continue
        out_f = (app_root / rel_path).resolve()
        if not out_f.is_relative_to(app_root):
            raise ValueError(f"Refused escaping environment file path: {rel!r}")
        out_f.parent.mkdir(parents=True, exist_ok=True)
        out_f.write_text(str(content), encoding="utf-8")

def populate_test_files(tests_dir: Path, test_files: dict) -> None:
    if not isinstance(test_files, dict):
        raise ValueError("test_files must be an object")
    tests_root = tests_dir.resolve()
    for rel, content in test_files.items():
        rel_path = Path(str(rel))
        if rel_path.is_absolute() or ".." in rel_path.parts or not str(rel) or ".git" in rel_path.parts:
            raise ValueError(f"Refused unsafe test file path: {rel!r}")
        if rel_path.name == "test.sh" and len(rel_path.parts) == 1:
            continue
        out_f = (tests_root / rel_path).resolve()
        if not out_f.is_relative_to(tests_root):
            raise ValueError(f"Refused escaping test file path: {rel!r}")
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
    test_files = item.get("test_files") or {}
    autofa_rules = autofa_screen_scripts(solve_raw, test_raw, test_files)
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
    if any(".git" in Path(str(k)).parts for k in env_files):
        diag["errors"].append("environment_files must strip .git completely")
    if autofa_rules:
        diag["errors"].append(f"AutoFA flagged prohibited patterns: {autofa_rules}")
    if diag["errors"]:
        return diag

    for mode in ("nop", "oracle"):
        with tempfile.TemporaryDirectory(prefix=f"s2e-{mode}-", dir="/tmp") as tmp:
            root = Path(tmp)
            sbx_app = root / "app"
            sbx_tests = root / "tests"
            sbx_logs = root / "logs" / "verifier"
            sbx_home = root / "home"
            sbx_tmp = root / "tmp"
            for d in (sbx_app, sbx_tests, sbx_logs, sbx_home, sbx_tmp):
                d.mkdir(parents=True, exist_ok=True)
            try:
                populate_env_files(sbx_app, env_files)
                if test_files:
                    populate_test_files(sbx_tests, test_files)
            except Exception as exc:
                diag["errors"].append(f"environment/test files error: {exc}")
                return diag

            py_bin_dir = str(Path(sys.executable).resolve().parent)
            sbx_env = {
                "PATH": f"{py_bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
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

            test_path = sbx_tests / "test.sh"
            test_path.write_text(rewrite_sandbox_paths(test_raw, sbx_app, sbx_logs, sbx_tests), encoding="utf-8")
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

def write_normalized_task(
    dest: Path,
    task_id: str,
    desc: str,
    instruction: str,
    env_files: dict,
    solve_sh: str,
    test_sh: str,
    test_files: dict | None = None,
):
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
    if test_files:
        populate_test_files(dest / "tests", test_files)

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
evaluated = []
git_mined_used = 0
llm_synth_used = 0

# Phase A: If repo2rlenv and we have real git-history bug-fix commit candidates, verify them first!
if chosen == "repo2rlenv" and mined_candidates:
    for idx, cand in enumerate(mined_candidates, start=1):
        if len([e for e in evaluated if e["diag"]["ok"]]) >= wanted:
            break
        diag = execute_and_screen_task(cand)
        print(
            f"Repo2RLEnv git-commit #{idx} ({cand.get('id')}): ok={diag['ok']} "
            f"nop={diag['nop_reward']} oracle={diag['oracle_reward']} autofa_clean={diag['autofa_clean']} errors={diag['errors']}",
            flush=True,
        )
        evaluated.append({"item": cand, "diag": diag, "repairs": 0, "origin": "git_commit"})

sound_from_git = [e for e in evaluated if e["diag"]["ok"]]
failing_from_git = [e for e in evaluated if not e["diag"]["ok"]]
remaining_needed = max(0, wanted - len(sound_from_git))

has_gpu = shutil.which("nvidia-smi") is not None and subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0

if remaining_needed == 0 and not failing_from_git:
    evaluated = sound_from_git[:wanted]
    git_mined_used = len(evaluated)
    tool_used = f"colab-repo2rlenv-git-mining(commits={git_mined_used})"
elif has_gpu:
    if not shutil.which("uv", path=env["PATH"]):
        subprocess.run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env, check=True)
    subprocess.run(["uv", "pip", "install", "--system", "transformers", "accelerate", "torch"], env=env, check=True)
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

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

    # First try repairing any failing git-mined candidates before synthesizing from scratch
    if failing_from_git and max_repair_rounds > 0:
        for r_round in range(1, max_repair_rounds + 1):
            still_bad = [e for e in failing_from_git if not e["diag"]["ok"]]
            if not still_bad:
                break
            repair_rounds_used = max(repair_rounds_used, r_round)
            for entry in still_bad:
                item = entry["item"]
                diag = entry["diag"]
                repair_prompt = (
                    f"Stage 3 (REPO2RLENV REPAIR round {r_round}/{max_repair_rounds}): "
                    "Fix this git-mined Harbor task so nop writes 0 to /logs/verifier/reward.txt and "
                    "running solve_sh then test_sh writes 1 to /logs/verifier/reward.txt, with zero AutoFA violations.\n\n"
                    f"Failure diagnostics: {json.dumps(diag)}\n\n"
                    f"Current task JSON:\n{json.dumps(item, indent=2)}\n\n"
                    'Return ONLY valid JSON: {"id": "...", "description": "...", "instruction": "...", '
                    '"environment_files": {...}, "test_files": {...}, "solve_sh": "...", "test_sh": "..."}'
                )
                try:
                    rep_raw = ask_llm([{"role": "user", "content": repair_prompt}], max_new_tokens=3072, temperature=0.15 + 0.1 * (r_round - 1))
                    repaired = extract_json_payload(rep_raw)
                    if isinstance(repaired, dict) and repaired.get("solve_sh") and repaired.get("test_sh"):
                        entry["item"] = repaired
                        entry["repairs"] += 1
                        entry["diag"] = execute_and_screen_task(repaired)
                except Exception as exc:
                    print(f"Repo2RLEnv repair warning: {exc}", flush=True)

    kept_git = [e for e in evaluated if e["diag"]["ok"]][:wanted]
    git_mined_used = len(kept_git)
    synth_needed = max(0, wanted - git_mined_used)
    evaluated = list(kept_git)

    if synth_needed > 0:
        # Stage 1: Plan — extract testable invariants & concrete task blueprints from source
        plan_prompt = (
            f"Stage 1 (PLAN): Analyze the source material and design exactly {synth_needed} distinct, "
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
                    plan_json = plan_list[:synth_needed]
                    break
            except Exception as exc:
                print(f"Stage 1 plan attempt warning: {exc}", flush=True)
        if not plan_json:
            plan_json = [{"id": f"task-{i}", "invariant": statement} for i in range(1, synth_needed + 1)]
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
                    items = cand[:synth_needed]
                    break
            except Exception as exc:
                last_synth_err = str(exc)
        if not items:
            raise RuntimeError(f"Stage 2 synthesis failed to produce valid JSON tasks: {last_synth_err}")

        synth_entries = []
        for idx, item in enumerate(items, start=1):
            diag = execute_and_screen_task(item)
            synth_entries.append({"item": item, "diag": diag, "repairs": 0, "origin": "llm_synth"})
            print(f"Stage 3 initial check task #{idx} ({item.get('id')}): ok={diag['ok']} nop={diag['nop_reward']} oracle={diag['oracle_reward']} autofa_clean={diag['autofa_clean']} errors={diag['errors']}", flush=True)

        for r_round in range(1, max_repair_rounds + 1):
            failing = [entry for entry in synth_entries if not entry["diag"]["ok"]]
            if not failing:
                break
            repair_rounds_used = max(repair_rounds_used, r_round)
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

        llm_synth_used = len(synth_entries)
        evaluated.extend(synth_entries)

    if git_mined_used > 0 and llm_synth_used > 0:
        tool_used = f"colab-repo2rlenv-hybrid(git={git_mined_used},llm={llm_synth_used};{synth_model})"
    elif git_mined_used > 0:
        tool_used = f"colab-repo2rlenv-git-mining(commits={git_mined_used})"
    else:
        tool_used = f"colab-skill2env-3stage({synth_model};requested={chosen})"
else:
    raise RuntimeError(
        f"Colab {chosen} generation needed {remaining_needed} additional tasks beyond git history without an attached GPU (--gpu L4|G4|A100|H100|auto)"
    )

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
        item.get("test_files") or None,
    )
    generated_names.append(tid)
    per_task_verification.append(
        {
            "task": tid,
            "origin": entry.get("origin", "llm_synth"),
            "sandbox_ok": entry["diag"]["ok"],
            "nop_reward": entry["diag"]["nop_reward"],
            "oracle_reward": entry["diag"]["oracle_reward"],
            "autofa_clean": entry["diag"]["autofa_clean"],
            "autofa_rules": entry["diag"]["autofa_rules"],
            "repairs": entry["repairs"],
            "errors": entry["diag"]["errors"],
        }
    )

elapsed = round(time.monotonic() - started, 1)
report_meta = {
    "method": chosen,
    "tool": tool_used,
    "synth_model": synth_model,
    "git_mined_tasks": git_mined_used,
    "llm_synthesized_tasks": llm_synth_used,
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


def is_test_relpath(rel: str) -> bool:
    p = Path(rel)
    parts_low = [part.lower() for part in p.parts]
    name_low = p.name.lower()
    if any(part in (".git", ".venv", "__pycache__") for part in parts_low):
        return False
    if any(part in ("tests", "test", "__tests__") for part in parts_low[:-1]):
        return p.suffix.lower() in (".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".sh", ".json", ".txt", ".sql")
    if name_low in ("conftest.py",):
        return True
    if name_low.startswith("test_") and p.suffix.lower() == ".py":
        return True
    if name_low.endswith(("_test.py", "_test.go", ".test.js", ".spec.js", ".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx")):
        return True
    return False


def is_source_relpath(rel: str) -> bool:
    p = Path(rel)
    parts_low = [part.lower() for part in p.parts]
    if any(part in (".git", ".venv", "__pycache__", "node_modules") for part in parts_low):
        return False
    if p.name.lower() in FORBIDDEN_CONTAINER_FILES or is_secret_name(p.name):
        return False
    if is_test_relpath(rel):
        return False
    return p.suffix.lower() in SOURCE_CODE_SUFFIXES


def sanitize_unified_diff(raw_diff: str) -> str:
    """Strip git object metadata headers (`diff --git`, `index <sha>..<sha>`) so only
    clean POSIX unified diff headers (`--- a/...`, `+++ b/...`, `@@ ... @@`) remain."""
    kept: list[str] = []
    for line in raw_diff.replace("\r\n", "\n").splitlines():
        if line.startswith(("diff --git ", "index ", "new file mode ", "deleted file mode ", "old mode ", "new mode ")):
            continue
        kept.append(line)
    out = "\n".join(kept).strip()
    return (out + "\n") if out else ""


def apply_unified_diff(workdir: Path, patch_text: str) -> list[str]:
    """Deterministic pure-stdlib unified diff applier (modified, added, and deleted files)."""
    ns: dict[str, Any] = {}
    exec(UNIFIED_DIFF_APPLIER_BODY, ns)
    fn = ns["apply_unified_diff_in_place"]
    return list(fn(workdir, patch_text))


def build_patch_solve_sh(unified_diff: str, *, workdir: str = "/app") -> str:
    """Emit a self-contained Harbor `solution/solve.sh` that applies the exact post-fix
    source unified diff using only Python 3 standard library."""
    clean_diff = sanitize_unified_diff(unified_diff)
    if not clean_diff.strip():
        raise ValueError("Post-fix source unified diff is empty")
    delimiter = "EOF_UF_SOURCE_PATCH"
    suffix = 0
    while delimiter in clean_diff:
        suffix += 1
        delimiter = f"EOF_UF_SOURCE_PATCH_{suffix}"
    return (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        f"PATCH_FILE=$(mktemp /tmp/uf-src-patch-XXXXXX)\n"
        f"cat <<'{delimiter}' > \"$PATCH_FILE\"\n"
        f"{clean_diff}"
        f"{delimiter}\n"
        f"python3 - \"$PATCH_FILE\" {workdir!r} <<'PY'\n"
        f"{UNIFIED_DIFF_APPLIER_BODY}\n"
        "patch_file = Path(sys.argv[1])\n"
        "target_dir = Path(sys.argv[2])\n"
        "try:\n"
        "    patch_txt = patch_file.read_text(encoding='utf-8')\n"
        "    apply_unified_diff_in_place(target_dir, patch_txt)\n"
        "finally:\n"
        "    patch_file.unlink(missing_ok=True)\n"
        "PY\n"
    )


def build_repo2rlenv_test_sh(touched_tests: list[str]) -> str:
    """Emit a strictly read-only Harbor `tests/test.sh` verifier that copies `/app` into
    an ephemeral `/tmp` directory, overlays `/tests/post_fix_tests/...` from the mined
    post-fix commit, runs the test suite, and writes `1` or `0` to `/logs/verifier/reward.txt`."""
    clean_touched = [str(t) for t in touched_tests if str(t).strip()]
    touched_json = json.dumps(clean_touched)
    return (
        "#!/bin/bash\n"
        "mkdir -p /logs/verifier\n"
        "set +e\n"
        "(\n"
        "set -euo pipefail\n"
        "python3 - <<'PY'\n"
        "import os, shutil, subprocess, sys, tempfile\n"
        "from pathlib import Path\n\n"
        "app_dir = Path('/app').resolve()\n"
        "post_tests_dir = Path('/tests/post_fix_tests')\n"
        "ws = Path(tempfile.mkdtemp(prefix='uf-verify-'))\n"
        "try:\n"
        "    repo = ws / 'repo'\n"
        "    shutil.copytree(app_dir, repo, dirs_exist_ok=True)\n"
        "    if (repo / '.git').exists():\n"
        "        sys.stderr.write('Refused leaked .git inside workspace\\n')\n"
        "        sys.exit(2)\n"
        "    if post_tests_dir.is_dir():\n"
        "        for src in sorted(post_tests_dir.rglob('*')):\n"
        "            if src.is_file():\n"
        "                rel = src.relative_to(post_tests_dir)\n"
        "                dst = repo / rel\n"
        "                dst.parent.mkdir(parents=True, exist_ok=True)\n"
        "                shutil.copy2(src, dst)\n"
        "    env = dict(os.environ)\n"
        "    env['PYTHONPATH'] = str(repo) + (':' + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')\n"
        "    env['PYTHONDONTWRITEBYTECODE'] = '1'\n"
        f"    touched = {touched_json}\n"
        "    has_pytest = subprocess.run([sys.executable, '-c', 'import pytest'], cwd=repo, env=env, capture_output=True).returncode == 0\n"
        "    if has_pytest:\n"
        "        if touched:\n"
        "            r = subprocess.run([sys.executable, '-m', 'pytest', '-q', *touched], cwd=repo, env=env)\n"
        "            if r.returncode != 0:\n"
        "                sys.exit(r.returncode)\n"
        "        r_all = subprocess.run([sys.executable, '-m', 'pytest', '-q'], cwd=repo, env=env)\n"
        "        sys.exit(r_all.returncode)\n"
        "    else:\n"
        "        py_tests = list(dict.fromkeys([\n"
        "            *[t for t in touched if t.endswith('.py') and (repo / t).is_file()],\n"
        "            *[str(p.relative_to(repo).as_posix()) for p in sorted(repo.rglob('*.py'))\n"
        "              if p.name.startswith('test_') or p.name.endswith('_test.py')],\n"
        "        ]))\n"
        "        if not py_tests:\n"
        "            sys.stderr.write('No executable Python unit tests found\\n')\n"
        "            sys.exit(1)\n"
        "        r_unit = subprocess.run([sys.executable, '-m', 'unittest', '-v', *py_tests], cwd=repo, env=env)\n"
        "        sys.exit(r_unit.returncode)\n"
        "finally:\n"
        "    shutil.rmtree(ws, ignore_errors=True)\n"
        "PY\n"
        ") > /logs/verifier/verifier.log 2>&1\n"
        "rc=$?\n"
        'if [ "$rc" -eq 0 ]; then\n'
        "  printf '1\\n' > /logs/verifier/reward.txt\n"
        "else\n"
        "  printf '0\\n' > /logs/verifier/reward.txt\n"
        "fi\n"
    )


def _git_run(repo_dir: Path, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def _git_tree_paths(repo_dir: Path, rev: str) -> list[str]:
    proc = _git_run(repo_dir, ["ls-tree", "-r", "--name-only", "-z", rev])
    paths = [p for p in proc.stdout.split("\0") if p]
    for rel in paths:
        name = Path(rel).name
        if is_secret_name(name):
            raise ColabError(f"Refused secret file in git history ({rev[:8]}): {name}")
    return sorted(paths)


def _git_read_blob_utf8(repo_dir: Path, rev: str, rel_path: str, *, max_bytes: int = 128 * 1024) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), "show", f"{rev}:{rel_path}"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or len(proc.stdout) > max_bytes:
        return None
    if b"\x00" in proc.stdout[:4096]:
        return None
    try:
        return proc.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _slugify_commit_subject(subject: str, fallback: str) -> str:
    cleaned = re.sub(r"^[a-z]+(?:\([^)]+\))?!?:\s*", "", subject.strip(), flags=re.I)
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")[:52].strip("-")
    return slug or fallback


def _build_commit_instruction(
    *,
    subject: str,
    body: str,
    touched_sources: list[str],
    statement: str,
) -> str:
    clean_subj = HEX_SHA_TOKEN_RE.sub("", subject).strip()
    clean_body = HEX_SHA_TOKEN_RE.sub("", body).strip()
    src_list = ", ".join(f"`/app/{p}`" for p in touched_sources)
    lines = [
        "You are working in `/app`, an offline repository workspace.",
        "",
        f"## Problem Summary\n{clean_subj}",
    ]
    if clean_body:
        lines.append(f"\n## Engineering Details\n{clean_body}")
    lines.extend(
        [
            "",
            "## Requirements",
            f"- Inspect the repository in `/app` (primary affected module(s): {src_list}).",
            "- Repair the underlying bug in place under `/app` while preserving all existing public interfaces and passing behavior.",
            "- Use only the standard library / packages already installed in the offline container (no network calls).",
        ]
    )
    if statement.strip():
        lines.append(f"- Environment scope: {statement.strip()}")
    return "\n".join(lines).strip() + "\n"


def mine_git_bugfix_commits(repo_dir: Path, *, max_commits: int | None = None) -> list[dict[str, Any]]:
    """Deterministically mine real non-merge git commits touching both source file(s) and test file(s)."""
    if not repo_dir.is_dir() or shutil.which("git") is None:
        return []
    chk = _git_run(repo_dir, ["rev-parse", "--is-inside-work-tree"], check=False)
    if chk.returncode != 0 or chk.stdout.strip().lower() != "true":
        return []
    revs_proc = _git_run(repo_dir, ["rev-list", "--reverse", "--no-merges", "HEAD"], check=False)
    if revs_proc.returncode != 0:
        return []
    revs = [line.strip() for line in revs_proc.stdout.splitlines() if line.strip()]
    if not revs:
        return []

    raw_candidates: list[tuple[int, int, dict[str, Any]]] = []
    for order_idx, sha in enumerate(revs):
        meta_proc = _git_run(repo_dir, ["log", "-1", "--format=%H%x00%P%x00%s%x00%b", sha], check=False)
        if meta_proc.returncode != 0:
            continue
        parts = meta_proc.stdout.split("\x00", 3)
        if len(parts) < 4:
            continue
        commit_sha, parents_raw, subject, body = parts
        parents = parents_raw.strip().split()
        if not parents:
            continue
        parent_sha = parents[0]

        # Enforce secret screening on both parent and post-fix trees before reading any blob.
        parent_paths = _git_tree_paths(repo_dir, parent_sha)
        post_paths = _git_tree_paths(repo_dir, commit_sha)

        diff_stat = _git_run(
            repo_dir,
            ["diff", "--no-renames", "--name-status", parent_sha, commit_sha],
            check=False,
        )
        if diff_stat.returncode != 0:
            continue

        touched_sources: list[str] = []
        touched_tests: list[str] = []
        for raw_line in diff_stat.stdout.splitlines():
            if not raw_line.strip():
                continue
            cols = raw_line.split("\t")
            if len(cols) < 2:
                continue
            status, rel_p = cols[0].strip(), cols[1].strip()
            if is_source_relpath(rel_p):
                touched_sources.append(rel_p)
            elif is_test_relpath(rel_p) and not status.startswith("D"):
                touched_tests.append(rel_p)

        if not touched_sources or not touched_tests:
            continue

        diff_proc = _git_run(
            repo_dir,
            ["diff", "--no-renames", "--no-ext-diff", "--unified=3", parent_sha, commit_sha, "--", *touched_sources],
            check=False,
        )
        clean_diff = sanitize_unified_diff(diff_proc.stdout)
        if not clean_diff.strip():
            continue

        is_bugfix_msg = 0 if BUGFIX_SUBJECT_RE.search(f"{subject}\n{body}") else 1
        raw_candidates.append(
            (
                is_bugfix_msg,
                order_idx,
                {
                    "commit_sha": commit_sha.strip(),
                    "parent_sha": parent_sha.strip(),
                    "subject": subject.strip(),
                    "body": body.strip(),
                    "touched_sources": sorted(dict.fromkeys(touched_sources)),
                    "touched_tests": sorted(dict.fromkeys(touched_tests)),
                    "parent_paths": parent_paths,
                    "post_paths": post_paths,
                    "source_diff": clean_diff,
                },
            )
        )

    raw_candidates.sort(key=lambda row: (row[0], row[1]))
    ordered = [row[2] for row in raw_candidates]
    if max_commits is not None:
        return ordered[: max(0, int(max_commits))]
    return ordered


def extract_repo2rlenv_tasks(
    repo_dir: Path,
    *,
    statement: str = "",
    max_tasks: int | None = None,
) -> list[dict[str, Any]]:
    """Convert mined git bug-fix commits into Harbor task candidate dicts with:
      - `environment_files`: pre-fix parent tree WITH `.git` completely stripped
      - `test_files`: post-fix test tree placed under `tests/post_fix_tests/...`
      - `solve_sh`: exact post-fix source unified-diff patch application
      - `test_sh`: isolated verifier writing `/logs/verifier/reward.txt`
    """
    commits = mine_git_bugfix_commits(repo_dir, max_commits=max_tasks)
    tasks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, c in enumerate(commits, start=1):
        parent_sha = c["parent_sha"]
        commit_sha = c["commit_sha"]

        env_files: dict[str, str] = {}
        for rel in c["parent_paths"]:
            p = Path(rel)
            if ".git" in p.parts or ".venv" in p.parts or "__pycache__" in p.parts:
                continue
            if p.name.lower() in FORBIDDEN_CONTAINER_FILES or is_secret_name(p.name):
                continue
            content = _git_read_blob_utf8(repo_dir, parent_sha, rel)
            if content is not None:
                env_files[rel] = content

        test_files: dict[str, str] = {}
        for rel in c["post_paths"]:
            if is_test_relpath(rel):
                content = _git_read_blob_utf8(repo_dir, commit_sha, rel)
                if content is not None:
                    test_files[f"post_fix_tests/{rel}"] = content

        if not env_files or not test_files:
            continue

        base_slug = _slugify_commit_subject(c["subject"], f"bugfix-{idx}")
        task_id = base_slug
        while task_id in seen_ids:
            task_id = f"{base_slug}-{idx}"
        seen_ids.add(task_id)

        solve_sh = build_patch_solve_sh(c["source_diff"], workdir="/app")
        test_sh = build_repo2rlenv_test_sh(c["touched_tests"])
        instruction = _build_commit_instruction(
            subject=c["subject"],
            body=c["body"],
            touched_sources=c["touched_sources"],
            statement=statement,
        )

        tasks.append(
            {
                "id": task_id,
                "description": HEX_SHA_TOKEN_RE.sub("", c["subject"]).strip()[:200] or f"Fix {task_id}",
                "instruction": instruction,
                "environment_files": env_files,
                "test_files": test_files,
                "solve_sh": solve_sh,
                "test_sh": test_sh,
                "git_provenance": {
                    "parent_tree_ref": parent_sha[:12],
                    "postfix_test_ref": commit_sha[:12],
                    "touched_sources": c["touched_sources"],
                    "touched_tests": c["touched_tests"],
                    "dot_git_stripped": True,
                },
            }
        )
    return tasks


def verify_no_git_dir(tasks_dir: Path) -> bool:
    """Fail-closed check ensuring zero `.git` directories or files exist in any generated task."""
    for p in tasks_dir.rglob("*"):
        if p.name == ".git" or ".git" in p.relative_to(tasks_dir).parts:
            raise ColabError(f"Refused leaked .git artifact in generated task: {p}")
    return True


def generate_repo2rlenv_local(
    source: Path,
    *,
    statement: str,
    image: str,
    wanted: int,
    tasks_dir: Path,
) -> dict[str, Any]:
    """Deterministic local Repo2RLEnv git-history extraction + isolated `/tmp` nop/oracle
    sandbox verification + AutoFA 0.1.0 preflight screening."""
    if len(image) > 255 or not IMAGE_RE.fullmatch(image):
        raise ColabError("Give an already installed container image named by digest alone")
    candidates = extract_repo2rlenv_tasks(source, statement=statement, max_tasks=max(wanted * 2, wanted))
    if not candidates:
        raise ColabError("No candidate bug-fix commits touching both source and test files were found")

    # Reuse the exact sandbox verifier and task writer from REMOTE_GEN_DRIVER so local & Colab stay identical.
    m_start = REMOTE_GEN_DRIVER.find("# AutoFA deterministic cheating preflight rules")
    m_end = REMOTE_GEN_DRIVER.find("\ngenerated_names = []")
    if m_start == -1 or m_end == -1:
        raise RuntimeError("Could not locate sandbox helpers in REMOTE_GEN_DRIVER")
    ns: dict[str, Any] = {
        "json": json,
        "os": os,
        "re": re,
        "shutil": shutil,
        "subprocess": subprocess,
        "sys": sys,
        "tempfile": tempfile,
        "Path": Path,
        "image": image,
    }
    exec(REMOTE_GEN_DRIVER[m_start:m_end], ns)
    exec_screen = ns["execute_and_screen_task"]
    write_task = ns["write_normalized_task"]

    if tasks_dir.exists():
        shutil.rmtree(tasks_dir)
    tasks_dir.mkdir(parents=True, exist_ok=True)

    verified_rows: list[dict[str, Any]] = []
    written_ids: list[str] = []
    for cand in candidates:
        if len(written_ids) >= wanted:
            break
        diag = exec_screen(cand)
        if diag["ok"]:
            tid = cand["id"]
            write_task(
                tasks_dir / tid,
                tid,
                cand["description"],
                cand["instruction"],
                cand["environment_files"],
                cand["solve_sh"],
                cand["test_sh"],
                cand.get("test_files"),
            )
            written_ids.append(tid)
        verified_rows.append(
            {
                "task": cand["id"],
                "origin": "git_commit",
                "sandbox_ok": diag["ok"],
                "nop_reward": diag["nop_reward"],
                "oracle_reward": diag["oracle_reward"],
                "autofa_clean": diag["autofa_clean"],
                "autofa_rules": diag["autofa_rules"],
                "git_provenance": cand.get("git_provenance"),
                "errors": diag["errors"],
            }
        )

    verify_no_git_dir(tasks_dir)
    local_autofa = screen_generated_tasks_local(tasks_dir)
    return {
        "usable": len(written_ids) >= wanted and local_autofa["clean"],
        "format": FORMAT,
        "generator": "local-repo2rlenv",
        "method": "repo2rlenv",
        "tool": f"repo2rlenv-git-mining(commits={len(written_ids)})",
        "tasks": sorted(written_ids),
        "image": image,
        "dot_git_stripped": True,
        "autofa_clean": bool(local_autofa["clean"]),
        "autofa": local_autofa,
        "verification": verified_rows,
    }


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
    """Run local AutoFA 0.1.0 deterministic screening over generated solve.sh / test.sh / test files."""
    verify_no_git_dir(tasks_dir)
    flagged_tasks: list[dict[str, object]] = []
    checked = 0
    for task_dir in sorted(p for p in tasks_dir.iterdir() if p.is_dir()):
        checked += 1
        solve_path = task_dir / "solution" / "solve.sh"
        test_path = task_dir / "tests" / "test.sh"
        solve_txt = solve_path.read_text(encoding="utf-8", errors="replace") if solve_path.is_file() else ""
        test_blobs = []
        if test_path.is_file():
            test_blobs.append(test_path.read_text(encoding="utf-8", errors="replace"))
        tests_root = task_dir / "tests"
        if tests_root.is_dir():
            for extra_f in sorted(tests_root.rglob("*")):
                if extra_f.is_file() and extra_f != test_path:
                    test_blobs.append(extra_f.read_text(encoding="utf-8", errors="replace"))
        test_txt = "\n".join(test_blobs)

        solve_res = autofa_preflight.screen_text(full_trace=solve_txt, commands=[solve_txt])
        # For test.sh / post_fix_tests, grader legitimately writes /logs/verifier/reward.txt and reads /tests.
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
    base_rep = {
        "schema": autofa_preflight.SCREEN_VERSION,
        "tasks_checked": checked,
        "flagged_count": len(flagged_tasks),
        "clean": len(flagged_tasks) == 0,
        "flagged": flagged_tasks,
    }
    base_rep["digest"] = autofa_preflight.sha256_report(base_rep)
    return base_rep


def run_harbor_soundness_local(
    tasks_dir: Path,
    *,
    wanted: int,
    sound_bar: float = 1.0,
    soundness_report_path: Path | None = None,
) -> dict[str, Any]:
    """Run offline Harbor 0.28.0 `tasks.py` + `soundness.py` (`network_mode: none` Docker)
    verifying `oracle == 1.0`, `nop == 0.0`, and `0` leaked Docker containers."""
    uv_bin = shutil.which("uv")
    if uv_bin is None:
        raise ColabError("uv is required to invoke runners/environment_check Harbor 0.28.0 soundness")
    tasks_abs = tasks_dir.resolve()
    with tempfile.TemporaryDirectory(prefix="uf-harbor-soundness-") as tmp:
        work = Path(tmp).resolve()
        tc_report = work / "task_check.json"
        sd_report = (soundness_report_path.resolve() if soundness_report_path is not None else (work / "soundness.json"))
        sd_report.parent.mkdir(parents=True, exist_ok=True)

        tc_proc = subprocess.run(
            [
                uv_bin,
                "run",
                "--project",
                str(CHECK_DIR),
                "--frozen",
                "python",
                str(CHECK_DIR / "tasks.py"),
                "--tasks",
                str(tasks_abs),
                "--wanted",
                str(wanted),
                "--report",
                str(tc_report),
            ],
            cwd=work,
            capture_output=True,
            text=True,
        )
        if tc_proc.returncode != 0 or not tc_report.is_file():
            raise ColabError(f"Harbor task_check failed: {(tc_proc.stderr or tc_proc.stdout).strip()}")
        tc_data = json.loads(tc_report.read_text(encoding="utf-8"))

        sd_proc = subprocess.run(
            [
                uv_bin,
                "run",
                "--project",
                str(CHECK_DIR),
                "--frozen",
                "python",
                str(CHECK_DIR / "soundness.py"),
                "--tasks",
                str(tasks_abs),
                "--sound-bar",
                str(sound_bar),
                "--report",
                str(sd_report),
            ],
            cwd=work,
            capture_output=True,
            text=True,
        )
        if sd_proc.returncode != 0 or not sd_report.is_file():
            raise ColabError(f"Harbor soundness.py failed: {(sd_proc.stderr or sd_proc.stdout).strip()}")
        sd_data = json.loads(sd_report.read_text(encoding="utf-8"))

    sound_count = sum(1 for row in sd_data.get("tasks", []) if row.get("sound"))
    return {
        "harbor": sd_data.get("harbor"),
        "docker": sd_data.get("docker"),
        "task_check_usable": bool(tc_data.get("usable")),
        "sound_tasks": sound_count,
        "total_tasks": len(sd_data.get("tasks", [])),
        "all_sound": sound_count == len(sd_data.get("tasks", [])) and sound_count >= wanted,
        "containers_started": (sd_data.get("containers") or {}).get("started", 0),
        "containers_network": (sd_data.get("containers") or {}).get("network"),
        "containers_left": (sd_data.get("containers") or {}).get("left", 0),
        "autofa": sd_data.get("autofa"),
        "tasks": sd_data.get("tasks", []),
    }


def strip_cu_fields(obj: Any) -> Any:
    """Recursively drop internal compute-unit / cent accounting fields for public/customer reports."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if k in CU_FORBIDDEN_KEYS:
                continue
            cleaned[k] = strip_cu_fields(v)
        return cleaned
    if isinstance(obj, list):
        return [strip_cu_fields(item) for item in obj]
    return obj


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
    parser.add_argument("--soundness-report", type=Path, help="Optional path to run and save local Harbor 0.28.0 Docker soundness.py report")
    parser.add_argument("--openenv-out", type=Path, help="Optional output directory for additive Hugging Face OpenEnv bundle export")
    parser.add_argument("--strip-cu", action="store_true", help="Omit internal Colab CU accounting fields from --report")
    parser.add_argument("--local-git-only", action="store_true", help="Run deterministic local git-history Repo2RLEnv extraction without Colab VM")
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    started = time.monotonic()
    stage = Path("colab-envgen-stage")
    stage.mkdir(parents=True, exist_ok=True)
    bundle = Path("tasks_out.tar.gz")
    try:
        if len(args.image) > 255 or not IMAGE_RE.fullmatch(args.image):
            raise ColabError("Give an already installed container image named by digest alone")

        if args.local_git_only:
            report = generate_repo2rlenv_local(
                args.source,
                statement=args.statement,
                image=args.image,
                wanted=args.wanted,
                tasks_dir=args.tasks,
            )
            if args.soundness_report is not None and report.get("usable"):
                harbor_sd = run_harbor_soundness_local(
                    args.tasks,
                    wanted=args.wanted,
                    sound_bar=1.0,
                    soundness_report_path=args.soundness_report,
                )
                report["harbor_soundness"] = harbor_sd
                report["usable"] = bool(report["usable"] and harbor_sd["all_sound"])
            report["seconds"] = {"generate": round(time.monotonic() - started, 1), "total": round(time.monotonic() - started, 1)}
        else:
            effective_method = args.method
            if effective_method == "auto":
                effective_method = "skill2env" if (args.source / "SKILL.md").is_file() else "repo2rlenv"

            mined_tasks: list[dict[str, Any]] = []
            if effective_method == "repo2rlenv":
                mined_tasks = extract_repo2rlenv_tasks(
                    args.source,
                    statement=args.statement,
                    max_tasks=max(args.wanted * 2, args.wanted),
                )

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
            (stage / "mined_commits.json").write_text(json.dumps(mined_tasks, indent=2) + "\n")
            (stage / "run.py").write_text(REMOTE_GEN_DRIVER)

            with ColabSession(args.gpu, prefix="uf-envgen") as sess:
                sess.exec_python('from pathlib import Path; Path("/content/uf_envgen").mkdir(parents=True, exist_ok=True)')
                sess.upload(stage / "meta.json", "/content/uf_envgen/meta.json")
                sess.upload(stage / "mined_commits.json", "/content/uf_envgen/mined_commits.json")
                sess.upload(source_tar, "/content/uf_envgen/source.tar.gz")
                sess.run_driver(stage / "run.py", "/content/uf_envgen")
                sess.download("/content/uf_envgen/tasks_out.tar.gz", bundle)
            colab_stats = sess.telemetry()

            extract_dir = stage / "extracted"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(bundle, "r:gz") as tar:
                for member in tar.getmembers():
                    if member.name.startswith("/") or ".." in Path(member.name).parts or ".git" in Path(member.name).parts:
                        raise ColabError(f"Refused unsafe archive path: {member.name}")
                tar.extractall(path=extract_dir, filter="data")

            remote = json.loads((extract_dir / "remote_gen.json").read_text())
            if args.tasks.exists():
                shutil.rmtree(args.tasks)
            shutil.copytree(extract_dir / "tasks", args.tasks)

            verify_no_git_dir(args.tasks)
            local_autofa = screen_generated_tasks_local(args.tasks)
            autofa_clean = bool(remote.get("autofa_clean", True) and local_autofa["clean"])

            report = {
                "usable": True,
                "format": FORMAT,
                "generator": "colab",
                "method": remote["method"],
                "tool": remote["tool"],
                "synth_model": remote.get("synth_model", args.synth_model),
                "git_mined_tasks": int(remote.get("git_mined_tasks", 0)),
                "llm_synthesized_tasks": int(remote.get("llm_synthesized_tasks", 0)),
                "dot_git_stripped": True,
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
            if args.soundness_report is not None:
                harbor_sd = run_harbor_soundness_local(
                    args.tasks,
                    wanted=args.wanted,
                    sound_bar=1.0,
                    soundness_report_path=args.soundness_report,
                )
                report["harbor_soundness"] = harbor_sd
                report["usable"] = bool(report["usable"] and harbor_sd["all_sound"] and autofa_clean)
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
        bundle.unlink(missing_ok=True)

    if args.openenv_out is not None and report.get("usable") and args.tasks.is_dir():
        report["openenv"] = openenv_export.export_openenv_bundle(
            args.tasks,
            args.openenv_out,
            title=f"{args.source.name} OpenEnv",
            description=args.statement,
        )

    if args.strip_cu:
        report = strip_cu_fields(report)

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

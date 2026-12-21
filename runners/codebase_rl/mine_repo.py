#!/usr/bin/env python3
"""Tier 1 Repo2RLEnv Chronological Miner, Offline Soundness Gate & Split Sealer (`runners/codebase_rl/mine_repo.py`).

Reuses `runners/colab_gpu/generate_env.py` git-diff sanitization and patch helpers while adding:
  1. Multi-language toolchain detection (`python`, `node`, `rust`, `go`, `elixir`) + lockfile extraction
     for building a single pinned offline base Docker image on `sandboxd`.
  2. Commit-timestamp (`%ct`) preservation and strict diff-size / file-count scoping (`<= 12` files,
     `<= 400` diff lines) for clean multi-turn RL tasks.
  3. Live `sandboxd` offline soundness verification (`nop == 0.0`, `oracle == 1.0`, zero `.git`,
     `--network=none`) + `AutoFA` static cheating screen.
  4. Multi-attempt solvability filtering (`K=8`) and strict chronological splitting:
     oldest 75-80% -> `train_pool` (85%) + `selection_val` (15%); newest 20-25% -> sealed `held_out_eval`
     with SHA-256 `splits_manifest.json` so held-out tasks never reach the trainer.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import io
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

_THIS_DIR = Path(__file__).resolve().parent
_RUNNERS_DIR = _THIS_DIR.parent
for _p in (
    _RUNNERS_DIR / "colab_gpu",
    _RUNNERS_DIR / "sandboxd",
    _RUNNERS_DIR / "environment_check",
    _RUNNERS_DIR / "autofa",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import generate_env as gen_env  # noqa: E402
from client import SandboxdClient, mint_job_token  # noqa: E402
from techtree_autofa.adapters import NormalizedRollout  # noqa: E402
from techtree_autofa.screening import screen_cheating_preflight  # noqa: E402

SCHEMA_VERSION = "techtree.codebase_rl.mine.v1"

_LOCKFILE_CANDIDATES = (
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "setup.py",
    "setup.cfg",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "Cargo.toml",
    "Cargo.lock",
    "go.mod",
    "go.sum",
    "mix.exs",
    "mix.lock",
)

_SECRET_TEXT_PATTERNS = (
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bsk-(?:proj|svcacct|live|test)-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{24,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
)


def _sha256_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _has_live_secret(text: str) -> bool:
    return any(rx.search(text) for rx in _SECRET_TEXT_PATTERNS)


def detect_toolchain(repo_dir: Path) -> tuple[str, dict[str, str]]:
    """Detect primary repo toolchain and extract lockfiles/manifests for `sandboxd` image build."""
    lock_files: dict[str, str] = {}
    for name in _LOCKFILE_CANDIDATES:
        p = repo_dir / name
        if p.is_file() and p.stat().st_size <= 512 * 1024:
            lock_files[name] = p.read_text(encoding="utf-8", errors="replace")

    if "pyproject.toml" in lock_files or "requirements.txt" in lock_files or "setup.py" in lock_files:
        toolchain = "python"
    elif "package.json" in lock_files:
        toolchain = "node"
    elif "Cargo.toml" in lock_files:
        toolchain = "rust"
    elif "go.mod" in lock_files:
        toolchain = "go"
    elif "mix.exs" in lock_files:
        toolchain = "elixir"
    else:
        toolchain = "python"
    return toolchain, lock_files


def build_toolchain_test_sh(toolchain: str, touched_tests: list[str]) -> str:
    """Build an isolated Harbor `/tests/test.sh` verifier supporting `src/` layouts and writing reward.txt."""
    safe_tests = [p for p in touched_tests if p and not p.startswith("/") and ".." not in Path(p).parts]
    if toolchain == "python":
        touched_json = json.dumps(safe_tests)
        return (
            "#!/usr/bin/env bash\n"
            "mkdir -p /logs/verifier\n"
            "set +e\n"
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
            "    py_paths = [str(repo / 'src')] if (repo / 'src').is_dir() else []\n"
            "    py_paths.append(str(repo))\n"
            "    if env.get('PYTHONPATH'):\n"
            "        py_paths.append(env['PYTHONPATH'])\n"
            "    env['PYTHONPATH'] = ':'.join(py_paths)\n"
            "    env['PYTHONDONTWRITEBYTECODE'] = '1'\n"
            "    if (repo / 'pyproject.toml').is_file():\n"
            "        meta_dir = ws / 'meta'\n"
            "        meta_dir.mkdir(exist_ok=True)\n"
            "        subprocess.run(\n"
            "            [sys.executable, '-m', 'pip', 'install', '--no-deps', '--no-build-isolation', '--no-index', '--target', str(meta_dir), '-e', str(repo)],\n"
            "            cwd=repo, env=env, capture_output=True, check=False,\n"
            "        )\n"
            "        env['PYTHONPATH'] = str(meta_dir) + ':' + env['PYTHONPATH']\n"
            "        # Fallback lightweight .dist-info if editable build backend is unavailable offline\n"
            "        if not list(meta_dir.glob('*.dist-info')):\n"
            "            try:\n"
            "                import tomllib\n"
            "                proj = tomllib.loads((repo / 'pyproject.toml').read_text()).get('project', {})\n"
            "                pname = str(proj.get('name') or '').strip()\n"
            "                pver = str(proj.get('version') or '0.0.0').strip()\n"
            "                if pname:\n"
            "                    di = meta_dir / f\"{pname.replace('-', '_')}-{pver}.dist-info\"\n"
            "                    di.mkdir(exist_ok=True)\n"
            "                    (di / 'METADATA').write_text(f'Metadata-Version: 2.1\\nName: {pname}\\nVersion: {pver}\\n')\n"
            "            except Exception:\n"
            "                pass\n"
            f"    touched = {touched_json}\n"
            "    targets = [t for t in touched if (repo / t).is_file()]\n"
            "    cmd = [sys.executable, '-m', 'pytest', '-q', *(targets if targets else [])]\n"
            "    r = subprocess.run(cmd, cwd=repo, env=env)\n"
            "    sys.exit(r.returncode)\n"
            "finally:\n"
            "    shutil.rmtree(ws, ignore_errors=True)\n"
            "PY\n"
            "rc=$?\n"
            "if [ \"$rc\" -eq 0 ]; then\n"
            "  printf '1\\n' > /logs/verifier/reward.txt\n"
            "else\n"
            "  printf '0\\n' > /logs/verifier/reward.txt\n"
            "fi\n"
        )

    if toolchain == "node":
        run_cmd = "npx vitest run " + " ".join(safe_tests) if safe_tests else "npm test -- --run"
    elif toolchain == "go":
        pkgs = sorted({"./" + str(Path(p).parent) for p in safe_tests}) or ["./..."]
        run_cmd = "go test " + " ".join(pkgs)
    elif toolchain == "rust":
        run_cmd = "cargo test --offline"
    elif toolchain == "elixir":
        run_cmd = "mix test " + " ".join(safe_tests)
    else:
        run_cmd = "pytest -q " + " ".join(safe_tests)

    return (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        "mkdir -p /logs/verifier\n"
        "cd /app\n"
        "if [ -e /app/.git ]; then echo 'Refused leaked .git' >&2; printf '0\\n' > /logs/verifier/reward.txt; exit 1; fi\n"
        "if [ -d /tests/post_fix_tests ]; then cp -R /tests/post_fix_tests/. /app/; fi\n"
        f"if {run_cmd}; then\n"
        "  printf '1\\n' > /logs/verifier/reward.txt\n"
        "else\n"
        "  printf '0\\n' > /logs/verifier/reward.txt\n"
        "fi\n"
    )


def _git_extract_tree_utf8(
    repo_dir: Path,
    rev: str,
    *,
    only_tests: bool = False,
    max_file_bytes: int = 128 * 1024,
) -> dict[str, str]:
    """Extract UTF-8 files at `rev` in a single `git archive` call (100x faster than per-file `git show`)."""
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), "archive", "--format=tar", rev],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return {}
    out: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tf:
        for member in tf.getmembers():
            if not member.isfile() or member.size > max_file_bytes:
                continue
            rel = member.name.lstrip("./")
            p = Path(rel)
            if not rel or ".git" in p.parts or ".venv" in p.parts or "__pycache__" in p.parts or "node_modules" in p.parts:
                continue
            if p.name.lower() in gen_env.FORBIDDEN_CONTAINER_FILES or gen_env.is_secret_name(p.name):
                continue
            if only_tests and not gen_env.is_test_relpath(rel):
                continue
            fh = tf.extractfile(member)
            if fh is None:
                continue
            raw = fh.read()
            if b"\x00" in raw[:4096]:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if _has_live_secret(text):
                continue
            key = f"post_fix_tests/{rel}" if only_tests else rel
            out[key] = text
    return out


def mine_chronological_candidates(
    repo_dir: Path,
    *,
    max_commits_scan: int = 400,
    max_candidates: int = 60,
    max_changed_files: int = 12,
    max_diff_lines: int = 400,
    statement: str = "",
) -> tuple[str, dict[str, str], list[dict[str, Any]]]:
    """Mine real commits touching both source and test files, retaining exact commit timestamps."""
    toolchain, lock_files = detect_toolchain(repo_dir)
    revs_proc = gen_env._git_run(
        repo_dir,
        ["rev-list", "--no-merges", f"--max-count={max(1, int(max_commits_scan))}", "HEAD"],
        check=True,
    )
    # Reverse to chronological ascending order (oldest -> newest)
    revs = list(reversed([ln.strip() for ln in revs_proc.stdout.splitlines() if ln.strip()]))

    tasks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, sha in enumerate(revs, start=1):
        meta_proc = gen_env._git_run(
            repo_dir,
            ["log", "-1", "--format=%H%x00%P%x00%ct%x00%s%x00%b", sha],
            check=False,
        )
        if meta_proc.returncode != 0:
            continue
        parts = meta_proc.stdout.split("\x00", 4)
        if len(parts) < 5:
            continue
        commit_sha, parents_raw, ts_raw, subject, body = parts
        parents = parents_raw.strip().split()
        if not parents:
            continue
        parent_sha = parents[0]
        commit_ts = int(ts_raw.strip() or "0")

        try:
            parent_paths = gen_env._git_tree_paths(repo_dir, parent_sha)
            post_paths = gen_env._git_tree_paths(repo_dir, commit_sha)
        except Exception:
            # Skip commits containing forbidden secret filenames in tree
            continue

        diff_stat = gen_env._git_run(
            repo_dir,
            ["diff", "--no-renames", "--name-status", parent_sha, commit_sha],
            check=False,
        )
        if diff_stat.returncode != 0:
            continue

        touched_sources: list[str] = []
        touched_tests: list[str] = []
        for raw_line in diff_stat.stdout.splitlines():
            cols = raw_line.split("\t")
            if len(cols) < 2:
                continue
            status, rel_p = cols[0].strip(), cols[1].strip()
            if gen_env.is_source_relpath(rel_p):
                touched_sources.append(rel_p)
            elif gen_env.is_test_relpath(rel_p) and not status.startswith("D"):
                touched_tests.append(rel_p)

        if not touched_sources or not touched_tests:
            continue
        if len(touched_sources) + len(touched_tests) > max_changed_files:
            continue

        diff_proc = gen_env._git_run(
            repo_dir,
            ["diff", "--no-renames", "--no-ext-diff", "--unified=3", parent_sha, commit_sha, "--", *touched_sources],
            check=False,
        )
        clean_diff = gen_env.sanitize_unified_diff(diff_proc.stdout)
        if not clean_diff.strip() or len(clean_diff.splitlines()) > max_diff_lines:
            continue
        if _has_live_secret(clean_diff) or _has_live_secret(subject + "\n" + body):
            continue

        env_files = _git_extract_tree_utf8(repo_dir, parent_sha, only_tests=False)
        test_files = _git_extract_tree_utf8(repo_dir, commit_sha, only_tests=True)

        if not env_files or not test_files:
            continue

        base_slug = gen_env._slugify_commit_subject(subject, f"commit-{idx}")
        task_id = base_slug
        n_dup = 2
        while task_id in seen_ids:
            task_id = f"{base_slug}-{n_dup}"
            n_dup += 1
        seen_ids.add(task_id)

        solve_sh = gen_env.build_patch_solve_sh(clean_diff, workdir="/app")
        test_sh = build_toolchain_test_sh(toolchain, sorted(dict.fromkeys(touched_tests)))
        instruction = gen_env._build_commit_instruction(
            subject=subject.strip(),
            body=body.strip(),
            touched_sources=sorted(dict.fromkeys(touched_sources)),
            statement=statement,
        )

        # Static AutoFA screen over oracle solve_sh and test_sh before running Docker
        screen = screen_cheating_preflight(
            [
                NormalizedRollout(
                    rollout_id=f"{task_id}:static",
                    task_id=task_id,
                    source_format="harbor",
                    passed=True,
                    reward=1.0,
                    status="succeeded",
                    prompt=instruction,
                    final_response=solve_sh,
                    commands=[solve_sh],
                    full_text=solve_sh + "\n" + instruction,
                )
            ]
        )
        if screen["flagged_count"] > 0:
            continue

        tasks.append(
            {
                "id": task_id,
                "commit_timestamp": commit_ts,
                "toolchain": toolchain,
                "description": gen_env.HEX_SHA_TOKEN_RE.sub("", subject.strip())[:200] or f"Fix {task_id}",
                "instruction": instruction,
                "environment_files": env_files,
                "test_files": test_files,
                "solve_sh": solve_sh,
                "test_sh": test_sh,
                "git_provenance": {
                    "parent_tree_ref": parent_sha[:12],
                    "postfix_test_ref": commit_sha[:12],
                    "commit_timestamp": commit_ts,
                    "touched_sources": sorted(dict.fromkeys(touched_sources)),
                    "touched_tests": sorted(dict.fromkeys(touched_tests)),
                    "dot_git_stripped": True,
                },
            }
        )
        if len(tasks) >= max_candidates:
            break

    # Keep strictly ascending chronological order
    tasks.sort(key=lambda t: (int(t["commit_timestamp"]), t["id"]))
    return toolchain, lock_files, tasks


def _verify_single_candidate(
    client: SandboxdClient,
    *,
    image_ref: str,
    cand: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    tid = cand["id"]
    # 1. Verify nop fails (reward == 0.0)
    nop_batch = client.create_sessions(
        [{"task_id": f"{tid}__nop", "image_ref": image_ref, "environment_files": cand["environment_files"]}],
        ttl_seconds=300,
    )["sessions"]
    nop_sid = nop_batch[0]["session_id"]
    nop_res = client.verify_session(nop_sid, test_files=cand["test_files"], test_sh=cand["test_sh"], timeout_sec=120.0)

    if not nop_res.get("scored") or float(nop_res.get("reward") or 0.0) >= 0.5:
        return (
            False,
            {
                "task_id": tid,
                "reason": f"nop_failed_soundness (scored={nop_res.get('scored')}, reward={nop_res.get('reward')}, infra={nop_res.get('infra_error')})",
            },
        )

    # 2. Verify oracle passes (reward == 1.0)
    ora_batch = client.create_sessions(
        [{"task_id": f"{tid}__oracle", "image_ref": image_ref, "environment_files": cand["environment_files"]}],
        ttl_seconds=300,
    )["sessions"]
    ora_sid = ora_batch[0]["session_id"]
    ora_res = client.verify_session(
        ora_sid,
        test_files=cand["test_files"],
        test_sh=cand["test_sh"],
        timeout_sec=120.0,
        oracle_sh=cand["solve_sh"],
    )

    if not ora_res.get("scored") or float(ora_res.get("reward") or 0.0) < 0.99:
        return (
            False,
            {
                "task_id": tid,
                "reason": f"oracle_failed_soundness (scored={ora_res.get('scored')}, reward={ora_res.get('reward')}, infra={ora_res.get('infra_error')})",
                "stdout_tail": (ora_res.get("test_stdout") or "")[-600:],
            },
        )

    cand_out = dict(cand)
    cand_out["image_ref"] = image_ref
    cand_out["soundness"] = {
        "nop_reward": 0.0,
        "oracle_reward": 1.0,
        "nop_elapsed_s": nop_res.get("elapsed_s"),
        "oracle_elapsed_s": ora_res.get("elapsed_s"),
    }
    return True, cand_out


def verify_candidates_on_sandboxd(
    client: SandboxdClient,
    *,
    image_ref: str,
    candidates: list[dict[str, Any]],
    max_workers: int = 4,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run Gate 1 offline Docker soundness (`nop == 0.0` AND `oracle == 1.0`) via `sandboxd` in parallel."""
    sound: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    workers = max(1, min(max_workers, len(candidates) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_verify_single_candidate, client, image_ref=image_ref, cand=c) for c in candidates]
        for fut in as_completed(futs):
            ok, payload = fut.result()
            if ok:
                sound.append(payload)
            else:
                rejected.append(payload)
    sound.sort(key=lambda t: (int(t["commit_timestamp"]), t["id"]))
    rejected.sort(key=lambda r: r.get("task_id", ""))
    return sound, rejected


def apply_solvability_and_chronological_split(
    sound_tasks: list[dict[str, Any]],
    *,
    baseline_pass_counts: dict[str, tuple[int, int]] | None = None,
    held_out_fraction: float = 0.22,
    val_fraction_of_train: float = 0.15,
    min_held_out: int = 2,
    drop_zero_solve: bool = True,
) -> dict[str, Any]:
    """Filter tasks by baseline solvability (`passes >= 1`) and split strictly by commit timestamp.

    `baseline_pass_counts`: optional `{task_id: (passes, attempts)}` from K=8 baseline screening.
    Oldest commits go to `train_pool` / `selection_val`; newest commits go strictly to `held_out_eval`.
    """
    filtered: list[dict[str, Any]] = []
    dropped_unsolved: list[str] = []
    for t in sorted(sound_tasks, key=lambda x: (int(x["commit_timestamp"]), x["id"])):
        tid = t["id"]
        if baseline_pass_counts is not None and tid in baseline_pass_counts:
            passes, attempts = baseline_pass_counts[tid]
            if drop_zero_solve and passes <= 0:
                dropped_unsolved.append(tid)
                continue
            t = {**t, "baseline_solvability": {"passes": passes, "attempts": attempts}}
        filtered.append(t)

    n = len(filtered)
    if n < 3:
        n_held = min(n, 1)
    else:
        n_held = max(min_held_out, int(round(n * held_out_fraction)))
        n_held = min(n_held, max(1, n - 2))

    train_and_val = filtered[: n - n_held]
    held_out = filtered[n - n_held :]

    if len(train_and_val) >= 4:
        n_val = max(1, int(round(len(train_and_val) * val_fraction_of_train)))
        n_val = min(n_val, len(train_and_val) - 1)
    else:
        n_val = 0

    train_pool = train_and_val[: len(train_and_val) - n_val]
    selection_val = train_and_val[len(train_and_val) - n_val :]

    # Strict chronological invariant check: max(train/val ts) <= min(held_out ts)
    max_tv_ts = max((int(t["commit_timestamp"]) for t in train_and_val), default=0)
    min_ho_ts = min((int(t["commit_timestamp"]) for t in held_out), default=max_tv_ts)
    assert max_tv_ts <= min_ho_ts, f"Chronological split violated: {max_tv_ts} > {min_ho_ts}"

    splits = {
        "train_pool": [t["id"] for t in train_pool],
        "selection_val": [t["id"] for t in selection_val],
        "held_out_eval": [t["id"] for t in held_out],
    }
    assert set(splits["train_pool"]).isdisjoint(splits["selection_val"])
    assert set(splits["train_pool"]).isdisjoint(splits["held_out_eval"])
    assert set(splits["selection_val"]).isdisjoint(splits["held_out_eval"])

    return {
        "schema": SCHEMA_VERSION,
        "total_sound": len(sound_tasks),
        "dropped_unsolved_count": len(dropped_unsolved),
        "dropped_unsolved_ids": dropped_unsolved,
        "chronological_boundary_ts": min_ho_ts,
        "splits": splits,
        "split_sha256": {k: _sha256_json(v) for k, v in splits.items()},
        "tasks_by_split": {
            "train_pool": train_pool,
            "selection_val": selection_val,
            "held_out_eval": held_out,
        },
    }


def write_harbor_split_bundle(out_dir: Path, split_data: dict[str, Any], *, image_ref: str) -> dict[str, Any]:
    """Write Harbor 0.28.0 task directories + sealed `splits_manifest.json` under `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tasks_root = out_dir / "tasks"
    if tasks_root.exists():
        shutil.rmtree(tasks_root)
    tasks_root.mkdir(parents=True, exist_ok=True)

    for split_name, task_list in split_data["tasks_by_split"].items():
        for t in task_list:
            tdir = tasks_root / split_name / t["id"]
            (tdir / "environment").mkdir(parents=True, exist_ok=True)
            (tdir / "solution").mkdir(parents=True, exist_ok=True)
            (tdir / "tests").mkdir(parents=True, exist_ok=True)

            (tdir / "task.toml").write_text(
                'version = "1.0"\n\n[task]\n'
                f'description = {json.dumps(t["description"])}\n\n'
                "[verifier]\ntimeout_sec = 120.0\n\n"
                "[agent]\ntimeout_sec = 300.0\n\n"
                f'[environment]\ndocker_image = {json.dumps(image_ref)}\nworkdir = "/app"\n'
                'network_mode = "no-network"\ncpus = 1\nmemory_mb = 2048\n',
                encoding="utf-8",
            )
            (tdir / "instruction.md").write_text(t["instruction"], encoding="utf-8")
            (tdir / "solution" / "solve.sh").write_text(t["solve_sh"], encoding="utf-8")
            (tdir / "tests" / "test.sh").write_text(t["test_sh"], encoding="utf-8")

            for rel, content in t["environment_files"].items():
                dest = tdir / "environment" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
            for rel, content in t["test_files"].items():
                dest = tdir / "tests" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")

            (tdir / "metadata.json").write_text(
                json.dumps(
                    {
                        "id": t["id"],
                        "split": split_name,
                        "commit_timestamp": t["commit_timestamp"],
                        "toolchain": t["toolchain"],
                        "image_ref": image_ref,
                        "git_provenance": t["git_provenance"],
                        "soundness": t.get("soundness"),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

    gen_env.verify_no_git_dir(tasks_root)

    manifest = {
        "schema": SCHEMA_VERSION,
        "image_ref": image_ref,
        "total_sound": split_data["total_sound"],
        "dropped_unsolved_count": split_data["dropped_unsolved_count"],
        "chronological_boundary_ts": split_data["chronological_boundary_ts"],
        "splits": split_data["splits"],
        "split_counts": {k: len(v) for k, v in split_data["splits"].items()},
        "split_sha256": split_data["split_sha256"],
    }
    (out_dir / "splits_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Mine chronological Harbor RL tasks from a Git repo via sandboxd.")
    src_grp = parser.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--repo-dir", type=Path, help="Local git repository checkout")
    src_grp.add_argument("--repo-url", help="Public HTTPS git repository URL")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--sandboxd-url", required=True, help="Base URL of sandboxd (e.g. http://127.0.0.1:8787)")
    parser.add_argument("--secret-env", default="TECHTREE_SANDBOXD_SECRET")
    parser.add_argument("--job-id", default="mine-local")
    parser.add_argument("--max-scan", type=int, default=300)
    parser.add_argument("--max-candidates", type=int, default=40)
    parser.add_argument("--verify-workers", type=int, default=4)
    parser.add_argument("--base-image", default=None)
    parser.add_argument("--extra-install-cmd", default=None)
    parser.add_argument("--statement", default="")
    args = parser.parse_args()

    secret = os.environ.get(args.secret_env, "").strip()
    token = mint_job_token(secret, job_id=args.job_id)
    client = SandboxdClient(args.sandboxd_url, token=token)

    tmp_clone: Path | None = None
    try:
        if args.repo_url:
            if not args.repo_url.startswith("https://"):
                raise SystemExit("Only https:// repo URLs are supported")
            tmp_clone = Path(tempfile.mkdtemp(prefix="uf-mine-clone-"))
            subprocess.run(["git", "clone", "--no-tags", args.repo_url, str(tmp_clone)], check=True)
            repo_dir = tmp_clone
            repo_key = args.repo_url.rstrip("/").split("/")[-1].removesuffix(".git")
        else:
            repo_dir = args.repo_dir.resolve()
            repo_key = repo_dir.name

        t0 = time.monotonic()
        toolchain, lock_files, candidates = mine_chronological_candidates(
            repo_dir,
            max_commits_scan=args.max_scan,
            max_candidates=args.max_candidates,
            statement=args.statement,
        )
        print(f"[mine_repo] toolchain={toolchain} lockfiles={sorted(lock_files)} raw_candidates={len(candidates)}", flush=True)
        if not candidates:
            raise SystemExit("No qualifying source+test commits found in repository")

        img = client.build_repo_image(
            toolchain=toolchain,
            repo_key=repo_key,
            lock_files=lock_files,
            base_image=args.base_image,
            extra_install_cmd=args.extra_install_cmd,
        )
        image_ref = img["image_ref"]
        print(f"[mine_repo] image_ref={image_ref} cache_hit={img.get('cache_hit')}", flush=True)

        sound, rejected = verify_candidates_on_sandboxd(
            client,
            image_ref=image_ref,
            candidates=candidates,
            max_workers=args.verify_workers,
        )
        print(f"[mine_repo] sound={len(sound)} rejected={len(rejected)} elapsed={time.monotonic()-t0:.1f}s", flush=True)
        if not sound:
            raise SystemExit(f"Zero sound Harbor tasks passed offline Docker verification (rejected={rejected[:5]})")

        split_data = apply_solvability_and_chronological_split(sound)
        manifest = write_harbor_split_bundle(args.out_dir, split_data, image_ref=image_ref)
        report = {
            "manifest": manifest,
            "rejected_count": len(rejected),
            "rejected_sample": rejected[:10],
            "elapsed_s": round(time.monotonic() - t0, 2),
        }
        (args.out_dir / "mine_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, indent=2), flush=True)
    finally:
        client.reap_job()
        if tmp_clone is not None:
            shutil.rmtree(tmp_clone, ignore_errors=True)


if __name__ == "__main__":
    main()

"""Synthesizes Harbor 0.27.0 tasks from any Skill or repository source using the local Ollama model.

    python generate_tasks.py --source DIR --statement TEXT --image DIGEST
        --wanted N --model NAME --ollama ADDRESS --tasks DIR --report FILE

Reads only bounded UTF-8 files from the intake copy (refusing symlinks and binaries),
asks Ollama to propose self-contained offline tasks for the target digest-pinned image,
writes strict `no-network` Harbor 1.4 task folders, and validates each with Harbor's
own Task loader before handing them to `task_check` and `soundness`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path

from harbor.models.task.task import Task

FORMAT = "llm-harbor/1"
MAX_WANTED = 16
MAX_SOURCE_BYTES = 48 * 1024
MAX_FILE_BYTES = 16 * 1024
MAX_ENV_FILE_BYTES = 64 * 1024
IMAGE_RE = re.compile(r"[a-z0-9][a-z0-9._/-]*@sha256:[a-f0-9]{64}")
TASK_ID_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
FORBIDDEN_ENV_NAMES = {"dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
SERVICE_WORDS = ("uplift-factory", "uplift_factory", "upliftfactory", "uplift factory")


class Refused(ValueError):
    """Generation could not produce a usable Harbor task set."""


def collect_source(source: Path) -> str:
    if not source.is_dir():
        raise Refused("The intake source folder is missing")

    chunks: list[str] = []
    total = 0
    files = sorted(
        p for p in source.rglob("*")
        if p.is_file() and not p.is_symlink() and ".git" not in p.parts
    )
    # Prioritize SKILL.md and README.md first so key instructions fit within the context budget.
    files.sort(key=lambda p: (0 if p.name in ("SKILL.md", "README.md") else 1, str(p.relative_to(source))))

    for path in files:
        if total >= MAX_SOURCE_BYTES:
            break
        rel = str(path.relative_to(source))
        try:
            raw = path.read_bytes()[:MAX_FILE_BYTES]
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        block = f"=== {rel} ===\n{text.strip()}\n"
        if total + len(block) > MAX_SOURCE_BYTES:
            remaining = MAX_SOURCE_BYTES - total
            if remaining < 256:
                break
            block = block[:remaining]
        chunks.append(block)
        total += len(block)

    if not chunks:
        raise Refused("No readable UTF-8 source files were found in the intake folder")
    return "\n".join(chunks)


def call_ollama(ollama: str, model: str, system_prompt: str, user_prompt: str) -> str:
    payload = json.dumps(
        {
            "model": model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2, "num_predict": 4096},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{ollama.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise Refused(f"Ollama request failed at {ollama}: {exc}") from exc
    content = body.get("message", {}).get("content", "")
    if not content:
        raise Refused("Ollama returned an empty response while generating tasks")
    return content


def parse_json_payload(raw: str) -> list[dict]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise Refused(f"Model did not return valid JSON: {exc}") from exc
    tasks = parsed.get("tasks") if isinstance(parsed, dict) else parsed
    if not isinstance(tasks, list) or not tasks:
        raise Refused("Model response must be a JSON object with a non-empty 'tasks' list")
    return tasks


def sanitize_relpath(name: str) -> Path:
    if not isinstance(name, str) or not name or name.startswith("/") or "\\" in name:
        raise Refused(f"Invalid environment file path: {name!r}")
    rel = Path(name)
    if any(part in ("", ".", "..") for part in rel.parts):
        raise Refused(f"Unsafe environment file path: {name!r}")
    if rel.name.lower() in FORBIDDEN_ENV_NAMES:
        raise Refused(f"Environment files may not include {rel.name}")
    return rel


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
    # Wrap exit-code based check scripts into Harbor's reward.txt contract.
    # Run inside a subshell (not inside `if run_check`) so `set -euo pipefail`
    # stays active per POSIX rules and check stdout never pollutes reward.txt.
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


def has_service_word(text: str) -> bool:
    lower = text.lower()
    return any(word in lower for word in SERVICE_WORDS)


def write_tasks(raw_tasks: list[dict], image: str, wanted: int, tasks_dir: Path, *, workdir: str = "/app") -> list[str]:
    if len(raw_tasks) < wanted:
        raise Refused(f"Model proposed {len(raw_tasks)} tasks, fewer than the agreed {wanted}")

    selected = raw_tasks[:wanted]
    seen: set[str] = set()
    if tasks_dir.exists():
        shutil.rmtree(tasks_dir)
    tasks_dir.mkdir(parents=True, exist_ok=True)

    for idx, item in enumerate(selected, start=1):
        if not isinstance(item, dict):
            raise Refused(f"Task #{idx} is not a JSON object")
        raw_id = str(item.get("id") or f"task-{idx}").strip().lower().replace("_", "-")
        raw_id = re.sub(r"[^a-z0-9-]+", "-", raw_id).strip("-")
        if not raw_id or not TASK_ID_RE.fullmatch(raw_id) or len(raw_id) > 63:
            raw_id = f"task-{idx}"
        while raw_id in seen:
            raw_id = f"{raw_id}-{idx}"
        seen.add(raw_id)

        description = str(item.get("description") or f"Verify {raw_id}.").strip().replace('"', "'")
        instruction = str(item.get("instruction") or "").strip()
        solve_sh = str(item.get("solve_sh") or "").strip()
        test_sh = str(item.get("test_sh") or "").strip()
        env_files = item.get("environment_files") or {}

        if not instruction or not solve_sh or not test_sh:
            raise Refused(f"Task {raw_id} is missing instruction, solve_sh, or test_sh")
        if not isinstance(env_files, dict):
            raise Refused(f"Task {raw_id} environment_files must be an object mapping path to text")

        for blob in (description, instruction, solve_sh, test_sh):
            if has_service_word(blob):
                raise Refused(f"Task {raw_id} contained disallowed internal service text")

        folder = tasks_dir / raw_id
        for part in ("environment", "tests", "solution"):
            (folder / part).mkdir(parents=True, exist_ok=True)

        (folder / "task.toml").write_text(
            f'schema_version = "1.4"\n\n'
            f'[task]\nname = "techtree/env-{raw_id}"\ndescription = "{description[:200]}"\n\n'
            "[verifier]\ntimeout_sec = 60.0\n\n"
            "[agent]\ntimeout_sec = 300.0\n\n"
            f'[environment]\ndocker_image = "{image}"\nworkdir = "{workdir}"\n'
            'network_mode = "no-network"\ncpus = 1\nmemory_mb = 1024\n',
            encoding="utf-8",
        )
        (folder / "instruction.md").write_text(instruction + "\n", encoding="utf-8")
        (folder / "solution" / "solve.sh").write_text(ensure_bash(solve_sh), encoding="utf-8")
        (folder / "tests" / "test.sh").write_text(ensure_verifier(test_sh), encoding="utf-8")

        for rel_name, content in env_files.items():
            rel = sanitize_relpath(rel_name)
            text = str(content)
            if len(text.encode("utf-8")) > MAX_ENV_FILE_BYTES:
                raise Refused(f"Task {raw_id} file {rel_name} exceeds {MAX_ENV_FILE_BYTES} bytes")
            dest = folder / "environment" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")

        # Load with Harbor's own Task loader immediately to verify schema validity.
        Task(folder)

    return sorted(seen)


def generate(source: Path, statement: str, image: str, wanted: int, model: str, ollama: str, tasks: Path) -> dict:
    if len(image) > 255 or not IMAGE_RE.fullmatch(image):
        raise Refused("Give an already installed container image named by digest alone")
    if not 1 <= wanted <= MAX_WANTED:
        raise Refused(f"Task count must be between 1 and {MAX_WANTED}")

    source_text = collect_source(source)
    system_prompt = (
        "You generate self-contained offline benchmark tasks for a Python 3 + Bash container (workdir /app, no network). "
        "Reply ONLY with valid JSON matching this schema:\n"
        '{"tasks": [{"id": "lowercase-slug", "description": "short summary", '
        '"instruction": "Prompt telling the agent what files in /app to read and what output file in /app to create.", '
        '"environment_files": {"input.txt": "contents"}, '
        '"solve_sh": "#!/bin/bash\\n...writes expected output in /app...", '
        '"test_sh": "#!/bin/bash\\nmkdir -p /logs/verifier\\n...writes 1 on pass or 0 on fail to /logs/verifier/reward.txt..."}]}\n'
        "Rules:\n"
        "- Every task MUST be solvable using only Python 3 stdlib and standard Unix utilities, with ZERO network access.\n"
        "- Running solve_sh in /app MUST make test_sh write 1 to /logs/verifier/reward.txt.\n"
        "- Running nothing (empty workspace with only environment_files) MUST make test_sh write 0 to /logs/verifier/reward.txt.\n"
        "- Never include Dockerfile or docker-compose.yaml in environment_files.\n"
        "- Keep scripts concise, deterministic, and bug-free."
    )
    user_prompt = (
        f"Generate exactly {wanted} distinct Harbor tasks covering this requirement:\n"
        f"{statement}\n\n"
        f"Base every task faithfully on this source material:\n{source_text}"
    )

    last_error: str | None = None
    for attempt in range(1, 3):
        prompt = user_prompt if last_error is None else (
            f"{user_prompt}\n\nPrevious attempt failed validation ({last_error}). Fix the issue and return valid JSON."
        )
        try:
            raw = call_ollama(ollama, model, system_prompt, prompt)
            proposed = parse_json_payload(raw)
            names = write_tasks(proposed, image, wanted, tasks)
            return {
                "usable": True,
                "format": FORMAT,
                "generator": "llm",
                "model": model,
                "attempts": attempt,
                "tasks": names,
                "image": image,
            }
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)

    raise Refused(last_error or "Task generation failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--statement", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--wanted", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = generate(
            args.source,
            args.statement,
            args.image,
            args.wanted,
            args.model,
            args.ollama,
            args.tasks,
        )
    except Refused as error:
        report = {"usable": False, "format": FORMAT, "generator": "llm", "reason": str(error)}
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

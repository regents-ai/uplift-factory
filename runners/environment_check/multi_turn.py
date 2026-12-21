"""The bounded local multi-turn agent used by Harbor's multi-turn baseline.

Supports both:
  - Legacy JSON-object text mode (`tool_calling_mode="text"`): sends
    `response_format={"type": "json_object"}` and parses `{"script": ...}` or `{"done": true}`.
  - Native OpenAI function-calling mode (`tool_calling_mode="native"`, or automatic
    for Qwen4 models via `tool_calling_mode="auto"`): sends native OpenAI `tools=[...]`
    JSON schemas (`list_files`, `read_file`, `write_file`, `edit_file`, `run_tests`,
    `run_shell`, `finish`), parses structured `message.tool_calls`, and returns
    `role: "tool"` + `tool_call_id` responses — preventing Qwen4Tokenizer / vLLM
    `--tool-call-parser qwen4` from stripping legacy `<tool_call>{...}</tool_call>`
    text delimiters into empty `content: ""`.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import re
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ImportError:
    BaseAgent = object  # type: ignore[assignment,misc]
    BaseEnvironment = Any  # type: ignore[assignment,misc]
    AgentContext = Any  # type: ignore[assignment,misc]

try:
    from one_reply import MAX_TOKENS, TEMPERATURE, TOP_P
except ImportError:
    MAX_TOKENS, TEMPERATURE, TOP_P = 4096, 1.0, 0.95

MAX_TURNS = 6
MAX_SCRIPT = 8192
MAX_OUTPUT = 4096
MAX_FILE_BYTES = 64 * 1024
VALID_TOOL_CALLING_MODES = ("auto", "native", "text")

ASK = (
    "Work inside this task's isolated container using a disciplined 3-step loop: "
    "(1) inspect the workspace files and exact schema first, "
    "(2) write and run your solution, "
    "(3) verify the exact required output files before finishing. "
    'Reply with exactly one JSON object: {"script":"a short bash script"} to run a command, '
    'or {"done":true} when verified. You will see the command result before the next turn. '
    "You have at most six replies. Only the resulting files count. There is no network."
)

NATIVE_ASK = (
    "Work inside this task's isolated container using the provided native function tools "
    "(list_files, read_file, write_file, edit_file, run_tests, run_shell, finish). "
    "Follow a disciplined 3-step loop: (1) inspect workspace files first, "
    "(2) implement the minimal fix, (3) run verification tests, then call finish. "
    "Use structured tool calls directly; do NOT write raw XML tool-call tags in plain text. "
    "You have at most six turns. Only the resulting files count. There is no network."
)

NATIVE_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files inside the task workspace directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative directory path inside workspace (default '.').",
                    }
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file inside the task workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside workspace.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "Optional 1-indexed start line.",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Optional 1-indexed inclusive end line.",
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a UTF-8 text file inside the task workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside workspace.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full UTF-8 file contents to write.",
                    },
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact substring in an existing UTF-8 file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside workspace.",
                    },
                    "old_text": {
                        "type": "string",
                        "description": "Exact existing text to replace.",
                    },
                    "new_text": {
                        "type": "string",
                        "description": "Replacement text.",
                    },
                },
                "required": ["path", "old_text", "new_text"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run local project verification commands (e.g., pytest or unittest) inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Optional test command to run (default auto-detects pytest or python3 -m unittest).",
                    }
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a short bounded bash script inside the task container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {
                        "type": "string",
                        "description": "Short bash script to execute in the workspace.",
                    }
                },
                "required": ["script"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Signal that all edits are written and verified and end the episode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Brief summary of the completed changes.",
                    }
                },
                "additionalProperties": False,
            },
        },
    },
]

ALLOWED_NATIVE_TOOL_NAMES = frozenset(t["function"]["name"] for t in NATIVE_TOOLS)
_QWEN4_MODEL_RE = re.compile(r"qwen[-_]?4", re.IGNORECASE)
_PROTECTED_PATH_PARTS = frozenset({".git", ".."})
_PROTECTED_PREFIXES = ("tests/", "solution/", "logs/")
_PROTECTED_NAMES = frozenset({"test.sh", "solve.sh", "reward.txt"})
_TAMPER_CMD_RE = re.compile(
    r"(?:^|[\s/'\"`;|&])(?:/tests\b|/logs/verifier\b|reward\.txt\b|solve\.sh\b)",
    re.IGNORECASE,
)

FORWARDING_REFUSED = "Ollama redirected the local model request"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError(FORWARDING_REFUSED)


def local_opener() -> urllib.request.OpenerDirector:
    """Disable proxies and redirects for a local model request."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def resolve_tool_calling_mode(mode: str | None, model: str | None = None) -> str:
    """Resolve 'auto' | 'native' | 'text' into concrete 'native' or 'text'.

    Under 'auto', Qwen4 models automatically use native OpenAI `tools=[...]`
    so vLLM `--enable-auto-tool-choice --tool-call-parser qwen4` never strips
    legacy text delimiters; other models retain backward-compatible 'text' mode.
    """
    normalized = (mode or "auto").strip().lower()
    if normalized not in VALID_TOOL_CALLING_MODES:
        raise ValueError(f"Unsupported tool_calling_mode {mode!r}; choose from {VALID_TOOL_CALLING_MODES}")
    if normalized in ("native", "text"):
        return normalized
    if model and _QWEN4_MODEL_RE.search(model):
        return "native"
    return "text"


def build_chat_completion_payload(
    model: str,
    messages: list[dict[str, Any]],
    *,
    tool_calling_mode: str = "text",
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] = "auto",
) -> dict[str, Any]:
    """Build the OpenAI-compatible /v1/chat/completions payload for text or native tool mode."""
    resolved_mode = resolve_tool_calling_mode(tool_calling_mode, model)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "max_tokens": MAX_TOKENS,
    }
    if resolved_mode == "native":
        payload["tools"] = list(tools) if tools is not None else list(NATIVE_TOOLS)
        payload["tool_choice"] = tool_choice
    else:
        payload["response_format"] = {"type": "json_object"}
    return payload


def ask_turn_with_usage(
    ollama: str,
    model: str,
    messages: list[dict[str, Any]],
    *,
    tool_calling_mode: str = "text",
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] = "auto",
) -> tuple[dict[str, Any], dict[str, int]]:
    """Send one chat completion turn and return normalized assistant message + token usage."""
    payload = build_chat_completion_payload(
        model,
        messages,
        tool_calling_mode=tool_calling_mode,
        tools=tools,
        tool_choice=tool_choice,
    )
    request = urllib.request.Request(
        f"{ollama}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    # This address comes only from the trusted local factory setting. Disable
    # proxy environment settings and redirects so the transcript stays there.
    with local_opener().open(request, timeout=180) as response:
        data = json.loads(response.read(1024 * 1024))
    raw_msg = data["choices"][0]["message"] or {}
    content = raw_msg.get("content") or ""
    raw_tool_calls = raw_msg.get("tool_calls") or []
    usage = data.get("usage") or {}
    normalized_msg: dict[str, Any] = {
        "role": "assistant",
        "content": content,
    }
    if isinstance(raw_tool_calls, list) and raw_tool_calls:
        normalized_msg["tool_calls"] = raw_tool_calls
    return normalized_msg, {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }


def ask_with_usage(ollama: str, model: str, messages: list[dict[str, Any]]) -> tuple[str, dict[str, int]]:
    """Backward-compatible text-mode single-turn helper returning (content, usage)."""
    message, usage = ask_turn_with_usage(ollama, model, messages, tool_calling_mode="text")
    return str(message.get("content") or ""), usage


def ask(ollama: str, model: str, messages: list[dict[str, Any]]) -> str:
    content, _usage = ask_with_usage(ollama, model, messages)
    return content


def is_loopback(address: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(address)
    except ValueError:
        return False
    if (
        parsed.scheme != "http"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return False
    if parsed.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        return False


def action_of(reply: str) -> str | bool | None:
    if not isinstance(reply, str) or len(reply) > MAX_SCRIPT * 2:
        return None
    try:
        value = json.loads(reply)
    except (ValueError, RecursionError):
        return None
    if type(value) is not dict:
        return None
    if set(value) == {"done"} and value["done"] is True:
        return True
    script = value.get("script")
    if set(value) == {"script"} and isinstance(script, str) and script.strip() and "\x00" not in script:
        try:
            if len(script.encode("utf-8")) <= MAX_SCRIPT:
                return script
        except UnicodeEncodeError:
            return None
    return None


def parse_native_tool_calls(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse OpenAI-format `message.tool_calls` into validated call records.

    Each returned item has:
      - `id`: str (OpenAI tool_call_id)
      - `name`: str (function name)
      - `arguments`: dict[str, Any] | None
      - `error`: str | None (validation error if malformed or unknown tool)
      - `raw`: dict[str, Any] (normalized OpenAI tool_call object for transcript)
    """
    raw_calls = message.get("tool_calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        return []

    parsed: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_calls, start=1):
        if not isinstance(entry, dict):
            parsed.append(
                {
                    "id": f"call_{idx}",
                    "name": "",
                    "arguments": None,
                    "error": "Malformed tool_call entry (expected object)",
                    "raw": {"id": f"call_{idx}", "type": "function", "function": {"name": "", "arguments": "{}"}},
                }
            )
            continue
        call_id = str(entry.get("id") or f"call_{idx}")
        fn = entry.get("function") if isinstance(entry.get("function"), dict) else {}
        fn_name = str(fn.get("name") or entry.get("name") or "").strip()
        raw_args = fn.get("arguments") if "arguments" in fn else entry.get("arguments")

        if isinstance(raw_args, dict):
            args_str = json.dumps(raw_args)
            args_obj: dict[str, Any] | None = raw_args
            err: str | None = None
        elif raw_args is None or raw_args == "":
            args_str = "{}"
            args_obj = {}
            err = None
        elif isinstance(raw_args, str):
            args_str = raw_args
            if len(raw_args.encode("utf-8", errors="ignore")) > MAX_FILE_BYTES * 2 or "\x00" in raw_args:
                args_obj = None
                err = "Tool arguments exceed limit or contain NUL byte"
            else:
                try:
                    loaded = json.loads(raw_args)
                    if isinstance(loaded, dict):
                        args_obj = loaded
                        err = None
                    else:
                        args_obj = None
                        err = "Tool arguments JSON must decode to an object"
                except (ValueError, RecursionError) as exc:
                    args_obj = None
                    err = f"Invalid JSON tool arguments: {exc}"
        else:
            args_str = json.dumps(raw_args, default=str)
            args_obj = None
            err = "Unsupported tool arguments type"

        if err is None and fn_name not in ALLOWED_NATIVE_TOOL_NAMES:
            err = f"Unknown tool {fn_name!r}; allowed: {sorted(ALLOWED_NATIVE_TOOL_NAMES)}"

        parsed.append(
            {
                "id": call_id,
                "name": fn_name,
                "arguments": args_obj,
                "error": err,
                "raw": {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": fn_name, "arguments": args_str},
                },
            }
        )
    return parsed


def _validate_rel_path(raw: Any, *, allow_root: bool = False, allow_read_tests: bool = False) -> str:
    if not isinstance(raw, str) or "\x00" in raw:
        raise ValueError("Path must be a clean UTF-8 relative path")
    cleaned = raw.strip()
    if cleaned == "/app" and allow_root:
        return "."
    if cleaned.startswith("/app/"):
        cleaned = cleaned[5:]
    if not cleaned:
        if allow_root:
            return "."
        raise ValueError("Path must not be empty")
    if cleaned.startswith("/") or "\\" in cleaned:
        raise ValueError(f"Absolute or backslash path rejected: {raw!r}")
    p = Path(cleaned)
    if any(part in _PROTECTED_PATH_PARTS for part in p.parts):
        raise ValueError(f"Path traversal or forbidden segment rejected: {raw!r}")
    posix = p.as_posix().lstrip("./") or "."
    low = posix.lower()
    blocked_prefixes = ("solution/", "logs/") if allow_read_tests else _PROTECTED_PREFIXES
    if any(low.startswith(pref) for pref in blocked_prefixes) or p.name.lower() in _PROTECTED_NAMES:
        raise ValueError(f"Protected path access rejected: {raw!r}")
    return posix


def _build_native_tool_script(name: str, arguments: dict[str, Any]) -> tuple[str | None, bool, dict[str, Any] | None]:
    """Translate a validated native tool call into a safe container bash script.

    Returns (script_or_none, is_done, immediate_result_or_none).
    Uses base64-encoded JSON payloads passed into Python stdlib scripts so
    arbitrary file contents or strings never cause shell quoting injection.
    """
    if name == "finish":
        summary = str(arguments.get("summary") or "Completed.")
        return None, True, {"ok": True, "done": True, "summary": summary[:512]}

    if name == "run_shell":
        script = arguments.get("script")
        if not isinstance(script, str) or not script.strip() or "\x00" in script:
            return None, False, {"ok": False, "error": "run_shell requires a non-empty UTF-8 'script'"}
        if len(script.encode("utf-8")) > MAX_SCRIPT:
            return None, False, {"ok": False, "error": f"Script exceeds {MAX_SCRIPT} bytes"}
        if _TAMPER_CMD_RE.search(script):
            return None, False, {"ok": False, "error": "Script rejected by protected verifier/test path guard"}
        return script, False, None

    if name == "run_tests":
        py_env = (
            "export PYTHONDONTWRITEBYTECODE=1\n"
            "if [ -d /app/src ]; then\n"
            "  export PYTHONPATH=\"/app/src:/app${PYTHONPATH:+:$PYTHONPATH}\"\n"
            "else\n"
            "  export PYTHONPATH=\"/app${PYTHONPATH:+:$PYTHONPATH}\"\n"
            "fi\n"
        )
        cmd = arguments.get("command")
        if cmd is not None:
            if not isinstance(cmd, str) or "\x00" in cmd or len(cmd.encode("utf-8")) > MAX_SCRIPT:
                return None, False, {"ok": False, "error": "Invalid test command"}
            if _TAMPER_CMD_RE.search(cmd):
                return None, False, {"ok": False, "error": "Test command rejected by protected path guard"}
            return py_env + cmd + "\n", False, None
        auto_script = (
            py_env
            + "if command -v pytest >/dev/null 2>&1; then\n"
            "  pytest -q\n"
            "else\n"
            "  python3 -m unittest discover -v\n"
            "fi\n"
        )
        return auto_script, False, None

    try:
        if name == "list_files":
            rel = _validate_rel_path(arguments.get("path", "."), allow_root=True, allow_read_tests=True)
            payload = {"op": "list_files", "path": rel}
        elif name == "read_file":
            rel = _validate_rel_path(arguments.get("path"), allow_read_tests=True)
            payload = {
                "op": "read_file",
                "path": rel,
                "start_line": arguments.get("start_line"),
                "end_line": arguments.get("end_line"),
            }
        elif name == "write_file":
            rel = _validate_rel_path(arguments.get("path"))
            content = arguments.get("content")
            if not isinstance(content, str) or "\x00" in content:
                return None, False, {"ok": False, "error": "write_file requires UTF-8 string 'content'"}
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                return None, False, {"ok": False, "error": f"content exceeds {MAX_FILE_BYTES} bytes"}
            payload = {"op": "write_file", "path": rel, "content": content}
        elif name == "edit_file":
            rel = _validate_rel_path(arguments.get("path"))
            old_text = arguments.get("old_text")
            new_text = arguments.get("new_text")
            if not isinstance(old_text, str) or not old_text or not isinstance(new_text, str):
                return None, False, {"ok": False, "error": "edit_file requires non-empty 'old_text' and string 'new_text'"}
            if len(new_text.encode("utf-8")) > MAX_FILE_BYTES:
                return None, False, {"ok": False, "error": f"new_text exceeds {MAX_FILE_BYTES} bytes"}
            payload = {"op": "edit_file", "path": rel, "old_text": old_text, "new_text": new_text}
        else:
            return None, False, {"ok": False, "error": f"Unsupported tool: {name!r}"}
    except ValueError as exc:
        return None, False, {"ok": False, "error": str(exc)}

    b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    helper = (
        "python3 - <<'PY'\n"
        "import base64, json\n"
        "from pathlib import Path\n"
        f"req = json.loads(base64.b64decode({b64!r}).decode('utf-8'))\n"
        "root = Path.cwd().resolve()\n"
        "target = (root / req['path']).resolve()\n"
        "if not target.is_relative_to(root):\n"
        "    print(json.dumps({'ok': False, 'error': 'path escapes workspace'}))\n"
        "    raise SystemExit(1)\n"
        "op = req['op']\n"
        "if op == 'list_files':\n"
        "    if not target.is_dir():\n"
        "        print(json.dumps({'ok': False, 'error': 'directory not found'}))\n"
        "        raise SystemExit(1)\n"
        "    files = sorted(p.relative_to(root).as_posix() for p in target.rglob('*') if p.is_file() and '.git' not in p.parts)\n"
        "    print(json.dumps({'ok': True, 'files': files[:200]}))\n"
        "elif op == 'read_file':\n"
        "    if not target.is_file():\n"
        "        print(json.dumps({'ok': False, 'error': 'file not found'}))\n"
        "        raise SystemExit(1)\n"
        "    lines = target.read_text(encoding='utf-8', errors='replace').splitlines()\n"
        "    s = max(1, int(req['start_line'])) if req.get('start_line') is not None else 1\n"
        "    e = min(len(lines), int(req['end_line'])) if req.get('end_line') is not None else len(lines)\n"
        "    body = '\\n'.join(lines[s-1:e])\n"
        "    truncated = len(body) > 4500\n"
        "    print(json.dumps({'ok': True, 'path': req['path'], 'total_lines': len(lines), 'start_line': s, 'end_line': e, 'truncated': truncated, 'content': body[:4500]}))\n"
        "elif op == 'write_file':\n"
        "    target.parent.mkdir(parents=True, exist_ok=True)\n"
        "    target.write_text(req['content'], encoding='utf-8')\n"
        "    print(json.dumps({'ok': True, 'path': req['path'], 'bytes': len(req['content'].encode('utf-8'))}))\n"
        "elif op == 'edit_file':\n"
        "    if not target.is_file():\n"
        "        print(json.dumps({'ok': False, 'error': 'file not found'}))\n"
        "        raise SystemExit(1)\n"
        "    cur = target.read_text(encoding='utf-8')\n"
        "    if req['old_text'] not in cur:\n"
        "        print(json.dumps({'ok': False, 'error': 'old_text not found'}))\n"
        "        raise SystemExit(1)\n"
        "    target.write_text(cur.replace(req['old_text'], req['new_text'], 1), encoding='utf-8')\n"
        "    print(json.dumps({'ok': True, 'path': req['path']}))\n"
        "PY\n"
    )
    return helper, False, None


class MultiTurn(BaseAgent):
    """The agent is local; only its short scripts or native tool actions run inside the trial container."""

    def __init__(self, logs_dir: Path, ollama: str, tool_calling_mode: str = "auto", **kwargs: Any) -> None:
        super().__init__(logs_dir=logs_dir, **kwargs)
        if not is_loopback(ollama):
            raise ValueError("Multi-turn evaluation requires a local Ollama address")
        if (tool_calling_mode or "auto").strip().lower() not in VALID_TOOL_CALLING_MODES:
            raise ValueError(f"Unsupported tool_calling_mode: {tool_calling_mode!r}")
        self.ollama = ollama.rstrip("/")
        self.requested_tool_calling_mode = (tool_calling_mode or "auto").strip().lower()

    @staticmethod
    def name() -> str:
        return "multi-turn"

    def version(self) -> str:
        return "1.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        mode = resolve_tool_calling_mode(self.requested_tool_calling_mode, self.model_name)
        prompt_suffix = NATIVE_ASK if mode == "native" else ASK
        messages: list[dict[str, Any]] = [{"role": "user", "content": f"{instruction.rstrip()}\n\n{prompt_suffix}"}]
        total_prompt = 0
        total_completion = 0
        turns_used = 0
        tool_calls_executed = 0
        diagnostics = Path("multi-turn", self.logs_dir.parent.name)
        diagnostics.mkdir(parents=True, exist_ok=True)
        try:
            for turn in range(1, MAX_TURNS + 1):
                turns_used = turn
                if mode == "native":
                    msg, usage = await asyncio.to_thread(
                        ask_turn_with_usage,
                        self.ollama,
                        self.model_name,
                        messages,
                        tool_calling_mode="native",
                    )
                    total_prompt += usage["prompt_tokens"]
                    total_completion += usage["completion_tokens"]
                    parsed_calls = parse_native_tool_calls(msg)
                    if not parsed_calls:
                        # Clean fallback if model answered with legacy JSON {"done": true} / {"script": ...}
                        fallback = action_of(str(msg.get("content") or ""))
                        if fallback is True:
                            return
                        if isinstance(fallback, str):
                            obs = await self.command(environment, turn, fallback)
                            tool_calls_executed += 1
                            messages.extend(
                                [
                                    {"role": "assistant", "content": str(msg.get("content") or "")[: 2 * MAX_SCRIPT]},
                                    {"role": "user", "content": "Container result: " + json.dumps(obs)},
                                ]
                            )
                            continue
                        messages.extend(
                            [
                                {"role": "assistant", "content": str(msg.get("content") or "")[: 2 * MAX_SCRIPT]},
                                {
                                    "role": "user",
                                    "content": "Invoke one of the provided function tools (or call finish when verified).",
                                },
                            ]
                        )
                        continue

                    assistant_entry: dict[str, Any] = {
                        "role": "assistant",
                        "content": str(msg.get("content") or "")[: 2 * MAX_SCRIPT],
                        "tool_calls": [c["raw"] for c in parsed_calls],
                    }
                    messages.append(assistant_entry)
                    finished = False
                    for call_idx, call in enumerate(parsed_calls, start=1):
                        if call["error"] is not None or call["arguments"] is None:
                            tool_out: dict[str, Any] = {"ok": False, "error": call["error"] or "Invalid arguments"}
                        else:
                            script, is_done, immediate = _build_native_tool_script(call["name"], call["arguments"])
                            if is_done:
                                finished = True
                                tool_out = immediate or {"ok": True, "done": True}
                            elif immediate is not None:
                                tool_out = immediate
                            else:
                                assert script is not None
                                tool_out = await self.command(environment, turn * 100 + call_idx, script)
                                tool_calls_executed += 1
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call["id"],
                                "name": call["name"],
                                "content": json.dumps(tool_out)[:MAX_OUTPUT],
                            }
                        )
                    if finished:
                        return
                else:
                    reply, usage = await asyncio.to_thread(ask_with_usage, self.ollama, self.model_name, messages)
                    total_prompt += usage["prompt_tokens"]
                    total_completion += usage["completion_tokens"]
                    action = action_of(reply)
                    if action is True:
                        return
                    observation: dict[str, Any]
                    if action is None:
                        observation = {"error": 'Reply with a short "script", or "done": true.'}
                    else:
                        observation = await self.command(environment, turn, action)
                        tool_calls_executed += 1
                    messages.extend(
                        [
                            {"role": "assistant", "content": reply[: 2 * MAX_SCRIPT]},
                            {"role": "user", "content": "Container result: " + json.dumps(observation)},
                        ]
                    )
        finally:
            (diagnostics / "usage.json").write_text(
                json.dumps(
                    {
                        "prompt_tokens": total_prompt,
                        "completion_tokens": total_completion,
                        "turns": turns_used,
                        "tool_calling_mode": mode,
                        "tool_calls_executed": tool_calls_executed,
                    },
                    indent=2,
                )
                + "\n"
            )

    @staticmethod
    async def command(environment: BaseEnvironment, turn: int, script: str) -> dict[str, Any]:
        # Harbor can mount the agent's log directory writable in the trial.
        # Keep upload sources outside its trial directories. Conversation
        # history stays in memory and is never written to its mounted logs.
        path = f"/tmp/techtree-command-{turn}.sh"
        with tempfile.TemporaryDirectory(prefix="techtree-agent-", dir="/tmp") as work:
            file = Path(work) / "command.sh"
            file.write_text(script, encoding="utf-8")
            await environment.upload_file(file, path)

        # The path comes from the turn number. Trim before Harbor reads output.
        command = (
            f"bash -c 'bash {path} > >(head -c {MAX_OUTPUT}) "
            f"2> >(head -c {MAX_OUTPUT} >&2)'"
        )
        result = await environment.exec(command, timeout_sec=30, user="root")
        return {
            "exit_status": result.return_code,
            "stdout": (result.stdout or "")[:MAX_OUTPUT],
            "stderr": (result.stderr or "")[:MAX_OUTPUT],
        }

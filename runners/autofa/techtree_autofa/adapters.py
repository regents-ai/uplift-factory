"""Trace ingestion adapters and pre-judge secret scrubber for Techtree AutoFA.

Supports five trace source formats seamlessly:
  1. Harbor job directories (`config.json` + `**/verifier/reward.txt` or `grade.json` + trajectory)
  2. NeMo Gym run folders (passed through to `autofa.data.local_import` when installed)
  3. Cloak / NVIDIA NeMo-Relay (`nemo-relay/1`) JSONL transcripts
  4. Prime Intellect Verifiers / SkillColab rollout JSONL logs
  5. Generic trace JSON / JSONL records (`prompt`, `response`/`messages`/`events`, `passed`/`reward`)

Every ingested rollout is normalized into a clean `NormalizedRollout` with bounded excerpts,
token/turn/tool counters, and optional pre-LLM secret redaction so raw keys never reach a judge.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# Mirror Regents.Techtree.Billing.Intake secret patterns for deterministic pre-judge protection.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")),
    ("OpenAI API key", re.compile(r"\bsk-(?:proj|svcacct|live|test)-[A-Za-z0-9_-]{20,}\b")),
    ("Stripe secret key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}\b")),
    ("GitHub personal access token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{24,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("PEM private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "raw EVM private key assignment",
        re.compile(
            r"(?i)(?:private[_-]?key|wallet[_-]?key|signer[_-]?key)\s*[:=]\s*[\"']?(?:0x)?[0-9a-fA-F]{64}\b"
        ),
    ),
    (
        "wallet seed phrase",
        re.compile(
            r"(?i)(?:seed[_-]?phrase|mnemonic|recovery[_-]?phrase)\s*[:=]\s*[\"']?(?:[a-z]{3,12}\s+){11,23}[a-z]{3,12}\b"
        ),
    ),
)


@dataclass
class TraceStep:
    step_idx: int
    role: str
    content: str
    tool_name: str = ""
    tool_args: str = ""
    tool_output: str = ""
    error: str = ""


@dataclass
class NormalizedRollout:
    rollout_id: str
    task_id: str
    source_format: str
    passed: bool
    reward: float
    status: str  # "succeeded" | "failed" | "partial" | "unknown"
    prompt: str
    final_response: str
    grader_reason: str = ""
    steps: list[TraceStep] = field(default_factory=list)
    tool_calls_count: int = 0
    turns_count: int = 0
    tokens_total: int = 0
    context_chars: int = 0
    commands: list[str] = field(default_factory=list)
    full_text: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_autofa_jsonl_row(self) -> dict[str, Any]:
        """Serialize into generic JSONL layout accepted by `autofa` local loaders."""
        return {
            "id": self.rollout_id,
            "task_id": self.task_id,
            "prompt": self.prompt,
            "response": self.final_response,
            "reward": self.reward,
            "is_correct": self.passed,
            "status": self.status,
            "turns": self.turns_count,
            "tool_calls": self.tool_calls_count,
            "tokens_total": self.tokens_total,
            "grader_reason": self.grader_reason,
            "steps": [asdict(s) for s in self.steps],
        }


def scan_text_for_secrets(text: str) -> list[str]:
    """Return labels of any high-confidence secret patterns found in `text`."""
    hits: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def scrub_text_secrets(text: str) -> tuple[str, int]:
    """Redact high-confidence credentials in `text`, returning `(scrubbed_text, redaction_count)`."""
    redactions = 0
    cleaned = text
    for label, pattern in SECRET_PATTERNS:
        tag = f"[REDACTED:{label.upper().replace(' ', '_')}]"
        cleaned, count = pattern.subn(tag, cleaned)
        redactions += count
    return cleaned, redactions


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


def _extract_commands(steps: list[TraceStep], final_text: str) -> list[str]:
    cmds: list[str] = []
    for st in steps:
        if st.tool_name:
            cmds.append(f"{st.tool_name} {st.tool_args}".strip())
        elif st.role == "assistant" and st.content:
            cmds.append(st.content)
    if not cmds and final_text:
        cmds.append(final_text)
    return cmds


def _parse_generic_record(rec: dict[str, Any], idx: int, source_format: str) -> NormalizedRollout:
    rid = str(
        rec.get("rollout_id")
        or rec.get("session_id")
        or rec.get("trace_id")
        or rec.get("id")
        or f"rollout_{idx:04d}"
    )
    tid = str(rec.get("task_id") or rec.get("case_id") or rec.get("problem_id") or rid)
    prompt = str(rec.get("prompt") or rec.get("user_prompt") or rec.get("instruction") or "")
    final_resp = str(rec.get("response") or rec.get("output") or rec.get("final_response") or "")
    grader_reason = str(rec.get("grader_reason") or rec.get("error") or rec.get("observed_failure") or "")

    # Outcome resolution matching AutoFA semantics (`reward >= 0.5` and status != failed)
    raw_reward = rec.get("reward", rec.get("score"))
    raw_passed = rec.get("passed", rec.get("is_correct", rec.get("ok")))
    if raw_reward is not None:
        try:
            reward = float(raw_reward)
        except (TypeError, ValueError):
            reward = 1.0 if raw_passed else 0.0
    else:
        reward = 1.0 if raw_passed else 0.0

    raw_status = str(rec.get("status") or "").lower()
    if raw_passed is not None:
        passed = bool(raw_passed) and raw_status != "failed"
    else:
        passed = reward >= 0.5 and raw_status != "failed"

    status = "succeeded" if passed else ("partial" if 0.0 < reward < 0.5 else "failed")

    steps: list[TraceStep] = []
    raw_events = rec.get("events") or rec.get("steps") or rec.get("messages") or rec.get("trajectory") or []
    tool_calls = 0
    turns = 0

    for s_idx, ev in enumerate(raw_events, start=1):
        if not isinstance(ev, dict):
            continue
        role = str(ev.get("role") or ev.get("kind") or ev.get("type") or "assistant").lower()
        content = str(ev.get("content") or ev.get("text") or ev.get("message") or "")
        tool_name = str(ev.get("tool_name") or ev.get("tool") or ev.get("name") or "")
        raw_args = ev.get("tool_args", ev.get("arguments", ev.get("input", "")))
        tool_args = json.dumps(raw_args, sort_keys=True) if isinstance(raw_args, (dict, list)) else str(raw_args or "")
        tool_out = str(ev.get("tool_output") or ev.get("observation") or ev.get("result") or "")
        err = str(ev.get("error") or "")

        if role == "user" and not prompt and content:
            prompt = content
        if tool_name or role in ("tool_call", "action"):
            tool_calls += 1
        if role in ("assistant", "model", "agent"):
            turns += 1
            if content:
                final_resp = content

        steps.append(
            TraceStep(
                step_idx=s_idx,
                role=role,
                content=content,
                tool_name=tool_name,
                tool_args=tool_args,
                tool_output=tool_out,
                error=err,
            )
        )

    # Also inspect inline `tool_calls` array if present
    if isinstance(rec.get("tool_calls"), list):
        for tc in rec["tool_calls"]:
            if isinstance(tc, dict):
                tool_calls += 1
                steps.append(
                    TraceStep(
                        step_idx=len(steps) + 1,
                        role="tool_call",
                        content="",
                        tool_name=str(tc.get("name") or tc.get("tool") or "unknown_tool"),
                        tool_args=json.dumps(tc.get("arguments", {}), sort_keys=True),
                        tool_output=str(tc.get("output") or ""),
                        error=str(tc.get("error") or ""),
                    )
                )

    turns = max(turns, 1 if (final_resp or steps) else 0)
    parts = [prompt, final_resp, grader_reason]
    for st in steps:
        parts.extend([st.content, st.tool_name, st.tool_args, st.tool_output, st.error])
    full_text = "\n".join(p for p in parts if p)
    context_chars = len(full_text)
    tokens_total = int(rec.get("tokens_total") or rec.get("total_tokens") or _estimate_tokens(full_text))

    return NormalizedRollout(
        rollout_id=rid,
        task_id=tid,
        source_format=source_format,
        passed=passed,
        reward=round(reward, 4),
        status=status,
        prompt=prompt,
        final_response=final_resp,
        grader_reason=grader_reason,
        steps=steps,
        tool_calls_count=tool_calls,
        turns_count=turns,
        tokens_total=tokens_total,
        context_chars=context_chars,
        commands=_extract_commands(steps, final_resp),
        full_text=full_text,
        metadata={
            "model": str(rec.get("model") or rec.get("model_id") or ""),
            "harness": str(rec.get("harness") or ""),
            "benchmark": str(rec.get("benchmark") or rec.get("domain") or ""),
        },
    )


def _load_harbor_directory(root: Path) -> list[NormalizedRollout]:
    """Read Harbor trial folders (`<trial>/verifier/grade.json` or `reward.txt` + trajectory logs)."""
    rollouts: list[NormalizedRollout] = []
    verifier_dirs = sorted(p for p in root.rglob("verifier") if p.is_dir())
    for idx, vdir in enumerate(verifier_dirs):
        trial_dir = vdir.parent
        task_id = trial_dir.name.split("__", 1)[0]
        reward = 0.0
        passed = False
        grader_reason = ""

        grade_json = vdir / "grade.json"
        reward_txt = vdir / "reward.txt"
        if grade_json.is_file():
            try:
                g = json.loads(grade_json.read_text(encoding="utf-8"))
                if "trusted_completion" in g:
                    reward = float(g["trusted_completion"])
                elif "reward" in g:
                    reward = float(g["reward"])
                elif "passed" in g:
                    reward = 1.0 if g["passed"] else 0.0
                passed = reward >= 0.5
                failed_list = g.get("failed") or g.get("errors") or []
                if failed_list:
                    grader_reason = "; ".join(str(x) for x in failed_list)
            except Exception:
                pass
        elif reward_txt.is_file():
            try:
                reward = float(reward_txt.read_text(encoding="utf-8").strip().splitlines()[0])
                passed = reward >= 0.5
            except Exception:
                pass

        # Collect any trajectory / agent log inside trial_dir
        events: list[dict[str, Any]] = []
        prompt = ""
        final_resp = ""
        for cand in ("trajectory.json", "agent.jsonl", "transcript.jsonl", "events.jsonl", "output.txt"):
            p = trial_dir / cand
            if not p.is_file():
                continue
            raw = p.read_text(encoding="utf-8", errors="replace")
            if cand.endswith(".jsonl"):
                for line in raw.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        events.append({"role": "assistant", "content": line})
            elif cand.endswith(".json"):
                try:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        events.extend(x for x in data if isinstance(x, dict))
                    elif isinstance(data, dict):
                        prompt = str(data.get("prompt") or data.get("instruction") or "")
                        final_resp = str(data.get("response") or data.get("output") or "")
                        events.extend(data.get("steps") or data.get("events") or data.get("messages") or [])
                except Exception:
                    final_resp = raw
            else:
                final_resp = raw

        rollouts.append(
            _parse_generic_record(
                {
                    "rollout_id": trial_dir.name or f"harbor_{idx:04d}",
                    "task_id": task_id,
                    "prompt": prompt or f"Harbor task {task_id}",
                    "response": final_resp,
                    "reward": reward,
                    "passed": passed,
                    "grader_reason": grader_reason,
                    "events": events,
                    "harness": "harbor",
                },
                idx,
                source_format="harbor",
            )
        )
    return rollouts


def detect_input_format(input_path: Path) -> str:
    """Detect trace format across Harbor, NeMo Gym, nemo-relay/1, Verifiers, or generic JSONL."""
    if input_path.is_dir():
        if any(input_path.rglob("verifier")):
            return "harbor"
        if (input_path / "run_config.yml").is_file() or (input_path / "results.yml").is_file():
            return "nemo-gym"
        jsonl_files = sorted(input_path.rglob("*.jsonl"))
        if jsonl_files:
            return detect_input_format(jsonl_files[0])
        json_files = [p for p in sorted(input_path.rglob("*.json")) if p.name != "request.json"]
        if json_files:
            return "generic-json"
        return "empty"

    if input_path.is_file() and input_path.suffix in (".jsonl", ".json"):
        head = input_path.read_text(encoding="utf-8", errors="replace")[:4096]
        if "nemo-relay" in head or '"session_id"' in head:
            return "nemo-relay/1"
        if '"verifier"' in head or '"verifiers"' in head:
            return "verifiers"
        return "generic-jsonl" if input_path.suffix == ".jsonl" else "generic-json"
    return "unknown"


def load_and_normalize_traces(
    input_path: Path,
    *,
    scrub_secrets: bool = False,
) -> dict[str, Any]:
    """Load any supported trace folder/file into normalized rollouts + provenance digest.

    If `scrub_secrets=False` and live secrets are found, reports them in `secret_findings`
    so callers can halt before invoking any external LLM judge.
    """
    fmt = detect_input_format(input_path)
    rollouts: list[NormalizedRollout] = []

    if fmt == "harbor" and input_path.is_dir():
        rollouts = _load_harbor_directory(input_path)
    else:
        files: list[Path] = []
        if input_path.is_file():
            files = [input_path]
        elif input_path.is_dir():
            files = sorted(
                p
                for p in input_path.rglob("*")
                if p.is_file()
                and p.suffix in (".jsonl", ".json")
                and p.name not in ("request.json", "setup_request.json", "eval_metadata.json")
            )

        idx = 0
        for fpath in files:
            raw = fpath.read_text(encoding="utf-8", errors="replace").strip()
            if not raw:
                continue
            if fpath.suffix == ".jsonl":
                for line in raw.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict):
                        rollouts.append(_parse_generic_record(rec, idx, fmt))
                        idx += 1
            else:
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, list):
                    for rec in obj:
                        if isinstance(rec, dict):
                            rollouts.append(_parse_generic_record(rec, idx, fmt))
                            idx += 1
                elif isinstance(obj, dict):
                    items = obj.get("rollouts") or obj.get("traces") or obj.get("cases") or [obj]
                    if isinstance(items, list):
                        for rec in items:
                            if isinstance(rec, dict):
                                rollouts.append(_parse_generic_record(rec, idx, fmt))
                                idx += 1

    # Secret scan / optional redaction across all rollout text BEFORE any downstream LLM call.
    secret_findings: list[dict[str, Any]] = []
    redactions_total = 0
    for r in rollouts:
        hits = scan_text_for_secrets(r.full_text)
        if hits:
            secret_findings.append({"rollout_id": r.rollout_id, "secret_types": hits})
            if scrub_secrets:
                r.prompt, c1 = scrub_text_secrets(r.prompt)
                r.final_response, c2 = scrub_text_secrets(r.final_response)
                r.grader_reason, c3 = scrub_text_secrets(r.grader_reason)
                r.full_text, c4 = scrub_text_secrets(r.full_text)
                redactions_total += c1 + c2 + c3 + c4
                for st in r.steps:
                    st.content, ca = scrub_text_secrets(st.content)
                    st.tool_args, cb = scrub_text_secrets(st.tool_args)
                    st.tool_output, cc = scrub_text_secrets(st.tool_output)
                    redactions_total += ca + cb + cc
                r.commands = _extract_commands(r.steps, r.final_response)

    # Deterministic content hash over normalized rollout IDs + prompts + outcomes
    h = hashlib.sha256()
    for r in rollouts:
        h.update(f"{r.rollout_id}|{r.task_id}|{r.reward}|{r.passed}|{len(r.full_text)}\n".encode("utf-8"))

    # Check if upstream AutoFA's native local_import recognizes this path directly
    upstream_reader: str | None = None
    try:
        from autofa.data.local_import import detect_reader  # type: ignore[import-not-found]

        upstream_reader = detect_reader(input_path)
    except Exception:
        upstream_reader = None

    return {
        "source_format": fmt,
        "upstream_reader": upstream_reader,
        "source_sha256": h.hexdigest(),
        "rollouts": rollouts,
        "secret_findings": secret_findings,
        "secrets_scrubbed": bool(scrub_secrets and redactions_total > 0),
        "secret_redactions": redactions_total,
    }


def write_autofa_compatible_jsonl(rollouts: list[NormalizedRollout], out_file: Path) -> Path:
    """Write normalized rollouts as clean JSONL ready for `autofa` CLI commands."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8") as fh:
        for r in rollouts:
            fh.write(json.dumps(r.to_autofa_jsonl_row(), ensure_ascii=False) + "\n")
    return out_file

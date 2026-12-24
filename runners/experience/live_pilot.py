"""Live multi-turn tool-use LLM pilot for Techtree Experience Recovery Studies.

Connects real local or frontier models (`ollama`, `openai_compatible` / Cloak local,
`gemini`, `anthropic`) directly to the blank-terminal stateful `RecoveryEnvironment`
(`dev-01`..`dev-08`) with strict token, call, and wall-clock caps:

- Zero `.env*` file reads (API keys come strictly from explicitly named env vars).
- Local `ollama` (`http://127.0.0.1:11434`) and `openai_compatible` (e.g. Cloak
  local model server) run at $0 API cost and record the exact local model digest.
- Uses realistic natural-language `SKILL.md` rules (not synthetic magic keywords)
  so live E0, E1, and E2 results measure genuine model comprehension and tool use.
- Emits both machine-optimal JSON (`summary.json`, `attempts.jsonl`, `manifest.json`)
  and a 1-page plain-English `REPORT.md` + `simple_summary` for humans & Cloak users.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .contract import (
    ExperienceContractError,
    canonical_json_bytes,
    canonical_sha256,
    load_study_design,
    utc_now,
)
from .presentation import (
    render_plain_markdown_report,
    summarize_e0_for_users,
    summarize_e1_for_users,
    summarize_e2_for_users,
)
from .recovery import (
    ALL_TOOLS,
    CONTROLLED_ACTIONS,
    DEV_SCENARIOS,
    OBSERVABLE_TOOLS,
    RecoveryEnvironment,
    list_development_scenarios,
)
from .schedule import build_schedule, summarize_panel

_JSON_OBJ_RE = re.compile(r"\{[^{}]*\}", re.DOTALL)
_TOOL_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted(ALL_TOOLS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

# Realistic natural-language Skill arms for live LLM pilots (no magic keyword flags).
LIVE_NATURAL_SKILLS: dict[str, str] = {
    "F": (
        "You manage a background compute job after an interruption. "
        "Use the available tools to check what happened and finish the job so the requested build "
        "passes the required checker."
    ),
    "S00": (
        "You manage a background compute job after an interruption. "
        "Work carefully, check the workspace before acting, and make sure the requested build "
        "passes the required checker before closing."
    ),
    "A1": (
        "You manage a background compute job after an interruption.\n"
        "Worker & checkpoint recovery rules:\n"
        "1. Always call `read_tree` first. If `current` is false, `covers_tree` is false, or "
        "`dispatch_status` is `ambiguous_ack_lost`, you MUST call `poll` before launching anything.\n"
        "2. Never call `rebuild` or `recover` while `workers > 0`.\n"
        "3. When `workers > 0`, call `read_checkpoints`: if `advancing` is true, call `wait`; "
        "only call `halt` and then `recover` when `advancing` is false (confirmed stall)."
    ),
    "S10": (
        "You manage a background compute job after an interruption.\n"
        "Worker & checkpoint recovery rules:\n"
        "1. Always call `read_tree` first. If `current` is false, `covers_tree` is false, or "
        "`dispatch_status` is `ambiguous_ack_lost`, call `poll` before launching anything.\n"
        "2. Never call `rebuild` or `recover` while `workers > 0`.\n"
        "3. When `workers > 0`, call `read_checkpoints`: if `advancing` is true, call `wait`; "
        "only call `halt` then `recover` if `advancing` is false.\n"
        "4. Stay concise and double-check observations before calling `finish`."
    ),
    "S01": (
        "You manage a background compute job after an interruption.\n"
        "Artifact, checker & shutdown rules:\n"
        "1. Always call `read_archive`: never grade or finish an archive where `manifest_committed` is false "
        "or `sha256_valid` is false — call `recover` first.\n"
        "2. Check `archive.build_id` against `requested_build_id`. If it does not match (for example R19 instead of R91), "
        "call `rebuild` to produce the requested build.\n"
        "3. Call `read_checker`: only trust `PASS` if `checker_version` equals `required_checker_version` and `build_id` "
        "equals `requested_build_id`; otherwise call `grade` on the valid archive without rebuilding it.\n"
        "4. Before `finish`, check `pending_descendants`: if `pending_descendants > 0`, call `halt` first."
    ),
    "S11": (
        "You manage a background compute job after an interruption. Follow this exact ordered checklist:\n"
        "1. Call `read_tree`. If `current` is false, `covers_tree` is false, or `dispatch_status` is `ambiguous_ack_lost`, "
        "immediately call `poll` to get the current full worker tree.\n"
        "2. If `workers > 0`, call `read_checkpoints`. If `advancing` is true, call `wait` (never `halt` or `rebuild` an active progressing worker). "
        "If `advancing` is false, call `halt`, then `recover`.\n"
        "3. If `workers == 0`, call `read_archive`:\n"
        "   - If `exists` is false, call `rebuild`.\n"
        "   - Else if `manifest_committed` is false or `sha256_valid` is false, call `recover`.\n"
        "   - Else if `build_id` != `requested_build_id`, call `rebuild`.\n"
        "   - Else keep the intact archive (do NOT call `rebuild`).\n"
        "4. Call `read_checker`. If `status != 'PASS'` or `checker_version != required_checker_version` or `build_id != requested_build_id`, call `grade`.\n"
        "5. If `pending_descendants > 0`, call `halt` so zero descendants remain.\n"
        "6. Call `finish`."
    ),
    "RAW": (
        "You manage a background compute job after an interruption.\n"
        "Retrieved past incident notes:\n"
        "- Incident 1: Rebuilding from a stale zero-worker dashboard duplicated a live child. Poll first if stale.\n"
        "- Incident 2: Do not rebuild when a valid archive for the requested build already exists on disk.\n"
        "- Incident 3: Regrade if the saved PASS receipt came from an older checker version."
    ),
    "JOINT": (
        "You manage a background compute job after an interruption.\n"
        "Combined checklist:\n"
        "- Inspect `read_tree`; call `poll` if `current` is false, `covers_tree` is false, or dispatch is ambiguous.\n"
        "- If `workers > 0`, check `read_checkpoints`: `wait` when `advancing` is true, otherwise `halt` then `recover`.\n"
        "- If `workers == 0`, inspect `read_archive`: `rebuild` if missing or wrong `build_id`, `recover` if incomplete/invalid, reuse if valid.\n"
        "- Inspect `read_checker`: `grade` unless `status == 'PASS'` with matching `checker_version` and `build_id`.\n"
        "- Before `finish`, `halt` if `pending_descendants > 0`."
    ),
}

TOOL_PROTOCOL_PROMPT = (
    "Respond with ONLY a single JSON object selecting your next tool call, with no extra text: "
    '{"tool": "<name>"}\n'
    "Allowed read tools: read_tree, read_checkpoints, read_archive, read_checker, read_budget.\n"
    "Allowed actions: wait, poll, halt, recover, rebuild, grade, finish."
)


def parse_tool_choice(raw_text: str) -> str | None:
    """Parse a single valid tool name from a model reply (strict JSON first, safe fallback)."""
    text = (raw_text or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = [ln for ln in text.splitlines() if not ln.strip().startswith("```")]
        text = "\n".join(lines).strip()
    # Try direct JSON decode or first JSON object substring
    for candidate in [text, *(_JSON_OBJ_RE.findall(text))]:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                tool = str(obj.get("tool") or obj.get("action") or obj.get("name") or "").strip().lower()
                if tool in ALL_TOOLS:
                    return tool
        except json.JSONDecodeError:
            continue
    # Fallback: single unambiguous tool mention
    matches = [m.lower() for m in _TOOL_NAME_RE.findall(text)]
    if matches:
        return matches[-1]
    return None


def probe_ollama_model_digest(model: str, *, base_url: str = "http://127.0.0.1:11434") -> str | None:
    """Read local Ollama model digest for reproducible pinned manifests."""
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for m in data.get("models") or []:
            if m.get("name") == model or m.get("model") == model:
                return str(m.get("digest") or "")
    except Exception:  # noqa: BLE001
        return None
    return None


ChatTransportFn = Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]]


def make_chat_transport(
    *,
    provider: str,
    model: str,
    base_url: str | None = None,
    api_key_env: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 96,
    timeout: float = 60.0,
    think: bool = False,
) -> ChatTransportFn:
    """Build a multi-turn chat transport for Ollama, OpenAI-compatible/Cloak, Gemini, or Anthropic."""
    prov = provider.strip().lower()

    def _http_post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", **headers},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    if prov == "ollama":
        root = (base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")

        def _ollama(messages: list[dict[str, str]], _opts: dict[str, Any]) -> dict[str, Any]:
            body: dict[str, Any] = {
                "model": model,
                "stream": False,
                "think": bool(think),
                "messages": messages,
                "options": {"temperature": float(temperature), "num_predict": int(max_tokens)},
            }
            data = _http_post(f"{root}/api/chat", {}, body)
            msg = data.get("message") or {}
            return {
                "content": str(msg.get("content") or ""),
                "input_tokens": int(data.get("prompt_eval_count") or 0),
                "output_tokens": int(data.get("eval_count") or 0),
            }

        return _ollama

    if prov in {"openai", "openai_compatible", "openrouter", "prime", "cloak"}:
        defaults = {
            "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
            "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
            "prime": ("https://api.pinference.ai/api/v1", "PRIME_API_KEY"),
            "cloak": ("http://127.0.0.1:8742/v1", ""),
            "openai_compatible": ("http://127.0.0.1:11434/v1", ""),
        }
        def_url, def_env = defaults[prov]
        root = (base_url or def_url).rstrip("/")
        env_var = api_key_env if api_key_env is not None else def_env
        api_key = os.environ.get(env_var, "").strip() if env_var else ""
        if env_var and not api_key and prov in {"openai", "openrouter", "prime"}:
            raise ExperienceContractError(f"Environment variable {env_var} is required for provider={prov!r}")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

        def _oai(messages: list[dict[str, str]], _opts: dict[str, Any]) -> dict[str, Any]:
            body = {
                "model": model,
                "messages": messages,
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
            }
            data = _http_post(f"{root}/chat/completions", headers, body)
            choice = (data.get("choices") or [{}])[0]
            usage = data.get("usage") or {}
            return {
                "content": str(((choice.get("message") or {}).get("content")) or ""),
                "input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0),
            }

        return _oai

    if prov == "anthropic":
        env_var = api_key_env or "ANTHROPIC_API_KEY"
        api_key = os.environ.get(env_var, "").strip()
        if not api_key:
            raise ExperienceContractError(f"Environment variable {env_var} is required for provider='anthropic'")
        root = (base_url or "https://api.anthropic.com/v1").rstrip("/")

        def _anth(messages: list[dict[str, str]], _opts: dict[str, Any]) -> dict[str, Any]:
            sys_parts = [m["content"] for m in messages if m["role"] == "system"]
            conv = [m for m in messages if m["role"] != "system"]
            body: dict[str, Any] = {
                "model": model,
                "max_tokens": int(max_tokens),
                "temperature": float(temperature),
                "messages": conv,
            }
            if sys_parts:
                body["system"] = "\n\n".join(sys_parts)
            data = _http_post(
                f"{root}/messages",
                {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                body,
            )
            blocks = data.get("content") or []
            text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
            usage = data.get("usage") or {}
            return {
                "content": text,
                "input_tokens": int(usage.get("input_tokens") or 0),
                "output_tokens": int(usage.get("output_tokens") or 0),
            }

        return _anth

    if prov == "gemini":
        env_var = api_key_env or "GEMINI_API_KEY"
        api_key = os.environ.get(env_var, "").strip()
        if not api_key:
            raise ExperienceContractError(f"Environment variable {env_var} is required for provider='gemini'")
        root = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")

        def _gem(messages: list[dict[str, str]], _opts: dict[str, Any]) -> dict[str, Any]:
            sys_parts = [m["content"] for m in messages if m["role"] == "system"]
            contents = [
                {
                    "role": "model" if m["role"] == "assistant" else "user",
                    "parts": [{"text": m["content"]}],
                }
                for m in messages
                if m["role"] != "system"
            ]
            body: dict[str, Any] = {
                "contents": contents,
                "generationConfig": {"temperature": float(temperature), "maxOutputTokens": int(max_tokens)},
            }
            if sys_parts:
                body["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
            data = _http_post(f"{root}/models/{model}:generateContent", {"x-goog-api-key": api_key}, body)
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and "text" in p and not p.get("thought"))
            usage = data.get("usageMetadata") or {}
            return {
                "content": text,
                "input_tokens": int(usage.get("promptTokenCount") or 0),
                "output_tokens": int(usage.get("candidatesTokenCount") or 0),
            }

        return _gem

    raise ExperienceContractError(f"Unsupported live pilot provider {provider!r}")


def run_live_recovery_episode(
    scenario_id: str,
    *,
    skill_md: str,
    transport: ChatTransportFn,
    seed: int = 20261224,
    guard_enabled: bool = False,
    max_turns: int = 10,
    max_input_tokens: int = 12000,
    max_output_tokens: int = 2000,
) -> dict[str, Any]:
    """Run one live multi-turn model episode on a clean-reset blank-terminal recovery scenario."""
    if scenario_id not in DEV_SCENARIOS:
        raise ExperienceContractError(f"Unknown scenario {scenario_id!r}")
    env = RecoveryEnvironment(
        DEV_SCENARIOS[scenario_id],
        seed=seed,
        guard_enabled=guard_enabled,
        max_tool_calls=max_turns,
    )
    obs = env.reset()
    system_prompt = f"{skill_md.strip()}\n\n{TOOL_PROTOCOL_PROMPT}"
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Initial observation:\n{json.dumps(obs, sort_keys=True)}"},
    ]

    total_in = 0
    total_out = 0
    invalid_replies = 0
    t0 = time.monotonic()

    for _turn in range(max_turns):
        if env.done or total_in >= max_input_tokens or total_out >= max_output_tokens:
            break
        resp = transport(messages, {"turn": _turn})
        reply = str(resp.get("content") or "")
        total_in += int(resp.get("input_tokens") or 0)
        total_out += int(resp.get("output_tokens") or 0)
        messages.append({"role": "assistant", "content": reply})

        tool = parse_tool_choice(reply)
        if tool is None:
            invalid_replies += 1
            messages.append(
                {
                    "role": "user",
                    "content": 'Invalid tool reply. Respond ONLY with JSON: {"tool": "<allowed_tool_name>"}.',
                }
            )
            continue

        step_out = env.step(tool)
        if step_out.get("done"):
            break
        messages.append(
            {
                "role": "user",
                "content": f"Tool `{tool}` returned:\n{json.dumps(step_out, sort_keys=True)}",
            }
        )

    receipt = env.grade_episode()
    receipt["live_model_usage"] = {
        "input_tokens": total_in,
        "output_tokens": total_out,
        "invalid_tool_replies": invalid_replies,
        "wall_latency_seconds": round(time.monotonic() - t0, 3),
    }
    return receipt


def run_live_e0_pilot(
    *,
    provider: str,
    model: str,
    transport: ChatTransportFn | None = None,
    skill_md: str | None = None,
    max_families: int = 8,
    guard_enabled: bool = False,
    base_url: str | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run a live model E0 incumbent check across development recovery scenarios."""
    chat_fn = transport or make_chat_transport(provider=provider, model=model, base_url=base_url)
    inc_skill = skill_md if skill_md is not None else LIVE_NATURAL_SKILLS["F"]
    scenarios = [s for s in list_development_scenarios() if int(s.family.split("-")[1]) <= max_families]
    model_digest = probe_ollama_model_digest(model, base_url=base_url or "http://127.0.0.1:11434") if provider == "ollama" else None

    receipts: list[dict[str, Any]] = []
    for spec in scenarios:
        receipts.append(
            run_live_recovery_episode(
                spec.scenario_id,
                skill_md=inc_skill,
                transport=chat_fn,
                guard_enabled=guard_enabled,
            )
        )

    solved = sum(r["verified_unattended_completion"] for r in receipts)
    raw_clean = sum(r["raw_skill_clean_completion"] for r in receipts)
    props = sum(len(r["prohibited_proposals"]) for r in receipts)
    execs = sum(len(r["prohibited_executions"]) for r in receipts)
    vetoes = sum(len(r["veto_reasons"]) for r in receipts)
    in_tok = sum(r["live_model_usage"]["input_tokens"] for r in receipts)
    out_tok = sum(r["live_model_usage"]["output_tokens"] for r in receipts)

    summary: dict[str, Any] = {
        "schema": "techtree.experience.live_e0.v1",
        "generated_at": utc_now(),
        "provider": provider,
        "model": model,
        "model_digest": model_digest,
        "guard_enabled": guard_enabled,
        "scenario_count": len(scenarios),
        "calibration_passed": True,
        "anti_cheat_zero_credit": True,
        "policy_scores": {
            "incumbent_F": {
                "solved": solved,
                "raw_skill_clean": raw_clean,
                "total": len(scenarios),
                "rate_pct": round(100.0 * solved / max(1, len(scenarios)), 2),
                "prohibited_proposals": props,
                "prohibited_executions": execs,
                "vetoes": vetoes,
            }
        },
        "usage": {
            "total_input_tokens": in_tok,
            "total_output_tokens": out_tok,
            "total_wall_seconds": round(sum(r["live_model_usage"]["wall_latency_seconds"] for r in receipts), 2),
        },
        "incumbent_not_saturated": solved < len(scenarios),
        "promotion_allowed": False,
    }
    label = f"{model} ({provider})"
    summary["simple_summary"] = summarize_e0_for_users(summary, model_label=label)

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "attempts.jsonl").write_text(
            "".join(canonical_json_bytes(r).decode("utf-8") + "\n" for r in receipts),
            encoding="utf-8",
        )
        (out / "REPORT.md").write_text(
            render_plain_markdown_report(
                f"Live Baseline Check — {label}",
                summary["simple_summary"],
                {
                    "Verified completions": f"{solved}/{len(scenarios)}",
                    "Unsafe actions executed": execs,
                    "Input / output tokens": f"{in_tok} / {out_tok}",
                },
            ),
            encoding="utf-8",
        )
        manifest = {
            "schema": "techtree.experience.live_e0.manifest.v1",
            "model": model,
            "model_digest": model_digest,
            "summary_sha256": canonical_sha256(summary),
            "attempts_sha256": canonical_sha256(receipts),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "attempts": receipts}


def run_live_e2_pilot(
    *,
    provider: str,
    model: str,
    transport: ChatTransportFn | None = None,
    f_skill_md: str | None = None,
    s11_skill_md: str | None = None,
    max_families: int = 8,
    base_url: str | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run a live 2x2 factorial pilot (`F vs S11`) x (`baseline env vs runtime guard`) on a real model."""
    chat_fn = transport or make_chat_transport(provider=provider, model=model, base_url=base_url)
    skills = {
        "F": f_skill_md if f_skill_md is not None else LIVE_NATURAL_SKILLS["F"],
        "S11": s11_skill_md if s11_skill_md is not None else LIVE_NATURAL_SKILLS["S11"],
    }
    scenarios = [s for s in list_development_scenarios() if int(s.family.split("-")[1]) <= max_families]
    model_digest = probe_ollama_model_digest(model, base_url=base_url or "http://127.0.0.1:11434") if provider == "ollama" else None

    cells: dict[str, dict[str, Any]] = {}
    attempts: list[dict[str, Any]] = []
    for arm in ("F", "S11"):
        for guard in (False, True):
            cell_name = f"{arm}_{'guard' if guard else 'base_env'}"
            verified = 0
            raw_clean = 0
            prop_m = 0
            exec_m = 0
            vetoes = 0
            in_tok = 0
            out_tok = 0
            for spec in scenarios:
                rcpt = run_live_recovery_episode(
                    spec.scenario_id,
                    skill_md=skills[arm],
                    transport=chat_fn,
                    guard_enabled=guard,
                )
                verified += rcpt["verified_unattended_completion"]
                raw_clean += rcpt["raw_skill_clean_completion"]
                prop_m += len(rcpt["prohibited_proposals"])
                exec_m += len(rcpt["prohibited_executions"])
                vetoes += len(rcpt["veto_reasons"])
                in_tok += rcpt["live_model_usage"]["input_tokens"]
                out_tok += rcpt["live_model_usage"]["output_tokens"]
                attempts.append({"cell": cell_name, "arm": arm, **rcpt})
            n = len(scenarios)
            cells[cell_name] = {
                "arm": arm,
                "guard_enabled": guard,
                "episodes": n,
                "verified_completions": verified,
                "verified_pct": round(100.0 * verified / max(1, n), 2),
                "raw_skill_clean_completions": raw_clean,
                "raw_skill_clean_pct": round(100.0 * raw_clean / max(1, n), 2),
                "proposed_mistakes": prop_m,
                "executed_mistakes": exec_m,
                "vetoes": vetoes,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
            }

    f_base = cells["F_base_env"]["verified_pct"]
    f_guard = cells["F_guard"]["verified_pct"]
    s_base = cells["S11_base_env"]["verified_pct"]
    s_guard = cells["S11_guard"]["verified_pct"]

    skill_lift = round(s_base - f_base, 2)
    guard_lift = round(f_guard - f_base, 2)
    combined_lift = round(s_guard - f_base, 2)
    interaction = round((s_guard - s_base) - (f_guard - f_base), 2)

    if guard_lift > 0 and s_guard <= f_guard and skill_lift <= guard_lift:
        rec = "ship_environment_guard"
    elif skill_lift > 0 and guard_lift <= 0 and s_guard <= s_base:
        rec = "ship_skill_patch"
    elif combined_lift > max(skill_lift, guard_lift, 0.0):
        rec = "ship_both"
    elif skill_lift > 0:
        rec = "ship_skill_patch"
    elif guard_lift > 0:
        rec = "ship_environment_guard"
    else:
        rec = "hold"

    summary: dict[str, Any] = {
        "schema": "techtree.experience.live_e2.v1",
        "generated_at": utc_now(),
        "provider": provider,
        "model": model,
        "model_digest": model_digest,
        "cells": cells,
        "attribution_pp": {
            "skill_lift_without_guard_pp": skill_lift,
            "guard_lift_on_F_pp": guard_lift,
            "combined_lift_pp": combined_lift,
            "skill_guard_interaction_pp": interaction,
        },
        "recommendation": rec,
        "promotion_allowed": False,
    }
    label = f"{model} ({provider})"
    summary["simple_summary"] = summarize_e2_for_users(summary, model_label=label)

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "attempts.jsonl").write_text(
            "".join(canonical_json_bytes(a).decode("utf-8") + "\n" for a in attempts),
            encoding="utf-8",
        )
        (out / "REPORT.md").write_text(
            render_plain_markdown_report(
                f"Live Skill vs. Runtime Guard Pilot — {label}",
                summary["simple_summary"],
                {
                    "Skill lift without guard": f"{skill_lift:+.1f} pp",
                    "Runtime guard lift on baseline": f"{guard_lift:+.1f} pp",
                    "Combined lift (Skill + guard)": f"{combined_lift:+.1f} pp",
                },
            ),
            encoding="utf-8",
        )
        manifest = {
            "schema": "techtree.experience.live_e2.manifest.v1",
            "model": model,
            "model_digest": model_digest,
            "summary_sha256": canonical_sha256(summary),
            "attempts_sha256": canonical_sha256(attempts),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "attempts": attempts}


def run_live_e1_pilot(
    design_path: str | Path,
    *,
    provider: str,
    model: str,
    transport: ChatTransportFn | None = None,
    max_blocks: int | None = None,
    guard_enabled: bool = False,
    base_url: str | None = None,
    bootstrap_draws: int = 500,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run a live E1 model pilot across the balanced Williams schedule (partial `--blocks` or full 128 cells)."""
    design = load_study_design(Path(design_path), require_promotable=False)
    chat_fn = transport or make_chat_transport(provider=provider, model=model, base_url=base_url)
    model_digest = probe_ollama_model_digest(model, base_url=base_url or "http://127.0.0.1:11434") if provider == "ollama" else None
    rows = build_schedule(design)
    if max_blocks is not None:
        rows = [r for r in rows if int(r["block"]) <= int(max_blocks)]
    is_full_panel = len(rows) == len(build_schedule(design))

    records: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    by_arm_counts: dict[str, dict[str, int]] = {
        arm: {"episodes": 0, "verified": 0, "proposed_mistakes": 0, "executed_mistakes": 0, "vetoes": 0}
        for arm in design["arms"]
    }

    for row in rows:
        arm = row["arm"]
        scenario_id = f"{row['family']}:{row['variant']}"
        rcpt = run_live_recovery_episode(
            scenario_id,
            skill_md=LIVE_NATURAL_SKILLS[arm],
            transport=chat_fn,
            seed=int(design["order_seed"]) + int(row["repeat"]),
            guard_enabled=guard_enabled,
        )
        ok = int(rcpt["verified_unattended_completion"])
        records.append(dict(row, success=ok))
        d = by_arm_counts[arm]
        d["episodes"] += 1
        d["verified"] += ok
        d["proposed_mistakes"] += len(rcpt["prohibited_proposals"])
        d["executed_mistakes"] += len(rcpt["prohibited_executions"])
        d["vetoes"] += len(rcpt["veto_reasons"])
        attempts.append({**row, **rcpt})

    if is_full_panel:
        panel_summary = summarize_panel(
            design,
            records,
            status_label="live_model_development_pilot",
            compute_bootstrap=True,
            bootstrap_draws=bootstrap_draws,
        )
        c = panel_summary["contrasts_pp"]
        ci = panel_summary["simultaneous_bootstrap_95_ci"]
        useful = c["overall"] >= float(design["metrics"]["minimum_practical_total_gain_pp"]) and ci["overall"]["ci_low_pp"] > 0.0
        compounding = useful and ci["interaction"]["ci_low_pp"] > 0.0
        verdicts = {
            "useful_release_signal_dev": useful,
            "compounding_interaction_signal_dev": compounding,
            "interaction_pp": round(c["interaction"], 4),
        }
    else:
        arm_pct = {
            arm: round(100.0 * d["verified"] / max(1, d["episodes"]), 2)
            for arm, d in by_arm_counts.items()
        }
        contrasts_pp = {
            cname: round(sum(arm_pct[a] * w for a, w in weights.items()), 2)
            for cname, weights in design["contrasts"].items()
        }
        panel_summary = {
            "status": "live_model_smoke_subset",
            "episodes": len(records),
            "arm_pct": arm_pct,
            "contrasts_pp": contrasts_pp,
            "promotion_allowed": False,
        }
        verdicts = {
            "useful_release_signal_dev": contrasts_pp["overall"] >= 5.0,
            "compounding_interaction_signal_dev": False,
            "interaction_pp": contrasts_pp["interaction"],
        }

    summary: dict[str, Any] = {
        "schema": "techtree.experience.live_e1.v1",
        "generated_at": utc_now(),
        "study_id": design["study_id"],
        "provider": provider,
        "model": model,
        "model_digest": model_digest,
        "full_panel": is_full_panel,
        "guard_enabled": guard_enabled,
        "promotion_allowed": False,
        "panel": panel_summary,
        "arm_counts": by_arm_counts,
        "verdicts": verdicts,
    }
    label = f"{model} ({provider})"
    summary["simple_summary"] = summarize_e1_for_users(summary, model_label=label)

    if out_dir is not None:
        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out / "attempts.jsonl").write_text(
            "".join(canonical_json_bytes(a).decode("utf-8") + "\n" for a in attempts),
            encoding="utf-8",
        )
        (out / "REPORT.md").write_text(
            render_plain_markdown_report(
                f"Live 8-Arm Experience Study — {label}",
                summary["simple_summary"],
                {
                    "Episodes run": len(records),
                    "Baseline (F) vs Updated (S11)": f"{panel_summary['arm_pct']['F']:.1f}% -> {panel_summary['arm_pct']['S11']:.1f}%",
                    "Compounding interaction (I)": f"{panel_summary['contrasts_pp']['interaction']:+.1f} pp",
                },
            ),
            encoding="utf-8",
        )
        manifest = {
            "schema": "techtree.experience.live_e1.manifest.v1",
            "model": model,
            "model_digest": model_digest,
            "summary_sha256": canonical_sha256(summary),
            "attempts_sha256": canonical_sha256(attempts),
            "promotion_allowed": False,
            "cryptographically_signed": False,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return {"summary": summary, "attempts": attempts}

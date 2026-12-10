#!/usr/bin/env python3
"""Unified target-profile batch evaluator for Skill Uplift (`Baseline`, `Selection`, `FinalTest`, and working eval).

Supports two isolated target execution backends under one immutable `target_profile` contract:
1. `transformers` (`colab_transformers`): spins up ONE ephemeral personal Colab GPU runtime
   (`T4`/`L4`/`A100`), arms the independent watchdog timer, evaluates all `(arm, case, repeat)`
   entries against the pinned `(hf_model, revision, precision, thinking_mode, temperature, top_p,
   max_new_tokens)` profile, and guarantees `colab stop` in `finally:`.
2. `frontier_api`: evaluates directly against the declared frontier provider API
   (`anthropic`, `gemini`, `openai`, `openrouter`, `prime`) using ONLY the explicitly
   allowlisted API key environment variable — zero Colab VM required.

Also exports `call_frontier_api` / `measure_frontier_api` for reuse inside `skills_loop.py`
when working search targets a live frontier API model.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from continuous_time import session_clock
from session import ColabError, _is_transient, _is_unavailable, run_colab

_RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}

_DEFAULT_BASE_URLS = {
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "prime": "https://api.pinference.ai/api/v1",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _http_post_json(
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    *,
    timeout: float = 120.0,
    max_retries: int = 4,
) -> dict[str, Any]:
    encoded = json.dumps(body).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "Techtree-TargetEval/1.0", **headers}
    delay = 2.0
    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, data=encoded, headers=req_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:  # noqa: BLE001
                pass
            last_err = RuntimeError(f"HTTP {exc.code} from {url}: {detail}")
            if exc.code in _RETRYABLE_HTTP and attempt < max_retries:
                time.sleep(delay)
                delay = min(delay * 2.0, 20.0)
                continue
            raise last_err from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = RuntimeError(f"Network error calling {url}: {exc}")
            if attempt < max_retries:
                time.sleep(delay)
                delay = min(delay * 2.0, 20.0)
                continue
            raise last_err from None
    raise last_err or RuntimeError(f"Request to {url} failed")


def call_frontier_api(
    *,
    provider: str,
    model: str,
    api_key: str,
    system_prompt: str | None,
    user_prompt: str,
    temperature: float | None = 0.0,
    top_p: float = 0.95,
    max_tokens: int = 512,
    effort: str | None = None,
    base_url: str | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Call a frontier provider API (Anthropic, Gemini, OpenAI-compatible) and return reply + token usage."""
    prov = (provider or "").strip().lower()
    if not api_key:
        raise ValueError(f"Missing API key for frontier provider {prov!r}")
    root = (base_url or _DEFAULT_BASE_URLS.get(prov) or "").rstrip("/")
    if not root:
        raise ValueError(f"Unsupported frontier provider {prov!r}")

    if prov == "anthropic":
        no_temp_model = any(tok in model.lower() for tok in ("opus-5", "sonnet-5", "haiku-5", "fable-5"))
        eff_max_tokens = int(max_tokens)
        # Adaptive thinking shares max_tokens on Opus 5 / Fable 5; reserve headroom so text never truncates empty
        if no_temp_model and effort in ("medium", "high"):
            floor = 4096 if effort == "high" else 2048
            eff_max_tokens = max(eff_max_tokens, floor)
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": eff_max_tokens,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if not no_temp_model and temperature is not None:
            body["temperature"] = float(temperature)
        if effort:
            body["output_config"] = {"effort": str(effort)}
        if system_prompt:
            body["system"] = system_prompt
        anth_headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        ws_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "").strip()
        if ws_id:
            anth_headers["anthropic-workspace-id"] = ws_id
        try:
            data = _http_post_json(
                f"{root}/messages",
                anth_headers,
                body,
                timeout=timeout,
            )
        except RuntimeError as exc:
            if "temperature" in str(exc).lower() and "temperature" in body:
                body.pop("temperature", None)
                data = _http_post_json(
                    f"{root}/messages",
                    anth_headers,
                    body,
                    timeout=timeout,
                )
            else:
                raise
        blocks = data.get("content") or []
        text = "".join(
            str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        )
        usage = data.get("usage") or {}
        return {
            "reply": text,
            "prompt_tokens": int(usage.get("input_tokens") or 0),
            "completion_tokens": int(usage.get("output_tokens") or 0),
            "provider_model": str(data.get("model") or model),
        }

    if prov == "gemini":
        gen_cfg: dict[str, Any] = {
            "topP": float(top_p),
            "maxOutputTokens": int(max_tokens),
        }
        if temperature is not None:
            gen_cfg["temperature"] = float(temperature)
        if effort:
            gen_cfg["thinkingConfig"] = {"thinkingLevel": str(effort).upper()}
        body = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        if system_prompt:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        try:
            data = _http_post_json(
                f"{root}/models/{model}:generateContent",
                {"x-goog-api-key": api_key},
                body,
                timeout=timeout,
            )
        except RuntimeError as exc:
            if "thinking" in str(exc).lower() and "thinkingConfig" in gen_cfg:
                gen_cfg.pop("thinkingConfig", None)
                data = _http_post_json(
                    f"{root}/models/{model}:generateContent",
                    {"x-goog-api-key": api_key},
                    body,
                    timeout=timeout,
                )
            else:
                raise
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(
            str(p.get("text") or "")
            for p in parts
            if isinstance(p, dict) and "text" in p and not p.get("thought")
        )
        usage = data.get("usageMetadata") or {}
        return {
            "reply": text,
            "prompt_tokens": int(usage.get("promptTokenCount") or 0),
            "completion_tokens": int(usage.get("candidatesTokenCount") or 0),
            "provider_model": str(data.get("modelVersion") or model),
        }

    if prov in ("openai", "openrouter", "prime", "openai_compatible"):
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        body = {
            "model": model,
            "messages": messages,
            "max_tokens": int(max_tokens),
        }
        if temperature is not None:
            body["temperature"] = float(temperature)
            body["top_p"] = float(top_p)
        if effort and prov in ("openai", "openrouter"):
            body["reasoning_effort"] = str(effort).lower()
        try:
            data = _http_post_json(
                f"{root}/chat/completions",
                {"Authorization": f"Bearer {api_key}"},
                body,
                timeout=timeout,
            )
        except RuntimeError as exc:
            err_l = str(exc).lower()
            if ("reasoning_effort" in err_l or "temperature" in err_l or "max_tokens" in err_l) and (
                "reasoning_effort" in body or "temperature" in body
            ):
                body.pop("reasoning_effort", None)
                if "temperature" in err_l:
                    body.pop("temperature", None)
                    body.pop("top_p", None)
                if "max_completion_tokens" in err_l and "max_tokens" in body:
                    body["max_completion_tokens"] = body.pop("max_tokens")
                data = _http_post_json(
                    f"{root}/chat/completions",
                    {"Authorization": f"Bearer {api_key}"},
                    body,
                    timeout=timeout,
                )
            else:
                raise
        choices = data.get("choices") or []
        text = str(((choices[0].get("message") or {}).get("content") or "")) if choices else ""
        usage = data.get("usage") or {}
        return {
            "reply": text,
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "provider_model": str(data.get("model") or model),
        }

    raise ValueError(f"Unsupported frontier provider {prov!r}")


def measure_frontier_api_cases(
    *,
    profile: dict[str, Any],
    skill_text: str | None,
    cases: list[dict[str, Any]],
    repeats: int,
    temperature_override: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evaluate one skill candidate across working cases against a live frontier API model."""
    provider = str(profile["api_provider"])
    api_model = str(profile["api_model"])
    key_env = str(profile["api_key_env"])
    api_key = os.environ.get(key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Frontier target evaluation requires {key_env} to be set.")
    base_url = profile.get("api_base_url")
    temp = (
        float(temperature_override)
        if temperature_override is not None
        else float(profile.get("temperature", 0.0))
    )
    top_p = float(profile.get("top_p", 0.95))
    max_tokens = int(profile.get("max_new_tokens", 512))
    effort = profile.get("effort") or profile.get("default_effort")

    observations: list[dict[str, Any]] = []
    replies: list[dict[str, Any]] = []
    for case in cases:
        cid = str(case["id"])
        expected = str(case["answer"]).strip()
        if temp <= 0.0:
            res = call_frontier_api(
                provider=provider,
                model=api_model,
                api_key=api_key,
                system_prompt=skill_text,
                user_prompt=str(case["prompt"]),
                temperature=0.0,
                top_p=top_p,
                max_tokens=max_tokens,
                effort=effort,
                base_url=base_url,
            )
            reply_text = res["reply"]
            score = int(reply_text.strip() == expected)
            for rep in range(1, repeats + 1):
                replies.append({"case_id": cid, "repeat": rep, "reply": reply_text})
                observations.append({"case_id": cid, "repeat": rep, "score": score})
        else:
            for rep in range(1, repeats + 1):
                res = call_frontier_api(
                    provider=provider,
                    model=api_model,
                    api_key=api_key,
                    system_prompt=skill_text,
                    user_prompt=str(case["prompt"]),
                    temperature=temp,
                    top_p=top_p,
                    max_tokens=max_tokens,
                    effort=effort,
                    base_url=base_url,
                )
                reply_text = res["reply"]
                score = int(reply_text.strip() == expected)
                replies.append({"case_id": cid, "repeat": rep, "reply": reply_text})
                observations.append({"case_id": cid, "repeat": rep, "score": score})
    return observations, replies


def _eval_frontier_batch(spec: dict[str, Any]) -> dict[str, Any]:
    profile = spec["target_profile"]
    provider = str(profile["api_provider"])
    api_model = str(profile["api_model"])
    key_env = str(profile["api_key_env"])
    api_key = os.environ.get(key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Frontier target evaluation requires {key_env} to be set.")

    repeats = int(spec["repeats"])
    # For multi-repeat statistical tests (CMH), default to stochastic sampling so each repeat
    # is an independent draw rather than a duplicate of a single greedy forward pass.
    default_temp = 0.7 if repeats > 1 else 0.0
    temperature = float(profile.get("certify_temperature", default_temp))
    top_p = float(profile.get("certify_top_p", profile.get("top_p", 0.9)))
    max_tokens = int(profile.get("max_new_tokens", 512))
    effort = profile.get("effort") or profile.get("default_effort")
    base_url = profile.get("api_base_url")
    weights_tag = f"api:{provider}/{api_model}" + (f":effort={effort}" if effort else "")
    set_name = str(spec["set_name"])
    cases = spec["cases"]

    attempts: list[dict[str, Any]] = []
    for arm in spec["arms"]:
        skill_path = arm.get("skill_path")
        skill_text = Path(skill_path).read_text(encoding="utf-8") if skill_path else None
        for case in cases:
            expected = str(case["answer"]).strip()
            for rep in range(1, repeats + 1):
                started_at = utc_now()
                res = call_frontier_api(
                    provider=provider,
                    model=api_model,
                    api_key=api_key,
                    system_prompt=skill_text,
                    user_prompt=str(case["prompt"]),
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=max_tokens,
                    effort=effort,
                    base_url=base_url,
                )
                finished_at = utc_now()
                reply_text = res["reply"]
                solved = reply_text.strip() == expected
                attempts.append(
                    {
                        "case_set": set_name,
                        "case_id": str(case["id"]),
                        "arm": str(arm["name"]),
                        "repeat": rep,
                        "answer": expected,
                        "reply": reply_text,
                        "reward": 1.0 if solved else 0.0,
                        "solved": solved,
                        "prompt_tokens": int(res.get("prompt_tokens") or 0),
                        "completion_tokens": int(res.get("completion_tokens") or 0),
                        "weights": weights_tag,
                        "started_at": started_at,
                        "finished_at": finished_at,
                    }
                )

    return {
        "engine": "frontier_api",
        "model": str(profile.get("model_label") or api_model),
        "weights": weights_tag,
        "settings": {
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "thinking": profile.get("thinking_mode", "disabled") != "disabled",
        },
        "attempts": attempts,
    }


def _stop_colab(name: str, config_path: Path) -> bool:
    try:
        res = run_colab(["stop", "-s", name], config_path=config_path, check=False, timeout=25.0)
        return res.returncode == 0 and "[colab] Session terminated." in res.stdout.splitlines()
    except Exception:  # noqa: BLE001
        return False


def _remote_exec(name: str, config_path: Path, code: str, deadline: float, call_timeout: float) -> str:
    _, clock = session_clock()
    delay = 3.0
    for attempt in range(3):
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError("Colab target_eval deadline exceeded")
        step_timeout = max(1.0, min(remaining, call_timeout))
        proc_timeout = min(remaining, step_timeout + 15.0)
        try:
            proc = run_colab(
                ["exec", "-s", name, "--timeout", str(max(1, int(step_timeout)))],
                config_path=config_path,
                input_text=code,
                check=False,
                timeout=proc_timeout,
            )
        except ColabError as exc:
            sys.stderr.write(f"[target_eval] colab exec attempt {attempt + 1} timed out/errored: {exc}\n")
            sys.stderr.flush()
            if attempt < 2 and (deadline - clock()) > delay + 20:
                time.sleep(delay)
                delay = min(delay * 2.0, 15.0)
                continue
            raise
        if proc.returncode == 0:
            return proc.stdout
        combined = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
        if combined:
            sys.stderr.write(f"[target_eval] colab exec attempt {attempt + 1} failed: {combined[-800:]}\n")
            sys.stderr.flush()
        if attempt < 2 and _is_transient(combined) and (deadline - clock()) > delay + 15:
            time.sleep(delay)
            delay = min(delay * 2.0, 15.0)
            continue
        raise ColabError(f"Colab target_eval exec failed (rc={proc.returncode})")
    raise ColabError("Colab target_eval exec failed after retries")


def _eval_colab_batch(spec: dict[str, Any]) -> dict[str, Any]:
    profile = spec["target_profile"]
    gpu = str(spec.get("gpu") or profile.get("required_gpu") or "T4")
    policy = spec.get("policy") or {}
    work_seconds = int(policy.get("work_seconds") or 900)
    hf_model = str(profile["hf_model"])
    revision = str(profile.get("revision") or "main")
    repeats = int(spec["repeats"])
    # Honest multi-repeat stochastic sampling for CMH certification (Qwen3 official non-thinking defaults: 0.7/0.8).
    default_temp = 0.7 if repeats > 1 else 0.0
    temperature = float(profile.get("certify_temperature", default_temp))
    top_p = float(profile.get("certify_top_p", 0.8 if temperature > 0.0 else 0.95))
    max_tokens = int(profile.get("max_new_tokens", 512))
    enable_thinking = profile.get("thinking_mode", "disabled") != "disabled"
    weights_tag = f"hf:{hf_model}@{revision}"

    arms_payload = []
    for arm in spec["arms"]:
        skill_path = arm.get("skill_path")
        arms_payload.append(
            {
                "name": str(arm["name"]),
                "skill": Path(skill_path).read_text(encoding="utf-8") if skill_path else None,
            }
        )

    remote_payload = {
        "model": hf_model,
        "revision": revision,
        "set_name": str(spec["set_name"]),
        "cases": [{"id": str(c["id"]), "prompt": str(c["prompt"]), "answer": str(c["answer"])} for c in spec["cases"]],
        "arms": arms_payload,
        "repeats": repeats,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
        "enable_thinking": enable_thinking,
        "weights": weights_tag,
    }

    config_path = (Path.cwd() / ".runtime" / "target_eval_session.json").resolve()
    config_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    step_tag = str(spec.get("step_id") or spec.get("job_id") or "eval")[:12]
    name = f"uf-eval-{step_tag}"

    _, clock = session_clock()
    start = clock()
    deadline = start + work_seconds
    allocated = False
    stopped = False

    try:
        delay = 5.0
        last_diag = ""
        for attempt in range(4):
            rem = deadline - clock()
            if rem <= 30:
                raise TimeoutError("Insufficient time left to allocate Colab GPU for target_eval")
            proc = run_colab(
                ["new", "-s", name, "--gpu", gpu],
                config_path=config_path,
                check=False,
                timeout=min(rem, 300.0),
                assign_retries=6,
            )
            if proc.returncode == 0:
                allocated = True
                break
            combined = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
            last_diag = combined[-600:] if combined else f"rc={proc.returncode}"
            sys.stderr.write(f"[target_eval] colab new --gpu {gpu} attempt {attempt + 1}/4 failed: {last_diag}\n")
            sys.stderr.flush()
            if config_path.is_file():
                allocated = True
                break
            if attempt < 3 and (_is_transient(combined) or _is_unavailable(combined) or "SSL" in combined):
                time.sleep(delay)
                delay = min(delay * 2.0, 30.0)
                continue
            break
        if not allocated:
            raise ColabError(f"Colab {gpu} session could not be allocated for target_eval ({last_diag[:240]}).")

        # Arm independent watchdog
        rem_sec = max(60.0, deadline - clock())
        wd_script = f"import time; time.sleep({rem_sec!r}); from google.colab import runtime; runtime.unassign()"
        wd_code = f"""# TARGET_EVAL_WATCHDOG
import os, subprocess, sys
assert os.environ.get('TBE_RUNTIME_ADDR')
_wd = subprocess.Popen([sys.executable, '-c', {wd_script!r}], start_new_session=True,
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
assert _wd.poll() is None
print('TARGET_EVAL_WATCHDOG_ARMED')
"""
        if "TARGET_EVAL_WATCHDOG_ARMED" not in _remote_exec(name, config_path, wd_code, deadline, 60.0).splitlines():
            raise ColabError("Could not arm remote watchdog timer for target_eval.")

        eval_code = f"""# TARGET_EVAL_BATCH
import json, torch, transformers
from datetime import datetime, timezone
from transformers import AutoModelForCausalLM, AutoTokenizer

_cfg = json.loads({json.dumps(remote_payload)!r})
_dtype = torch.bfloat16 if torch.cuda.get_device_capability(0)[0] >= 8 else torch.float16
_tok = AutoTokenizer.from_pretrained(_cfg['model'], revision=_cfg['revision'], trust_remote_code=False)
_tok.padding_side = 'left'
if _tok.pad_token_id is None and _tok.eos_token_id is not None:
    _tok.pad_token_id = _tok.eos_token_id
_mdl = None
for _cls in [AutoModelForCausalLM] + [getattr(transformers, _n, None) for _n in ('AutoModelForMultimodalLM', 'AutoModelForImageTextToText')]:
    if _cls is None:
        continue
    try:
        _mdl = _cls.from_pretrained(
            _cfg['model'],
            revision=_cfg['revision'],
            torch_dtype=_dtype,
            trust_remote_code=False,
            use_safetensors=True,
            device_map='auto',
        ).eval()
        break
    except ValueError:
        continue
if _mdl is None:
    raise RuntimeError(f"Unsupported architecture for {{_cfg['model']}}")
print('[target_eval] model loaded', flush=True)

_temp = float(_cfg['temperature'])
_repeats = int(_cfg['repeats'])
_stochastic = _temp > 0.0
_batch_size = 8

_attempts = []
for _arm in _cfg['arms']:
    _work = []
    for _c in _cfg['cases']:
        _msgs = []
        if _arm['skill'] is not None:
            _msgs.append(dict(role='system', content=_arm['skill']))
        _msgs.append(dict(role='user', content=_c['prompt']))
        try:
            _text = _tok.apply_chat_template(
                _msgs,
                add_generation_prompt=True,
                tokenize=False,
                enable_thinking=bool(_cfg['enable_thinking']),
            )
        except TypeError:
            _text = _tok.apply_chat_template(
                _msgs,
                add_generation_prompt=True,
                tokenize=False,
            )
        if _stochastic:
            for _r in range(1, _repeats + 1):
                _work.append((_c, _r, _text))
        else:
            _work.append((_c, 1, _text))

    for _start in range(0, len(_work), _batch_size):
        _chunk = _work[_start:_start + _batch_size]
        _texts = [_item[2] for _item in _chunk]
        _enc = _tok(_texts, return_tensors='pt', padding=True)
        _ids = _enc['input_ids'].to('cuda')
        _attn = _enc['attention_mask'].to('cuda')
        _pad_len = int(_ids.shape[1])
        _gkw = dict(
            max_new_tokens=int(_cfg['max_tokens']),
            attention_mask=_attn,
            pad_token_id=_tok.pad_token_id,
        )
        if _stochastic:
            _gkw.update(do_sample=True, temperature=_temp, top_p=float(_cfg['top_p']))
        else:
            _gkw.update(do_sample=False)
        _t0 = datetime.now(timezone.utc).isoformat()
        with torch.inference_mode():
            _outs = _mdl.generate(_ids, **_gkw)
        _t1 = datetime.now(timezone.utc).isoformat()
        for _idx, (_c, _r, _text) in enumerate(_chunk):
            _prompt_toks = int(_attn[_idx].sum().item())
            _gen_ids = _outs[_idx][_pad_len:]
            if _tok.eos_token_id is not None:
                _eos_pos = (_gen_ids == _tok.eos_token_id).nonzero(as_tuple=False)
                if _eos_pos.numel() > 0:
                    _gen_ids = _gen_ids[:int(_eos_pos[0].item()) + 1]
            _ans = _tok.decode(_gen_ids, skip_special_tokens=True)
            _expected = str(_c['answer']).strip()
            _solved = (_ans.strip() == _expected)
            _rep_list = [_r] if _stochastic else list(range(1, _repeats + 1))
            for _rep_num in _rep_list:
                _attempts.append(dict(
                    case_set=_cfg['set_name'],
                    case_id=_c['id'],
                    arm=_arm['name'],
                    repeat=_rep_num,
                    answer=_expected,
                    reply=_ans,
                    reward=1.0 if _solved else 0.0,
                    solved=_solved,
                    prompt_tokens=_prompt_toks,
                    completion_tokens=int(_gen_ids.shape[0]),
                    weights=_cfg['weights'],
                    started_at=_t0,
                    finished_at=_t1,
                ))
        print(f"[target_eval] arm={{_arm['name']}} progress={{min(_start + _batch_size, len(_work))}}/{{len(_work)}}", flush=True)

print('TARGET_EVAL_RESULT=' + json.dumps(dict(attempts=_attempts)))
"""
        cold_cap = 600.0 if gpu in ("A100", "H100") else 480.0
        stdout = _remote_exec(name, config_path, eval_code, deadline, cold_cap)
        result_obj = None
        for line in stdout.splitlines():
            if line.startswith("TARGET_EVAL_RESULT="):
                result_obj = json.loads(line.removeprefix("TARGET_EVAL_RESULT="))
                break
        if result_obj is None or not isinstance(result_obj.get("attempts"), list):
            raise ColabError("Colab target_eval returned no valid TARGET_EVAL_RESULT payload.")
    finally:
        if allocated or config_path.is_file():
            stopped = _stop_colab(name, config_path)
            if stopped:
                config_path.unlink(missing_ok=True)
        else:
            stopped = True

    elapsed_s = max(1, math.ceil(clock() - start))
    if not stopped:
        raise ColabError(f"Colab target_eval could not confirm stop of session {name}.")

    return {
        "engine": "colab_transformers",
        "model": hf_model,
        "weights": weights_tag,
        "settings": {
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "thinking": enable_thinking,
        },
        "attempts": result_obj["attempts"],
        "session": {"gpu": gpu, "seconds": elapsed_s, "stop_confirmed": stopped},
    }


def run_batch(spec: dict[str, Any]) -> dict[str, Any]:
    profile = spec.get("target_profile") or {}
    engine = str(profile.get("engine") or "").strip().lower()
    if engine == "frontier_api":
        return _eval_frontier_batch(spec)
    if engine in ("transformers", "colab_transformers"):
        return _eval_colab_batch(spec)
    raise ValueError(f"Unsupported target_eval engine: {engine!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run unified target-profile batch evaluation")
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        result = run_batch(spec)
        _atomic_write_json(args.report, result)
        return 0
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[target_eval] FAILED: {exc}\n" + traceback.format_exc())
        sys.stderr.flush()
        return 1


if __name__ == "__main__":
    sys.exit(main())

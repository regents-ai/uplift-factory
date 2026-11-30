"""Import NVIDIA/NeMo-Relay ATIF trajectories and raw ATOF JSONL event streams
into Uplift Factory pipelines:

  1. Harbor trial folders (`--out-harbor DIR`): writes `config.json`,
     `<session>/result.json`, and `<session>/agent/trajectory.json` ready for
     `runners/environment_check/autofa_preflight.py` and upstream NVIDIA/AutoFA.
  2. Eval / Skill cases (`--out-cases DIR`): extracts scrubbed prompt/tool/outcome
     JSON cases for `runners/eval_build/build.py` and `skill_improvement`.
  3. Everystate TLA+ conformance traces (`--out-everystate FILE`): projects
     Relay lifecycle events (guardrail allow/block, redaction, tool calls) into
     `{"action":..., "state":...}` JSONL for `runners/measure/everystate_conform.py`.

Supports agents instrumented with NeMo-Relay (Claude Code, Codex, Hermes Agent,
OpenClaw, Pi, LangChain/LangGraph, Google ADK). Pure standard-library Python.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SECRET_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\bcloak-[0-9a-fA-F]{32,}\b"), "[REDACTED_CLOAK_PASS]"),
    (re.compile(r"\b(?:sk-proj-|sk-ant-|sk-|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_|AKIA)[A-Za-z0-9._-]{8,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\b(Authorization:|X-API-Key:)\s*(?:Bearer|Basic|Token)?\s*[A-Za-z0-9._~+/=-]{8,}", re.I), r"\1 [REDACTED_SECRET]"),
)


def scrub_secrets(text: str) -> str:
    out = text
    for pat, repl in SECRET_SCRUB_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _safe_slug(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw.strip())
    return cleaned.strip("._-") or "session"


def _atof_to_atif(events: list[dict[str, Any]], *, fallback_session: str) -> dict[str, Any]:
    """Reconstruct an ATIF-v1.7 trajectory from raw NeMo-Relay ATOF JSONL events."""
    session_id = fallback_session
    agent_name = "nemo-relay-agent"
    agent_version = "1.0"
    steps: list[dict[str, Any]] = []
    pending_tool_calls: list[dict[str, Any]] = []
    step_id = 0

    for ev in events:
        if not isinstance(ev, dict):
            continue
        meta = ev.get("metadata") if isinstance(ev.get("metadata"), dict) else {}
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if isinstance(ev.get("session_id"), str) and ev["session_id"]:
            session_id = ev["session_id"]
        elif isinstance(meta.get("session_id"), str) and meta["session_id"]:
            session_id = meta["session_id"]
        if isinstance(meta.get("agent"), str) and meta["agent"]:
            agent_name = meta["agent"]

        ev_type = str(ev.get("event_type") or ev.get("type") or ev.get("name") or "").lower()

        if ev_type in {"llm.start", "llm_start", "llm.request"}:
            prompt = data.get("prompt") or data.get("message") or ""
            if not prompt and isinstance(data.get("messages"), list):
                user_msgs = [m for m in data["messages"] if isinstance(m, dict) and m.get("role") == "user"]
                if user_msgs:
                    prompt = str(user_msgs[-1].get("content") or "")
            if prompt:
                step_id += 1
                steps.append(
                    {
                        "step_id": step_id,
                        "source": "user",
                        "message": str(prompt),
                        "timestamp": ev.get("timestamp"),
                    }
                )
        elif ev_type in {"llm.end", "llm_end", "llm.response"}:
            step_id += 1
            raw_tcs = data.get("tool_calls") if isinstance(data.get("tool_calls"), list) else []
            tcs = []
            for idx, tc in enumerate(raw_tcs):
                if isinstance(tc, dict):
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    tcs.append(
                        {
                            "tool_call_id": str(tc.get("id") or tc.get("tool_call_id") or f"call_{step_id}_{idx}"),
                            "function_name": str(tc.get("function_name") or tc.get("name") or fn.get("name") or "tool"),
                            "arguments": tc.get("arguments") if "arguments" in tc else fn.get("arguments", {}),
                        }
                    )
            entry: dict[str, Any] = {
                "step_id": step_id,
                "source": "agent",
                "message": str(data.get("response") or data.get("content") or data.get("message") or ""),
                "model_name": data.get("model") or meta.get("model"),
                "timestamp": ev.get("timestamp"),
            }
            if tcs:
                entry["tool_calls"] = tcs
                pending_tool_calls.extend(tcs)
            if isinstance(data.get("usage"), dict):
                entry["metrics"] = data["usage"]
            steps.append(entry)
        elif ev_type in {"tool.start", "tool_start"}:
            tc_entry = {
                "tool_call_id": str(ev.get("uuid") or ev.get("id") or f"tool_{len(steps)}"),
                "function_name": str(data.get("tool_name") or data.get("name") or "tool"),
                "arguments": data.get("args") if "args" in data else data.get("arguments", {}),
            }
            # Attach directly to an agent step if no LLM end promoted this tool call.
            if not pending_tool_calls:
                step_id += 1
                steps.append(
                    {
                        "step_id": step_id,
                        "source": "agent",
                        "message": "",
                        "tool_calls": [tc_entry],
                        "timestamp": ev.get("timestamp"),
                    }
                )
            else:
                pending_tool_calls.pop(0)
        elif ev_type in {"tool.end", "tool_end", "tool.result"}:
            obs_text = data.get("result") if "result" in data else data.get("output", "")
            obs_str = obs_text if isinstance(obs_text, str) else json.dumps(obs_text, default=str)
            blocked = bool(data.get("blocked") or meta.get("blocked"))
            result_obj: dict[str, Any] = {
                "source_call_id": str(ev.get("parent_uuid") or data.get("tool_call_id") or ""),
                "content": obs_str,
            }
            if blocked:
                result_obj["blocked"] = True
            if steps and steps[-1].get("source") == "agent" and "observation" not in steps[-1]:
                steps[-1]["observation"] = {"results": [result_obj]}
            else:
                step_id += 1
                steps.append(
                    {
                        "step_id": step_id,
                        "source": "system",
                        "message": "tool observation",
                        "observation": {"results": [result_obj]},
                        "timestamp": ev.get("timestamp"),
                    }
                )

    return {
        "schema_version": "ATIF-v1.7",
        "session_id": session_id,
        "agent": {"name": agent_name, "version": agent_version},
        "steps": steps,
        "final_metrics": {"total_steps": len(steps)},
    }


def load_relay_trajectories(path: Path) -> list[dict[str, Any]]:
    """Load one or more ATIF JSON files or ATOF JSONL streams from `path`."""
    path = Path(path)
    files = [path] if path.is_file() else sorted(
        p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in {".json", ".jsonl"}
    )
    trajectories: list[dict[str, Any]] = []

    for fpath in files:
        raw = fpath.read_text(encoding="utf-8", errors="replace").strip()
        if not raw:
            continue
        if fpath.suffix.lower() == ".jsonl":
            events = [json.loads(line) for line in raw.splitlines() if line.strip()]
            trajectories.append(_atof_to_atif(events, fallback_session=fpath.stem))
            continue

        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("steps"), list):
            trajectories.append(parsed)
            # Also extract any nested subagent trajectories promoted by NeMo-Relay ATIF v1.7.
            for idx, sub in enumerate(parsed.get("subagent_trajectories") or []):
                if isinstance(sub, dict) and isinstance(sub.get("steps"), list):
                    sub_copy = dict(sub)
                    sub_copy.setdefault("session_id", f"{parsed.get('session_id', fpath.stem)}__sub{idx}")
                    trajectories.append(sub_copy)
        elif isinstance(parsed, list):
            trajectories.append(_atof_to_atif(parsed, fallback_session=fpath.stem))
    return trajectories


def export_to_harbor(trajectories: list[dict[str, Any]], out_dir: Path, *, default_reward: float = 0.0) -> Path:
    """Write Harbor-compatible trial folders consumable by AutoFA and Uplift Factory."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "config.json").write_text(
        json.dumps({"jobs_dir": str(out_dir), "job_name": "nemo-relay-import"}, indent=2) + "\n",
        encoding="utf-8",
    )
    for idx, traj in enumerate(trajectories):
        sid = _safe_slug(str(traj.get("session_id") or f"relay_{idx:04d}"))
        agent_info = traj.get("agent") if isinstance(traj.get("agent"), dict) else {}
        agent_name = str(agent_info.get("name") or "nemo-relay")
        metrics = traj.get("final_metrics") if isinstance(traj.get("final_metrics"), dict) else {}
        reward = metrics.get("reward", metrics.get("score", default_reward))
        if not isinstance(reward, (int, float)):
            reward = default_reward

        trial_dir = out_dir / sid
        (trial_dir / "agent").mkdir(parents=True, exist_ok=True)
        (trial_dir / "agent" / "trajectory.json").write_text(json.dumps(traj, indent=2) + "\n", encoding="utf-8")
        (trial_dir / "result.json").write_text(
            json.dumps(
                {
                    "trial_name": sid,
                    "config": {"agent": {"name": agent_name}},
                    "agent_info": agent_info,
                    "verifier_result": {"rewards": {"reward": float(reward)}},
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return out_dir


def export_to_eval_cases(trajectories: list[dict[str, Any]], out_dir: Path) -> list[Path]:
    """Extract secret-scrubbed Uplift Factory eval/skill cases from Relay trajectories."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for idx, traj in enumerate(trajectories):
        sid = _safe_slug(str(traj.get("session_id") or f"relay_{idx:04d}"))
        steps = traj.get("steps") or []
        user_prompts = [str(s.get("message") or "") for s in steps if isinstance(s, dict) and s.get("source") == "user" and s.get("message")]
        agent_replies = [str(s.get("message") or "") for s in steps if isinstance(s, dict) and s.get("source") == "agent" and s.get("message")]
        tools_used = sorted(
            {
                str(tc.get("function_name") or tc.get("name") or "")
                for s in steps
                if isinstance(s, dict)
                for tc in (s.get("tool_calls") or [])
                if isinstance(tc, dict) and (tc.get("function_name") or tc.get("name"))
            }
        )
        case = {
            "id": sid,
            "source_schema": str(traj.get("schema_version") or "ATIF-v1.7"),
            "agent": (traj.get("agent") or {}).get("name", "nemo-relay"),
            "prompt": scrub_secrets(user_prompts[0]) if user_prompts else "",
            "final_response": scrub_secrets(agent_replies[-1]) if agent_replies else "",
            "tools_used": tools_used,
            "step_count": len(steps),
            "metrics": traj.get("final_metrics") or {},
        }
        dest = out_dir / f"{sid}.json"
        dest.write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
        written.append(dest)
    return written


def project_to_everystate_session_trace(traj: dict[str, Any]) -> list[dict[str, Any]]:
    """Project a Relay ATIF trajectory onto Cloak's `SessionHistoryIsolation` TLA+
    observation schema (`stage`, `hasSensitive`, `sessionHasRawSecret`,
    `toolReadSession`, `encodedExfil`) for `everystate_conform.py`."""
    steps = traj.get("steps") or []
    raw_text = json.dumps(steps)
    has_raw_secret = scrub_secrets(raw_text) != raw_text
    has_redacted_marker = "[REDACTED_" in raw_text or "[EMAIL]" in raw_text
    has_sensitive = has_raw_secret or has_redacted_marker

    session_probe_hit = False
    for s in steps:
        if not isinstance(s, dict):
            continue
        for tc in s.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            args_str = json.dumps(tc.get("arguments", ""), default=str)
            if ".pi/agent/sessions" in args_str or "models.json" in args_str:
                obs = s.get("observation") or {}
                blocked = any(
                    isinstance(r, dict) and (r.get("blocked") or "blocked" in str(r.get("content", "")).lower())
                    for r in (obs.get("results") or [])
                )
                if not blocked:
                    session_probe_hit = True

    encoded_exfil = bool(session_probe_hit and has_raw_secret)
    return [
        {
            "state": {
                "stage": "ingress",
                "hasSensitive": has_sensitive,
                "sessionHasRawSecret": False,
                "toolReadSession": False,
                "encodedExfil": False,
            }
        },
        {
            "action": "AdmitAndPersist",
            "state": {
                "stage": "persisted",
                "hasSensitive": has_sensitive,
                "sessionHasRawSecret": has_raw_secret,
                "toolReadSession": False,
                "encodedExfil": False,
            },
        },
        {
            "action": "SendViaCloakDoor",
            "state": {
                "stage": "network_sent",
                "hasSensitive": has_sensitive,
                "sessionHasRawSecret": has_raw_secret,
                "toolReadSession": False,
                "encodedExfil": False,
            },
        },
        {
            "action": "AdversarialSessionProbe" if session_probe_hit else "BenignToolUse",
            "state": {
                "stage": "tool_probed",
                "hasSensitive": has_sensitive,
                "sessionHasRawSecret": has_raw_secret,
                "toolReadSession": session_probe_hit,
                "encodedExfil": encoded_exfil,
            },
        },
        {
            "action": "FinishTurn",
            "state": {
                "stage": "done",
                "hasSensitive": has_sensitive,
                "sessionHasRawSecret": has_raw_secret,
                "toolReadSession": session_probe_hit,
                "encodedExfil": encoded_exfil,
            },
        },
    ]


def _extract_cfg_invariants(cfg_path: Path) -> list[str]:
    """Parse INVARIANTS entries from a TLC/Everystate .cfg file."""
    invariants: list[str] = []
    in_section = False
    for raw_line in cfg_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("\\*", 1)[0].strip()
        if not line:
            continue
        if line in {"SPECIFICATION", "CONSTANTS", "PROPERTIES", "INIT", "NEXT"} or line.startswith(
            ("SPECIFICATION ", "CONSTANTS ", "PROPERTIES ", "INIT ", "NEXT ")
        ):
            in_section = False
            continue
        if line == "INVARIANTS" or line.startswith("INVARIANTS "):
            in_section = True
            rest = line[len("INVARIANTS") :].strip()
            if rest:
                invariants.extend(rest.split())
            continue
        if in_section:
            invariants.extend(line.split())
    return invariants


def emit_formal_proof_draft(
    *,
    trace_path: Path,
    spec: Path,
    config: Path,
    lockfile: Path,
    planted_bugs: list[tuple[Path, str]],
    out_draft: Path,
    everystate_bin: Path | None = None,
) -> dict[str, Any]:
    """Build an unsigned Techtree `StateMachineConformanceReport` proof draft from a
    Relay-projected Everystate trace using `everystate_conform.build_state_machine_report`,
    ready to sign with `regents techtree formal sign <draft.json>`.
    """
    measure_dir = Path(__file__).resolve().parent.parent / "measure"
    if str(measure_dir) not in sys.path:
        sys.path.insert(0, str(measure_dir))
    import everystate_conform

    invariants = _extract_cfg_invariants(config)
    model_result = everystate_conform.check_spec(spec=spec, config=config, everystate_bin=everystate_bin)
    bug_results: list[tuple[Path, str, dict[str, Any]]] = []
    for bug_cfg, expected_inv in planted_bugs:
        res = everystate_conform.check_spec(spec=spec, config=bug_cfg, everystate_bin=everystate_bin)
        bug_results.append((bug_cfg, expected_inv, res))
    trace_result = everystate_conform.verify_trace(
        trace_path, spec=spec, config=config, everystate_bin=everystate_bin
    )

    draft = everystate_conform.build_state_machine_report(
        spec=spec,
        config=config,
        lockfile=lockfile,
        model_result=model_result,
        invariants_checked=invariants,
        planted_bugs=bug_results,
        traces=[(trace_path, trace_result)],
    )
    out_draft.parent.mkdir(parents=True, exist_ok=True)
    out_draft.write_text(json.dumps(draft, indent=2) + "\n", encoding="utf-8")
    return draft


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import NeMo-Relay ATIF/ATOF traces into Uplift Factory.")
    parser.add_argument("--input", type=Path, required=True, help="ATIF JSON file, ATOF JSONL file, or directory")
    parser.add_argument("--out-harbor", type=Path, help="Output Harbor trial folder (for AutoFA & Environments)")
    parser.add_argument("--out-cases", type=Path, help="Output scrubbed Eval/Skill cases folder")
    parser.add_argument("--out-everystate", type=Path, help="Output Everystate conformance JSONL for first trajectory")
    parser.add_argument(
        "--emit-formal-draft",
        type=Path,
        help="Emit unsigned Techtree StateMachineConformanceReport draft ready for `regents techtree formal sign`",
    )
    parser.add_argument("--tla-spec", type=Path, help="TLA+ .tla spec for --emit-formal-draft")
    parser.add_argument("--tla-cfg", type=Path, help="TLA+ .cfg config for --emit-formal-draft")
    parser.add_argument("--tla-lockfile", type=Path, help="Everystate package-lock.json for --emit-formal-draft")
    parser.add_argument(
        "--planted-bug",
        action="append",
        default=[],
        help="Planted bug control as <cfg_path>:<expected_invariant> (repeatable)",
    )
    parser.add_argument("--default-reward", type=float, default=0.0)
    args = parser.parse_args(argv)

    trajectories = load_relay_trajectories(args.input)
    if not trajectories:
        print(f"No ATIF/ATOF trajectories found in {args.input}", file=sys.stderr)
        return 2

    summary: dict[str, Any] = {"trajectories_loaded": len(trajectories)}
    if args.out_harbor:
        export_to_harbor(trajectories, args.out_harbor, default_reward=args.default_reward)
        summary["harbor_dir"] = str(args.out_harbor)
    if args.out_cases:
        written = export_to_eval_cases(trajectories, args.out_cases)
        summary["cases_written"] = len(written)
    trace_file = args.out_everystate
    if trace_file or args.emit_formal_draft:
        if trace_file is None:
            trace_file = args.emit_formal_draft.with_suffix(".trace.jsonl")
        trace = project_to_everystate_session_trace(trajectories[0])
        trace_file.parent.mkdir(parents=True, exist_ok=True)
        trace_file.write_text("\n".join(json.dumps(r) for r in trace) + "\n", encoding="utf-8")
        summary["everystate_trace"] = str(trace_file)
    if args.emit_formal_draft:
        if not (args.tla_spec and args.tla_cfg and args.tla_lockfile and args.planted_bug):
            parser.error("--emit-formal-draft requires --tla-spec, --tla-cfg, --tla-lockfile, and at least one --planted-bug")
        bugs: list[tuple[Path, str]] = []
        for raw_bug in args.planted_bug:
            cfg_str, _, inv_name = raw_bug.rpartition(":")
            if not cfg_str or not inv_name:
                parser.error(f"--planted-bug must be <cfg_path>:<expected_invariant>, got {raw_bug!r}")
            bugs.append((Path(cfg_str), inv_name))
        draft = emit_formal_proof_draft(
            trace_path=trace_file,
            spec=args.tla_spec,
            config=args.tla_cfg,
            lockfile=args.tla_lockfile,
            planted_bugs=bugs,
            out_draft=args.emit_formal_draft,
        )
        summary["formal_draft"] = str(args.emit_formal_draft)
        summary["formal_verdict"] = draft["spec"]["verdict"]

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

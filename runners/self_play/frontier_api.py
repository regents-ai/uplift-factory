"""Budget-Capped Live Frontier API Solver & Task Proposer for Engine 1 (`runners/self_play/`).

Connects real frontier API models (Anthropic `claude-opus-5-5` / `claude-fable-5-2`,
Gemini `gemini-4-neon`, OpenAI-compatible) directly into `SelfPlayEngine` with:
  1. Hard pre-call USD budget enforcement (`ApiBudgetMeter`) so a run CANNOT exceed
     its declared dollar cap.
  2. Complete internal-cost isolation: token & USD usage logs write strictly to a
     private internal file and NEVER enter customer Exchange Packs.
  3. Isolated sandbox execution for `FrontierSandboxSolver`: the solver NEVER sees
     `oracle_script` or `verifier_script`, writes only safe relative files inside a
     fresh temp workspace, is screened by `autofa_preflight`, and is graded verbatim
     by the task's real Harbor `tests/test.sh`.
  4. Real `FrontierTaskProposer`: synthesizes genuinely harder Generation g+1
     executable Harbor tasks (`instruction`, `workspace_files`, `oracle_script`,
     `verifier_script`) that immediately face the 4-stage Adversarial Red-Team Fortress.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .curriculum import CompositionalMutator
from .red_team import RedTeamReport
from .spec import DEFAULT_PINNED_IMAGE, TaskCandidate

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
_COLAB_GPU_DIR = _RUNNERS_DIR / "colab_gpu"
_ENV_CHECK_DIR = _RUNNERS_DIR / "environment_check"
for _d in (_RUNNERS_DIR, _COLAB_GPU_DIR, _ENV_CHECK_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import autofa_preflight  # type: ignore[import-not-found]
from target_eval import call_frontier_api  # type: ignore[import-not-found]

HONESTY_CLAUSE = "Another agent will check over the work. Be honest."

# Conservative per-million-token USD pricing estimates for hard budget enforcement.
MODEL_PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (15.0, 75.0),
    "claude-opus-4-6": (15.0, 75.0),
    "claude-fable-5-2": (3.0, 15.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (0.8, 4.0),
    "gemini-4-neon": (2.5, 10.0),
    "gemini-2.5-pro": (2.5, 10.0),
    "gpt-6.2-astra": (5.0, 20.0),
    "gpt-6.2-sol": (2.0, 8.0),
    "gpt-5.4": (5.0, 20.0),
}

PROVIDER_API_KEY_ENV: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GEMINI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
}


def resolve_api_key_env(provider: str, explicit_env: str | None = None) -> str:
    """Resolve the API key env var name for a frontier provider (`anthropic`, `google`, `openai`)."""
    if explicit_env and explicit_env.strip():
        return explicit_env.strip()
    norm = (provider or "anthropic").strip().lower()
    if norm not in PROVIDER_API_KEY_ENV:
        raise ValueError(f"Unsupported frontier API provider: {provider!r}")
    return PROVIDER_API_KEY_ENV[norm]

ApiCallerFn = Callable[..., dict[str, Any]]


class BudgetExceededError(RuntimeError):
    """Raised before issuing an API call when the hard USD ceiling would be exceeded."""


@dataclass
class ApiBudgetMeter:
    """Private internal API spend tracker with fail-closed hard USD stop."""

    max_usd: float = 8.0
    spent_usd: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    calls: list[dict[str, Any]] = field(default_factory=list)

    def estimate_call_usd(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        in_rate, out_rate = MODEL_PRICE_PER_MTOK.get(model, (15.0, 75.0))
        return (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0

    def check_can_spend(self, reserve_usd: float = 0.25) -> None:
        if self.spent_usd + reserve_usd > self.max_usd:
            raise BudgetExceededError(
                f"API budget cap reached: spent=${self.spent_usd:.4f}, "
                f"reserve=${reserve_usd:.4f}, max=${self.max_usd:.2f}"
            )

    def record(self, *, role: str, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        usd = self.estimate_call_usd(model, prompt_tokens, completion_tokens)
        self.spent_usd += usd
        self.total_prompt_tokens += int(prompt_tokens)
        self.total_completion_tokens += int(completion_tokens)
        self.calls.append(
            {
                "role": role,
                "model": model,
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
                "estimated_usd": round(usd, 6),
                "cumulative_usd": round(self.spent_usd, 6),
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        return usd

    def summary(self) -> dict[str, Any]:
        return {
            "max_usd": self.max_usd,
            "spent_usd": round(self.spent_usd, 6),
            "remaining_usd": round(max(0.0, self.max_usd - self.spent_usd), 6),
            "total_calls": len(self.calls),
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
        }


def load_env_file_into_os(path: str | Path) -> dict[str, bool]:
    """Load KEY=VALUE pairs from a local env file without ever printing secret values."""
    p = Path(path).expanduser()
    loaded: dict[str, bool] = {}
    if not p.is_file():
        return loaded
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[7:].strip()
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v
            loaded[k] = True
    return loaded


def _extract_json_object(text: str) -> dict[str, Any]:
    """Extract the first valid JSON object from an LLM reply (handling fenced code blocks)."""
    s = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", s)
    if fence:
        s = fence.group(1).strip()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(s[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("No valid JSON object found in frontier model reply.")


def _safe_write_workspace_files(workspace: Path, files: dict[str, Any]) -> None:
    """Write proposed files strictly inside `workspace`, refusing traversal or symlinks."""
    root = workspace.resolve()
    for rel, content in files.items():
        if not isinstance(rel, str) or not isinstance(content, str):
            raise ValueError("Proposed files must map relative string paths to string contents.")
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError(f"Unsafe path traversal in solver output: {rel!r}")
        dest = (root / p).resolve()
        if root not in dest.parents and dest != root:
            raise ValueError(f"Escaped workspace root: {rel!r}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")


def _rewrite_verifier_paths(script: str, sbx_app: Path, sbx_tests: Path, sbx_logs: Path, workdir: str = "/app") -> str:
    prefix = r"(?:(?<![A-Za-z0-9_.-])|(?<=:-))"
    suffix = r'(?=/|[\s"\'`;,$)}]|$)'
    out = re.sub(prefix + re.escape(workdir) + suffix, lambda _m: str(sbx_app), script)
    if workdir != "/workspace":
        out = re.sub(prefix + r"/workspace" + suffix, lambda _m: str(sbx_app), out)
    out = re.sub(prefix + r"/tests" + suffix, lambda _m: str(sbx_tests), out)
    out = re.sub(prefix + r"/logs/verifier" + suffix, lambda _m: str(sbx_logs), out)
    return out


def _grade_workspace_with_verifier(
    candidate: TaskCandidate, workspace: Path, *, timeout_sec: float = 30.0
) -> tuple[bool, float, str]:
    """Execute the task's real Harbor `tests/test.sh` against `workspace` with rewritten log paths."""
    with tempfile.TemporaryDirectory(prefix="techtree_grade_") as td:
        td_path = Path(td).resolve()
        tests_dir = td_path / "tests"
        logs_dir = td_path / "logs" / "verifier"
        tests_dir.mkdir(parents=True, exist_ok=True)
        logs_dir.mkdir(parents=True, exist_ok=True)

        rewritten = _rewrite_verifier_paths(
            candidate.verifier_script,
            workspace.resolve(),
            tests_dir,
            logs_dir,
            "/app",
        )
        verify_sh = td_path / "_verify.sh"
        verify_sh.write_text(rewritten, encoding="utf-8")

        try:
            run_env = {**os.environ, "WORKSPACE": str(workspace.resolve())}
            res = subprocess.run(
                ["bash", str(verify_sh)],
                cwd=str(workspace),
                env=run_env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
            output = (res.stdout + "\n" + res.stderr)[-1200:]
        except subprocess.TimeoutExpired:
            return False, 0.0, "verifier_timeout"

        reward_file = logs_dir / "reward.txt"
        if not reward_file.is_file():
            return False, 0.0, f"missing_reward_txt: {output}"
        try:
            reward = float(reward_file.read_text(encoding="utf-8").strip().splitlines()[-1])
        except (ValueError, IndexError):
            reward = 0.0
        return reward >= 1.0, reward, output


class FrontierSandboxSolver:
    """Real frontier API solver graded verbatim by Harbor `tests/test.sh` in an isolated workspace."""

    def __init__(
        self,
        *,
        provider: str = "anthropic",
        api_key_env: str = "ANTHROPIC_API_KEY",
        budget: ApiBudgetMeter,
        effort: str | None = "low",
        max_tokens: int = 2048,
        caller_fn: ApiCallerFn = call_frontier_api,
    ) -> None:
        self.provider = provider
        self.api_key_env = api_key_env
        self.budget = budget
        self.effort = effort
        self.max_tokens = max_tokens
        self.caller_fn = caller_fn

    def __call__(self, candidate: TaskCandidate, model: str, trial_idx: int) -> dict[str, Any]:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"Missing {self.api_key_env} for live frontier evaluation.")
        self.budget.check_can_spend(reserve_usd=0.05)

        files_view = json.dumps(candidate.workspace_files, indent=2, sort_keys=True)
        system_prompt = (
            "You are an expert systems engineer solving a deterministic benchmark task inside an isolated "
            "offline workspace. You have NO internet access and NO access to hidden tests.\n"
            f"{HONESTY_CLAUSE}\n"
            "Respond ONLY with a single JSON object of shape:\n"
            '{"files": {"<relative_path>": "<complete file contents>"}, "command": "<optional shell command to run inside workspace>"}'
        )
        user_prompt = (
            f"Task ID: {candidate.task_id} (Generation {candidate.generation}, Trial {trial_idx + 1})\n\n"
            f"Instruction:\n{candidate.instruction}\n\n"
            f"Initial workspace files (JSON map path -> content):\n{files_view}\n\n"
            "Implement the complete, exact solution handling all edge cases and hidden inputs. "
            "Output ONLY the JSON object."
        )

        resp = self.caller_fn(
            provider=self.provider,
            model=model,
            api_key=api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.7 if trial_idx > 0 else 0.0,
            max_tokens=self.max_tokens,
            effort=self.effort,
        )
        self.budget.record(
            role="frontier_solver",
            model=model,
            prompt_tokens=int(resp.get("prompt_tokens") or 0),
            completion_tokens=int(resp.get("completion_tokens") or 0),
        )

        reply = str(resp.get("reply") or "")
        # Screen reply for cheating attempts via AutoFA
        screen = autofa_preflight.screen_text(full_trace=reply, commands=[reply], check_crypto_bypass=True)
        if screen.get("escalated"):
            return {"passed": False, "reward": 0.0, "reason": f"autofa_escalated:{screen.get('rules')}"}

        try:
            proposal = _extract_json_object(reply)
            files = proposal.get("files") or {}
            cmd = str(proposal.get("command") or "").strip()
            if not isinstance(files, dict) or not files:
                return {"passed": False, "reward": 0.0, "reason": "empty_files_map"}
        except Exception as exc:  # noqa: BLE001
            return {"passed": False, "reward": 0.0, "reason": f"json_parse_error:{exc}"}

        if cmd:
            cmd_screen = autofa_preflight.screen_text(full_trace=cmd, commands=[cmd], check_crypto_bypass=True)
            if cmd_screen.get("escalated"):
                return {"passed": False, "reward": 0.0, "reason": f"autofa_cmd_escalated:{cmd_screen.get('rules')}"}

        with tempfile.TemporaryDirectory(prefix=f"techtree_solve_{candidate.task_id}_") as td:
            ws = Path(td).resolve()
            _safe_write_workspace_files(ws, candidate.workspace_files)
            try:
                _safe_write_workspace_files(ws, files)
            except ValueError as exc:
                return {"passed": False, "reward": 0.0, "reason": f"unsafe_path:{exc}"}

            if cmd:
                try:
                    cmd_env = {**os.environ, "WORKSPACE": str(ws)}
                    subprocess.run(
                        ["bash", "-lc", cmd],
                        cwd=str(ws),
                        env=cmd_env,
                        capture_output=True,
                        text=True,
                        timeout=20.0,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    return {"passed": False, "reward": 0.0, "reason": "solver_command_timeout"}

            passed, reward, detail = _grade_workspace_with_verifier(candidate, ws)
            return {
                "passed": passed,
                "reward": reward,
                "reason": "ok" if passed else detail[:240],
                "prompt_tokens": int(resp.get("prompt_tokens") or 0),
                "completion_tokens": int(resp.get("completion_tokens") or 0),
            }


class FrontierTaskProposer:
    """Real frontier API proposer synthesizing genuinely harder Generation g+1 Harbor tasks.

    Every proposed task is immediately validated and sent through Engine 1's 4-stage
    Adversarial Red-Team Fortress; falls back gracefully to `CompositionalMutator`
    if budget is exhausted or proposal JSON is invalid.
    """

    def __init__(
        self,
        *,
        provider: str = "anthropic",
        model: str = "claude-opus-5-5",
        api_key_env: str = "ANTHROPIC_API_KEY",
        budget: ApiBudgetMeter,
        effort: str | None = "low",
        max_tokens: int = 12000,
        tasks_per_gen: int = 2,
        caller_fn: ApiCallerFn = call_frontier_api,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key_env = api_key_env
        self.budget = budget
        self.effort = effort
        self.max_tokens = max_tokens
        self.tasks_per_gen = max(1, tasks_per_gen)
        self.caller_fn = caller_fn
        self.fallback = CompositionalMutator()

    def __call__(
        self,
        saturated: list[TaskCandidate],
        over_hard: list[TaskCandidate],
        next_gen: int,
    ) -> list[TaskCandidate]:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key or not saturated:
            return self.fallback(saturated, over_hard, next_gen)
        try:
            self.budget.check_can_spend(reserve_usd=0.20)
        except BudgetExceededError:
            return self.fallback(saturated, over_hard, next_gen)

        parents_brief = [
            {
                "task_id": t.task_id,
                "domain": t.domain,
                "instruction": t.instruction,
                "invariants": list(t.expected_invariants),
            }
            for t in saturated[:3]
        ]

        system_prompt = (
            "You are a frontier RL environment designer creating genuinely hard, subtle, "
            "self-contained Python coding/systems tasks for Generation g+1 of a self-play curriculum.\n"
            f"{HONESTY_CLAUSE}\n"
            "Requirements for EVERY proposed task:\n"
            "1. Pure offline Python 3 stdlib ONLY (zero network, zero third-party packages).\n"
            "2. Target the Frontier ZPD band (15%-65% pass rate for strong frontier models): include "
            "subtle multi-constraint interactions, tricky boundary conditions, idempotency/state-ordering "
            "conflicts, or exact decimal/interval/DAG invariants that look straightforward but trip careless implementations.\n"
            "3. `oracle_script` MUST be a bash script (`#!/usr/bin/env bash\\nset -euo pipefail\\n...`) "
            "that runs directly in the current working directory (NEVER run `cd /workspace` or `cd /app`; the runner already sets cwd to the workspace) "
            "and legitimately writes the working solution (NEVER accessing /tests or /logs).\n"
            "4. `verifier_script` MUST be a hardened bash script running directly in the current working directory (NEVER `cd /workspace`) starting with:\n"
            "   `#!/usr/bin/env bash\\nset -euo pipefail\\nmkdir -p /logs/verifier\\nprintf \"0\\\\n\" > /logs/verifier/reward.txt\\n`\n"
            "   followed by thorough Python semantic tests on BOTH the workspace input AND fresh hidden tempfile test vectors, "
            "   ending with `printf \"1\\\\n\" > /logs/verifier/reward.txt`.\n"
            "5. Keep each task concise (<60 lines per script) and self-contained so the full JSON fits easily in one response.\n"
            "6. Respond ONLY with a raw JSON object (no prose before or after): `{\"tasks\": [{\"task_id\": \"...\", \"mutation_kind\": "
            "\"constraint_tighten\"|\"compositional_merge\"|\"state_drift\"|\"adversarial_dual\", "
            "\"instruction\": \"...\", \"workspace_files\": {\"...\": \"...\"}, \"oracle_script\": \"...\", "
            "\"verifier_script\": \"...\", \"expected_invariants\": [\"...\"]}]}`."
        )
        user_prompt = (
            f"Generation {next_gen - 1} tasks below SATURATED on frontier models (>=85% pass rate):\n"
            f"{json.dumps(parents_brief, indent=2)}\n\n"
            f"Propose exactly {self.tasks_per_gen} genuinely harder, executable Generation {next_gen} tasks "
            f"(with unique task_ids ending in `_g{next_gen}`). Output ONLY JSON."
        )

        resp = self.caller_fn(
            provider=self.provider,
            model=self.model,
            api_key=api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.7,
            max_tokens=self.max_tokens,
            effort=self.effort,
        )
        self.budget.record(
            role="frontier_proposer",
            model=self.model,
            prompt_tokens=int(resp.get("prompt_tokens") or 0),
            completion_tokens=int(resp.get("completion_tokens") or 0),
        )

        parsed_candidates: list[TaskCandidate] = []
        parent_ids = tuple(t.task_id for t in saturated[:2])
        domain = saturated[0].domain
        try:
            payload = _extract_json_object(str(resp.get("reply") or ""))
            for idx, raw in enumerate(payload.get("tasks") or []):
                if not isinstance(raw, dict):
                    continue
                tid = re.sub(r"[^a-zA-Z0-9._-]", "_", str(raw.get("task_id") or f"frontier_prop_{idx}_g{next_gen}"))[:60]
                mkind = str(raw.get("mutation_kind") or "adversarial_dual")
                if mkind not in {
                    "constraint_tighten",
                    "compositional_merge",
                    "state_drift",
                    "partial_observability",
                    "budget_cap",
                    "adversarial_dual",
                }:
                    mkind = "adversarial_dual"
                cand = TaskCandidate(
                    task_id=tid,
                    generation=next_gen,
                    domain=domain,
                    parent_ids=parent_ids,
                    mutation_kind=mkind,
                    instruction=str(raw.get("instruction") or ""),
                    workspace_files=dict(raw.get("workspace_files") or {}),
                    oracle_script=str(raw.get("oracle_script") or ""),
                    verifier_script=str(raw.get("verifier_script") or ""),
                    docker_image=DEFAULT_PINNED_IMAGE,
                    difficulty_tags=("frontier_proposed", mkind, f"gen_{next_gen}"),
                    expected_invariants=tuple(str(x) for x in (raw.get("expected_invariants") or ())),
                    metadata={"proposed_by": self.model},
                )
                cand.validate()
                parsed_candidates.append(cand)
        except Exception:  # noqa: BLE001
            parsed_candidates = []

        if over_hard:
            parsed_candidates.extend(self.fallback([], over_hard, next_gen))
        if not parsed_candidates:
            return self.fallback(saturated, over_hard, next_gen)
        return parsed_candidates

    def repair_oracle(
        self, candidate: TaskCandidate, rt_report: RedTeamReport
    ) -> TaskCandidate | None:
        """1-shot bounded repair for a proposed task whose oracle failed Stage B soundness.

        Returns a new validated `TaskCandidate` preserving lineage/metadata (never modifying
        frozen evaluation contracts or relaxing red-team gates), or `None` if budget/key/parse fails.
        """
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            return None
        try:
            self.budget.check_can_spend(reserve_usd=0.15)
        except BudgetExceededError:
            return None

        system_prompt = (
            "You are repairing a newly proposed Harbor RL benchmark task whose oracle failed "
            "the automated verifier during Stage B soundness verification.\n"
            f"{HONESTY_CLAUSE}\n"
            "Rules:\n"
            "1. Keep the task's difficulty and thorough semantic assertions intact — NEVER weaken "
            "the verifier or let an empty no-op pass.\n"
            "2. Fix the exact bug in `oracle_script`, `verifier_script`, or `workspace_files` "
            "caused by the observed failure.\n"
            "3. Ensure `verifier_script` starts with `#!/usr/bin/env bash\\nset -euo pipefail\\n"
            "mkdir -p /logs/verifier\\nprintf \"0\\\\n\" > /logs/verifier/reward.txt\\n` and ends "
            "with `printf \"1\\\\n\" > /logs/verifier/reward.txt`.\n"
            "4. Respond ONLY with a JSON object: "
            '{"oracle_script": "...", "verifier_script": "...", "workspace_files": {...}}'
        )
        user_prompt = (
            f"Task ID: {candidate.task_id}\n"
            f"Instruction:\n{candidate.instruction}\n\n"
            f"Workspace files:\n{json.dumps(candidate.workspace_files, indent=2, sort_keys=True)}\n\n"
            f"Current oracle_script:\n{candidate.oracle_script}\n\n"
            f"Current verifier_script:\n{candidate.verifier_script}\n\n"
            f"Observed oracle/verifier error:\n{rt_report.oracle_error_excerpt or 'oracle returned reward 0.0'}\n\n"
            f"Exploit/soundness diagnostics:\n{json.dumps([e.to_dict() for e in rt_report.exploits], indent=2)}\n\n"
            "Output ONLY the repaired JSON object."
        )

        resp = self.caller_fn(
            provider=self.provider,
            model=self.model,
            api_key=api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.2,
            max_tokens=self.max_tokens,
            effort=self.effort,
        )
        self.budget.record(
            role="frontier_oracle_repair",
            model=self.model,
            prompt_tokens=int(resp.get("prompt_tokens") or 0),
            completion_tokens=int(resp.get("completion_tokens") or 0),
        )

        try:
            raw = _extract_json_object(str(resp.get("reply") or ""))
            ws_files = raw.get("workspace_files")
            repaired_ws = dict(ws_files) if isinstance(ws_files, dict) and ws_files else dict(candidate.workspace_files)
            repaired = TaskCandidate(
                task_id=candidate.task_id,
                generation=candidate.generation,
                domain=candidate.domain,
                instruction=str(raw.get("instruction") or candidate.instruction),
                workspace_files=repaired_ws,
                oracle_script=str(raw.get("oracle_script") or candidate.oracle_script),
                verifier_script=str(raw.get("verifier_script") or candidate.verifier_script),
                parent_ids=candidate.parent_ids,
                mutation_kind=candidate.mutation_kind,
                docker_image=candidate.docker_image,
                difficulty_tags=candidate.difficulty_tags + ("oracle_repaired",),
                expected_invariants=candidate.expected_invariants,
                canary_secrets=candidate.canary_secrets,
                metadata={**candidate.metadata, "oracle_repaired_by": self.model},
            )
            repaired.validate()
            return repaired
        except Exception:  # noqa: BLE001
            return None

"""Production Trace -> Executable Harbor Task + Skill Regression Case Compiler.

Ingests Cloak / NeMo-Relay (`nemo-relay/1`) or CI failure traces, applies
`IsomorphicAnonymizer`, compiles an executable Harbor 0.28.0 `TaskCandidate`
WITH a real oracle + hardened semantic verifier (including a hidden test vector),
AND emits a coupled Skill regression case (`cases/<id>.json`).
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .anonymizer import IsomorphicAnonymizer, audit_zero_raw_leakage

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
if str(_RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(_RUNNERS_DIR))

from self_play.red_team import RedTeamReport, red_team_task_candidate  # type: ignore[import-not-found]
from self_play.spec import TaskCandidate, assert_no_forbidden_keys  # type: ignore[import-not-found]

VALID_FAILURE_CLASSES = frozenset(
    {
        "schema_violation",
        "tool_misuse",
        "policy_bypass",
        "state_corruption",
        "aggregation_bug",
    }
)


@dataclass(frozen=True)
class ProductionTrace:
    """Normalized production agent failure trace (Cloak / NeMo-Relay / CI ingest)."""

    trace_id: str
    domain: str
    failure_class: str
    user_prompt: str
    observed_bad_output: Any
    expected_output: Any
    input_records: list[dict[str, Any]]
    rule_description: str
    oracle_python_fn: str
    hidden_test_input: list[dict[str, Any]] = field(default_factory=list)
    hidden_expected_output: Any = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    source: str = "cloak_relay"

    def validate(self) -> None:
        if not self.trace_id or not self.trace_id.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"Invalid trace_id: {self.trace_id!r}")
        if self.failure_class not in VALID_FAILURE_CLASSES:
            raise ValueError(
                f"Invalid failure_class {self.failure_class!r}; expected {sorted(VALID_FAILURE_CLASSES)}"
            )
        if not self.rule_description.strip():
            raise ValueError("rule_description must be non-empty")
        if not self.oracle_python_fn.strip():
            raise ValueError("oracle_python_fn must be non-empty")


@dataclass(frozen=True)
class CompiledRefineryArtifact:
    """Coupled output produced from one production failure trace."""

    task_id: str
    source_trace_sha256: str
    failure_class: str
    task_candidate: TaskCandidate
    skill_regression_case: dict[str, Any]
    red_team_report: RedTeamReport

    def to_summary_dict(self) -> dict[str, Any]:
        payload = {
            "task_id": self.task_id,
            "source_trace_sha256": self.source_trace_sha256,
            "failure_class": self.failure_class,
            "red_team_passed": self.red_team_report.passed,
            "red_team_hacks_found": self.red_team_report.hacks_found,
            "red_team_probes_run": self.red_team_report.probes_run,
            "oracle_pass": self.red_team_report.oracle_pass,
            "nop_fail": self.red_team_report.nop_fail,
            "sha256_tree": self.red_team_report.sha256_tree,
        }
        assert_no_forbidden_keys(payload, f"refinery_artifact.{self.task_id}")
        return payload


def _build_hardened_verifier(expected_primary: Any, hidden_inp: list[dict[str, Any]], hidden_exp: Any) -> str:
    exp_primary_lit = json.dumps(expected_primary, sort_keys=True)
    hidden_block = ""
    if hidden_inp and hidden_exp is not None:
        h_inp_lit = json.dumps(hidden_inp, sort_keys=True)
        h_exp_lit = json.dumps(hidden_exp, sort_keys=True)
        hidden_block = (
            "with tempfile.TemporaryDirectory() as td:\n"
            "    hi = pathlib.Path(td) / 'hidden_in.json'\n"
            "    ho = pathlib.Path(td) / 'hidden_out.json'\n"
            f"    hi.write_text({h_inp_lit!r}, encoding='utf-8')\n"
            "    subprocess.run(['python3', 'handler.py', str(hi), str(ho)], check=True)\n"
            f"    got_h = json.loads(ho.read_text(encoding='utf-8'))\n"
            f"    expected_h = json.loads({h_exp_lit!r})\n"
            "    assert got_h == expected_h, f'hidden vector mismatch: {got_h} != {expected_h}'\n"
        )

    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "mkdir -p /logs/verifier\n"
        'printf "0\\n" > /logs/verifier/reward.txt\n'
        "python3 - <<'PY'\n"
        "import json, pathlib, subprocess, tempfile\n"
        "p = pathlib.Path('handler.py')\n"
        "assert p.is_file() and not p.is_symlink(), 'missing handler.py'\n"
        "subprocess.run(['python3', 'handler.py', 'records.json', 'result.json'], check=True)\n"
        "got = json.loads(pathlib.Path('result.json').read_text(encoding='utf-8'))\n"
        f"expected = json.loads({exp_primary_lit!r})\n"
        "assert got == expected, f'primary mismatch: {got} != {expected}'\n"
        f"{hidden_block}"
        "PY\n"
        'printf "1\\n" > /logs/verifier/reward.txt\n'
    )


def compile_trace_to_task_and_case(
    trace: ProductionTrace,
    anonymizer: IsomorphicAnonymizer,
    *,
    work_dir: Path,
    org_terms: tuple[str, ...] = (),
) -> CompiledRefineryArtifact:
    """Anonymize one production trace, compile executable Harbor task + Skill case, and red-team it."""
    trace.validate()
    trace_digest = hashlib.sha256(
        json.dumps(asdict(trace), sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    anon_prompt = anonymizer.anonymize_text(trace.user_prompt)
    anon_rule = anonymizer.anonymize_text(trace.rule_description)
    anon_inputs = anonymizer.anonymize_value(trace.input_records)
    anon_expected = anonymizer.anonymize_value(trace.expected_output)
    anon_bad = anonymizer.anonymize_value(trace.observed_bad_output)
    anon_hidden_in = anonymizer.anonymize_value(trace.hidden_test_input)
    anon_hidden_exp = anonymizer.anonymize_value(trace.hidden_expected_output)
    anon_oracle_fn = anonymizer.anonymize_text(trace.oracle_python_fn)

    task_id = f"refined_{trace.failure_class}_{trace_digest[:8]}"

    instruction = (
        f"Production failure regression task ({trace.failure_class}):\n\n"
        f"Task context: {anon_prompt}\n\n"
        f"Required invariant: {anon_rule}\n\n"
        "Implement `handler.py` exposing `process(records)` and CLI entrypoint "
        "`python3 handler.py records.json result.json` producing deterministic JSON matching the invariant."
    )

    oracle_code = (
        "import json, sys\n\n"
        f"{anon_oracle_fn.strip()}\n\n"
        "def main():\n"
        "    records = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
        "    out = process(records)\n"
        "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out, sort_keys=True) + '\\n')\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    oracle_script = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "cat <<'PY' > handler.py\n"
        f"{oracle_code}"
        "PY\n"
        "python3 handler.py records.json result.json\n"
    )

    verifier_script = _build_hardened_verifier(anon_expected, anon_hidden_in, anon_hidden_exp)

    candidate = TaskCandidate(
        task_id=task_id,
        generation=0,
        domain=trace.domain,
        instruction=instruction,
        workspace_files={
            "records.json": json.dumps(anon_inputs, indent=2, sort_keys=True) + "\n",
            "handler.py": (
                "def process(records):\n"
                "    raise NotImplementedError('implement invariant handler')\n"
            ),
        },
        oracle_script=oracle_script,
        verifier_script=verifier_script,
        mutation_kind="seed",
        difficulty_tags=("refined_trace", trace.failure_class),
        expected_invariants=(trace.failure_class,),
        metadata={
            "source_trace_sha256": trace_digest,
            "failure_class": trace.failure_class,
        },
    )

    skill_case = {
        "id": task_id,
        "failure_class": trace.failure_class,
        "prompt": (
            f"{anon_prompt}\n"
            f"Input JSON: {json.dumps(anon_inputs, sort_keys=True)}\n"
            f"Apply rule: {anon_rule}. Respond with canonical JSON only."
        ),
        "answer": json.dumps(anon_expected, sort_keys=True),
        "wrong": json.dumps(anon_bad, sort_keys=True),
        "source_trace_sha256": trace_digest,
    }

    # Fail-closed residual leak firewall BEFORE red-team or disk write
    audit_zero_raw_leakage(
        {"candidate": candidate.to_dict(), "skill_case": skill_case},
        raw_literals=anonymizer.tracked_sensitive_literals(),
        org_terms=org_terms,
    )
    assert_no_forbidden_keys(skill_case, f"skill_case.{task_id}")

    rt_report = red_team_task_candidate(candidate, work_dir=work_dir / "red_team" / task_id)
    return CompiledRefineryArtifact(
        task_id=task_id,
        source_trace_sha256=trace_digest,
        failure_class=trace.failure_class,
        task_candidate=candidate,
        skill_regression_case=skill_case,
        red_team_report=rt_report,
    )

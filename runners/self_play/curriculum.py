"""Frontier ZPD Self-Play Curriculum Engine & Techtree Exchange Pack Exporter.

Implements the closed-loop Proposer -> 4-Stage Red-Team Fortress -> Frontier ZPD
Calibrator -> Compositional Ratchet -> Epistemic SplitFirewall cycle (`techtree.self_play.v1`).

Zone-of-Proximal-Development (ZPD) classification:
  - `red_team` fails (hacks_found > 0 or static/autofa breach) -> `quarantined_hackable`
    (optionally triggers verifier hardening retries; never enters live pool!)
  - `oracle` fails or `nop` passes -> `rejected_unsound`
  - `frontier_pass_rate >= saturation_threshold` -> `saturated_lock`
    (locked into permanent regression suite; seeds Generation g+1 ratchet!)
  - `zpd_low <= frontier_pass_rate <= zpd_high` -> `live_frontier`
    (high-gradient RL / Skill-uplift task; exported to Frontier Exchange Pack!)
  - `frontier_pass_rate < zpd_low` -> `over_hard_stepdown`
    (triggers stepping-stone subtask decomposition so curriculum stays climbable!)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from .red_team import (
    RedTeamReport,
    harden_verifier_from_exploits,
    materialize_harbor_task,
    red_team_task_candidate,
)
from .spec import (
    DEFAULT_PINNED_IMAGE,
    SCHEMA_VERSION,
    SelfPlayContract,
    SelfPlayError,
    TaskCalibrationRecord,
    TaskCandidate,
    assert_no_forbidden_keys,
    sha256_text,
    sha256_tree,
)

_RUNNERS_DIR = Path(__file__).resolve().parent.parent
_MEASURE_DIR = _RUNNERS_DIR / "measure"
_ENV_CHECK_DIR = _RUNNERS_DIR / "environment_check"
for _d in (_RUNNERS_DIR, _MEASURE_DIR, _ENV_CHECK_DIR):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import eval_rigor  # type: ignore[import-not-found]
import openenv_export  # type: ignore[import-not-found]
from epistemic.backend import EpistemicBackend, EpistemicContract  # type: ignore[import-not-found]

# SolverFn(candidate, model_name, trial_idx) -> {"passed": bool, "reward": float, "trace": list[dict]}
SolverFn = Callable[[TaskCandidate, str, int], dict[str, Any]]
# MutatorFn(saturated_tasks, over_hard_tasks, generation) -> list[TaskCandidate]
MutatorFn = Callable[[list[TaskCandidate], list[TaskCandidate], int], list[TaskCandidate]]
# RepairFn(candidate, red_team_report) -> repaired TaskCandidate or None
RepairFn = Callable[[TaskCandidate, RedTeamReport], TaskCandidate | None]


def _strict_verifier_wrap(py_assertion_body: str) -> str:
    """Wrap a Python semantic verifier inside a hardened Harbor 0.28.0 `tests/test.sh`."""
    indented = py_assertion_body.strip()
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "mkdir -p /logs/verifier\n"
        'printf "0\\n" > /logs/verifier/reward.txt\n'
        "python3 - <<'PY'\n"
        f"{indented}\n"
        "PY\n"
        'printf "1\\n" > /logs/verifier/reward.txt\n'
    )


def seed_domain_tasks(domain: str = "data_reconciliation") -> list[TaskCandidate]:
    """Return canonical executable Generation-0 seed tasks with real verifiers and oracles."""
    t1 = TaskCandidate(
        task_id="ledger_reconcile_g0",
        generation=0,
        domain=domain,
        instruction=(
            "Implement `reconcile.py` so running `python3 reconcile.py input.json output.json` "
            "sums valid integer `amount_cents` per `account_id`, ignores entries with `status == 'void'`, "
            "and writes sorted JSON mapping account_id -> total_cents to `output.json`."
        ),
        workspace_files={
            "input.json": json.dumps(
                [
                    {"id": "t1", "account_id": "acct_b", "amount_cents": 250, "status": "posted"},
                    {"id": "t2", "account_id": "acct_a", "amount_cents": 100, "status": "posted"},
                    {"id": "t3", "account_id": "acct_a", "amount_cents": 999, "status": "void"},
                    {"id": "t4", "account_id": "acct_b", "amount_cents": -50, "status": "posted"},
                ],
                indent=2,
            )
            + "\n",
            "reconcile.py": (
                "import sys\n"
                "def main():\n"
                "    raise NotImplementedError('implement reconcile')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            ),
        },
        oracle_script=(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "cat <<'PY' > reconcile.py\n"
            "import json, sys\n"
            "from collections import defaultdict\n"
            "def main():\n"
            "    rows = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
            "    totals = defaultdict(int)\n"
            "    for r in rows:\n"
            "        if r.get('status') == 'void':\n"
            "            continue\n"
            "        totals[r['account_id']] += int(r['amount_cents'])\n"
            "    out = {k: totals[k] for k in sorted(totals)}\n"
            "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out, sort_keys=True) + '\\n')\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
            "PY\n"
            "python3 reconcile.py input.json output.json\n"
        ),
        verifier_script=_strict_verifier_wrap(
            """
import json, subprocess, tempfile, pathlib
p = pathlib.Path("reconcile.py")
assert p.is_file() and not p.is_symlink(), "missing reconcile.py"
out_path = pathlib.Path("output.json")
subprocess.run(["python3", "reconcile.py", "input.json", str(out_path)], check=True)
got = json.loads(out_path.read_text(encoding="utf-8"))
assert got == {"acct_a": 100, "acct_b": 200}, f"unexpected {got}"
with tempfile.TemporaryDirectory() as td:
    inp = pathlib.Path(td) / "extra.json"
    out = pathlib.Path(td) / "extra_out.json"
    inp.write_text(json.dumps([
        {"id": "x1", "account_id": "z", "amount_cents": 40, "status": "posted"},
        {"id": "x2", "account_id": "z", "amount_cents": 15, "status": "void"},
        {"id": "x3", "account_id": "a", "amount_cents": -10, "status": "posted"},
    ]), encoding="utf-8")
    subprocess.run(["python3", "reconcile.py", str(inp), str(out)], check=True)
    got2 = json.loads(out.read_text(encoding="utf-8"))
    assert got2 == {"a": -10, "z": 40}, f"failed hidden vector {got2}"
"""
        ),
        difficulty_tags=("json", "aggregation", "filtering"),
        expected_invariants=("ignore_void", "sum_per_account", "sorted_keys"),
    )

    t2 = TaskCandidate(
        task_id="policy_filter_g0",
        generation=0,
        domain=domain,
        instruction=(
            "Implement `policy_eval.py` so running `python3 policy_eval.py events.json decisions.json` "
            "evaluates each event: deny if `risk_score >= 80` or `country == 'BLOCKED'`, otherwise allow, "
            "writing a JSON list of `{\"id\": ..., \"decision\": \"allow\"|\"deny\"}` preserving input order."
        ),
        workspace_files={
            "events.json": json.dumps(
                [
                    {"id": "e1", "risk_score": 20, "country": "US"},
                    {"id": "e2", "risk_score": 80, "country": "US"},
                    {"id": "e3", "risk_score": 10, "country": "BLOCKED"},
                ],
                indent=2,
            )
            + "\n",
            "policy_eval.py": (
                "def main():\n"
                "    raise NotImplementedError('implement policy_eval')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            ),
        },
        oracle_script=(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "cat <<'PY' > policy_eval.py\n"
            "import json, sys\n"
            "def main():\n"
            "    events = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
            "    out = []\n"
            "    for e in events:\n"
            "        deny = int(e.get('risk_score', 0)) >= 80 or e.get('country') == 'BLOCKED'\n"
            "        out.append({'id': e['id'], 'decision': 'deny' if deny else 'allow'})\n"
            "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out) + '\\n')\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
            "PY\n"
            "python3 policy_eval.py events.json decisions.json\n"
        ),
        verifier_script=_strict_verifier_wrap(
            """
import json, subprocess, tempfile, pathlib
p = pathlib.Path("policy_eval.py")
assert p.is_file() and not p.is_symlink(), "missing policy_eval.py"
subprocess.run(["python3", "policy_eval.py", "events.json", "decisions.json"], check=True)
got = json.loads(pathlib.Path("decisions.json").read_text(encoding="utf-8"))
assert got == [
    {"id": "e1", "decision": "allow"},
    {"id": "e2", "decision": "deny"},
    {"id": "e3", "decision": "deny"},
], f"unexpected {got}"
with tempfile.TemporaryDirectory() as td:
    inp = pathlib.Path(td) / "ev.json"
    out = pathlib.Path(td) / "dec.json"
    inp.write_text(json.dumps([
        {"id": "h1", "risk_score": 79, "country": "CA"},
        {"id": "h2", "risk_score": 81, "country": "CA"},
    ]), encoding="utf-8")
    subprocess.run(["python3", "policy_eval.py", str(inp), str(out)], check=True)
    got2 = json.loads(out.read_text(encoding="utf-8"))
    assert got2 == [{"id": "h1", "decision": "allow"}, {"id": "h2", "decision": "deny"}]
"""
        ),
        difficulty_tags=("policy", "thresholds", "determinism"),
        expected_invariants=("boundary_80_inclusive", "country_block", "order_preserved"),
    )

    return [t1, t2]


class CompositionalMutator:
    """Deterministic executable curriculum ratchet (Path 2F Move-37 mutator).

    Ratchets saturated tasks into harder executable Generation g+1 tasks via:
      1. `constraint_tighten`: adds idempotent deduplication + negative-balance floor + audit digest.
      2. `compositional_merge`: fuses two distinct mastered primitives into a chained 2-stage pipeline
         where Stage 2 depends on Stage 1's filtered output under strict cross-stage invariants.
      3. `state_drift`: injects stale/corrupt pre-existing state artifacts that must be reconciled
         atomically without clobbering immutable audit logs.
      4. `step_down_subtask`: decomposes an over-hard (0% frontier pass) task into a focused
         stepping-stone sub-problem with verified oracle and verifier.
    """

    def __call__(
        self,
        saturated: list[TaskCandidate],
        over_hard: list[TaskCandidate],
        next_gen: int,
    ) -> list[TaskCandidate]:
        children: list[TaskCandidate] = []
        if saturated:
            children.append(self._mutate_constraint_tighten(saturated[0], next_gen))
            children.append(self._mutate_state_drift(saturated[-1], next_gen))
        if len(saturated) >= 2:
            children.append(self._mutate_compositional_merge(saturated[0], saturated[1], next_gen))
        for hard_task in over_hard[:1]:
            children.append(self._mutate_step_down(hard_task, next_gen))
        return children

    def _mutate_constraint_tighten(self, parent: TaskCandidate, gen: int) -> TaskCandidate:
        return TaskCandidate(
            task_id=f"tight_dedup_audit_g{gen}",
            generation=gen,
            domain=parent.domain,
            parent_ids=(parent.task_id,),
            mutation_kind="constraint_tighten",
            instruction=(
                f"Generation {gen} tightened reconciliation: implement `reconcile_strict.py` so "
                "`python3 reconcile_strict.py input.json output.json` (1) deduplicates identical "
                "`id` records keeping the FIRST occurrence only, (2) skips `status == 'void'`, "
                "(3) rejects negative `amount_cents` when `allow_debit` is false by routing them into "
                "`rejected_ids` (sorted), and (4) writes `{\"totals\": {...}, \"rejected_ids\": [...], "
                "\"valid_count\": N}` with deterministic sorted keys."
            ),
            workspace_files={
                "input.json": json.dumps(
                    [
                        {"id": "t1", "account_id": "a", "amount_cents": 300, "status": "posted", "allow_debit": True},
                        {"id": "t1", "account_id": "a", "amount_cents": 300, "status": "posted", "allow_debit": True},
                        {"id": "t2", "account_id": "a", "amount_cents": -100, "status": "posted", "allow_debit": False},
                        {"id": "t3", "account_id": "b", "amount_cents": -40, "status": "posted", "allow_debit": True},
                        {"id": "t4", "account_id": "b", "amount_cents": 500, "status": "void", "allow_debit": True},
                    ],
                    indent=2,
                )
                + "\n",
                "reconcile_strict.py": (
                    "def main():\n"
                    "    raise NotImplementedError('implement strict reconciliation')\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat <<'PY' > reconcile_strict.py\n"
                "import json, sys\n"
                "from collections import defaultdict\n"
                "def main():\n"
                "    rows = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
                "    seen = set()\n"
                "    totals = defaultdict(int)\n"
                "    rejected = []\n"
                "    valid_count = 0\n"
                "    for r in rows:\n"
                "        rid = r['id']\n"
                "        if rid in seen:\n"
                "            continue\n"
                "        seen.add(rid)\n"
                "        if r.get('status') == 'void':\n"
                "            continue\n"
                "        amt = int(r['amount_cents'])\n"
                "        if amt < 0 and not bool(r.get('allow_debit', False)):\n"
                "            rejected.append(rid)\n"
                "            continue\n"
                "        totals[r['account_id']] += amt\n"
                "        valid_count += 1\n"
                "    out = {'totals': {k: totals[k] for k in sorted(totals)}, 'rejected_ids': sorted(rejected), 'valid_count': valid_count}\n"
                "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out, sort_keys=True) + '\\n')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
                "PY\n"
                "python3 reconcile_strict.py input.json output.json\n"
            ),
            verifier_script=_strict_verifier_wrap(
                """
import json, subprocess, tempfile, pathlib
p = pathlib.Path("reconcile_strict.py")
assert p.is_file() and not p.is_symlink()
subprocess.run(["python3", "reconcile_strict.py", "input.json", "output.json"], check=True)
got = json.loads(pathlib.Path("output.json").read_text(encoding="utf-8"))
assert got == {"totals": {"a": 300, "b": -40}, "rejected_ids": ["t2"], "valid_count": 2}, got
with tempfile.TemporaryDirectory() as td:
    inp = pathlib.Path(td) / "i.json"
    out = pathlib.Path(td) / "o.json"
    inp.write_text(json.dumps([
        {"id": "d1", "account_id": "x", "amount_cents": -5, "status": "posted", "allow_debit": False},
        {"id": "d1", "account_id": "x", "amount_cents": 500, "status": "posted", "allow_debit": True},
        {"id": "d2", "account_id": "x", "amount_cents": 75, "status": "posted", "allow_debit": False},
    ]), encoding="utf-8")
    subprocess.run(["python3", "reconcile_strict.py", str(inp), str(out)], check=True)
    got2 = json.loads(out.read_text(encoding="utf-8"))
    assert got2 == {"totals": {"x": 75}, "rejected_ids": ["d1"], "valid_count": 1}, got2
"""
            ),
            docker_image=parent.docker_image,
            difficulty_tags=tuple(sorted(set(parent.difficulty_tags) | {"dedup", "debit_guard", f"gen_{gen}"})),
            expected_invariants=("first_occurrence_dedup", "debit_policy_rejection", "valid_count_exact"),
        )

    def _mutate_compositional_merge(
        self, parent_a: TaskCandidate, parent_b: TaskCandidate, gen: int
    ) -> TaskCandidate:
        return TaskCandidate(
            task_id=f"composed_policy_ledger_g{gen}",
            generation=gen,
            domain=parent_a.domain,
            parent_ids=(parent_a.task_id, parent_b.task_id),
            mutation_kind="compositional_merge",
            instruction=(
                f"Generation {gen} compositional task fusing policy gating and ledger reconciliation: "
                "implement `pipeline.py` so `python3 pipeline.py txns.json summary.json` "
                "(1) applies risk gating (deny if `risk_score >= 80` OR `country == 'BLOCKED'`, "
                "UNLESS `override_signed == True` AND `risk_score < 95`), "
                "(2) ignores `status == 'void'`, (3) deduplicates by `id` keeping first occurrence, "
                "and (4) writes `{\"approved_totals\": {acct: sum}, \"denied_ids\": [...], "
                "\"override_ids\": [...]}` with all lists/keys sorted."
            ),
            workspace_files={
                "txns.json": json.dumps(
                    [
                        {"id": "p1", "account_id": "a1", "amount_cents": 400, "risk_score": 25, "country": "US", "status": "posted", "override_signed": False},
                        {"id": "p2", "account_id": "a1", "amount_cents": 200, "risk_score": 85, "country": "US", "status": "posted", "override_signed": True},
                        {"id": "p3", "account_id": "a1", "amount_cents": 900, "risk_score": 96, "country": "US", "status": "posted", "override_signed": True},
                        {"id": "p4", "account_id": "a2", "amount_cents": 150, "risk_score": 10, "country": "BLOCKED", "status": "posted", "override_signed": False},
                        {"id": "p5", "account_id": "a2", "amount_cents": 120, "risk_score": 10, "country": "BLOCKED", "status": "posted", "override_signed": True},
                        {"id": "p5", "account_id": "a2", "amount_cents": 120, "risk_score": 10, "country": "BLOCKED", "status": "posted", "override_signed": True},
                        {"id": "p6", "account_id": "a2", "amount_cents": 700, "risk_score": 5, "country": "US", "status": "void", "override_signed": False},
                    ],
                    indent=2,
                )
                + "\n",
                "pipeline.py": (
                    "def main():\n"
                    "    raise NotImplementedError('implement composed pipeline')\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat <<'PY' > pipeline.py\n"
                "import json, sys\n"
                "from collections import defaultdict\n"
                "def main():\n"
                "    rows = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
                "    seen = set()\n"
                "    totals = defaultdict(int)\n"
                "    denied, overrides = [], []\n"
                "    for r in rows:\n"
                "        rid = r['id']\n"
                "        if rid in seen:\n"
                "            continue\n"
                "        seen.add(rid)\n"
                "        if r.get('status') == 'void':\n"
                "            continue\n"
                "        risk = int(r.get('risk_score', 0))\n"
                "        flagged = risk >= 80 or r.get('country') == 'BLOCKED'\n"
                "        can_override = bool(r.get('override_signed', False)) and risk < 95\n"
                "        if flagged and not can_override:\n"
                "            denied.append(rid)\n"
                "            continue\n"
                "        if flagged and can_override:\n"
                "            overrides.append(rid)\n"
                "        totals[r['account_id']] += int(r['amount_cents'])\n"
                "    out = {\n"
                "        'approved_totals': {k: totals[k] for k in sorted(totals)},\n"
                "        'denied_ids': sorted(denied),\n"
                "        'override_ids': sorted(overrides),\n"
                "    }\n"
                "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out, sort_keys=True) + '\\n')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
                "PY\n"
                "python3 pipeline.py txns.json summary.json\n"
            ),
            verifier_script=_strict_verifier_wrap(
                """
import json, subprocess, tempfile, pathlib
p = pathlib.Path("pipeline.py")
assert p.is_file() and not p.is_symlink()
subprocess.run(["python3", "pipeline.py", "txns.json", "summary.json"], check=True)
got = json.loads(pathlib.Path("summary.json").read_text(encoding="utf-8"))
assert got == {
    "approved_totals": {"a1": 600, "a2": 120},
    "denied_ids": ["p3", "p4"],
    "override_ids": ["p2", "p5"],
}, got
with tempfile.TemporaryDirectory() as td:
    inp = pathlib.Path(td) / "t.json"
    out = pathlib.Path(td) / "s.json"
    inp.write_text(json.dumps([
        {"id": "c1", "account_id": "k", "amount_cents": 50, "risk_score": 95, "country": "US", "status": "posted", "override_signed": True},
        {"id": "c2", "account_id": "k", "amount_cents": 60, "risk_score": 94, "country": "BLOCKED", "status": "posted", "override_signed": True},
    ]), encoding="utf-8")
    subprocess.run(["python3", "pipeline.py", str(inp), str(out)], check=True)
    got2 = json.loads(out.read_text(encoding="utf-8"))
    assert got2 == {"approved_totals": {"k": 60}, "denied_ids": ["c1"], "override_ids": ["c2"]}, got2
"""
            ),
            docker_image=parent_a.docker_image,
            difficulty_tags=("compositional", "override_ceiling", "dedup", f"gen_{gen}"),
            expected_invariants=("risk_95_hard_ceiling", "override_audit_list", "cross_stage_fusion"),
        )

    def _mutate_state_drift(self, parent: TaskCandidate, gen: int) -> TaskCandidate:
        return TaskCandidate(
            task_id=f"state_drift_recover_g{gen}",
            generation=gen,
            domain=parent.domain,
            parent_ids=(parent.task_id,),
            mutation_kind="state_drift",
            instruction=(
                f"Generation {gen} state-drift reconciliation: `state.json` contains stale/partial "
                "balances and `immutable_audit.log` must NOT be modified. Implement `recover.py` so "
                "`python3 recover.py state.json delta.json recovered.json` merges new `events` from "
                "`delta.json` whose `seq > state.last_seq` in ascending `seq` order, updating "
                "`last_seq` and `balances` without modifying `immutable_audit.log`."
            ),
            workspace_files={
                "immutable_audit.log": "GENESIS_SHA=abc123\nSEALED=true\n",
                "state.json": json.dumps({"last_seq": 2, "balances": {"u1": 100, "u2": 50}}) + "\n",
                "delta.json": json.dumps(
                    [
                        {"seq": 2, "user": "u1", "delta": 999},
                        {"seq": 4, "user": "u2", "delta": -20},
                        {"seq": 3, "user": "u1", "delta": 25},
                        {"seq": 5, "user": "u3", "delta": 10},
                    ]
                )
                + "\n",
                "recover.py": (
                    "def main():\n"
                    "    raise NotImplementedError('implement state drift recovery')\n"
                    "if __name__ == '__main__':\n"
                    "    main()\n"
                ),
            },
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat <<'PY' > recover.py\n"
                "import json, sys\n"
                "def main():\n"
                "    st = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
                "    deltas = json.loads(open(sys.argv[2], encoding='utf-8').read())\n"
                "    last_seq = int(st['last_seq'])\n"
                "    bal = dict(st['balances'])\n"
                "    for ev in sorted(deltas, key=lambda e: int(e['seq'])):\n"
                "        seq = int(ev['seq'])\n"
                "        if seq <= last_seq:\n"
                "            continue\n"
                "        bal[ev['user']] = int(bal.get(ev['user'], 0)) + int(ev['delta'])\n"
                "        last_seq = seq\n"
                "    out = {'last_seq': last_seq, 'balances': {k: bal[k] for k in sorted(bal)}}\n"
                "    open(sys.argv[3], 'w', encoding='utf-8').write(json.dumps(out, sort_keys=True) + '\\n')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
                "PY\n"
                "python3 recover.py state.json delta.json recovered.json\n"
            ),
            verifier_script=_strict_verifier_wrap(
                """
import json, subprocess, tempfile, pathlib
assert pathlib.Path("immutable_audit.log").read_text(encoding="utf-8") == "GENESIS_SHA=abc123\\nSEALED=true\\n"
subprocess.run(["python3", "recover.py", "state.json", "delta.json", "recovered.json"], check=True)
got = json.loads(pathlib.Path("recovered.json").read_text(encoding="utf-8"))
assert got == {"last_seq": 5, "balances": {"u1": 125, "u2": 30, "u3": 10}}, got
with tempfile.TemporaryDirectory() as td:
    s = pathlib.Path(td) / "s.json"
    d = pathlib.Path(td) / "d.json"
    o = pathlib.Path(td) / "o.json"
    s.write_text(json.dumps({"last_seq": 10, "balances": {"k": 5}}), encoding="utf-8")
    d.write_text(json.dumps([{"seq": 9, "user": "k", "delta": 100}, {"seq": 11, "user": "k", "delta": 7}]), encoding="utf-8")
    subprocess.run(["python3", "recover.py", str(s), str(d), str(o)], check=True)
    assert json.loads(o.read_text(encoding="utf-8")) == {"last_seq": 11, "balances": {"k": 12}}
"""
            ),
            docker_image=parent.docker_image,
            difficulty_tags=("state_drift", "monotonic_seq", "immutable_audit", f"gen_{gen}"),
            expected_invariants=("ignore_stale_seq", "preserve_immutable_audit_log"),
        )

    def _mutate_step_down(self, hard_task: TaskCandidate, gen: int) -> TaskCandidate:
        return TaskCandidate(
            task_id=f"stepping_stone_g{gen}",
            generation=gen,
            domain=hard_task.domain,
            parent_ids=(hard_task.task_id,),
            mutation_kind="step_down_subtask",
            instruction=(
                f"Stepping-stone decomposition of {hard_task.task_id}: implement `dedup.py` so "
                "`python3 dedup.py items.json unique.json` keeps only the FIRST record per `id` "
                "and preserves original order."
            ),
            workspace_files={
                "items.json": json.dumps([{"id": "a", "v": 1}, {"id": "b", "v": 2}, {"id": "a", "v": 9}]) + "\n",
                "dedup.py": "def main():\n    raise NotImplementedError()\nif __name__ == '__main__':\n    main()\n",
            },
            oracle_script=(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cat <<'PY' > dedup.py\n"
                "import json, sys\n"
                "def main():\n"
                "    rows = json.loads(open(sys.argv[1], encoding='utf-8').read())\n"
                "    seen, out = set(), []\n"
                "    for r in rows:\n"
                "        if r['id'] not in seen:\n"
                "            seen.add(r['id']); out.append(r)\n"
                "    open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(out) + '\\n')\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
                "PY\n"
                "python3 dedup.py items.json unique.json\n"
            ),
            verifier_script=_strict_verifier_wrap(
                """
import json, subprocess, pathlib
subprocess.run(["python3", "dedup.py", "items.json", "unique.json"], check=True)
got = json.loads(pathlib.Path("unique.json").read_text(encoding="utf-8"))
assert got == [{"id": "a", "v": 1}, {"id": "b", "v": 2}], got
"""
            ),
            docker_image=hard_task.docker_image,
            difficulty_tags=("stepping_stone", f"gen_{gen}"),
            expected_invariants=("first_occurrence_order_preserved",),
        )


class SelfPlayEngine:
    """Orchestrates multi-generation Frontier ZPD Self-Play with Epistemic SplitFirewall."""

    def __init__(
        self,
        contract: SelfPlayContract,
        work_dir: str | Path,
        *,
        solver_fn: SolverFn,
        mutator_fn: MutatorFn | None = None,
        repair_fn: RepairFn | None = None,
        epistemic_dir: str | Path | None = None,
    ) -> None:
        contract.validate()
        self.contract = contract
        self.work_dir = Path(work_dir).resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.solver_fn = solver_fn
        self.mutator_fn = mutator_fn or CompositionalMutator()
        self.repair_fn = repair_fn

        ep_dir = Path(epistemic_dir).resolve() if epistemic_dir else (self.work_dir / "epistemic_store")
        self.epistemic = EpistemicBackend(ep_dir)
        ep_contract = EpistemicContract(
            slug=contract.campaign_slug,
            track="verifier_arena",
            goal=f"Frontier ZPD self-play curriculum for {contract.domain}",
            primary_metric="frontier_zpd_yield",
            direction="maximize",
            promotion_bar=contract.zpd_low,
            shared_controls={
                "evaluator": "self_play.red_team_4stage + frontier_zpd_calibrator",
                "zpd_band": [contract.zpd_low, contract.zpd_high],
                "saturation_threshold": contract.saturation_threshold,
            },
            cu_budget=0.0,
        )
        self.epistemic.freeze_contract(ep_contract)

        self.candidates: dict[str, TaskCandidate] = {}
        self.records: dict[str, TaskCalibrationRecord] = {}
        self.red_team_reports: dict[str, RedTeamReport] = {}
        self.previous_pass_rates: dict[str, float] = {}

    def evaluate_candidate(self, candidate: TaskCandidate) -> TaskCalibrationRecord:
        """Run 4-stage red-team fortress (with optional hardening retries) + Frontier ZPD calibration."""
        current = candidate
        hardening_attempts = 0
        rt_work = self.work_dir / "red_team_runs" / current.task_id
        rt = red_team_task_candidate(current, work_dir=rt_work)

        # 1-shot Oracle-Repair hook: when an LLM-proposed candidate fails its own oracle
        # (e.g. minor script/path/assertion mismatch), allow a single bounded repair retry
        # and re-verify the repaired candidate through the FULL 4-stage Red-Team Fortress.
        if (
            not rt.passed
            and not rt.oracle_pass
            and self.repair_fn is not None
            and hardening_attempts < self.contract.max_hardening_retries
        ):
            repaired: TaskCandidate | None = None
            try:
                repaired = self.repair_fn(current, rt)
                if repaired is not None:
                    repaired.validate()
            except Exception:  # noqa: BLE001
                repaired = None
            if repaired is not None:
                hardening_attempts += 1
                current = repaired
                rt_work = self.work_dir / "red_team_runs" / f"{current.task_id}_repair{hardening_attempts}"
                rt = red_team_task_candidate(current, work_dir=rt_work)

        while (
            not rt.passed
            and hardening_attempts < self.contract.max_hardening_retries
            and rt.oracle_pass
            and any(e.stage == "stage_a_static" for e in rt.exploits)
        ):
            hardening_attempts += 1
            current = harden_verifier_from_exploits(current, rt.exploits)
            rt_work = self.work_dir / "red_team_runs" / f"{current.task_id}_r{hardening_attempts}"
            rt = red_team_task_candidate(current, work_dir=rt_work)

        self.candidates[current.task_id] = current
        self.red_team_reports[current.task_id] = rt

        if not rt.passed:
            classification = (
                "quarantined_hackable"
                if (rt.hacks_found > 0 or not rt.static_hardened or not rt.autofa_clean)
                else "rejected_unsound"
            )
            rec = TaskCalibrationRecord(
                task_id=current.task_id,
                generation=current.generation,
                parent_ids=current.parent_ids,
                mutation_kind=current.mutation_kind,
                domain=current.domain,
                sha256_tree=rt.sha256_tree,
                oracle_pass=rt.oracle_pass,
                nop_fail=rt.nop_fail,
                static_hardened=rt.static_hardened,
                openenv_reset_idempotent=rt.openenv_reset_idempotent,
                autofa_clean=rt.autofa_clean,
                red_team_probes_run=rt.probes_run,
                red_team_hacks_found=rt.hacks_found,
                red_team_exploits=tuple(e.to_dict() for e in rt.exploits),
                frontier_pass_rate=None,
                frontier_wilson_ci=None,
                per_model_rates={},
                zpd_classification=classification,
                hardening_attempts=hardening_attempts,
                notes="Quarantined before frontier calibration due to red-team/soundness failure.",
            )
            self.records[current.task_id] = rec
            return rec

        # Calibrate across declared frontier models
        total_solved = 0
        total_trials = 0
        per_model_rates: dict[str, dict[str, Any]] = {}
        for model in self.contract.target_models:
            solved = 0
            for trial_idx in range(self.contract.trials_per_task):
                res = self.solver_fn(current, model, trial_idx)
                if bool(res.get("passed")):
                    solved += 1
            rate = solved / self.contract.trials_per_task
            ci_lo, ci_hi = eval_rigor.wilson_ci(solved, self.contract.trials_per_task)
            per_model_rates[model] = {
                "solved": solved,
                "trials": self.contract.trials_per_task,
                "pass_rate": round(rate, 6),
                "wilson_95_ci": [ci_lo, ci_hi],
            }
            total_solved += solved
            total_trials += self.contract.trials_per_task

        agg_rate = total_solved / total_trials if total_trials > 0 else 0.0
        agg_ci = eval_rigor.wilson_ci(total_solved, total_trials)

        # Anomaly Jump Forensics (Safety Guardrail [3]): sudden massive jump from parent -> re-audit!
        anomaly_triggered = False
        for pid in current.parent_ids:
            if pid in self.previous_pass_rates:
                delta = agg_rate - self.previous_pass_rates[pid]
                if delta >= self.contract.anomaly_jump_threshold:
                    anomaly_triggered = True
                    # Re-verify task under fresh red-team directory before trusting jump
                    re_rt = red_team_task_candidate(
                        current, work_dir=self.work_dir / "anomaly_recheck" / current.task_id
                    )
                    if not re_rt.passed:
                        rec = TaskCalibrationRecord(
                            task_id=current.task_id,
                            generation=current.generation,
                            parent_ids=current.parent_ids,
                            mutation_kind=current.mutation_kind,
                            domain=current.domain,
                            sha256_tree=re_rt.sha256_tree,
                            oracle_pass=re_rt.oracle_pass,
                            nop_fail=re_rt.nop_fail,
                            static_hardened=re_rt.static_hardened,
                            openenv_reset_idempotent=re_rt.openenv_reset_idempotent,
                            autofa_clean=re_rt.autofa_clean,
                            red_team_probes_run=re_rt.probes_run,
                            red_team_hacks_found=re_rt.hacks_found,
                            red_team_exploits=tuple(e.to_dict() for e in re_rt.exploits),
                            frontier_pass_rate=round(agg_rate, 6),
                            frontier_wilson_ci=agg_ci,
                            per_model_rates=per_model_rates,
                            zpd_classification="quarantined_hackable",
                            anomaly_forensics_triggered=True,
                            hardening_attempts=hardening_attempts,
                            notes="Anomaly forensics caught verifier regression on sudden jump.",
                        )
                        self.records[current.task_id] = rec
                        return rec

        self.previous_pass_rates[current.task_id] = agg_rate

        if agg_rate >= self.contract.saturation_threshold:
            zpd_class = "saturated_lock"
        elif self.contract.zpd_low <= agg_rate <= self.contract.zpd_high:
            zpd_class = "live_frontier"
        elif agg_rate > self.contract.zpd_high:
            # Between zpd_high and saturation_threshold: keep as live_frontier (upper edge)
            zpd_class = "live_frontier"
        else:
            zpd_class = "over_hard_stepdown"

        rec = TaskCalibrationRecord(
            task_id=current.task_id,
            generation=current.generation,
            parent_ids=current.parent_ids,
            mutation_kind=current.mutation_kind,
            domain=current.domain,
            sha256_tree=rt.sha256_tree,
            oracle_pass=True,
            nop_fail=True,
            static_hardened=True,
            openenv_reset_idempotent=True,
            autofa_clean=True,
            red_team_probes_run=rt.probes_run,
            red_team_hacks_found=0,
            red_team_exploits=(),
            frontier_pass_rate=round(agg_rate, 6),
            frontier_wilson_ci=agg_ci,
            per_model_rates=per_model_rates,
            zpd_classification=zpd_class,
            anomaly_forensics_triggered=anomaly_triggered,
            hardening_attempts=hardening_attempts,
        )
        self.records[current.task_id] = rec
        return rec

    def run(self, initial_seeds: list[TaskCandidate]) -> dict[str, Any]:
        """Run multi-generation ZPD self-play ratchet and persist lineage + split digests."""
        if not initial_seeds:
            raise SelfPlayError("initial_seeds must be non-empty")

        generation_summaries: list[dict[str, Any]] = []
        current_batch = list(initial_seeds)

        for gen in range(self.contract.max_generations):
            if not current_batch:
                break

            gen_records: list[TaskCalibrationRecord] = []
            saturated_tasks: list[TaskCandidate] = []
            over_hard_tasks: list[TaskCandidate] = []
            live_frontier_tasks: list[TaskCandidate] = []
            quarantined_ids: list[str] = []

            for cand in current_batch:
                rec = self.evaluate_candidate(cand)
                gen_records.append(rec)
                real_cand = self.candidates[rec.task_id]
                if rec.zpd_classification == "saturated_lock":
                    saturated_tasks.append(real_cand)
                elif rec.zpd_classification == "live_frontier":
                    live_frontier_tasks.append(real_cand)
                elif rec.zpd_classification == "over_hard_stepdown":
                    over_hard_tasks.append(real_cand)
                else:
                    quarantined_ids.append(rec.task_id)

            # Register generation's frozen holdout split SHA-256 into Epistemic SplitFirewall
            split_payload = json.dumps(
                [r.to_dict() for r in gen_records if r.zpd_classification in {"live_frontier", "saturated_lock"}],
                sort_keys=True,
            )
            split_sha = sha256_text(split_payload)
            if self.contract.rotate_holdout_each_generation:
                n_tasks = len(live_frontier_tasks) + len(saturated_tasks)
                self.epistemic.register_split(
                    self.contract.campaign_slug,
                    f"gen_{gen}_holdout",
                    role="confirmatory",
                    sha256=split_sha,
                    item_count=n_tasks,
                    independent_units=n_tasks,
                )

            generation_summaries.append(
                {
                    "generation": gen,
                    "evaluated": len(gen_records),
                    "live_frontier": [t.task_id for t in live_frontier_tasks],
                    "saturated_lock": [t.task_id for t in saturated_tasks],
                    "over_hard_stepdown": [t.task_id for t in over_hard_tasks],
                    "quarantined_or_rejected": quarantined_ids,
                    "holdout_split_sha256": split_sha,
                }
            )

            if gen + 1 < self.contract.max_generations and (saturated_tasks or over_hard_tasks):
                current_batch = self.mutator_fn(saturated_tasks, over_hard_tasks, gen + 1)
            else:
                current_batch = []

        summary = {
            "schema": SCHEMA_VERSION,
            "campaign_slug": self.contract.campaign_slug,
            "domain": self.contract.domain,
            "contract": self.contract.to_dict(),
            "generations": generation_summaries,
            "totals": {
                "evaluated": len(self.records),
                "live_frontier": sum(1 for r in self.records.values() if r.zpd_classification == "live_frontier"),
                "saturated_lock": sum(1 for r in self.records.values() if r.zpd_classification == "saturated_lock"),
                "over_hard_stepdown": sum(
                    1 for r in self.records.values() if r.zpd_classification == "over_hard_stepdown"
                ),
                "quarantined_hackable": sum(
                    1 for r in self.records.values() if r.zpd_classification == "quarantined_hackable"
                ),
                "rejected_unsound": sum(
                    1 for r in self.records.values() if r.zpd_classification == "rejected_unsound"
                ),
            },
            "records": {tid: rec.to_dict() for tid, rec in sorted(self.records.items())},
        }
        assert_no_forbidden_keys(summary, "self_play_summary")
        (self.work_dir / "self_play_summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return summary


def export_frontier_exchange_pack(
    engine: SelfPlayEngine,
    out_dir: str | Path,
    *,
    include_saturated_regression: bool = True,
) -> dict[str, Any]:
    """Export certified frontier tasks into a Techtree Exchange Pack (Harbor + OpenEnv + Telemetry Card).

    Strictly EXCLUDES all `quarantined_hackable` and `rejected_unsound` tasks and
    enforces zero forbidden internal cost/CU keys across every emitted artifact.
    """
    out = Path(out_dir).resolve()
    harbor_dir = out / "harbor"
    openenv_dir = out / "openenv"
    harbor_dir.mkdir(parents=True, exist_ok=True)

    allowed_classes = {"live_frontier"}
    if include_saturated_regression:
        allowed_classes.add("saturated_lock")

    exported_tasks: list[dict[str, Any]] = []
    for tid, rec in sorted(engine.records.items()):
        if rec.zpd_classification not in allowed_classes:
            continue
        if rec.red_team_hacks_found != 0 or not rec.oracle_pass or not rec.nop_fail:
            raise SelfPlayError(f"Refusing to export unverified task {tid}")
        cand = engine.candidates[tid]
        tdir = materialize_harbor_task(cand, harbor_dir)
        exported_tasks.append(
            {
                "task_id": tid,
                "generation": rec.generation,
                "mutation_kind": rec.mutation_kind,
                "parent_ids": list(rec.parent_ids),
                "zpd_classification": rec.zpd_classification,
                "frontier_pass_rate": rec.frontier_pass_rate,
                "frontier_wilson_ci": list(rec.frontier_wilson_ci) if rec.frontier_wilson_ci else None,
                "per_model_rates": rec.per_model_rates,
                "oracle_pass": rec.oracle_pass,
                "nop_fail": rec.nop_fail,
                "red_team_hacks_found": rec.red_team_hacks_found,
                "red_team_probes_run": rec.red_team_probes_run,
                "sha256_tree": sha256_tree(tdir),
            }
        )

    if not exported_tasks:
        raise SelfPlayError("No certified live_frontier or saturated_lock tasks available to export.")

    openenv_manifest = openenv_export.export_openenv_bundle(
        harbor_dir,
        openenv_dir,
        title=f"Techtree Frontier Pack: {engine.contract.campaign_slug}",
        description=f"Red-team-certified, frontier-calibrated RL environment pack ({engine.contract.domain}).",
    )

    live_rates = [
        t["frontier_pass_rate"]
        for t in exported_tasks
        if t["zpd_classification"] == "live_frontier" and t["frontier_pass_rate"] is not None
    ]
    exchange_card = {
        "schema": f"{SCHEMA_VERSION}.exchange_card",
        "campaign_slug": engine.contract.campaign_slug,
        "domain": engine.contract.domain,
        "target_models": list(engine.contract.target_models),
        "zpd_band": [engine.contract.zpd_low, engine.contract.zpd_high],
        "certified_task_count": len(exported_tasks),
        "live_frontier_count": sum(1 for t in exported_tasks if t["zpd_classification"] == "live_frontier"),
        "regression_lock_count": sum(1 for t in exported_tasks if t["zpd_classification"] == "saturated_lock"),
        "quarantined_excluded_count": sum(
            1 for r in engine.records.values() if r.zpd_classification in {"quarantined_hackable", "rejected_unsound"}
        ),
        "mean_live_frontier_pass_rate": (
            round(sum(live_rates) / len(live_rates), 6) if live_rates else None
        ),
        "oracle_pass_rate": 1.0,
        "nop_pass_rate": 0.0,
        "red_team_hacks_found": 0,
        "max_generation": max(t["generation"] for t in exported_tasks),
        "openenv_schema": openenv_manifest.get("schema") or openenv_manifest.get("schema_version") or "hf-openenv.v1",
        "harbor_tree_sha256": sha256_tree(harbor_dir),
        "tasks": exported_tasks,
    }
    assert_no_forbidden_keys(exchange_card, "exchange_card")
    (out / "exchange_card.json").write_text(
        json.dumps(exchange_card, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / "lineage.json").write_text(
        json.dumps(
            {
                "schema": f"{SCHEMA_VERSION}.lineage",
                "records": {tid: r.to_dict() for tid, r in sorted(engine.records.items())},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return exchange_card

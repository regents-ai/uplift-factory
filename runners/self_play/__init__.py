"""Engine 1: Frontier ZPD Self-Play Curriculum & Adversarial Verifier Red-Teaming.

Implements Path 2F (Synthetic Frontier Task Generation) + Footnote [3] (RL/Env
Safety & Anti-Hack Fortress) for Techtree + Uplift Factory (`techtree.self_play.v1`).
"""

from .curriculum import (
    CompositionalMutator,
    RepairFn,
    SelfPlayEngine,
    export_frontier_exchange_pack,
    seed_domain_tasks,
)
from .exchange_publish import (
    PACK_SCHEMA,
    build_exchange_pack_payload,
    write_exchange_pack_payload,
)
from .red_team import (
    ExploitDiagnostic,
    RedTeamReport,
    harden_verifier_from_exploits,
    materialize_harbor_task,
    red_team_task_candidate,
)
from .spec import (
    DEFAULT_PINNED_IMAGE,
    FORBIDDEN_COST_KEYS,
    SCHEMA_VERSION,
    SelfPlayContract,
    TaskCalibrationRecord,
    TaskCandidate,
    assert_no_forbidden_keys,
    sha256_tree,
)

__all__ = [
    "CompositionalMutator",
    "DEFAULT_PINNED_IMAGE",
    "ExploitDiagnostic",
    "FORBIDDEN_COST_KEYS",
    "PACK_SCHEMA",
    "RedTeamReport",
    "RepairFn",
    "SCHEMA_VERSION",
    "SelfPlayContract",
    "SelfPlayEngine",
    "TaskCalibrationRecord",
    "TaskCandidate",
    "assert_no_forbidden_keys",
    "build_exchange_pack_payload",
    "export_frontier_exchange_pack",
    "harden_verifier_from_exploits",
    "materialize_harbor_task",
    "red_team_task_candidate",
    "seed_domain_tasks",
    "sha256_tree",
    "write_exchange_pack_payload",
]

"""Engine 2: Privacy-Preserving Production Trace-to-Task Refinery (`techtree.trace_refinery.v1`).

Bridges Path 1A (Enterprise Diffusion Micro-RSI) and Path 2C (Verified RL Task
Licensing) while solving the Enterprise Prisoner's Dilemma [1] via Isomorphic
Structural Anonymization + Engine 1's 4-stage Adversarial Red-Team Fortress.
"""

from .anonymizer import (
    AnonymizationReport,
    IsomorphicAnonymizer,
    RefineryPrivacyError,
    audit_zero_raw_leakage,
)
from .cloak_ingest import (
    CloakIngestSummary,
    ingest_cloak_jsonl,
    ingest_cloak_records,
    sample_cloak_relay_records,
)
from .compiler import (
    CompiledRefineryArtifact,
    ProductionTrace,
    compile_trace_to_task_and_case,
)
from .exporter import (
    SCHEMA_VERSION,
    refine_traces_to_bundle,
    sample_production_traces,
)

__all__ = [
    "AnonymizationReport",
    "CloakIngestSummary",
    "CompiledRefineryArtifact",
    "IsomorphicAnonymizer",
    "ProductionTrace",
    "RefineryPrivacyError",
    "SCHEMA_VERSION",
    "audit_zero_raw_leakage",
    "compile_trace_to_task_and_case",
    "ingest_cloak_jsonl",
    "ingest_cloak_records",
    "refine_traces_to_bundle",
    "sample_cloak_relay_records",
    "sample_production_traces",
]

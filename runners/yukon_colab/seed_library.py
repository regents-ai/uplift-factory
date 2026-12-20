"""Orthogonal distant-seed catalogs for Yukon Colab Epistemic Search waves.

Encodes structurally distinct optimization mechanism families (avoiding minor
single-parameter tweaks in the same basin), drawing directly from:
  - Hopper `sm_90a` inference-optimization techniques (WGMMA/TMA/mbarrier/L2/CMOS energy)
  - Reversible quantum circuit synthesis & peak-qubit shaving (`ecdsafail-challenge`)
  - Verified Byzantine consensus wire-coding & quorum-latency scheduling (`consensus-fast`)
"""

from __future__ import annotations

from typing import Any

SEED_CATALOGS: dict[str, list[dict[str, Any]]] = {
    "ecdsafail_challenge": [
        {
            "mechanism_family": "q_cap_surgical_shave",
            "hypothesis": "Lower dec3_pack::PEAK_CAP from 1223 to 1222 via expanded local overflow rewrites in q1223_shave.rs.",
            "first_unjustified_step": "Assumes all residual Q=1223 overflow ticks admit ancilla-free or <=+2T local rewrites without cascading secondary peaks.",
            "params": {"target_peak_cap": 1222, "mode": "surgical_shave"},
        },
        {
            "mechanism_family": "row_cap_profile_rebalance",
            "hypothesis": "Tighten per-tick pay/rail caps in dec3/row-caps.tsv around peak divide/multiply ticks to absorb Q=1223 spikes with lower T penalty.",
            "first_unjustified_step": "Assumes shifting 1-2 qubits of headroom across adjacent ticks avoids overflowing neighboring ticks in dec3_pack.",
            "params": {"target_peak_cap": 1222, "mode": "row_caps_rebalance"},
        },
        {
            "mechanism_family": "post_opt_toffoli_peephole",
            "hypothesis": "Extend post_opt / cond_pass / gate_fold / wave2b to cancel or fuse zero-qubit-cost Toffoli pairs at fixed Q=1223.",
            "first_unjustified_step": "Assumes additional commuting-window CCX/AND cancellations exist after existing post_opt passes without breaking phase cleanliness.",
            "params": {"target_peak_cap": 1223, "mode": "post_opt_toffoli"},
        },
        {
            "mechanism_family": "vm_schedule_window_sweep",
            "hypothesis": "Jointly vary --fold-window, --chunk-compare, --flag-compare, and --lf-yp8-window to find a lower Q*T Pareto knee.",
            "first_unjustified_step": "Assumes the current DEFAULT_BASE_ARGS schedule sits in a local basin left over from the Q=1225 ancestor.",
            "params": {"target_peak_cap": 1223, "mode": "vm_args_sweep"},
        },
    ],
    "consensus_fast": [
        {
            "mechanism_family": "wire_code_permutation",
            "hypothesis": "Reassign empty and 1-byte wire codes in ICGImpl.lean across high-weight fault behaviors to shave critical-path byte latency.",
            "first_unjustified_step": "Assumes swapping short wire codes reduces weighted latency across all 21 faulty pairs more than it increases primary endorsement delay.",
            "params": {"family": "wire_code_permutation"},
        },
        {
            "mechanism_family": "framing_header_compaction",
            "hypothesis": "Compact per-message sender/tag bit-packing while preserving injective decoding proof in Lean.",
            "first_unjustified_step": "Assumes smaller wire framing reduces latency across the 40/20/20/20 behavior weights without violating prefix-freeness.",
            "params": {"family": "framing_header_compaction"},
        },
        {
            "mechanism_family": "reserve_ack_priority",
            "hypothesis": "Reorder fast-path vs reserve acknowledgment emission order under withholding faults.",
            "first_unjustified_step": "Assumes prioritizing reserve acks improves tail latency without degrading optimistic-case completion.",
            "params": {"family": "reserve_ack_priority"},
        },
        {
            "mechanism_family": "quorum_threshold_shortcut",
            "hypothesis": "Trigger early decision emission when certified equivocation/quorum witnesses suffice without awaiting redundant echoes.",
            "first_unjustified_step": "Assumes Lean safety invariant still holds when skipping redundant echo rounds under all 21 faulty pairs.",
            "params": {"family": "quorum_threshold_shortcut"},
        },
    ],
    "tpow_h100_nvl": [
        {
            "mechanism_family": "ugpu_l2_ring_pipeline",
            "hypothesis": "Extend split-uGPU L2 ring pipelining to eliminate additional hidden-layer HBM3 activation traffic between L2 and L3.",
            "first_unjustified_step": "Assumes 30 MiB per uGPU L2 half can hold weights plus ring slots without triggering W2/W3 L2 eviction thrash.",
            "params": {"lxe_refs": ["mbarrier-ring-protocol", "tile-swizzle-l2-persistence"]},
        },
        {
            "mechanism_family": "hamming_perm_cmos_energy",
            "hypothesis": "Improve Dual-ParC4 + D4 weight Hamming-distance permutation quality to cut Tensor Core CMOS bit-switching watts under 400 W cap.",
            "first_unjustified_step": "Assumes additional aux-stream permutation refinement saves more energy in L1..L4 than its per-trial setup time costs.",
            "params": {"lxe_refs": ["int8-imma-q8-0-prefill-gemm", "achievable-rate-reference-microbenchmarks"]},
        },
        {
            "mechanism_family": "wgmma_epilogue_register_cap",
            "hypothesis": "Reduce SASS register pressure and RF bank conflicts in hidden/L4+head epilogue via PTX/SASS scheduling and uniform-reg offloading.",
            "first_unjustified_step": "Assumes ptxas avoids spilling and does not serialize WGMMA issue pipelines when lowering register pressure.",
            "params": {"lxe_refs": ["ptxas-wgmma-serialization-avoidance", "launch-bounds-register-cap-occupancy"]},
        },
        {
            "mechanism_family": "vnni_cpu_suffix_overlap",
            "hypothesis": "Optimize Zen 4 AVX-512 VNNI suffix worker kernel and late-join balance within the <= 2.0 CPU core budget.",
            "first_unjustified_step": "Assumes extra CPU suffix throughput stays strictly <= 1.98 average cores across all 7 ranked trials.",
            "params": {"lxe_refs": ["aa-calibrated-keep-rule", "instruction-cache-hot-code-budget"]},
        },
    ],
}


def list_seed_families(track_key: str) -> list[str]:
    if track_key not in SEED_CATALOGS:
        raise ValueError(f"Unknown track_key {track_key!r}; choose from {sorted(SEED_CATALOGS)}")
    return [s["mechanism_family"] for s in SEED_CATALOGS[track_key]]


def build_distant_seeds(
    track_key: str,
    *,
    overrides_by_family: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return >= 4 structurally orthogonal seed specs ready for `EpistemicColabOrchestrator`."""
    if track_key not in SEED_CATALOGS:
        raise ValueError(f"Unknown track_key {track_key!r}; choose from {sorted(SEED_CATALOGS)}")
    extra = overrides_by_family or {}
    seeds: list[dict[str, Any]] = []
    for base in SEED_CATALOGS[track_key]:
        item = dict(base)
        item["params"] = dict(base.get("params") or {})
        fam = item["mechanism_family"]
        if fam in extra:
            item["params"].update(extra[fam])
        seeds.append(item)
    return seeds

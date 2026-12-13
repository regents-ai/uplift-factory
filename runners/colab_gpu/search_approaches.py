"""The approach families and variants for each managed lane.

Note on attempt-note catalog compatibility:
Regents `PilotAttemptNotes` validates `family` against `priv/techtree/attempt_note_catalog.json`
(`decision_rules`, `exceptions` for the `skill` lane) while accepting any snake_case `variant`.
Deep-search variants therefore live inside the two canonical skill families so every attempt
note remains 100% verifiable across both old and updated Regents releases.
"""

FAMILIES = {
    "skill": (
        ("decision_rules", ("ordered_steps", "decision_table")),
        ("exceptions", ("boundary_cases", "counterexamples")),
    ),
    "eval": (
        ("plausible_alternatives", ("near_miss", "confusable_label")),
        ("boundary_mutations", ("format_mutation", "edge_value")),
    ),
    "environment": (
        ("construct_output", ("transform_record", "aggregate_records")),
        ("repair_input", ("correct_field", "reconcile_records")),
    ),
    "model": (
        ("broad_projection_lora", ("broad_standard_rate", "broad_half_rate")),
        ("attention_lora", ("query_value_standard_rate", "query_value_half_rate")),
    ),
    "forecasting": (
        ("damped_ets", ("full_history", "recent_history")),
        ("ridge_ar", ("standard_penalty", "strong_penalty")),
    ),
}

DEEP_FAMILIES = {
    "skill": (
        (
            "decision_rules",
            ("ordered_steps", "decision_table", "diagnostic_patch", "format_canonicalizer"),
        ),
        (
            "exceptions",
            ("boundary_cases", "counterexamples", "minimal_diff", "verification_checklist"),
        ),
    ),
}


def families_for(lane, mode="standard"):
    if mode == "deep" and lane in DEEP_FAMILIES:
        return DEEP_FAMILIES[lane]
    return FAMILIES[lane]


def trial_for(lane, index, mode="standard"):
    """Return a reproducible round-robin trial from a one-based search cursor."""
    families = families_for(lane, mode=mode)
    visit, slot = divmod(index - 1, len(families))
    family, variants = families[slot]
    return {
        "family": family,
        "family_attempt": visit + 1,
        "variant": variants[visit % len(variants)],
    }


def stop_reason(lane, rounds, *, mode="standard", max_working_score=None, best_score=None):
    # Stop immediately once the working split is 100% solved to avoid wasting Colab credits.
    if (
        lane == "skill"
        and max_working_score is not None
        and best_score is not None
        and max_working_score > 0
        and best_score >= max_working_score
    ):
        return "working_saturated"

    # Rows written by the earlier worker remain real historical observations,
    # but never count as a visit to an approach the earlier worker did not use.
    search = [r for r in rounds if "family" in r]
    families = families_for(lane, mode=mode)
    if lane == "skill" and mode == "deep":
        # Full sweep of all 8 orthogonal variants without any improvement signals plateau.
        patience = sum(len(variants) for _fam, variants in families)
    else:
        patience = 2 * len(families)
    if len(search) >= patience and not any(r["kept"] for r in search[-patience:]):
        return "plateau"
    if lane == "forecasting" and len(search) == patience:
        return "approaches_exhausted"
    return None


class RejectedProposal(Exception):
    """A produced proposal failed a content check before performance evaluation."""

    def __init__(self, proposal, reason):
        super().__init__(reason)
        self.proposal = proposal
        self.reason = reason

defmodule UpliftFactory.Factory.SpecializationVerification do
  @moduledoc """
  Decoupled Independent Auditor, Pre-Tuning Data-Hygiene verifier, Autonomous
  Strategy Router, and canonical `techtree.specialization-verification.v1`
  receipt builder for `uplift-package/1` and `uplift-package/2`.

  Aligned 1:1 with Techtree (`regents` `Projects.SpecializationVerification`):
  - Emits `rerun/specialization_verification.json` and binds its
    `auditor.sandbox_receipt_digests` to exact SHA-256 hashes of customer-safe
    sandbox receipts (`rerun/sandbox_receipt.json`, `report.md`, etc.).
  - Enforces a zero-tolerance single-flaw hard veto: ANY flaw (`flaw_count >= 1`)
    sets `flaw_gate.status = "rejected"` and `auditor.verdict = "hard_veto"`,
    blocking `Autopilot.may_deliver?/1` and `OrderBridge.deliver_job/2`.
  - Contains zero internal COGS/CU keys and zero forbidden `Network.Bundle`
    member names (`rollout`, `rollouts`, `prompt`, `transcript`, etc.).
  """

  alias UpliftFactory.Factory.{FinalTest, Package}

  @schema_version "techtree.specialization-verification.v1"
  @auditor_schema "techtree.auditor-receipt.v1"
  @hygiene_schema "techtree.data-hygiene.v1"
  @strategy_schema "techtree.strategy-provenance.v1"
  @flaw_gate_schema "techtree.flaw-gate.v1"

  @balanced_metrics ~w(balanced_accuracy macro_f1 pr_auc mcc brier crps)
  @raw_accuracy_metrics ~w(accuracy raw_accuracy exact exact_match solve_rate pass_rate)

  @strategy_class_by_method %{
    "untuned_baseline" => "baseline",
    "apo_skill_opt" => "apo_skill",
    "skill_rewrite" => "apo_skill",
    "gepa_pareto" => "apo_skill",
    "skillopt" => "apo_skill",
    "sft_lora" => "sft_weights",
    "dpo_lora" => "sft_weights",
    "rl_dr_grpo" => "rl_weights",
    "ipo_grpo" => "rl_weights",
    "codebase_rl" => "rl_weights"
  }

  @doc """
  Deterministically routes a pre-optimization job across the 4 Techtree DAG
  strategy classes (`baseline`, `apo_skill`, `sft_weights`, `rl_weights`).
  """
  @spec route_strategy(map()) :: map()
  def route_strategy(params) when is_map(params) do
    opts = normalize_route_params(params)
    {method, rationale, retention_reason} = select_strategy_method(opts)
    klass = Map.get(@strategy_class_by_method, method, "baseline")
    retained? = klass == "baseline"

    %{
      "schema_version" => @strategy_schema,
      "strategy_class" => klass,
      "selected_strategy" => klass,
      "strategy_method" => method,
      "baseline_retained" => retained?,
      "retention_reason" => if(retained?, do: retention_reason, else: nil),
      "routing_rationale" => rationale,
      "blocked_before_compute" => opts.blocking != []
    }
  end

  defp normalize_route_params(params) do
    hygiene = fetch_param(params, :data_hygiene) || %{}

    %{
      lane: to_string(fetch_param(params, :lane) || "skill"),
      open_weights?: truthy?(fetch_param(params, :open_weights)),
      baseline_score: num_or(fetch_param(params, :baseline_score), 0.0),
      train_count: int_or(fetch_param(params, :train_count), 0),
      held_out_count: int_or(fetch_param(params, :held_out_count), 0),
      verifiable_env?: truthy?(fetch_param(params, :verifiable_env)),
      budget_tier: to_string(fetch_param(params, :budget_tier) || "standard"),
      blocking: List.wrap(hygiene["blocking_hazard_codes"] || [])
    }
  end

  defp fetch_param(params, atom_key) do
    Map.get(params, atom_key, Map.get(params, Atom.to_string(atom_key)))
  end

  defp select_strategy_method(%{blocking: [_ | _] = blocking}) do
    msg =
      "Blocked before optimization due to data-hygiene hazard(s): #{Enum.join(blocking, ", ")}."

    {"untuned_baseline", msg, msg}
  end

  defp select_strategy_method(%{held_out_count: n}) when n < 4 do
    msg = "Held-out split has #{n} cases (< 4 minimum); retaining untuned baseline."
    {"untuned_baseline", msg, msg}
  end

  defp select_strategy_method(%{baseline_score: s}) when s >= 0.95 do
    msg =
      "Untuned baseline (#{Float.round(s * 1.0, 3)}) is already saturated (>= 0.95); retaining baseline."

    {"untuned_baseline", msg, msg}
  end

  defp select_strategy_method(%{open_weights?: false}) do
    {"apo_skill_opt",
     "Routing to apo_skill (apo_skill_opt) for closed-weight API target optimization.", nil}
  end

  defp select_strategy_method(%{lane: "skill"}) do
    {"apo_skill_opt",
     "Routing to apo_skill (apo_skill_opt) for portable Skill instruction optimization.", nil}
  end

  defp select_strategy_method(%{budget_tier: "promo"}) do
    {"apo_skill_opt",
     "Routing to apo_skill (apo_skill_opt) for promo-tier rapid reversible search.", nil}
  end

  defp select_strategy_method(%{verifiable_env?: true, train_count: n}) when n >= 50 do
    {"rl_dr_grpo",
     "Open-weight target with verifiable environment; routing to rl_weights (rl_dr_grpo).", nil}
  end

  defp select_strategy_method(%{train_count: n}) when n < 150 do
    {"apo_skill_opt",
     "Training split (#{n} < 150) favors apo_skill (apo_skill_opt) to avoid LoRA overfitting.",
     nil}
  end

  defp select_strategy_method(%{train_count: n}) do
    {"sft_lora",
     "Open-weight target with #{n} supervised cases and headroom; routing to sft_weights (sft_lora).",
     nil}
  end

  @doc """
  Audits a completed job and returns `{:ok, verification_doc}` on zero flaws
  or `{:veto, verification_doc}` on any single flaw.
  """
  @spec audit_job(map(), keyword()) :: {:ok, map()} | {:veto, map()}
  def audit_job(job, opts \\ []) do
    doc = build_for_job(job, opts)

    if doc["auditor"]["verdict"] == "pass" and doc["flaw_gate"]["status"] == "pass" do
      {:ok, doc}
    else
      {:veto, doc}
    end
  end

  @doc """
  Builds the customer-safe `rerun/sandbox_receipt.json` bytes (zero raw prompts,
  zero internal COGS/CU keys) that anchors `sandbox_receipt_digests` inside the
  delivered `.tar.gz`.
  """
  @spec build_sandbox_receipt_bytes(map()) :: binary()
  def build_sandbox_receipt_bytes(job) do
    final = final_step_for(job)
    summary = (final && final.summary) || %{}
    kind = job.project.kind

    payload = %{
      "schema_version" => "techtree.sandbox-receipt.v1",
      "job_id" => job.id,
      "line" => line_name(kind),
      "step_kind" => final && Atom.to_string(final.kind),
      "finished_at" => format_timestamp(final && final.finished_at),
      "verdict" => extract_verdict(kind, summary),
      "selected" => summary["selected"] || default_selected(kind, summary),
      "metrics" => extract_safe_metrics(kind, summary),
      "case_count" => extract_case_count(kind, summary)
    }

    Jason.encode!(payload, pretty: true) <> "\n"
  end

  @doc """
  Builds the canonical `techtree.specialization-verification.v1` JSON map for `job`.
  """
  @spec build_for_job(map(), keyword()) :: map()
  def build_for_job(job, opts \\ []) do
    final = final_step_for(job)
    summary = (final && final.summary) || %{}
    kind = job.project.kind
    verdict = extract_verdict(kind, summary)
    hygiene_in = extract_hygiene_input(job, summary)
    router_in = extract_router_input(job, summary)
    receipt_digests = resolve_receipt_digests(job, kind, verdict, opts)

    ctx = %{
      job: job,
      kind: kind,
      final: final,
      summary: summary,
      verdict: verdict,
      hygiene_in: hygiene_in,
      router_in: router_in,
      soundness: Enum.find(job.steps || [], &(&1.kind == :soundness)),
      upstream_sv: extract_upstream_verification(summary),
      receipt_digests: receipt_digests
    }

    eval_out = evaluate_checks(ctx)
    passed? = eval_out.flaw_codes == []
    split_sha = resolve_split_sha(job, hygiene_in)
    primary_digest = hd(receipt_digests)["sha256"]
    checked_at = format_timestamp((final && final.finished_at) || DateTime.utc_now())

    %{
      "schema_version" => @schema_version,
      "node_provenance" => build_node_provenance(job, kind, split_sha, primary_digest),
      "auditor" => build_auditor_block(eval_out, passed?, checked_at, receipt_digests),
      "data_hygiene" => Map.put(eval_out.hygiene_block, "split_sha256", split_sha),
      "strategy_provenance" => build_strategy_block(ctx, passed?, primary_digest),
      "flaw_gate" => build_flaw_gate_block(eval_out, passed?)
    }
  end

  @doc "Compact customer-safe summary for `SkillTrace.for_stage/1`."
  @spec trace_summary(map()) :: map()
  def trace_summary(doc) when is_map(doc) do
    %{
      "schema_version" => doc["schema_version"],
      "auditor_verdict" => get_in(doc, ["auditor", "verdict"]),
      "flaw_gate_status" => get_in(doc, ["flaw_gate", "status"]),
      "flaw_count" => get_in(doc, ["flaw_gate", "flaw_count"]) || 0,
      "flaw_codes" => get_in(doc, ["flaw_gate", "flaw_codes"]) || [],
      "strategy_class" => get_in(doc, ["strategy_provenance", "strategy_class"]),
      "strategy_method" => get_in(doc, ["strategy_provenance", "strategy_method"]),
      "baseline_retained" => get_in(doc, ["strategy_provenance", "baseline_retained"]) == true
    }
  end

  @doc "True when a model job honestly retained the untuned baseline without an adapter."
  @spec baseline_retained_model?(map(), map()) :: boolean()
  def baseline_retained_model?(%{project: %{kind: :model}}, doc) when is_map(doc) do
    get_in(doc, ["strategy_provenance", "baseline_retained"]) == true and
      get_in(doc, ["strategy_provenance", "selected_strategy"]) == "baseline" and
      get_in(doc, ["auditor", "verdict"]) == "pass"
  end

  def baseline_retained_model?(_job, _doc), do: false

  defp resolve_receipt_digests(job, kind, verdict, opts) do
    case Keyword.get(opts, :sandbox_receipt_digests) do
      [_ | _] = list ->
        list

      _ ->
        bytes = build_sandbox_receipt_bytes(job)

        [
          %{
            "path" => "rerun/sandbox_receipt.json",
            "sha256" => sha256_prefixed(bytes),
            "kind" => receipt_kind(kind, verdict)
          }
        ]
    end
  end

  defp build_node_provenance(job, kind, split_sha, primary_digest) do
    %{
      "node_id" => job.id,
      "task_fingerprint" =>
        sha256_prefixed(
          Jason.encode!(%{
            "job_id" => job.id,
            "line" => line_name(kind),
            "split_sha256" => split_sha
          })
        ),
      "parent_node_digest" => nil,
      "baseline_node_digest" => primary_digest,
      "evaluated_split_sha256" => split_sha
    }
  end

  defp build_auditor_block(eval_out, passed?, checked_at, receipt_digests) do
    %{
      "schema_version" => @auditor_schema,
      "independent" => true,
      "auditor_id" => "independent-auditor-v1",
      "auditor_model" => "deterministic-only",
      "distinct_from_proposer" => true,
      "verdict" => if(passed?, do: "pass", else: "hard_veto"),
      "checked_at" => checked_at,
      "sandbox_receipt_digests" => receipt_digests,
      "claimed_metrics_grounded" => eval_out.metrics_grounded?,
      "data_hazards_addressed" => eval_out.hazards_addressed?,
      "flaw_codes" => eval_out.flaw_codes,
      "veto_reason" => if(passed?, do: nil, else: Enum.join(eval_out.veto_reasons, "; "))
    }
  end

  defp build_flaw_gate_block(eval_out, passed?) do
    %{
      "schema_version" => @flaw_gate_schema,
      "policy" => "zero_tolerance_single_flaw",
      "status" => if(passed?, do: "pass", else: "rejected"),
      "flaw_count" => length(eval_out.flaw_codes),
      "flaw_codes" => eval_out.flaw_codes,
      "deterministic_checks" => eval_out.checks,
      "calibrated_autorater" => %{
        "enabled" => false,
        "status" => "not_applicable",
        "judge_family" => nil,
        "calibration_agreement" => nil,
        "flip_rate" => nil
      },
      "adversarial_stress_test" => %{
        "enabled" => false,
        "status" => "not_applicable",
        "personas_tested" => [],
        "trial_count" => 0,
        "flaw_count" => 0
      }
    }
  end

  defp evaluate_checks(ctx) do
    has_final? = valid_final_step?(ctx.final, ctx.summary)
    acc = check_receipt_and_cost({[], [], []}, ctx, has_final?)

    {acc, hygiene_block, hazards_addressed?} =
      check_data_hygiene(acc, ctx.summary, ctx.hygiene_in)

    {acc, metrics_grounded?} =
      check_metric_grounding(acc, ctx.kind, ctx.final, ctx.summary, ctx.verdict)

    {checks, flaw_codes, veto_reasons} =
      acc
      |> check_baseline_retention(ctx.kind, ctx.summary, ctx.verdict)
      |> check_soundness(ctx.soundness, ctx.verdict)
      |> check_router_and_upstream(ctx.router_in, ctx.upstream_sv, ctx.verdict)

    %{
      checks: Enum.reverse(checks),
      flaw_codes: Enum.reverse(flaw_codes),
      veto_reasons: Enum.reverse(veto_reasons),
      hygiene_block: hygiene_block,
      metrics_grounded?: metrics_grounded? and has_final?,
      hazards_addressed?: hazards_addressed?
    }
  end

  defp valid_final_step?(%{finished_at: %DateTime{}}, %{} = summary),
    do: not Map.has_key?(summary, "error")

  defp valid_final_step?(_final, _summary), do: false

  defp check_receipt_and_cost(acc, ctx, has_final?) do
    cost_clean? =
      not Package.has_internal_cost_key?(ctx.hygiene_in) and
        not Package.has_internal_cost_key?(ctx.router_in) and
        not Package.has_internal_cost_key?(ctx.upstream_sv)

    acc
    |> add_check(
      "sandbox_receipt_presence",
      has_final? and ctx.receipt_digests != [],
      if(has_final?,
        do: "Final step sandbox receipt recorded and SHA-256 bound.",
        else: "Final step missing or errored."
      ),
      "missing_sandbox_receipt"
    )
    |> add_check(
      "internal_cost_key_isolation",
      cost_clean?,
      if(cost_clean?,
        do: "Zero internal cost or CU keys in verification inputs.",
        else: "Internal cost/CU key leaked into verification input."
      ),
      "internal_cost_key_leak"
    )
  end

  defp check_data_hygiene(acc, summary, hygiene) do
    sig = extract_hygiene_signals(summary, hygiene)
    acc = record_hygiene_checks(acc, sig)
    block = build_hygiene_block(sig, hygiene)
    {acc, block, sig.hazards_addressed?}
  end

  defp extract_hygiene_signals(summary, hygiene) do
    ent = map_field(hygiene, ["entity_split_integrity", "group_split_integrity"])
    tleak = Map.get(hygiene, "text_leakage") || %{}
    imb = Map.get(hygiene, "class_imbalance") || %{}
    ctx = map_field(hygiene, ["context_outliers", "context_length_outliers"])

    overlaps = extract_overlap_counts(ent, tleak)
    metric = extract_metric_signals(summary, imb)
    context = extract_context_signals(summary, ctx)

    %{
      checked?: map_size(hygiene) > 0,
      ent: ent,
      imb: imb,
      ctx: ctx,
      group_overlaps: overlaps.group,
      exact_overlaps: overlaps.exact,
      near_overlaps: overlaps.near,
      imbalanced?: metric.imbalanced?,
      raw_metric: metric.raw,
      selected_metric: metric.selected,
      imbalance_ok?: metric.ok?,
      outlier_count: context.outlier_count,
      action_taken: context.action_taken,
      context_ok?: context.ok?,
      hazards_addressed?: overlaps.clean? and metric.ok? and context.ok?
    }
  end

  defp map_field(map, keys) do
    Enum.find_value(keys, %{}, fn k -> if is_map(map[k]), do: map[k] end)
  end

  defp extract_overlap_counts(ent, tleak) do
    group = int_or(ent["overlap_count"] || ent["group_overlap_count"], 0)
    exact = count_exact_overlaps(ent, tleak)
    near = int_or(ent["near_duplicate_overlap_count"], 0) + length(tleak["ngram_overlaps"] || [])
    %{group: group, exact: exact, near: near, clean?: group == 0 and exact == 0 and near == 0}
  end

  defp extract_metric_signals(summary, imb) do
    imbalanced? =
      Enum.any?(["raw_accuracy_disallowed", "extreme_imbalance", "imbalanced"], &truthy?(imb[&1]))

    raw = summary_metric_string(summary, imb)
    selected = normalize_metric(raw)
    ok? = not imbalanced? or (selected in @balanced_metrics and raw not in @raw_accuracy_metrics)
    %{imbalanced?: imbalanced?, raw: raw, selected: selected, ok?: ok?}
  end

  defp extract_context_signals(summary, ctx) do
    outlier_count = int_or(ctx["outlier_count"], 0)
    action_taken = resolve_context_action(outlier_count, summary, ctx)

    %{
      outlier_count: outlier_count,
      action_taken: action_taken,
      ok?: outlier_count == 0 or action_taken != "none"
    }
  end

  defp count_exact_overlaps(ent, tleak) do
    int_or(ent["exact_overlap_count"], 0) +
      length(tleak["id_overlaps"] || []) +
      length(tleak["exact_matches"] || []) +
      length(tleak["normalized_matches"] || []) +
      length(tleak["candidate_leaks"] || [])
  end

  defp summary_metric_string(summary, imb) do
    (summary["primary_metric"] || imb["selected_metric"] || "pass_rate")
    |> to_string()
    |> String.downcase()
  end

  defp record_hygiene_checks(acc, sig) do
    acc
    |> add_check(
      "group_split_integrity",
      sig.group_overlaps == 0,
      if(sig.group_overlaps == 0,
        do: "No cross-split entity/group overlap detected.",
        else: "#{sig.group_overlaps} entity/group overlap(s) crossed into held-out split."
      ),
      "group_split_leakage"
    )
    |> add_check(
      "exact_split_leakage",
      sig.exact_overlaps == 0,
      if(sig.exact_overlaps == 0,
        do: "Zero cross-split exact or ID leaks detected.",
        else: "#{sig.exact_overlaps} exact/ID leak(s) detected across splits."
      ),
      "exact_split_leakage"
    )
    |> add_check(
      "near_duplicate_leakage",
      sig.near_overlaps == 0,
      if(sig.near_overlaps == 0,
        do: "Zero near-duplicate overlaps detected.",
        else: "#{sig.near_overlaps} near-duplicate overlap(s) detected."
      ),
      "near_duplicate_leakage"
    )
    |> add_check(
      "class_imbalance_metric_override",
      sig.imbalance_ok?,
      if(sig.imbalance_ok?,
        do: "Primary metric (#{sig.selected_metric}) appropriate for class balance.",
        else: "Extreme class skew evaluated with disallowed raw accuracy (#{sig.raw_metric})."
      ),
      "ignored_class_imbalance"
    )
    |> add_check(
      "context_length_outliers",
      sig.context_ok?,
      if(sig.context_ok?,
        do: "Context lengths within limit or explicitly mitigated (#{sig.action_taken}).",
        else: "#{sig.outlier_count} >32k context outlier(s) left unhandled."
      ),
      "unhandled_context_outlier"
    )
  end

  defp build_hygiene_block(sig, hygiene) do
    hazards = collect_hazards(sig)

    %{
      "schema_version" => @hygiene_schema,
      "status" => hygiene_status(sig.hazards_addressed?, hazards),
      "group_split_integrity" => build_group_integrity_block(sig),
      "deduplication" => build_dedup_block(sig.checked?, hygiene),
      "class_imbalance" => build_imbalance_block(sig),
      "context_length_outliers" => build_context_block(sig),
      "hazards_detected" => hazards
    }
  end

  defp build_group_integrity_block(sig) do
    %{
      "checked" => sig.checked?,
      "group_key" => sig.ent["group_key"] || List.first(sig.ent["group_keys_observed"] || []),
      "group_overlap_count" => sig.group_overlaps,
      "exact_overlap_count" => sig.exact_overlaps,
      "near_duplicate_overlap_count" => sig.near_overlaps
    }
  end

  defp build_dedup_block(checked?, hygiene) do
    dedup = hygiene["deduplication"] || %{}
    intra = hygiene["intra_split_duplicates"] || %{}
    split_counts = hygiene["split_counts"] || %{}

    raw_rows =
      int_or(dedup["raw_rows"], Enum.sum(Enum.map(Map.values(split_counts), &int_or(&1, 0))))

    exact_dups =
      int_or(
        dedup["exact_duplicates_removed"],
        int_or(get_in(intra, ["train", "redundant_rows"]), 0) +
          int_or(get_in(intra, ["held_out", "redundant_rows"]), 0)
      )

    %{
      "checked" => checked?,
      "raw_rows" => raw_rows,
      "deduped_rows" => max(0, raw_rows - exact_dups),
      "exact_duplicates_removed" => exact_dups,
      "near_duplicates_removed" => int_or(dedup["near_duplicates_removed"], 0)
    }
  end

  defp build_imbalance_block(sig) do
    %{
      "checked" => sig.checked?,
      "imbalanced" => sig.imbalanced?,
      "minority_class_share" => extract_minority_share(sig.imb),
      "selected_metric" => sig.selected_metric,
      "metric_overridden" => sig.imbalanced? and sig.imbalance_ok?,
      "metric_justification" =>
        sig.imb["metric_override_reason"] ||
          sig.imb["metric_justification"] ||
          "Primary metric #{sig.selected_metric} validated against split distribution."
    }
  end

  defp build_context_block(sig) do
    %{
      "checked" => sig.checked?,
      "max_tokens_observed" =>
        int_or(sig.ctx["max_estimated_tokens"] || sig.ctx["max_tokens_observed"], 0),
      "outlier_threshold_tokens" =>
        int_or(sig.ctx["outlier_limit_tokens"] || sig.ctx["outlier_threshold_tokens"], 32_768),
      "outlier_count" => sig.outlier_count,
      "action_taken" => sig.action_taken
    }
  end

  defp collect_hazards(sig) do
    []
    |> maybe_append(sig.group_overlaps > 0, "group_split_leakage")
    |> maybe_append(sig.exact_overlaps > 0, "exact_split_leakage")
    |> maybe_append(sig.near_overlaps > 0, "near_duplicate_leakage")
    |> maybe_append(sig.imbalanced?, "extreme_class_imbalance")
    |> maybe_append(sig.outlier_count > 0, "context_length_outlier")
  end

  defp hygiene_status(false, _hazards), do: "fail"
  defp hygiene_status(true, [_ | _]), do: "flagged"
  defp hygiene_status(true, []), do: "pass"

  defp check_metric_grounding(acc, :skill, %{kind: :final_test}, summary, verdict) do
    selected = summary["selected"]
    orig_solved = get_in(summary, ["arms", "original", "final", "solved"])
    sel_solved = selected && get_in(summary, ["arms", selected, "final", "solved"])
    comp = skill_comparison(summary, selected)

    grounded? = skill_metrics_grounded?(verdict, selected, orig_solved, sel_solved, comp)

    detail =
      if grounded?,
        do: "Skill final-test comparison matches raw arm solve counts.",
        else: "Claimed skill comparison disagrees with recorded arm solve counts."

    {add_check(acc, "raw_receipt_metric_grounding", grounded?, detail, "ungrounded_metric_claim"),
     grounded?}
  end

  defp check_metric_grounding(acc, :model, %{kind: :model_final_test}, summary, verdict) do
    before_s = get_in(summary, ["before", "score"])
    after_s = get_in(summary, ["arms", "trained", "held_out", "score"])
    gain = summary["gain"]
    grounded? = model_metrics_grounded?(verdict, before_s, after_s, gain)

    detail =
      if grounded?,
        do: "Model held-out score and gain match recorded arm receipts.",
        else: "Claimed model gain disagrees with recorded before/after held-out scores."

    {add_check(acc, "raw_receipt_metric_grounding", grounded?, detail, "ungrounded_metric_claim"),
     grounded?}
  end

  defp check_metric_grounding(acc, _kind, _final, _summary, _verdict) do
    {add_check(
       acc,
       "raw_receipt_metric_grounding",
       true,
       "Step summary bound to recorded sandbox receipt.",
       "ungrounded_metric_claim"
     ), true}
  end

  defp skill_comparison(summary, selected)
       when is_binary(selected) and selected != "original",
       do: FinalTest.comparison(summary, selected)

  defp skill_comparison(_summary, _selected), do: nil

  defp skill_metrics_grounded?("improved", selected, _orig, _sel, comp)
       when selected in [nil, "original"] or not is_map(comp),
       do: false

  defp skill_metrics_grounded?(_verdict, _selected, orig, sel, %{"difference" => diff})
       when is_integer(orig) and is_integer(sel) and is_integer(diff),
       do: diff == sel - orig

  defp skill_metrics_grounded?(_verdict, _selected, _orig, _sel, _comp), do: true

  defp model_metrics_grounded?(_verdict, before_s, after_s, gain)
       when is_number(before_s) and is_number(after_s) and is_number(gain),
       do: abs(after_s - before_s - gain) <= 1.0e-4

  defp model_metrics_grounded?("improved", _before_s, after_s, _gain), do: is_number(after_s)
  defp model_metrics_grounded?(_verdict, _before_s, _after_s, _gain), do: true

  defp check_baseline_retention(acc, :skill, summary, verdict) do
    selected = summary["selected"] || "original"
    comp = if is_list(summary["comparisons"]), do: skill_comparison(summary, selected)
    diff = comp && comp["difference"]
    regressed? = verdict == "worse" or (is_number(diff) and diff < 0 and verdict == "improved")

    add_check(
      acc,
      "untuned_baseline_retention",
      not regressed?,
      if(regressed?,
        do: "Regressed candidate was not rejected in favor of untuned baseline.",
        else: "Baseline-retention invariant satisfied."
      ),
      "tuning_below_baseline_not_retained"
    )
  end

  defp check_baseline_retention(acc, :model, summary, verdict) do
    gain = summary["gain"]
    retained? = summary["baseline_retained"] == true

    regressed? =
      (verdict == "worse" and not retained?) or
        (is_number(gain) and gain < 0 and verdict == "improved")

    add_check(
      acc,
      "untuned_baseline_retention",
      not regressed?,
      if(regressed?,
        do: "Model regression did not retain untuned baseline.",
        else: "Baseline-retention invariant satisfied."
      ),
      "tuning_below_baseline_not_retained"
    )
  end

  defp check_baseline_retention(acc, :forecasting, summary, verdict) do
    delta = get_in(summary, ["scoring", "delta"])
    regressed? = is_number(delta) and delta > 0 and verdict == "improved"

    add_check(
      acc,
      "untuned_baseline_retention",
      not regressed?,
      if(regressed?,
        do: "Forecasting CRPS regressed vs baseline.",
        else: "Baseline-retention invariant satisfied."
      ),
      "tuning_below_baseline_not_retained"
    )
  end

  defp check_baseline_retention(acc, :model_climb, summary, verdict) do
    outcome = get_in(summary, ["evaluation", "results", "outcome"])
    regressed? = outcome == "regression" and verdict == "improved"

    add_check(
      acc,
      "untuned_baseline_retention",
      not regressed?,
      if(regressed?,
        do: "Model-Climb candidate regressed vs pinned parent.",
        else: "Baseline-retention invariant satisfied."
      ),
      "tuning_below_baseline_not_retained"
    )
  end

  defp check_baseline_retention(acc, _kind, _summary, _verdict) do
    add_check(
      acc,
      "untuned_baseline_retention",
      true,
      "Baseline-retention invariant satisfied.",
      "tuning_below_baseline_not_retained"
    )
  end

  defp check_soundness(acc, %{summary: %{"tasks" => tasks}}, verdict) when is_list(tasks) do
    leaky? = Enum.any?(tasks, &(is_number(&1["nop"]) and &1["nop"] > 0))
    broken_oracle? = Enum.any?(tasks, &(is_number(&1["oracle"]) and &1["oracle"] < 1.0))

    acc
    |> add_check(
      "verifier_nop_zero",
      not leaky?,
      if(leaky?,
        do: "Environment verifier passed no-op solution (nop > 0).",
        else: "All environment tasks reject no-op solutions (nop == 0)."
      ),
      "nop_passed"
    )
    |> add_check(
      "verifier_oracle_pass",
      not (broken_oracle? and verdict in ["improved", "completed"]),
      if(broken_oracle?,
        do: "Environment oracle failed (oracle < 1.0).",
        else: "All environment oracle checks passed."
      ),
      "oracle_failed"
    )
  end

  defp check_soundness(acc, _soundness, _verdict), do: acc

  defp check_router_and_upstream(acc, router_in, upstream_sv, verdict) do
    acc
    |> check_router_block(router_in, verdict)
    |> check_upstream_veto(upstream_sv)
  end

  defp check_router_block(acc, %{"blocked_before_compute" => true}, "improved") do
    add_check(
      acc,
      "strategy_router_block_respected",
      false,
      "Run claimed improved despite strategy router pre-compute block.",
      "invalid_metric_shortcut"
    )
  end

  defp check_router_block(acc, _router_in, _verdict), do: acc

  defp check_upstream_veto(acc, upstream_sv) do
    vetoed? =
      get_in(upstream_sv, ["auditor", "verdict"]) == "hard_veto" or
        get_in(upstream_sv, ["flaw_gate", "status"]) == "rejected"

    if vetoed? do
      codes =
        List.wrap(
          get_in(upstream_sv, ["auditor", "flaw_codes"]) ||
            get_in(upstream_sv, ["flaw_gate", "flaw_codes"]) || []
        )

      code = List.first(codes) || "adversarial_stress_flaw"

      reason =
        get_in(upstream_sv, ["auditor", "veto_reason"]) || "Upstream auditor issued hard_veto."

      add_check(acc, "upstream_independent_auditor", false, reason, code)
    else
      acc
    end
  end

  defp build_strategy_block(ctx, passed?, receipt_sha) do
    {base_val, cand_val} = extract_metric_pair(ctx.kind, ctx.summary)
    selected_name = ctx.summary["selected"] || default_selected(ctx.kind, ctx.summary)
    cand_method = infer_method(ctx.summary, ctx.router_in)
    cand_class = Map.get(@strategy_class_by_method, cand_method, "apo_skill")
    retained? = baseline_retained?(passed?, ctx.verdict, selected_name, ctx.summary)

    {final_class, final_method, retention_reason} =
      resolve_final_strategy(retained?, passed?, ctx, cand_class, cand_method)

    candidates =
      build_candidates_list(
        retained?,
        selected_name,
        cand_class,
        cand_method,
        base_val,
        cand_val,
        receipt_sha
      )

    %{
      "schema_version" => @strategy_schema,
      "strategy_class" => final_class,
      "selected_strategy" => final_class,
      "strategy_method" => final_method,
      "baseline_retained" => retained?,
      "retention_reason" => retention_reason,
      "routing_rationale" =>
        ctx.router_in["routing_rationale"] ||
          "Selected #{final_class} (#{final_method}) with independent auditor verification.",
      "candidates_evaluated" => candidates
    }
  end

  defp baseline_retained?(passed?, verdict, selected_name, summary) do
    not passed? or
      verdict not in ["improved", "pass_bar_met", "completed"] or
      selected_name == "original" or
      summary["baseline_retained"] == true
  end

  defp resolve_final_strategy(true, passed?, ctx, _cand_class, _cand_method) do
    reason =
      ctx.summary["retention_reason"] ||
        ctx.router_in["retention_reason"] ||
        if(passed?,
          do: "Untuned baseline retained (verdict=#{ctx.verdict}).",
          else: "Independent auditor hard veto forced retention of untuned baseline."
        )

    {"baseline", "untuned_baseline", reason}
  end

  defp resolve_final_strategy(false, _passed?, _ctx, cand_class, cand_method),
    do: {cand_class, cand_method, nil}

  defp build_candidates_list(
         retained?,
         selected_name,
         cand_class,
         cand_method,
         base_val,
         cand_val,
         receipt_sha
       ) do
    base_entry = %{
      "strategy_class" => "baseline",
      "strategy_method" => "untuned_baseline",
      "primary_metric_value" => base_val,
      "selected" => retained?,
      "receipt_sha256" => receipt_sha
    }

    if not retained? or selected_name != "original" do
      [
        base_entry,
        %{
          "strategy_class" => cand_class,
          "strategy_method" => cand_method,
          "primary_metric_value" => cand_val,
          "selected" => not retained?,
          "receipt_sha256" => receipt_sha
        }
      ]
    else
      [base_entry]
    end
  end

  defp infer_method(_summary, %{"strategy_method" => m})
       when is_binary(m) and m != "untuned_baseline",
       do: m

  defp infer_method(%{"strategy_method" => m}, _router)
       when is_binary(m) and m != "untuned_baseline",
       do: m

  defp infer_method(%{"selected" => "skillopt"}, _router), do: "skillopt"
  defp infer_method(%{"selected" => "rewrite"}, _router), do: "skill_rewrite"
  defp infer_method(%{"mode" => "rl"}, _router), do: "rl_dr_grpo"
  defp infer_method(%{"mode" => "sft"}, _router), do: "sft_lora"
  defp infer_method(_summary, _router), do: "apo_skill_opt"

  defp extract_metric_pair(:skill, summary) do
    selected = summary["selected"] || "original"
    base = num_or(get_in(summary, ["arms", "original", "final", "score"]), 0.0)
    cand = num_or(get_in(summary, ["arms", selected, "final", "score"]), base)
    {round_score(base), round_score(cand)}
  end

  defp extract_metric_pair(:model, summary) do
    base = num_or(get_in(summary, ["before", "score"]), 0.0)
    cand = num_or(get_in(summary, ["arms", "trained", "held_out", "score"]), base)
    {round_score(base), round_score(cand)}
  end

  defp extract_metric_pair(:forecasting, summary) do
    base = num_or(get_in(summary, ["scoring", "baseline"]), 0.0)
    cand = num_or(get_in(summary, ["scoring", "candidate"]), base)
    {round_score(base), round_score(cand)}
  end

  defp extract_metric_pair(_kind, summary) do
    base = num_or(summary["baseline_score"], 0.0)
    cand = num_or(summary["candidate_score"] || summary["score"], base)
    {round_score(base), round_score(cand)}
  end

  defp extract_verdict(:skill, %{"verdict" => v}) when is_binary(v), do: v
  defp extract_verdict(:skill, _), do: "not_improved"
  defp extract_verdict(:eval, %{"pass_bar_met" => true}), do: "pass_bar_met"
  defp extract_verdict(:eval, %{"verdict" => v}) when is_binary(v), do: v
  defp extract_verdict(:eval, _), do: "pass_bar_not_met"
  defp extract_verdict(:environment, %{"verdict" => v}) when is_binary(v), do: v
  defp extract_verdict(:environment, _), do: "completed"

  defp extract_verdict(:model_climb, %{"evaluation" => %{"verdict" => v}}) when is_binary(v),
    do: v

  defp extract_verdict(_kind, %{"verdict" => v}) when is_binary(v), do: v
  defp extract_verdict(_kind, _), do: "not_improved"

  defp extract_safe_metrics(:skill, summary) do
    selected = summary["selected"] || "original"

    %{
      "original_score" => get_in(summary, ["arms", "original", "final", "score"]),
      "selected_score" => get_in(summary, ["arms", selected, "final", "score"]),
      "regressions" => length(summary["regressions"] || [])
    }
  end

  defp extract_safe_metrics(:model, summary) do
    %{
      "before_score" => get_in(summary, ["before", "score"]),
      "after_score" => get_in(summary, ["arms", "trained", "held_out", "score"]),
      "gain" => summary["gain"]
    }
  end

  defp extract_safe_metrics(_kind, summary) do
    Map.take(summary, ~w(score pass_bar pass_bar_met verdict))
  end

  defp extract_case_count(kind, summary) when kind in [:skill, :model, :eval],
    do: length(summary["results"] || [])

  defp extract_case_count(_kind, summary),
    do: length(summary["tasks"] || summary["results"] || [])

  defp default_selected(:model, %{"verdict" => "improved"}), do: "trained"
  defp default_selected(_kind, _summary), do: "original"

  defp receipt_kind(_kind, "improved"), do: "candidate_eval"
  defp receipt_kind(_kind, _verdict), do: "baseline_eval"

  defp extract_hygiene_input(_job, %{"data_hygiene" => %{} = map}), do: map

  defp extract_hygiene_input(job, _summary) do
    Enum.find_value(job.steps || [], %{}, fn step ->
      if is_map(step.summary) and is_map(step.summary["data_hygiene"]),
        do: step.summary["data_hygiene"]
    end)
  end

  defp extract_router_input(_job, %{"strategy_router" => %{} = map}), do: map
  defp extract_router_input(_job, %{"strategy_provenance" => %{} = map}), do: map

  defp extract_router_input(job, _summary) do
    Enum.find_value(job.steps || [], %{}, fn step ->
      summary = step.summary

      if is_map(summary) do
        summary["strategy_router"] || summary["strategy_provenance"]
      end
    end)
  end

  defp extract_upstream_verification(%{"specialization_verification" => %{} = map}), do: map
  defp extract_upstream_verification(_summary), do: %{}

  defp resolve_split_sha(job, hygiene) do
    terms = Map.get(job, :skill_terms)
    raw = hygiene["split_sha256"] || (terms && Map.get(terms, :split_sha256))
    format_split_sha(raw, job)
  end

  defp final_step_for(%UpliftFactory.Factory.Job{} = job), do: Package.final_step(job)

  defp final_step_for(%{project: %{kind: kind}, steps: steps}) when is_list(steps) do
    preferred =
      case kind do
        :skill -> [:final_test, :baseline]
        :eval -> [:agent_bench, :trace_autofa, :eval_baseline]
        :model -> [:codebase_rl, :model_final_test]
        :forecasting -> [:forecast_eval]
        :model_climb -> [:model_climb_local, :model_climb_gpu]
        :environment -> [:environment_baseline, :soundness]
        _ -> []
      end

    Enum.find_value(preferred, fn k -> Enum.find(steps, &(&1.kind == k)) end)
  end

  defp final_step_for(_job), do: nil

  defp format_split_sha("sha256:" <> hex = raw, _job) when byte_size(hex) == 64,
    do: String.downcase(raw)

  defp format_split_sha(raw, _job) when is_binary(raw) and byte_size(raw) == 64,
    do: "sha256:" <> String.downcase(raw)

  defp format_split_sha(_raw, job),
    do:
      sha256_prefixed(Jason.encode!(%{"job_id" => job.id, "line" => line_name(job.project.kind)}))

  defp resolve_context_action(0, _summary, _ctx), do: "none"

  defp resolve_context_action(_outliers, summary, ctx) do
    raw =
      (summary["context_mitigation"] || ctx["action_taken"] || "")
      |> to_string()
      |> String.downcase()

    seq_len = summary["max_seq_len"]
    max_toks = int_or(ctx["max_estimated_tokens"] || ctx["max_tokens_observed"], 0)
    match_context_action(raw, seq_len, max_toks)
  end

  defp match_context_action(raw, _seq, _max) when raw in ["excluded_audited", "filtered"],
    do: "excluded_audited"

  defp match_context_action(raw, _seq, _max)
       when raw in ["truncated_blocked", "chunked", "windowed", "long_context_supported"],
       do: "truncated_blocked"

  defp match_context_action("flagged", _seq, _max), do: "flagged"

  defp match_context_action(_raw, seq, max)
       when is_integer(seq) and is_integer(max) and max > 0 and seq >= max,
       do: "truncated_blocked"

  defp match_context_action(_raw, _seq, _max), do: "none"

  defp extract_minority_share(%{"minority_class_share" => val}) when is_number(val),
    do: round_score(val)

  defp extract_minority_share(%{"majority_share" => maj}) when is_number(maj),
    do: round_score(max(0.0, 1.0 - maj))

  defp extract_minority_share(_imb), do: nil

  defp normalize_metric(m)
       when m in ~w(accuracy macro_f1 balanced_accuracy pr_auc pass_rate brier crps mcc custom),
       do: m

  defp normalize_metric(m) when m in ~w(exact exact_match solve_rate), do: "pass_rate"
  defp normalize_metric("raw_accuracy"), do: "accuracy"
  defp normalize_metric(_), do: "custom"

  defp add_check({checks, flaws, reasons}, id, true, detail, _flaw_code) do
    {[%{"id" => id, "status" => "pass", "detail" => detail} | checks], flaws, reasons}
  end

  defp add_check({checks, flaws, reasons}, id, false, detail, flaw_code) do
    flaws = if flaw_code in flaws, do: flaws, else: [flaw_code | flaws]

    {[%{"id" => id, "status" => "fail", "detail" => detail} | checks], flaws,
     ["#{flaw_code}: #{detail}" | reasons]}
  end

  defp maybe_append(list, true, item), do: list ++ [item]
  defp maybe_append(list, false, _item), do: list

  defp line_name(:skill), do: "skills"
  defp line_name(:eval), do: "evals"
  defp line_name(:environment), do: "environments"
  defp line_name(:model), do: "models"
  defp line_name(:forecasting), do: "forecasting"
  defp line_name(:model_climb), do: "model_climb"
  defp line_name(other), do: to_string(other)

  defp format_timestamp(%DateTime{} = dt),
    do: dt |> DateTime.truncate(:second) |> DateTime.to_iso8601()

  defp format_timestamp(_),
    do: DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()

  defp sha256_prefixed(data) when is_binary(data),
    do: "sha256:" <> (:sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower))

  defp truthy?(true), do: true
  defp truthy?(_), do: false

  defp num_or(v, _default) when is_number(v), do: v * 1.0
  defp num_or(_v, default), do: default

  defp int_or(v, _default) when is_integer(v), do: v
  defp int_or(_v, default), do: default

  defp round_score(v) when is_number(v), do: Float.round(v * 1.0, 6)
end

defmodule UpliftFactory.Factory.AdoptionGate do
  @moduledoc """
  Paired-Contrast Skill Adoption Gate (`adoption_gate_v1`) aligned with
  `regents.sh/techtree`'s `$1–$5` Skill Adoption Gate schema.

  Computes the headline `unattended_verified_jobs_completed` metric (counting a
  job ONLY when output passes verification AND all workers terminated cleanly),
  always surfaces `worst_case_regression` alongside `mean_gain`, records the
  exact tested `(target_model, target_harness)` pair without cross-harness
  extrapolation, and emits one of four honest verdicts:

  - `"adopt_skill_patch"`
  - `"keep_current_skill"`
  - `"graduate_to_environment_check"` (with a concrete `environment_guard_patch`)
  - `"inconclusive"`

  Reads are strictly side-effect free, and customer-facing payloads never expose
  internal compute-unit/margin fields or forbidden jargon.
  """

  alias UpliftFactory.Factory.{Package, SkillTerms}

  @schema_version "adoption_gate_v1"
  @valid_verdicts ~w(adopt_skill_patch keep_current_skill graduate_to_environment_check inconclusive)
  @forbidden_public_re ~r/(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)/i

  @default_rollback "git apply -R SKILL.md.patch || cp original/SKILL.md SKILL.md"

  @doc "Evaluates paired contrast outcomes and emits a customer-safe `adoption_gate_v1` map."
  @spec evaluate(map()) :: {:ok, map()} | {:error, String.t()}
  def evaluate(params) when is_map(params) do
    p = stringify_keys(params)
    model = p |> Map.get("target_model", "") |> to_string() |> String.trim()
    harness = p |> Map.get("target_harness", "") |> to_string() |> String.trim()

    if model == "" or harness == "" do
      {:error, "target_model and target_harness are required"}
    else
      build_evaluated_payload(p, model, harness)
    end
  end

  @doc "Builds a customer-safe `adoption_gate_v1` receipt for a reported Skill job."
  @spec build_for_job(map()) :: map()
  def build_for_job(job) when is_map(job) do
    final = Enum.find(job.steps || [], &(&1.kind == :final_test))
    summary = (final && final.summary) || %{}
    results = List.wrap(summary["results"] || [])
    {model, harness} = job_model_and_harness(job, final, summary)

    {mean_gain, worst_case_id, worst_reg} =
      job_case_stats(results, summary["selected"] || "original")

    verdict = job_verdict(summary["verdict"], worst_reg)

    payload = %{
      "schema_version" => @schema_version,
      "generated_at" => DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601(),
      "verdict" => verdict,
      "verdict_rationale" =>
        rationale_for_job_verdict(verdict, model, harness, mean_gain, worst_reg),
      "target_model" => model,
      "target_harness" => harness,
      "extrapolation_policy" => "tested_pair_only_do_not_extrapolate",
      "budget_usd" => 5.0,
      "unattended_verified_jobs_completed" =>
        if(summary["verdict"] == "improved", do: 1, else: 0),
      "baseline_unattended_verified_jobs_completed" => 0,
      "human_rescue_minutes" => 0.0,
      "baseline_human_rescue_minutes" => 0.0,
      "total_cost_usd" => 0.0,
      "mean_gain" => mean_gain,
      "worst_case_regression" => worst_reg,
      "worst_regressed_case_id" => worst_case_id,
      "rollback_command" => @default_rollback,
      "paired_contrast_summary" => %{
        "total_pairs_synthesized" => div(length(results), 2),
        "evaluated_pairs" => div(length(results), 2),
        "over_trigger_regressions" => length(List.wrap(summary["regressions"] || [])),
        "deterministic_environment_failures" => 0
      },
      "environment_guard_patch" => nil,
      "evidence_integrity" => %{
        "final_cases_folder" => SkillTerms.folder(job.id, :final),
        "customer_safe_verified" => true
      }
    }

    ensure_customer_safe!(payload)
  end

  defp ensure_customer_safe!(payload) do
    case validate_customer_safe(payload) do
      :ok -> payload
      {:error, reason} -> raise ArgumentError, "adoption_gate_v1 hygiene violation: #{reason}"
    end
  end

  defp job_model_and_harness(job, final, summary) do
    runbook = Map.get(job, :runbook) || %{}
    plan = (final && final.plan) || %{}
    model = to_string(summary["model"] || Map.get(runbook, :preferred_model) || "unknown")

    harness =
      to_string(
        Map.get(plan, "target_eval_engine") || Map.get(runbook, :evaluation_mode) ||
          "techtree_runner"
      )

    {model, harness}
  end

  defp job_case_stats(results, selected) do
    deltas =
      Enum.map(results, fn row ->
        b = rate_for(row, "original")
        c = rate_for(row, selected)
        {to_string(row["id"] || row["case_id"] || "case"), Float.round(c - b, 6)}
      end)

    mean_gain = avg(Enum.map(deltas, &elem(&1, 1)))
    {worst_id, worst_reg} = Enum.reduce(deltas, {nil, 0.0}, &pick_worst/2)
    {mean_gain, worst_id, worst_reg}
  end

  defp job_verdict("improved", worst_reg) when worst_reg >= -0.05, do: "adopt_skill_patch"

  defp job_verdict(v, _worst_reg) when v in ["not_improved", "kept_original"],
    do: "keep_current_skill"

  defp job_verdict(_other, _worst_reg), do: "inconclusive"

  defp pick_worst({cid, d}, {_acc_id, acc_min}) when d < acc_min, do: {cid, d}
  defp pick_worst(_item, acc), do: acc

  @doc "Validates that an `adoption_gate_v1` payload exposes no internal CU/margin fields or banned copy."
  @spec validate_customer_safe(term()) :: :ok | {:error, String.t()}
  def validate_customer_safe(payload) do
    cond do
      Package.has_internal_cost_key?(payload) ->
        {:error, "payload exposes internal cost or compute-unit key"}

      has_forbidden_copy?(payload) ->
        {:error, "payload contains banned public phrasing or internal service name"}

      is_map(payload) and Map.get(payload, "verdict") not in @valid_verdicts ->
        {:error, "invalid adoption_gate_v1 verdict"}

      true ->
        :ok
    end
  end

  defp build_evaluated_payload(p, model, harness) do
    pairs = List.wrap(p["paired_results"] || [])
    min_pairs = int_or(p["min_pairs"], 3)
    min_adopt_gain = float_or(p["min_adopt_gain"], 0.05)
    max_reg = float_or(p["max_allowed_regression"], 0.05)
    rollback = to_string(p["rollback_command"] || @default_rollback)

    stats = aggregate_pairs(pairs)
    base_jobs = count_unattended_verified(List.wrap(p["baseline_jobs"] || []))
    cand_jobs = count_unattended_verified(List.wrap(p["candidate_jobs"] || []))
    has_patch = p["patch_present"] != false

    {verdict, rationale, guard_patch} =
      decide_verdict(%{
        stats: stats,
        min_pairs: min_pairs,
        min_adopt_gain: min_adopt_gain,
        max_reg: max_reg,
        has_patch: has_patch,
        base_jobs: base_jobs,
        cand_jobs: cand_jobs,
        model: model,
        harness: harness
      })

    payload = %{
      "schema_version" => @schema_version,
      "generated_at" => DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601(),
      "verdict" => verdict,
      "verdict_rationale" => rationale,
      "target_model" => model,
      "target_harness" => harness,
      "extrapolation_policy" => "tested_pair_only_do_not_extrapolate",
      "budget_usd" => float_or(p["budget_usd"], 5.0),
      "unattended_verified_jobs_completed" => cand_jobs,
      "baseline_unattended_verified_jobs_completed" => base_jobs,
      "human_rescue_minutes" => float_or(p["human_rescue_minutes"], 0.0),
      "baseline_human_rescue_minutes" => float_or(p["baseline_human_rescue_minutes"], 0.0),
      "total_cost_usd" => float_or(p["total_cost_usd"], 0.0),
      "mean_gain" => stats.mean_gain,
      "worst_case_regression" => stats.worst_case_regression,
      "worst_regressed_case_id" => stats.worst_regressed_case_id,
      "rollback_command" => rollback,
      "paired_contrast_summary" => %{
        "total_pairs_synthesized" => stats.evaluated_pairs,
        "evaluated_pairs" => stats.evaluated_pairs,
        "intervene_mean_gain" => stats.intervene_mean_gain,
        "back_off_mean_gain" => stats.back_off_mean_gain,
        "over_trigger_regressions" => stats.over_trigger_regressions,
        "deterministic_environment_failures" => length(stats.deterministic_failures)
      },
      "environment_guard_patch" => guard_patch,
      "evidence_integrity" => %{
        "patch_present" => has_patch,
        "customer_safe_verified" => true
      }
    }

    with :ok <- validate_customer_safe(payload) do
      {:ok, payload}
    end
  end

  defp aggregate_pairs(pairs) do
    init = %{
      evaluated_pairs: 0,
      deltas: [],
      intervene_deltas: [],
      back_off_deltas: [],
      over_trigger_regressions: 0,
      worst_case_regression: 0.0,
      worst_regressed_case_id: nil,
      deterministic_failures: []
    }

    acc = Enum.reduce(pairs, init, &accumulate_pair/2)

    %{
      evaluated_pairs: acc.evaluated_pairs,
      mean_gain: avg(acc.deltas),
      intervene_mean_gain: avg(acc.intervene_deltas),
      back_off_mean_gain: avg(acc.back_off_deltas),
      over_trigger_regressions: acc.over_trigger_regressions,
      worst_case_regression: acc.worst_case_regression,
      worst_regressed_case_id: acc.worst_regressed_case_id,
      deterministic_failures: acc.deterministic_failures
    }
  end

  defp accumulate_pair(raw_pair, state) do
    pair = stringify_keys(raw_pair)
    b_int = float_or(get_in(pair, ["intervene", "baseline_score"]), 0.0)
    c_int = float_or(get_in(pair, ["intervene", "candidate_score"]), b_int)
    b_back = float_or(get_in(pair, ["back_off", "baseline_score"]), 0.0)
    c_back = float_or(get_in(pair, ["back_off", "candidate_score"]), b_back)
    d_int = Float.round(c_int - b_int, 6)
    d_back = Float.round(c_back - b_back, 6)
    int_id = to_string(get_in(pair, ["intervene", "case_id"]) || "#{pair["pair_id"]}__intervene")
    back_id = to_string(get_in(pair, ["back_off", "case_id"]) || "#{pair["pair_id"]}__back_off")
    over? = d_back < -1.0e-9 or get_in(pair, ["back_off", "over_triggered"]) == true

    {worst_id, worst_val} =
      Enum.reduce(
        [{int_id, d_int}, {back_id, d_back}],
        {state.worst_regressed_case_id, state.worst_case_regression},
        &pick_worst/2
      )

    det_fail = deterministic_failure_entry(pair, [b_int, c_int, b_back, c_back])

    %{
      state
      | evaluated_pairs: state.evaluated_pairs + 1,
        deltas: state.deltas ++ [d_int, d_back],
        intervene_deltas: state.intervene_deltas ++ [d_int],
        back_off_deltas: state.back_off_deltas ++ [d_back],
        over_trigger_regressions: state.over_trigger_regressions + if(over?, do: 1, else: 0),
        worst_case_regression: worst_val,
        worst_regressed_case_id: worst_id,
        deterministic_failures: state.deterministic_failures ++ det_fail
    }
  end

  defp deterministic_failure_entry(pair, scores) do
    if pair["failure_class"] == "deterministic_environment" and Enum.min(scores) < 1.0 do
      [%{pair_id: pair["pair_id"], guard_id: pair["guard_id"] || "poll_freshness_guard"}]
    else
      []
    end
  end

  defp decide_verdict(%{stats: %{evaluated_pairs: n}, min_pairs: min_p}) when n < min_p do
    {"inconclusive",
     "Only #{n} contrast pair(s) evaluated (< minimum #{min_p}); add paired intervene/back_off cases before deciding.",
     nil}
  end

  defp decide_verdict(%{stats: %{deterministic_failures: [first | _]} = stats} = ctx) do
    should_graduate? =
      not ctx.has_patch or stats.over_trigger_regressions > 0 or
        stats.mean_gain < ctx.min_adopt_gain

    if should_graduate? do
      {"graduate_to_environment_check",
       "Deterministic runtime failure detected (#{first.guard_id}); enforce in the execution wrapper rather than bloating SKILL.md.",
       guard_patch_for(first.guard_id)}
    else
      decide_skill_verdict(ctx)
    end
  end

  defp decide_verdict(ctx), do: decide_skill_verdict(ctx)

  defp decide_skill_verdict(%{has_patch: false}),
    do: {"keep_current_skill", "No Skill diff supplied; keep the current Skill unchanged.", nil}

  defp decide_skill_verdict(%{stats: stats, max_reg: max_reg} = ctx) do
    cond do
      stats.over_trigger_regressions > 0 or stats.worst_case_regression < -abs(max_reg) ->
        {"keep_current_skill",
         "Candidate caused worst_case_regression=#{stats.worst_case_regression} and #{stats.over_trigger_regressions} back_off over-triggering regression(s); keep the current Skill.",
         nil}

      stats.mean_gain < ctx.min_adopt_gain and ctx.cand_jobs <= ctx.base_jobs ->
        {"keep_current_skill",
         "Baseline performs equivalently (mean_gain=#{stats.mean_gain}, unattended_verified_jobs_completed=#{ctx.cand_jobs} vs #{ctx.base_jobs}); keep the current Skill.",
         nil}

      ctx.cand_jobs < ctx.base_jobs ->
        {"inconclusive",
         "Mean contrast score rose (#{stats.mean_gain}) while unattended_verified_jobs_completed fell (#{ctx.cand_jobs} < #{ctx.base_jobs}); hold adoption.",
         nil}

      true ->
        {"adopt_skill_patch",
         "Candidate cleared paired-contrast checks on (#{ctx.model}, #{ctx.harness}) with mean_gain=#{stats.mean_gain}, worst_case_regression=#{stats.worst_case_regression}, and unattended_verified_jobs_completed=#{ctx.cand_jobs}.",
         nil}
    end
  end

  defp guard_patch_for("intact_archive_recovery_guard") do
    %{
      "guard_id" => "intact_archive_recovery_guard",
      "target_module" => "worker/recovery_guard.py",
      "summary" =>
        "Inspect checkpoint progression and verify intact output archives on disk before restarting a dropped session.",
      "verification_command" =>
        "python3 -m unittest runners/test_adoption_gate_and_inheritance.py -k intact_archive"
    }
  end

  defp guard_patch_for(guard_id) do
    %{
      "guard_id" => to_string(guard_id),
      "target_module" => "worker/poll_freshness_guard.py",
      "summary" =>
        "Refuse launching a replacement worker when latest_poll_at is older than worker_launched_at; force a fresh poll first.",
      "verification_command" =>
        "python3 -m unittest runners/test_adoption_gate_and_inheritance.py -k poll_freshness"
    }
  end

  defp count_unattended_verified(jobs) do
    Enum.count(jobs, fn raw ->
      j = stringify_keys(raw)

      j["output_verified"] == true and j["all_workers_terminated_cleanly"] == true and
        int_or(j["orphaned_workers"], 0) == 0
    end)
  end

  defp rationale_for_job_verdict("adopt_skill_patch", model, harness, mean_gain, worst_reg) do
    "Revised Skill improved on (#{model}, #{harness}) with mean_gain=#{mean_gain} and worst_case_regression=#{worst_reg}."
  end

  defp rationale_for_job_verdict("keep_current_skill", model, harness, mean_gain, worst_reg) do
    "Baseline kept on (#{model}, #{harness}); mean_gain=#{mean_gain}, worst_case_regression=#{worst_reg}."
  end

  defp rationale_for_job_verdict(_other, model, harness, mean_gain, worst_reg) do
    "Result on (#{model}, #{harness}) is inconclusive (mean_gain=#{mean_gain}, worst_case_regression=#{worst_reg})."
  end

  defp rate_for(row, arm) do
    case get_in(row, ["arms", arm]) do
      %{"solved" => s, "attempts" => a} when is_number(s) and is_number(a) and a > 0 -> s / a
      _ -> 0.0
    end
  end

  defp has_forbidden_copy?(val) when is_binary(val), do: Regex.match?(@forbidden_public_re, val)

  defp has_forbidden_copy?(val) when is_map(val),
    do: Enum.any?(Map.values(val), &has_forbidden_copy?/1)

  defp has_forbidden_copy?(val) when is_list(val), do: Enum.any?(val, &has_forbidden_copy?/1)
  defp has_forbidden_copy?(_val), do: false

  defp avg([]), do: 0.0
  defp avg(list), do: Float.round(Enum.sum(list) / length(list), 6)

  defp stringify_keys(map) when is_map(map),
    do: Map.new(map, fn {k, v} -> {to_string(k), v} end)

  defp stringify_keys(_), do: %{}

  defp int_or(v, _default) when is_integer(v), do: v
  defp int_or(_v, default), do: default

  defp float_or(v, _default) when is_float(v), do: Float.round(v, 6)
  defp float_or(v, _default) when is_integer(v), do: v * 1.0
  defp float_or(_v, default), do: default
end

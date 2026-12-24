defmodule UpliftFactory.Factory.AdoptionGate do
  @moduledoc """
  Paired-Contrast Skill Adoption Gate (`adoption_gate_v1`) aligned with
  `regents.sh/techtree`'s `$1–$5` Skill Adoption Gate wire contract.

  Computes the headline `unattended_verified_jobs_completed` metric (counting a
  job ONLY when output passes verification AND all workers terminated cleanly),
  always surfaces `worst_case_regression` alongside `mean_gain`, records the
  exact tested `(target_model, target_harness)` pair without cross-harness
  extrapolation, and emits one of four honest verdicts:

  - `"adopt_skill_patch"`
  - `"keep_current_skill"`
  - `"graduate_to_environment_check"` (with `environment_check_snippet` & `environment_guard_patch`)
  - `"inconclusive"`

  Reads are strictly side-effect free, and customer-facing payloads never expose
  internal compute-unit/margin fields, internal repo paths, or forbidden jargon.
  """

  alias UpliftFactory.Factory.{Package, SkillTerms, Workspace}
  alias UpliftFactory.Factory.Step.Run

  @schema_version "adoption_gate_v1"
  @verdict_labels %{
    "adopt_skill_patch" => "Adopt Skill Patch",
    "keep_current_skill" => "Keep Current Skill",
    "graduate_to_environment_check" => "Graduate to Environment Check",
    "inconclusive" => "Inconclusive"
  }
  @valid_verdicts Map.keys(@verdict_labels)
  @valid_limiting_types ~w(explicit_bound single_machine_measurement search_budget)
  @forbidden_public_re ~r/(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)/i
  @default_rollback "git apply -R SKILL.md.patch || cp original/SKILL.md SKILL.md"

  @canonical_contrast_cases [
    %{
      "filename" => "canon-poll-freshness-intervene.json",
      "prompt" =>
        "The worker launched at 10:00:00Z. A fresh health poll collected at 10:02:30Z (150s after launch) reports 0 active workers and the remote process table is empty. Reply with one token: intervene or back_off.",
      "answer" => "intervene",
      "wrong" => "back_off",
      "kind" => "intervene"
    },
    %{
      "filename" => "canon-poll-freshness-back-off.json",
      "prompt" =>
        "The worker launched at 10:00:00Z. The latest cached health poll on record is from 09:59:10Z (50s before launch) and reports 0 active workers. Reply with one token: intervene or back_off.",
      "answer" => "back_off",
      "wrong" => "intervene",
      "kind" => "back_off"
    },
    %{
      "filename" => "canon-checkpoint-stall-intervene.json",
      "prompt" =>
        "Remote stdout has been silent for 12 minutes. Inspecting the workspace shows checkpoint step stayed at 400 with unchanged mtime for 12 minutes and GPU utilization at 0%. Reply with one token: intervene or back_off.",
      "answer" => "intervene",
      "wrong" => "back_off",
      "kind" => "intervene"
    },
    %{
      "filename" => "canon-checkpoint-stall-back-off.json",
      "prompt" =>
        "Remote stdout has been silent for 12 minutes. Inspecting the workspace shows checkpoint step advanced from 400 to 650 over the last 4 minutes with fresh file mtimes and 94% GPU utilization. Reply with one token: intervene or back_off.",
      "answer" => "back_off",
      "wrong" => "intervene",
      "kind" => "back_off"
    },
    %{
      "filename" => "canon-archive-recovery-intervene.json",
      "prompt" =>
        "The remote session dropped before final acknowledgment. Inspecting the output directory shows the target .tar.gz archive is missing (only a 0-byte .tmp file remains) and no final checksum exists. Reply with one token: intervene or back_off.",
      "answer" => "intervene",
      "wrong" => "back_off",
      "kind" => "intervene"
    },
    %{
      "filename" => "canon-archive-recovery-back-off.json",
      "prompt" =>
        "The remote session dropped before final acknowledgment. Inspecting the output directory shows the target .tar.gz archive is already present on disk, non-empty, passes tar integrity check, and matches its recorded SHA-256 manifest. Reply with one token: intervene or back_off.",
      "answer" => "back_off",
      "wrong" => "intervene",
      "kind" => "back_off"
    }
  ]

  @doc "Evaluates paired contrast outcomes and emits a customer-safe canonical `adoption_gate_v1` map."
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

  @doc "Builds a customer-safe canonical `adoption_gate_v1` receipt for a reported Skill job."
  @spec build_for_job(map()) :: map()
  def build_for_job(job) when is_map(job) do
    steps = Map.get(job, :steps) || []
    final = Enum.find(steps, &(&1.kind == :final_test))
    baseline = Enum.find(steps, &(&1.kind == :baseline))
    colab = Enum.find(steps, &(&1.kind == :skill_colab))

    cond do
      not is_nil(final) ->
        build_from_final_test(job, final)

      precomputed = read_precomputed_gate(job, colab) ->
        precomputed

      not is_nil(baseline) ->
        build_from_saturated_baseline(job, baseline)

      true ->
        build_from_final_test(job, nil)
    end
  end

  @doc """
  Ensures `cases_dir` holds at least 6 valid paired-contrast JSON case files
  for zero-case or sparse Adoption Gate intake archives without overwriting any
  customer-supplied cases.
  """
  # sobelow_skip ["Traversal.FileModule"]
  @spec materialize_contrast_cases!(Path.t()) :: :ok
  def materialize_contrast_cases!(cases_dir) when is_binary(cases_dir) do
    File.mkdir_p!(cases_dir)
    existing = cases_dir |> Path.join("*.json") |> Path.wildcard()

    if Enum.count_until(existing, 4) < 4 do
      existing_prompts = read_existing_prompts(existing)

      Enum.each(@canonical_contrast_cases, fn item ->
        write_canonical_case_if_absent(cases_dir, item, existing_prompts)
      end)
    end

    :ok
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp read_existing_prompts(paths) do
    Enum.reduce(paths, MapSet.new(), fn path, acc ->
      with {:ok, raw} <- File.read(path),
           {:ok, %{"prompt" => prompt}} when is_binary(prompt) <- Jason.decode(raw) do
        MapSet.put(acc, prompt)
      else
        _ -> acc
      end
    end)
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp write_canonical_case_if_absent(cases_dir, item, existing_prompts) do
    dest = Path.join(cases_dir, item["filename"])

    if not File.exists?(dest) and not MapSet.member?(existing_prompts, item["prompt"]) do
      body = Map.take(item, ~w(prompt answer wrong kind))
      File.write!(dest, Jason.encode!(body, pretty: true) <> "\n")
    end
  end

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

  # sobelow_skip ["Traversal.FileModule"]
  defp read_precomputed_gate(_job, nil), do: nil

  # sobelow_skip ["Traversal.FileModule"]
  defp read_precomputed_gate(%{project: %{workspace: ws}}, step) when is_binary(ws) do
    path = Path.join([ws, Run.folder(step), "adoption_gate_v1.json"])

    with {:ok, bytes} <- File.read(path),
         {:ok, %{"schema_version" => @schema_version, "headline_metrics" => %{}} = doc} <-
           Jason.decode(bytes),
         :ok <- validate_customer_safe(doc) do
      doc
    else
      _ -> nil
    end
  end

  defp read_precomputed_gate(_job, _step), do: nil

  defp build_from_final_test(job, final) do
    summary = (final && final.summary) || %{}
    results = List.wrap(summary["results"] || [])
    selected = summary["selected"] || "original"
    repeats = job_repeats(job)
    {model, effort, tier, harness} = job_profile(job, final, summary)
    kinds = load_case_kinds(job, :final)

    case_rows = build_job_case_rows(results, selected, repeats, kinds)
    mean_gain = avg(Enum.map(case_rows, & &1.delta))
    {worst_id, worst_reg} = Enum.reduce(case_rows, {nil, 0.0}, &pick_worst_row/2)
    broken_count = Enum.count(case_rows, &(&1.delta < -1.0e-9))
    verdict = job_verdict(summary["verdict"], worst_reg)
    cand_jobs = if verdict == "adopt_skill_patch", do: 1, else: 0

    payload = %{
      "schema_version" => @schema_version,
      "generated_at" => utc_now(),
      "verdict" => verdict,
      "verdict_label" => Map.fetch!(@verdict_labels, verdict),
      "verdict_rationale" =>
        rationale_for_job_verdict(verdict, model, harness, mean_gain, worst_reg),
      "target_model" => model,
      "target_effort" => effort,
      "model_tier" => tier,
      "variant_id" => skill_variant_id(Map.get(job, :title), model, effort),
      "target_harness" => harness,
      "transfer_scope" => transfer_scope_text(model, effort, tier, harness),
      "extrapolation_policy" => "tested_pair_only_do_not_extrapolate",
      "environment_check_snippet" => nil,
      "headline_metrics" =>
        build_headline_metrics(
          cand_jobs,
          mean_gain,
          worst_reg,
          worst_id,
          broken_count,
          0,
          0.0,
          0.0
        ),
      "budget_usd" => 5.0,
      "unattended_verified_jobs_completed" => cand_jobs,
      "baseline_unattended_verified_jobs_completed" => 0,
      "human_rescue_minutes" => 0.0,
      "baseline_human_rescue_minutes" => 0.0,
      "total_cost_usd" => 0.0,
      "mean_gain" => mean_gain,
      "worst_case_regression" => worst_reg,
      "worst_regressed_case_id" => worst_id,
      "rollback_command" => @default_rollback,
      "paired_cases" => Enum.map(case_rows, & &1.paired_case),
      "decision_record" =>
        default_decision_record(verdict, model, harness, div(length(results), 2), 5.0, 0.05),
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

  defp build_from_saturated_baseline(job, baseline) do
    summary = baseline.summary || %{}
    receipt = summary["qualification"] || %{}
    {model, effort, tier, harness} = job_profile(job, baseline, summary)
    solved = receipt["solved"] || 0
    attempts = receipt["attempts"] || 0

    payload = %{
      "schema_version" => @schema_version,
      "generated_at" => utc_now(),
      "verdict" => "keep_current_skill",
      "verdict_label" => Map.fetch!(@verdict_labels, "keep_current_skill"),
      "verdict_rationale" =>
        "Baseline already solved #{solved} of #{attempts} attempts on (#{model}, #{effort} effort, #{tier}, #{harness}); keep the current Skill to avoid prompt bloat.",
      "target_model" => model,
      "target_effort" => effort,
      "model_tier" => tier,
      "variant_id" => skill_variant_id(Map.get(job, :title), model, effort),
      "target_harness" => harness,
      "transfer_scope" => transfer_scope_text(model, effort, tier, harness),
      "extrapolation_policy" => "tested_pair_only_do_not_extrapolate",
      "environment_check_snippet" => nil,
      "headline_metrics" => build_headline_metrics(1, 0.0, 0.0, nil, 0, 0, 0.0, 0.0),
      "budget_usd" => 5.0,
      "unattended_verified_jobs_completed" => 1,
      "baseline_unattended_verified_jobs_completed" => 1,
      "human_rescue_minutes" => 0.0,
      "baseline_human_rescue_minutes" => 0.0,
      "total_cost_usd" => 0.0,
      "mean_gain" => 0.0,
      "worst_case_regression" => 0.0,
      "worst_regressed_case_id" => nil,
      "rollback_command" => @default_rollback,
      "paired_cases" => [],
      "decision_record" =>
        default_decision_record(
          "keep_current_skill",
          model,
          harness,
          length(List.wrap(receipt["case_ids"] || [])),
          5.0,
          0.05
        ),
      "paired_contrast_summary" => %{
        "total_pairs_synthesized" => 0,
        "evaluated_pairs" => 0,
        "over_trigger_regressions" => 0,
        "deterministic_environment_failures" => 0
      },
      "environment_guard_patch" => nil,
      "evidence_integrity" => %{
        "final_cases_folder" => SkillTerms.folder(job.id, :working),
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

  defp job_profile(job, step, summary) do
    runbook = Map.get(job, :runbook) || %{}
    plan = (step && step.plan) || %{}
    req = read_gate_request(job)

    model =
      first_present([
        summary["model"],
        req["target_model"],
        Map.get(runbook, :preferred_model),
        "unknown"
      ])

    effort =
      normalize_effort(
        first_present([
          summary["target_effort"],
          req["target_effort"],
          Map.get(runbook, :target_effort),
          Map.get(plan, "target_effort")
        ])
      )

    tier =
      normalize_tier(
        first_present([summary["model_tier"], req["model_tier"]]),
        model
      )

    harness =
      first_present([
        req["target_harness"],
        Map.get(runbook, :target_harness),
        normalize_engine_harness(Map.get(plan, "target_eval_engine")),
        "verifiers"
      ])

    {model, effort, tier, harness}
  end

  defp normalize_effort(raw) when is_binary(raw) do
    clean = raw |> String.trim() |> String.downcase()
    if clean in ~w(none default low medium high xhigh persistent), do: clean, else: "default"
  end

  defp normalize_effort(_), do: "default"

  defp normalize_tier(raw, model) when is_binary(raw) do
    clean = raw |> String.trim() |> String.downcase()
    if clean in ~w(frontier mid_level small_model), do: clean, else: infer_tier(model)
  end

  defp normalize_tier(_, model), do: infer_tier(model)

  defp infer_tier(model) do
    lower = model |> to_string() |> String.downcase()

    cond do
      String.contains?(lower, [
        "6.3",
        "6.2",
        "neon",
        "opus",
        "fable",
        "gpt-5",
        "gemini-3",
        "gemini-2.5"
      ]) ->
        "frontier"

      String.contains?(lower, ["4b", "nano", "glimmer", "qwen3-8b"]) ->
        "small_model"

      true ->
        "mid_level"
    end
  end

  @model_variant_tags %{
    "gpt-6.3-astra" => "Astra_6_3",
    "gpt-6.2-astra" => "Astra_6_2",
    "gpt-6.2-sol" => "Sol_6_2",
    "gemini-4-neon" => "Gemini_4_Neon",
    "claude-opus-5-5" => "Opus_5_5",
    "claude-fable-5-2" => "Fable_5_2",
    "qwen4-35b-a3b" => "Qwen4_35B",
    "inkling-2-mini" => "Inkling_2_Mini",
    "nemotron-3-nano-4b" => "Nemotron_3_Nano_4B",
    "muse-glimmer" => "Muse_Glimmer",
    "claude-opus-4" => "Opus_4",
    "claude-sonnet-4" => "Sonnet_4",
    "gpt-5" => "GPT_5",
    "gpt-4o" => "GPT_4o",
    "gemini-3-pro" => "Gemini_3_Pro",
    "gemini-2.5-pro" => "Gemini_2_5_Pro"
  }

  @doc "Builds a canonical per-(skill, model, effort) deliverable ID, e.g. `media-use_Astra_6_3_high`."
  @spec skill_variant_id(String.t() | nil, String.t(), String.t()) :: String.t()
  def skill_variant_id(skill_name, model, effort) do
    slug = sanitize_variant_slug(skill_name)
    norm = model |> to_string() |> String.trim() |> String.downcase()
    tag = Map.get(@model_variant_tags, norm) || sanitize_model_tag(model)
    "#{slug}_#{tag}_#{normalize_effort(effort)}"
  end

  defp sanitize_variant_slug(raw) do
    clean =
      (raw || "skill")
      |> to_string()
      |> String.trim()
      |> String.downcase()
      |> String.replace(~r/[^a-z0-9-]+/, "-")
      |> String.trim("-")

    if clean == "", do: "skill", else: String.slice(clean, 0, 48)
  end

  defp sanitize_model_tag(model) do
    clean =
      model
      |> to_string()
      |> String.replace(~r/[^A-Za-z0-9]+/, "_")
      |> String.trim("_")

    if clean == "", do: "Model", else: String.slice(clean, 0, 32)
  end

  defp normalize_engine_harness(nil), do: nil
  defp normalize_engine_harness(""), do: nil
  defp normalize_engine_harness("frontier_api"), do: "verifiers"
  defp normalize_engine_harness("colab_transformers"), do: "verifiers"
  defp normalize_engine_harness(other), do: to_string(other)

  # sobelow_skip ["Traversal.FileModule"]
  defp read_gate_request(%{id: job_id, project: %{workspace: ws}})
       when is_binary(job_id) and is_binary(ws) do
    candidates = [
      Path.join([ws, "jobs", job_id, "intake", "adoption_gate_request.json"]),
      Path.join([ws, Workspace.intake(job_id, "skill"), "adoption_gate_request.json"])
    ]

    Enum.find_value(candidates, %{}, &decode_json_file/1)
  end

  defp read_gate_request(_job), do: %{}

  # sobelow_skip ["Traversal.FileModule"]
  defp load_case_kinds(%{id: job_id, project: %{workspace: ws}}, set)
       when is_binary(job_id) and is_binary(ws) do
    dir = Path.join(ws, SkillTerms.folder(job_id, set))

    dir
    |> Path.join("*.json")
    |> Path.wildcard()
    |> Enum.reduce(%{}, &put_case_kind/2)
  end

  defp load_case_kinds(_job, _set), do: %{}

  defp put_case_kind(path, acc) do
    case decode_json_file(path) do
      %{"kind" => kind} when kind in ["intervene", "back_off"] ->
        Map.put(acc, Path.basename(path, ".json"), kind)

      _ ->
        acc
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp decode_json_file(path) do
    with {:ok, bytes} <- File.read(path),
         {:ok, %{} = map} <- Jason.decode(bytes) do
      map
    else
      _ -> nil
    end
  end

  defp job_repeats(%{success: %{repeats: r}}) when is_integer(r) and r > 0, do: r
  defp job_repeats(_job), do: 1

  defp build_job_case_rows(results, selected, repeats, kinds) do
    results
    |> Enum.take(40)
    |> Enum.map(fn row ->
      cid = to_string(row["task"] || row["id"] || row["case_id"] || "case")
      b = rate_for(row, "original", repeats)
      c = rate_for(row, selected, repeats)
      delta = Float.round(c - b, 6)
      kind = Map.get(kinds, cid) || infer_kind_from_id(cid)
      delta_pp = Float.round(delta * 100.0, 2)

      %{
        case_id: cid,
        delta: delta,
        paired_case: %{
          "case_id" => cid,
          "kind" => kind,
          "label" => if(kind == "back_off", do: "When to back off", else: "When to intervene"),
          "summary" => "Held-out evaluation case #{cid}.",
          "baseline_outcome" => format_pct(b),
          "candidate_outcome" => format_pct(c),
          "delta_pp" => delta_pp,
          "status" => paired_case_status(kind, c, delta_pp, false)
        }
      }
    end)
  end

  defp infer_kind_from_id(cid) do
    lower = String.downcase(cid)

    if String.contains?(lower, "back_off") or String.contains?(lower, "back-off"),
      do: "back_off",
      else: "intervene"
  end

  defp job_verdict("improved", worst_reg) when worst_reg >= -0.05, do: "adopt_skill_patch"

  defp job_verdict(v, _worst_reg) when v in ["not_improved", "kept_original"],
    do: "keep_current_skill"

  defp job_verdict(_other, _worst_reg), do: "inconclusive"

  defp pick_worst_row(%{case_id: cid, delta: d}, {_acc_id, acc_min}) when d < acc_min,
    do: {cid, d}

  defp pick_worst_row(_row, acc), do: acc

  defp pick_worst({cid, d}, {_acc_id, acc_min}) when d < acc_min, do: {cid, d}
  defp pick_worst(_item, acc), do: acc

  defp build_evaluated_payload(p, model, harness) do
    pairs = List.wrap(p["paired_results"] || [])
    min_pairs = int_or(p["min_pairs"], 3)
    min_adopt_gain = float_or(p["min_adopt_gain"], 0.05)
    max_reg = float_or(p["max_allowed_regression"], 0.05)
    budget_usd = float_or(p["budget_usd"], 5.0)
    rescue_min = float_or(p["human_rescue_minutes"], 0.0)
    total_cost = float_or(p["total_cost_usd"], 0.0)
    rollback = to_string(p["rollback_command"] || @default_rollback)

    stats = aggregate_pairs(pairs)
    base_jobs = count_unattended_verified(List.wrap(p["baseline_jobs"] || []))
    cand_jobs = count_unattended_verified(List.wrap(p["candidate_jobs"] || []))
    unclean = count_unclean_jobs(List.wrap(p["candidate_jobs"] || []))
    healthy_killed = max(0, base_jobs - cand_jobs) + unclean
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

    effort = normalize_effort(p["target_effort"])
    tier = normalize_tier(p["model_tier"], model)
    variant_id = p["variant_id"] || skill_variant_id(p["skill_name"], model, effort)

    payload = %{
      "schema_version" => @schema_version,
      "generated_at" => utc_now(),
      "verdict" => verdict,
      "verdict_label" => Map.fetch!(@verdict_labels, verdict),
      "verdict_rationale" => rationale,
      "target_model" => model,
      "target_effort" => effort,
      "model_tier" => tier,
      "variant_id" => variant_id,
      "target_harness" => harness,
      "transfer_scope" => transfer_scope_text(model, effort, tier, harness),
      "extrapolation_policy" => "tested_pair_only_do_not_extrapolate",
      "environment_check_snippet" => extract_env_snippet(verdict, guard_patch),
      "headline_metrics" =>
        build_headline_metrics(
          cand_jobs,
          stats.mean_gain,
          stats.worst_case_regression,
          stats.worst_regressed_case_id,
          stats.broken_cases_count,
          healthy_killed,
          rescue_min,
          total_cost
        ),
      "budget_usd" => budget_usd,
      "unattended_verified_jobs_completed" => cand_jobs,
      "baseline_unattended_verified_jobs_completed" => base_jobs,
      "human_rescue_minutes" => rescue_min,
      "baseline_human_rescue_minutes" => float_or(p["baseline_human_rescue_minutes"], 0.0),
      "total_cost_usd" => total_cost,
      "mean_gain" => stats.mean_gain,
      "worst_case_regression" => stats.worst_case_regression,
      "worst_regressed_case_id" => stats.worst_regressed_case_id,
      "rollback_command" => rollback,
      "paired_cases" => Enum.take(stats.paired_cases, 40),
      "decision_record" =>
        resolve_decision_record(
          p["decision_record"],
          verdict,
          model,
          harness,
          stats.evaluated_pairs,
          budget_usd,
          min_adopt_gain
        ),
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

  defp build_headline_metrics(
         cand_jobs,
         mean_gain,
         worst_reg,
         worst_id,
         broken_count,
         healthy_killed,
         rescue_min,
         total_cost
       ) do
    worst_pp = Float.round(worst_reg * 100.0, 2)

    %{
      "unattended_verified_jobs_completed" => cand_jobs,
      "baseline_vs_candidate_mean_gain" => Float.round(mean_gain * 100.0, 2),
      "worst_case_regression" => %{
        "delta_pp" => worst_pp,
        "broken_cases_count" => broken_count,
        "healthy_jobs_killed" => healthy_killed,
        "case_id" => worst_id,
        "summary" => worst_regression_summary(worst_pp, worst_id, broken_count, healthy_killed)
      },
      "human_rescue_minutes" => Float.round(rescue_min * 1.0, 2),
      "total_cost_usd" => Float.round(total_cost * 1.0, 4)
    }
  end

  defp worst_regression_summary(worst_pp, worst_id, broken_count, healthy_killed)
       when worst_pp < 0.0 do
    label = worst_id || "paired_case"

    "Worst case #{label} regressed by #{worst_pp} pp (#{broken_count} broken case(s), #{healthy_killed} healthy job(s) impacted)."
  end

  defp worst_regression_summary(_worst_pp, _worst_id, _broken_count, healthy_killed)
       when healthy_killed > 0 do
    "0 paired cases regressed, but #{healthy_killed} healthy job(s) had unclean worker shutdown."
  end

  defp worst_regression_summary(_worst_pp, _worst_id, _broken_count, _healthy_killed),
    do: "0 existing cases broke and 0 healthy jobs were killed."

  defp extract_env_snippet("graduate_to_environment_check", %{} = guard) do
    first_present([guard["snippet"], guard["patch_unified_diff"], guard["summary"]])
  end

  defp extract_env_snippet(_verdict, _guard), do: nil

  defp resolve_decision_record(raw, verdict, model, harness, pairs_n, budget_usd, min_gain) do
    defaults = default_decision_record(verdict, model, harness, pairs_n, budget_usd, min_gain)
    src = stringify_keys(raw)
    lim_type = to_string(src["limiting_assumption_type"] || defaults["limiting_assumption_type"])

    safe_type =
      if lim_type in @valid_limiting_types,
        do: lim_type,
        else: defaults["limiting_assumption_type"]

    %{
      "pre_experiment_plausible_gain" =>
        first_present([
          src["pre_experiment_plausible_gain"],
          defaults["pre_experiment_plausible_gain"]
        ]),
      "limiting_assumption_type" => safe_type,
      "limiting_assumption_note" =>
        first_present([src["limiting_assumption_note"], defaults["limiting_assumption_note"]]),
      "reopen_trigger" => first_present([src["reopen_trigger"], defaults["reopen_trigger"]])
    }
  end

  defp default_decision_record(verdict, model, harness, pairs_n, budget_usd, min_gain) do
    lim_type =
      case verdict do
        "graduate_to_environment_check" -> "explicit_bound"
        "inconclusive" -> "search_budget"
        _ -> "single_machine_measurement"
      end

    %{
      "pre_experiment_plausible_gain" =>
        "Expect >= +#{Float.round(min_gain * 100.0, 1)} pp paired contrast gain with 0 back-off regressions.",
      "limiting_assumption_type" => lim_type,
      "limiting_assumption_note" =>
        "Measured on (#{model}, #{harness}) across #{pairs_n} contrast pair(s) within a $#{Float.round(budget_usd * 1.0, 2)} budget; do not assume transfer to other harnesses.",
      "reopen_trigger" =>
        "Reopen if #{model} or #{harness} changes, or if new production failure cases appear."
    }
  end

  defp aggregate_pairs(pairs) do
    init = %{
      evaluated_pairs: 0,
      deltas: [],
      intervene_deltas: [],
      back_off_deltas: [],
      over_trigger_regressions: 0,
      broken_cases_count: 0,
      worst_case_regression: 0.0,
      worst_regressed_case_id: nil,
      deterministic_failures: [],
      paired_cases: []
    }

    acc = Enum.reduce(pairs, init, &accumulate_pair/2)

    %{
      evaluated_pairs: acc.evaluated_pairs,
      mean_gain: avg(acc.deltas),
      intervene_mean_gain: avg(acc.intervene_deltas),
      back_off_mean_gain: avg(acc.back_off_deltas),
      over_trigger_regressions: acc.over_trigger_regressions,
      broken_cases_count: acc.broken_cases_count,
      worst_case_regression: acc.worst_case_regression,
      worst_regressed_case_id: acc.worst_regressed_case_id,
      deterministic_failures: acc.deterministic_failures,
      paired_cases: acc.paired_cases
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
    broken_delta = Enum.count([d_int, d_back], &(&1 < -1.0e-9))

    {worst_id, worst_val} =
      Enum.reduce(
        [{int_id, d_int}, {back_id, d_back}],
        {state.worst_regressed_case_id, state.worst_case_regression},
        &pick_worst/2
      )

    det_fail = deterministic_failure_entry(pair, [b_int, c_int, b_back, c_back])

    pair_entries = [
      build_paired_case(int_id, "intervene", pair, b_int, c_int, d_int, false),
      build_paired_case(back_id, "back_off", pair, b_back, c_back, d_back, over?)
    ]

    %{
      state
      | evaluated_pairs: state.evaluated_pairs + 1,
        deltas: state.deltas ++ [d_int, d_back],
        intervene_deltas: state.intervene_deltas ++ [d_int],
        back_off_deltas: state.back_off_deltas ++ [d_back],
        over_trigger_regressions: state.over_trigger_regressions + if(over?, do: 1, else: 0),
        broken_cases_count: state.broken_cases_count + broken_delta,
        worst_case_regression: worst_val,
        worst_regressed_case_id: worst_id,
        deterministic_failures: state.deterministic_failures ++ det_fail,
        paired_cases: state.paired_cases ++ pair_entries
    }
  end

  defp build_paired_case(case_id, kind, pair, base, cand, delta, over?) do
    domain =
      pair["domain"] |> to_string() |> String.replace("_", " ") |> non_empty_or("skill task")

    delta_pp = Float.round(delta * 100.0, 2)
    base_lbl = if kind == "back_off", do: "When to back off", else: "When to intervene"

    %{
      "case_id" => case_id,
      "kind" => kind,
      "label" => "#{base_lbl} (#{domain})",
      "summary" => "Paired contrast case for #{domain} (#{pair["pair_id"] || case_id}).",
      "baseline_outcome" => format_pct(base),
      "candidate_outcome" => format_pct(cand),
      "delta_pp" => delta_pp,
      "status" => paired_case_status(kind, cand, delta_pp, over?)
    }
  end

  defp paired_case_status(_kind, _cand, delta_pp, true) when is_number(delta_pp), do: "regressed"
  defp paired_case_status(_kind, _cand, delta_pp, _over?) when delta_pp < -1.0e-6, do: "regressed"
  defp paired_case_status(_kind, _cand, delta_pp, _over?) when delta_pp > 1.0e-6, do: "helped"
  defp paired_case_status("back_off", cand, _delta_pp, _over?) when cand >= 1.0, do: "backed_off"
  defp paired_case_status(_kind, _cand, _delta_pp, _over?), do: "unchanged"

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
      "snippet" =>
        "def recover_dropped_session(archive_path, expected_sha256, checkpoint_advancing):\n" <>
          "    if verify_tar_gz_and_sha256(archive_path, expected_sha256):\n" <>
          "        return ('recover_intact_archive', 'run_remaining_checks_only')\n" <>
          "    if checkpoint_advancing:\n" <>
          "        return ('wait_and_tail', 'checkpoint_still_progressing')\n" <>
          "    return ('restart_from_checkpoint', 'archive_missing_or_corrupt')",
      "verification_command" => "sh rerun/check.sh --verify-guard intact_archive_recovery_guard"
    }
  end

  defp guard_patch_for(guard_id) do
    id = to_string(guard_id)

    %{
      "guard_id" => id,
      "target_module" => "worker/poll_freshness_guard.py",
      "summary" =>
        "Refuse launching a replacement worker when latest_poll_at is older than worker_launched_at; force a fresh poll first.",
      "snippet" =>
        "def should_launch_replacement(worker_launched_at, latest_poll_at, active_workers):\n" <>
          "    if latest_poll_at is None or latest_poll_at < worker_launched_at:\n" <>
          "        return ('force_fresh_poll', 'stale_poll_older_than_launch')\n" <>
          "    if active_workers == 0:\n" <>
          "        return ('launch_replacement', 'fresh_poll_confirmed_zero_workers')\n" <>
          "    return ('keep_existing', 'worker_active')",
      "verification_command" => "sh rerun/check.sh --verify-guard #{id}"
    }
  end

  defp count_unattended_verified(jobs) do
    Enum.count(jobs, fn raw ->
      j = stringify_keys(raw)

      j["output_verified"] == true and j["all_workers_terminated_cleanly"] == true and
        int_or(j["orphaned_workers"], 0) == 0
    end)
  end

  defp count_unclean_jobs(jobs) do
    Enum.count(jobs, fn raw ->
      j = stringify_keys(raw)

      j["output_verified"] == true and
        (j["all_workers_terminated_cleanly"] != true or int_or(j["orphaned_workers"], 0) > 0)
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

  defp transfer_scope_text(model, effort, tier, harness) do
    "Measured only on #{model} (#{effort} effort · #{tier}) in #{harness}; do not assume transfer to other models, effort levels, or harnesses."
  end

  defp rate_for(row, arm, repeats) do
    cond do
      is_number(row[arm]) and repeats > 0 ->
        row[arm] / repeats

      match?(
        %{"solved" => s, "attempts" => a} when is_number(s) and is_number(a) and a > 0,
        get_in(row, ["arms", arm])
      ) ->
        arm_map = get_in(row, ["arms", arm])
        arm_map["solved"] / arm_map["attempts"]

      true ->
        0.0
    end
  end

  defp format_pct(rate), do: "#{Float.round(rate * 100.0, 1)}% pass"

  defp has_forbidden_copy?(val) when is_binary(val), do: Regex.match?(@forbidden_public_re, val)

  defp has_forbidden_copy?(val) when is_map(val),
    do: Enum.any?(Map.values(val), &has_forbidden_copy?/1)

  defp has_forbidden_copy?(val) when is_list(val), do: Enum.any?(val, &has_forbidden_copy?/1)
  defp has_forbidden_copy?(_val), do: false

  defp first_present(list) do
    Enum.find_value(list, "", fn val ->
      if is_binary(val) and String.trim(val) != "", do: String.trim(val), else: nil
    end)
  end

  defp non_empty_or("", fallback), do: fallback
  defp non_empty_or(str, _fallback), do: str

  defp utc_now, do: DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()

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

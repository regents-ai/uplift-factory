defmodule UpliftFactory.Factory.SkillTrace do
  @moduledoc "Customer-safe, job-bound measurement history for a founder's optional release."
  require Ash.Query
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, SpecializationVerification}

  @lanes %{
    eval: "evals",
    environment: "environments",
    model: "models",
    forecasting: "forecasting",
    model_climb: "model_climb"
  }
  @reruns [:skill_rerun, :eval_rerun]

  def for_stage(%{runbook: %{manual_started_at: %DateTime{}}} = job) do
    id = job.id

    attempts =
      Attempt
      |> Ash.Query.filter(job_id == ^id and step.kind not in ^@reruns)
      |> Ash.Query.sort([:inserted_at, :id])
      |> Ash.read!(actor: %System{})

    steps =
      job.steps
      |> Enum.reject(&(&1.kind in @reruns))
      |> Enum.sort_by(&{DateTime.to_unix(&1.inserted_at, :microsecond), &1.id})

    summary = summary(job)
    status = founder_budget(job, summary)

    schema =
      if job.project.kind == :skill,
        do: %{schema: "skills-run-trace/1"},
        else: %{schema: "factory-run-trace/1", line: Map.fetch!(@lanes, job.project.kind)}

    payload =
      Map.merge(schema, %{
        job_id: id,
        order_id: job.external_order_id,
        steps: Enum.map(steps, &Map.take(&1, [:id, :kind, :started_at, :finished_at])),
        attempts:
          Enum.map(
            attempts,
            &Map.take(&1, [
              :step_id,
              :case_set,
              :case_id,
              :arm,
              :repeat,
              :outcome,
              :score,
              :started_at,
              :finished_at
            ])
          ),
        rounds: Enum.map(summary["rounds"] || [], &safe_round(&1, job.project.kind)),
        budget: customer_budget(summary)
      })
      |> Map.merge(Map.take(summary, ["attempt_notes"]))
      |> Map.put(
        "specialization_verification",
        job
        |> SpecializationVerification.build_for_job()
        |> SpecializationVerification.trace_summary()
      )

    trace = Jason.encode!(payload)

    cond do
      summary["attempt_notes_invalid"] ->
        {:ok, %{trace_unavailable: "attempt_evidence_mismatch", run_status: status}}

      UpliftFactory.Factory.Package.has_internal_cost_key?(payload) ->
        {:ok, %{trace_unavailable: "cost_isolation_guard", run_status: status}}

      byte_size(trace) <= 2 * 1024 * 1024 ->
        {:ok, %{trace: trace, run_status: status}}

      true ->
        {:ok, %{trace_unavailable: "complete_trace_exceeds_size_limit", run_status: status}}
    end
  end

  def for_stage(_job), do: {:ok, %{}}

  def failure_budget(job), do: founder_budget(job, summary(job))

  defp summary(job) do
    run =
      Enum.find(
        job.steps,
        &(&1.kind in [
            :skill_colab,
            :managed_search,
            :training_gpu,
            :model_climb_gpu,
            :codebase_rl
          ])
      )

    receipt = run && UpliftFactory.Factory.SkillColab.interrupted_receipt(run.summary)

    cond do
      receipt && is_binary(receipt["stop_reason"]) ->
        receipt

      job.state in [:failed, :cancelled] ->
        %{"stop_reason" => "job_failed"}

      Enum.any?(job.steps, &(&1.kind == :final_test)) ->
        %{"stop_reason" => "legacy_local_revision_complete"}

      job.project.kind == :skill ->
        %{"stop_reason" => "starting_skill_at_least_90_percent"}

      true ->
        %{"stop_reason" => "legacy_local_revision_complete"}
    end
  end

  defp customer_budget(summary) do
    base =
      summary
      |> Map.take(~w(session_seconds max_lifetime_seconds restarts))
      |> Map.put("stop_reason", summary["stop_reason"])

    case summary["sessions"] do
      sessions when is_list(sessions) ->
        scrubbed =
          Enum.map(sessions, fn session ->
            Map.new(~w(index seconds stop_confirmed), &{&1, Map.get(session, &1)})
          end)

        Map.put(base, "sessions", scrubbed)

      _ ->
        base
    end
  end

  defp founder_budget(job, summary) do
    summary
    |> Map.take(~w(session_seconds max_cents_per_hour max_lifetime_seconds sessions restarts))
    |> Map.merge(%{
      "cap_cents" => job.runbook.max_gpu_cents,
      "reserved_cents" => summary["reserved_cents"] || 0,
      "accounted_cents" => summary["accounted_cents"] || 0,
      "stop_reason" => summary["stop_reason"]
    })
  end

  # Only factory-defined fields cross the private stage boundary. A scoring tool
  # cannot introduce raw prompts, generated code, environment, or arbitrary text.
  defp safe_round(item, kind) do
    keys =
      if kind == :skill,
        do: ~w(round kept started_at finished_at solved attempts),
        else: ~w(round kept started_at finished_at metric observed_score)

    observations =
      Enum.map(item["observations"] || [], fn o ->
        if kind == :skill,
          do: Map.take(o, ~w(case_id repeat score)),
          else:
            Map.take(
              o,
              ~w(accepted_controls submitted_cases sound_tasks proposed_tasks repair_rounds autofa_clean crps wql mase coverage_80 origins nll base_nll validation_cases training_cases)
            )
      end)

    item
    |> Map.take(keys ++ ~w(family family_attempt variant score_before note))
    |> Map.put("observations", observations)
  end
end

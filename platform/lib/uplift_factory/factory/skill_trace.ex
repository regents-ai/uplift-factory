defmodule UpliftFactory.Factory.SkillTrace do
  @moduledoc "Customer-safe, job-bound measurement history for a founder's optional release."
  require Ash.Query
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Attempt

  def for_stage(%{runbook: %{manual_started_at: %DateTime{}}} = job) do
    id = job.id

    attempts =
      Attempt
      |> Ash.Query.filter(job_id == ^id and step.kind != :skill_rerun)
      |> Ash.Query.sort([:inserted_at, :id])
      |> Ash.read!(actor: %System{})

    steps =
      job.steps
      |> Enum.reject(&(&1.kind == :skill_rerun))
      |> Enum.sort_by(&{DateTime.to_unix(&1.inserted_at, :microsecond), &1.id})

    run = Enum.find(steps, &(&1.kind == :skill_colab))

    summary =
      cond do
        run ->
          run.summary

        Enum.any?(steps, &(&1.kind == :final_test)) ->
          %{"stop_reason" => "legacy_local_revision_complete"}

        true ->
          %{"stop_reason" => "starting_skill_at_least_90_percent"}
      end

    budget = %{
      cap_cents: job.runbook.max_gpu_cents,
      reserved_cents: summary["reserved_cents"] || 0,
      accounted_cents: summary["accounted_cents"] || 0,
      stop_reason: summary["stop_reason"]
    }

    trace =
      Jason.encode!(%{
        schema: "skills-run-trace/1",
        job_id: id,
        order_id: job.external_order_id,
        steps: Enum.map(steps, &row(&1, [:id, :kind, :started_at, :finished_at])),
        attempts:
          Enum.map(
            attempts,
            &row(&1, [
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
        rounds: summary["rounds"] || [],
        budget:
          Map.merge(
            budget,
            Map.take(summary, [
              "session_seconds",
              "max_cents_per_hour",
              "max_lifetime_seconds",
              "sessions",
              "restarts"
            ])
          )
      })

    if byte_size(trace) <= 2 * 1024 * 1024,
      do: {:ok, %{trace: trace}},
      else: {:error, :trace_exceeds_private_stage_limit}
  end

  def for_stage(_job), do: {:ok, %{}}

  defp row(record, keys),
    do: record |> Map.take(keys) |> Map.put(:cost_cents, Decimal.to_float(record.cost_cents))
end

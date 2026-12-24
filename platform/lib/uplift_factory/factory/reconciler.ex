defmodule UpliftFactory.Factory.Reconciler do
  @moduledoc """
  Five-minute Oban cron worker (`:outside_calls`) that keeps external side
  effects reconciled without shortening Oban's 12-hour global Lifeline:

  1. **Orphaned Colab VM Reaper:** Finds unfinished Colab steps whose
     write-ahead `spend.json` records a `"starting"` or `"active"` session with
     a dead OS process (`pid`), runs `colab stop` via the saved session handle,
     measures post-stop Compute Units, and fails the step with its exact
     reconciled `cost_cents`.
  2. **Undelivered External Order Retry:** Finds `:reported` external-order jobs
     that are not yet marked `delivered_at` and have no open escalation,
     verifies `Runbook.may_deliver?/1`, and enqueues `OrderBridge` delivery.
  """

  use Oban.Worker,
    queue: :outside_calls,
    max_attempts: 1,
    unique: [period: 120, states: [:available, :scheduled, :executing]]

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Autopilot, Job, OrderBridge, SpendJournal, Step}
  alias UpliftFactory.Factory.Step.Run

  @colab_kinds [
    :training_gpu,
    :eval_prime_rl,
    :task_generation,
    :skill_colab,
    :managed_search,
    :model_climb_gpu,
    :codebase_rl
  ]

  @impl Oban.Worker
  def perform(%Oban.Job{}) do
    reap_orphaned_colab_steps()
    retry_undelivered_orders()
    :ok
  end

  @doc "Reaps any unfinished Colab GPU step whose OS process died mid-run."
  @spec reap_orphaned_colab_steps() :: non_neg_integer()
  def reap_orphaned_colab_steps do
    actor = %System{}

    steps =
      Step
      |> Ash.Query.filter(kind in ^@colab_kinds and is_nil(finished_at))
      |> Ash.Query.load(job: :project)
      |> Ash.read!(actor: actor)

    Enum.count(steps, &reap_step_if_orphaned(&1, actor))
  end

  @doc "Enqueues delivery (or escalates) for any `:reported` external-order job not yet delivered."
  @spec retry_undelivered_orders() :: non_neg_integer()
  def retry_undelivered_orders do
    if OrderBridge.enabled?() do
      actor = %System{}

      jobs =
        Job
        |> Ash.Query.filter(
          state == :reported and not is_nil(external_order_id) and is_nil(delivered_at) and
            is_nil(escalation_reason)
        )
        |> Ash.Query.load([:project, :steps])
        |> Ash.read!(actor: actor)

      Enum.count(jobs, &reconcile_delivery(&1, actor))
    else
      0
    end
  end

  defp reap_step_if_orphaned(step, actor) do
    dir = Path.join(step.job.project.workspace, Run.folder(step))

    if SpendJournal.orphaned_colab?(dir) do
      _ = SpendJournal.reap_orphan_colab(dir)
      # Preserve intact packaged archives instead of failing a completed deliverable (R14/R30)
      if has_intact_archive?(step.job) do
        false
      else
        step
        |> Ash.Changeset.for_update(
          :fail,
          %{error: "Orphaned Colab runtime reaped after host crash"},
          actor: actor
        )
        |> Ash.update!()

        true
      end
    else
      false
    end
  end

  defp has_intact_archive?(%{project: %{workspace: ws}} = job) when is_binary(ws) do
    archive_dir = Path.join([ws, "jobs", job.id, "package"])

    archive_dir
    |> Path.join("*.tar.gz")
    |> Path.wildcard()
    |> Enum.any?(fn path ->
      match?({:recover_existing_archive, _}, OrderBridge.inspect_dropped_order_archive(path))
    end)
  end

  defp has_intact_archive?(_job), do: false

  defp reconcile_delivery(job, actor) do
    case Autopilot.may_deliver?(job) do
      {:ok, :deliver} ->
        case OrderBridge.enqueue_delivery(job.id, job.external_order_id) do
          {:ok, _oban_job} -> true
          _error -> false
        end

      {:escalate, reason} ->
        Factory.escalate_job!(job, reason, actor: actor)
        false

      {:hold, :manual} ->
        false
    end
  end
end

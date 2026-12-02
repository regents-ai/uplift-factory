defmodule UpliftFactory.Factory.Job.Notices do
  @moduledoc """
  Tells every machine listening that a job has moved on from a step, failed,
  been cancelled or been paused, or that one of its attempts has finished, once
  its transaction commits: a notice on Oban's notifier, channel
  `:factory_jobs`, `%{"job" => id, "event" => action, "state" => state}` for
  the job and `%{"job" => id, "attempt" => id}` for an attempt. The operator
  command following the job, which may run its queue on another machine than
  the one that paused or cancelled it, waits for these
  (`Mix.UpliftFactory.Command.wait!/2`).

  When a job with an `:auto` runbook (or an external order awaiting delivery)
  enters a gate (`:awaiting_review`, `:awaiting_training_approval`, or
  `:reported`), enqueues `UpliftFactory.Factory.Autopilot` cleanly outside the
  job's own transaction.
  """

  use Ash.Notifier

  alias UpliftFactory.Factory.{Attempt, Job}

  @events [
    :finish_intake,
    :finish_managed_search,
    :agree_environment,
    :finish_scoring_check,
    :refuse_cases,
    :report_skill_baseline,
    :finish_baseline,
    :finish_rewrite,
    :finish_improvement,
    :finish_selection,
    :finish_final_test,
    :agree_eval,
    :finish_build,
    :finish_eval_baseline,
    :finish_rerun,
    :fail_rerun,
    :finish_prime_rl_eval,
    :fail_prime_rl_eval,
    :check_generated_tasks,
    :accept_tasks,
    :refuse_tasks,
    :finish_soundness,
    :stop_soundness,
    :finish_environment_baseline,
    :finish_model_intake,
    :finish_qualify,
    :finish_model_baseline,
    :finish_training_package,
    :finish_training_plan,
    :finish_training,
    :finish_model_final_test,
    :finish_forecast_eval,
    :finish_model_climb,
    :mark_delivered,
    :escalate,
    :clear_escalation,
    :fail,
    :cancel,
    :pause
  ]

  @autopilot_states [:awaiting_review, :awaiting_training_approval, :reported]

  @impl true
  def notify(%Ash.Notifier.Notification{resource: Job, action: %{name: event}, data: job})
      when event in @events do
    Oban.Notifier.notify(Oban, :factory_jobs, %{job: job.id, event: event, state: job.state})
    maybe_enqueue_autopilot(job)
    :ok
  end

  def notify(%Ash.Notifier.Notification{resource: Attempt, action: %{name: :run}, data: attempt}) do
    Oban.Notifier.notify(Oban, :factory_jobs, %{job: attempt.job_id, attempt: attempt.id})
  end

  def notify(_notification), do: :ok

  @doc "Queues automation for a transition or an interrupted order."
  def enqueue_autopilot(job) do
    %{"job_id" => job.id, "state" => Atom.to_string(job.state)}
    |> Oban.Job.new(
      worker: "UpliftFactory.Factory.Autopilot",
      queue: :factory,
      max_attempts: 3,
      unique: [
        period: 120,
        keys: [:job_id, :state],
        states: [:available, :scheduled, :executing, :retryable]
      ]
    )
    |> Oban.insert()
  end

  defp maybe_enqueue_autopilot(%{state: state, runbook: %{managed_offer: offer}} = job)
       when state in [:awaiting_success, :awaiting_tasks] and is_binary(offer),
       do: enqueue_autopilot(job)

  defp maybe_enqueue_autopilot(
         %{state: :awaiting_success, runbook: %{skills_pilot_success: statement}} = job
       )
       when is_binary(statement), do: enqueue_autopilot(job)

  defp maybe_enqueue_autopilot(%{state: state} = job) when state in @autopilot_states do
    auto? = match?(%{runbook: %{mode: :auto}, escalation_reason: nil}, job)

    pending_order_delivery? =
      state == :reported and is_binary(job.external_order_id) and is_nil(job.delivered_at) and
        is_nil(job.escalation_reason)

    if auto? or pending_order_delivery? do
      enqueue_autopilot(job)
    end
  end

  defp maybe_enqueue_autopilot(_job), do: :ok
end

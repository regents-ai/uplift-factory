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
  """

  use Ash.Notifier

  alias UpliftFactory.Factory.{Attempt, Job}

  @events [
    :finish_intake,
    :finish_scoring_check,
    :refuse_cases,
    :finish_baseline,
    :finish_rewrite,
    :finish_improvement,
    :finish_selection,
    :finish_final_test,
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
    :fail,
    :cancel,
    :pause
  ]

  @impl true
  def notify(%Ash.Notifier.Notification{resource: Job, action: %{name: event}, data: job})
      when event in @events do
    Oban.Notifier.notify(Oban, :factory_jobs, %{job: job.id, event: event, state: job.state})
  end

  def notify(%Ash.Notifier.Notification{resource: Attempt, action: %{name: :run}, data: attempt}) do
    Oban.Notifier.notify(Oban, :factory_jobs, %{job: attempt.job_id, attempt: attempt.id})
  end

  def notify(_notification), do: :ok
end

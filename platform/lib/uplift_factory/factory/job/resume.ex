defmodule UpliftFactory.Factory.Job.Resume do
  @moduledoc """
  Once a job is resumed, its unfinished work is queued again, in the same
  transaction, through the same triggers that queued it first: each step not
  yet started runs, each queued attempt starts, each running attempt (one whose
  run was waiting when the job paused) runs, and each measuring step whose
  attempts have all finished completes. Every trigger's job is unique to its
  record, so one still in Oban is kept rather than doubled, and none runs a
  finished step or attempt again.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, Step}

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.after_action(changeset, fn _changeset, job ->
      job_id = job.id

      steps =
        Step
        |> Ash.Query.filter(job_id == ^job_id and is_nil(finished_at))
        |> Ash.read!(actor: %System{})

      attempts =
        Attempt
        |> Ash.Query.filter(job_id == ^job_id and state in [:queued, :running])
        |> Ash.read!(actor: %System{})

      measuring = MapSet.new(attempts, & &1.step_id)
      {planned, unplanned} = Enum.split_with(steps, & &1.plan)

      {managed, remaining} =
        Enum.split_with(
          unplanned,
          &(&1.kind in [:skill_colab, :managed_search] or &1.tool == "managed-colab-model")
        )

      {gpu, local} =
        Enum.split_with(
          remaining,
          &(&1.kind in [:eval_prime_rl, :training_gpu, :model_climb_gpu, :codebase_rl])
        )

      AshOban.run_triggers(local, :run)
      AshOban.run_triggers(gpu, :run_gpu)
      AshOban.run_triggers(managed, :run_skill_colab)
      AshOban.run_triggers(Enum.reject(planned, &MapSet.member?(measuring, &1.id)), :complete)
      AshOban.run_triggers(Enum.filter(attempts, &(&1.state == :queued)), :start)
      AshOban.run_triggers(Enum.filter(attempts, &(&1.state == :running)), :run)
      {:ok, job}
    end)
  end
end

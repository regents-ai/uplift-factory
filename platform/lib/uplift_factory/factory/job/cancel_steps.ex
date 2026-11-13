defmodule UpliftFactory.Factory.Job.CancelSteps do
  @moduledoc """
  Once a job is cancelled, so are its steps' background jobs: one still waiting
  never runs, and Oban stops one that is running, which stops its tool
  (`UpliftFactory.Runner`).
  """

  use Ash.Resource.Change

  import Ecto.Query, only: [from: 2]

  alias UpliftFactory.Factory.Step.Workers.Run

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.after_transaction(changeset, fn
      _changeset, {:ok, job} = result ->
        {:ok, _cancelled} = Oban.cancel_all_jobs(step_jobs(job.id))
        result

      _changeset, error ->
        error
    end)
  end

  @impl true
  def atomic(changeset, opts, context), do: {:ok, change(changeset, opts, context)}

  defp step_jobs(job_id) do
    from(j in Oban.Job,
      where:
        j.worker == ^Oban.Worker.to_string(Run) and fragment("?->>'job_id' = ?", j.args, ^job_id)
    )
  end
end

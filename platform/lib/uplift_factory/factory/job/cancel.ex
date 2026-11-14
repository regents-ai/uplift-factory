defmodule UpliftFactory.Factory.Job.Cancel do
  @moduledoc """
  Once a job is cancelled, so is its work: in the same transaction its queued
  and running attempts are `cancelled`, and once that commits Oban cancels
  every background job of it. One still waiting never runs; one running is
  stopped, on whichever machine runs it, which stops its tool and every process
  the tool started (`UpliftFactory.Runner`).
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Attempt
  alias UpliftFactory.Factory.Job.Background

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.after_action(fn _changeset, job ->
      job_id = job.id

      Attempt
      |> Ash.Query.filter(job_id == ^job_id and state in [:queued, :running])
      |> Ash.bulk_update!(:cancel, %{},
        actor: %System{},
        strategy: [:atomic, :stream],
        return_errors?: true
      )

      {:ok, job}
    end)
    |> Ash.Changeset.after_transaction(fn
      _changeset, {:ok, job} = result ->
        {:ok, _cancelled} = Oban.cancel_all_jobs(Background.all(job.id))
        result

      _changeset, error ->
        error
    end)
  end
end

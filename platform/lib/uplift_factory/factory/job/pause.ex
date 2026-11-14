defmodule UpliftFactory.Factory.Job.Pause do
  @moduledoc """
  Once a job is paused, Oban cancels its background jobs still waiting to run,
  in the same transaction: no queued attempt or step starts, and the one
  running finishes as it would. A background job that reaches a paused job
  anyway does nothing, since every step and attempt trigger runs only while
  its job is not paused. Resuming queues them again
  (`UpliftFactory.Factory.Job.Resume`).
  """

  use Ash.Resource.Change

  alias UpliftFactory.Factory.Job.Background

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.after_action(changeset, fn _changeset, job ->
      {:ok, _cancelled} = Oban.cancel_all_jobs(Background.waiting(job.id))
      {:ok, job}
    end)
  end
end

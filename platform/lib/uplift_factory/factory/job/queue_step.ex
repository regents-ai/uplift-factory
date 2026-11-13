defmodule UpliftFactory.Factory.Job.QueueStep do
  @moduledoc """
  Queues the job's next step, of the kind `kind`, in the transaction that moves
  the job on to it, with the inputs that kind takes from the job
  (`inputs/1` of its module, `UpliftFactory.Factory.Step.Kind`).
  """

  use Ash.Resource.Change

  alias UpliftFactory.Factory.Step.Kind

  @impl true
  def change(changeset, opts, _context) do
    kind = Keyword.fetch!(opts, :kind)

    Ash.Changeset.after_action(changeset, fn _changeset, job ->
      Kind.queue!(kind, job.id, Kind.module(kind).inputs(job))
      {:ok, job}
    end)
  end
end

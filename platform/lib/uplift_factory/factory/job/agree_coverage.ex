defmodule UpliftFactory.Factory.Job.AgreeCoverage do
  @moduledoc """
  Records what an environment job must deliver (`UpliftFactory.Factory.Coverage`):
  what it covers, how many tasks, the bar for a sound task, the repeats and who
  agreed, with the time.

  An agreement is made once: the job is saved only while it still waits for its
  agreement, so two agreements made at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:coverage, %{
      statement: Ash.Changeset.get_argument(changeset, :statement),
      tasks: Ash.Changeset.get_argument(changeset, :tasks),
      sound_bar: Ash.Changeset.get_argument(changeset, :sound_bar),
      repeats: Ash.Changeset.get_argument(changeset, :repeats),
      baseline_mode: Ash.Changeset.get_argument(changeset, :baseline_mode),
      agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
      agreed_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
  end
end

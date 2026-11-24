defmodule UpliftFactory.Factory.Job.AgreeSuccess do
  @moduledoc """
  Records what success means for a job (`UpliftFactory.Factory.Success`): the
  statement, the pass bar, the repeats and who agreed, with the time.

  An agreement is made once: the job is saved only while it still waits for its
  agreement, so two agreements made at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:success, %{
      statement: Ash.Changeset.get_argument(changeset, :statement),
      pass_bar: Ash.Changeset.get_argument(changeset, :pass_bar),
      repeats: Ash.Changeset.get_argument(changeset, :repeats),
      scorer: Ash.Changeset.get_argument(changeset, :scorer) || :exact,
      agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
      agreed_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
  end
end

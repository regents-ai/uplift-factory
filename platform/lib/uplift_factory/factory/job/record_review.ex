defmodule UpliftFactory.Factory.Job.RecordReview do
  @moduledoc """
  Records an eval job's case review (`UpliftFactory.Factory.Review`): who
  reviewed the cases, their notes and the cases they rejected, with the time.

  A review is made once: the job is saved only while it still waits for its
  review, so two reviews made at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:review, %{
      reviewed_by: Ash.Changeset.get_argument(changeset, :reviewed_by),
      reviewed_at: DateTime.utc_now(),
      notes: Ash.Changeset.get_argument(changeset, :notes),
      rejected: changeset |> Ash.Changeset.get_argument(:rejected) |> Enum.uniq() |> Enum.sort()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_review))
  end
end

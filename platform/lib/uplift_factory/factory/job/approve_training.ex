defmodule UpliftFactory.Factory.Job.ApproveTraining do
  @moduledoc """
  Records a person's approval of a model job's training
  (`UpliftFactory.Factory.TrainingApproval`): the learning rate and who
  approved, with the time.

  An approval is given once: the job is saved only while it still waits for
  it, so two approvals given at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:training_approval, %{
      learning_rate: Ash.Changeset.get_argument(changeset, :learning_rate),
      approved_by: Ash.Changeset.get_argument(changeset, :approved_by),
      approved_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_training_approval))
  end
end

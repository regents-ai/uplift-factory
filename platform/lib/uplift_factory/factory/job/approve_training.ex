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
    backend = Ash.Changeset.get_argument(changeset, :backend)
    gpu = Ash.Changeset.get_argument(changeset, :gpu)
    mode = Ash.Changeset.get_argument(changeset, :mode)

    cond do
      backend == :colab and is_nil(gpu) ->
        Ash.Changeset.add_error(changeset,
          field: :gpu,
          message:
            "Choose a Colab GPU (auto, L4, G4, A100 or H100) when training with backend :colab"
        )

      backend == :local and not is_nil(gpu) ->
        Ash.Changeset.add_error(changeset,
          field: :gpu,
          message: "Local Mac training does not take a Colab GPU"
        )

      backend == :local and mode == :rl ->
        Ash.Changeset.add_error(changeset,
          field: :mode,
          message: "RL training requires an NVIDIA GPU (backend :colab)"
        )

      true ->
        changeset
        |> Ash.Changeset.force_change_attribute(:training_approval, %{
          learning_rate: Ash.Changeset.get_argument(changeset, :learning_rate),
          backend: backend,
          gpu: gpu,
          mode: mode,
          approved_by: Ash.Changeset.get_argument(changeset, :approved_by),
          approved_at: DateTime.utc_now()
        })
        |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_training_approval))
    end
  end
end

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
    optimizer = Ash.Changeset.get_argument(changeset, :optimizer)

    case validate_approval(backend, gpu, mode, optimizer) do
      :ok ->
        changeset
        |> Ash.Changeset.force_change_attribute(:training_approval, %{
          learning_rate: Ash.Changeset.get_argument(changeset, :learning_rate),
          backend: backend,
          gpu: gpu,
          mode: mode,
          optimizer: optimizer,
          approved_by: Ash.Changeset.get_argument(changeset, :approved_by),
          approved_at: DateTime.utc_now()
        })
        |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_training_approval))

      {:error, field, message} ->
        Ash.Changeset.add_error(changeset, field: field, message: message)
    end
  end

  defp validate_approval(:colab, nil, _mode, _optimizer),
    do:
      {:error, :gpu,
       "Choose a Colab GPU (auto, L4, G4, A100 or H100) when training with backend :colab"}

  defp validate_approval(:local, gpu, _mode, _optimizer) when not is_nil(gpu),
    do: {:error, :gpu, "Local Mac training does not take a Colab GPU"}

  defp validate_approval(:local, _gpu, :rl, _optimizer),
    do: {:error, :mode, "RL training requires an NVIDIA GPU (backend :colab)"}

  defp validate_approval(:local, _gpu, _mode, :muon),
    do: {:error, :optimizer, "Muon optimizer requires prime-rl on an NVIDIA GPU (backend :colab)"}

  defp validate_approval(_backend, _gpu, _mode, _optimizer), do: :ok
end

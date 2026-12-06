defmodule UpliftFactory.Factory.Job.AgreeModelClimb do
  @moduledoc """
  Validates backend/GPU rules and study track parity, then records
  `model_climb_terms` on the job.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Actors.System

  @impl true
  def change(changeset, _opts, _context) do
    backend = Ash.Changeset.get_argument(changeset, :backend)
    gpu = Ash.Changeset.get_argument(changeset, :gpu)
    track = Ash.Changeset.get_argument(changeset, :track)
    study_track = intake_track(changeset.data)

    case validate_terms(backend, gpu, track, study_track) do
      :ok ->
        changeset
        |> Ash.Changeset.force_change_attribute(:model_climb_terms, %{
          statement: Ash.Changeset.get_argument(changeset, :statement),
          track: track,
          backend: backend,
          gpu: gpu,
          max_cu: Ash.Changeset.get_argument(changeset, :max_cu),
          rollout_max_tokens: Ash.Changeset.get_argument(changeset, :rollout_max_tokens),
          recipe_dir: Ash.Changeset.get_argument(changeset, :recipe_dir),
          improvement_bar: Ash.Changeset.get_argument(changeset, :improvement_bar),
          level: Ash.Changeset.get_argument(changeset, :level),
          agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
          agreed_at: DateTime.utc_now()
        })
        |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))

      {:error, field, message} ->
        Ash.Changeset.add_error(changeset, field: field, message: message)
    end
  end

  defp intake_track(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.find(steps, &(&1.kind == :model_climb_intake)) do
      %{summary: %{"track" => track}} when is_binary(track) -> track
      _other -> nil
    end
  end

  defp validate_terms(:colab, nil, _track, _study_track),
    do:
      {:error, :gpu,
       "Choose a Colab GPU (auto, L4, G4, A100 or H100) when running with backend :colab"}

  defp validate_terms(:local, gpu, _track, _study_track) when not is_nil(gpu),
    do: {:error, :gpu, "Local offline Model-Climb verification does not take a Colab GPU"}

  defp validate_terms(_backend, _gpu, track, study_track)
       when is_binary(study_track) do
    if Atom.to_string(track) == study_track,
      do: :ok,
      else:
        {:error, :track,
         "Track #{track} does not match the study's intake track (#{study_track})"}
  end

  defp validate_terms(_backend, _gpu, _track, _study_track), do: :ok
end

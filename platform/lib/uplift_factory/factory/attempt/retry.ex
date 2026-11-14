defmodule UpliftFactory.Factory.Attempt.Retry do
  @moduledoc """
  A retry is the same case, arm and repeat asked again, with the same inputs
  and settings, as a new attempt whose `retry_of` is the one it replaces. Only
  the latest attempt there can be retried, only when it ended in an error, and
  only while its step is still to finish and its job is neither cancelled nor
  failed: an attempt that passed or failed stands, so retrying cannot pick a
  measurement's results.

  The step's row is locked in the retry's transaction, so a retry and the
  step's completion cannot cross: the step either completes first and refuses
  the retry, or waits for the retry and runs it.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, Step}

  @copied [
    :step_id,
    :job_id,
    :case_set,
    :case_id,
    :repeat,
    :arm,
    :model,
    :skill_sha256,
    :inputs,
    :inputs_sha256,
    :config,
    :config_sha256
  ]

  @impl true
  def change(changeset, _opts, _context) do
    id = Ash.Changeset.get_argument(changeset, :attempt_id)

    original =
      Attempt
      |> Ash.Query.filter(id == ^id)
      |> Ash.Query.load([:latest, :job])
      |> Ash.read_one!(actor: %System{})

    case refusal(original) do
      nil ->
        changeset
        |> Ash.Changeset.force_change_attributes(
          original
          |> Map.take(@copied)
          |> Map.put(:retry_of_id, original.id)
        )
        |> Ash.Changeset.before_action(&step_unfinished/1)

      message ->
        Ash.Changeset.add_error(changeset, field: :attempt_id, message: message)
    end
  end

  defp refusal(nil), do: "There is no such attempt"
  defp refusal(%{latest: false}), do: "This attempt has been retried already"

  defp refusal(%{outcome: outcome}) when outcome != :error,
    do: "Only an attempt that ended in an error can be retried"

  defp refusal(%{job: %{state: state}}) when state in [:cancelled, :failed],
    do: "Its job is #{state}"

  defp refusal(_original), do: nil

  defp step_unfinished(changeset) do
    step_id = Ash.Changeset.get_attribute(changeset, :step_id)

    step =
      Step
      |> Ash.Query.filter(id == ^step_id)
      |> Ash.Query.lock(:for_update)
      |> Ash.read_one!(actor: %System{})

    if step.finished_at,
      do:
        Ash.Changeset.add_error(changeset, field: :attempt_id, message: "Its step has finished"),
      else: changeset
  end
end

defmodule UpliftFactory.Factory.Step.WithinSpendCap do
  @moduledoc """
  A step that costs money starts only when its project's spend cap covers it:
  what the project's steps have cost, the estimates of its steps still to
  finish, and this step's estimate together stay within the cap.

  It runs in the transaction that queues the step, after locking the project's
  row, so two steps queued at once cannot both take the last of the cap.
  """

  use Ash.Resource.Validation

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Project

  @impl true
  def validate(changeset, _opts, _context) do
    job_id = Ash.Changeset.get_attribute(changeset, :job_id)
    estimate = Ash.Changeset.get_attribute(changeset, :estimate_cents)

    project =
      Project
      |> Ash.Query.filter(exists(jobs, id == ^job_id))
      |> Ash.Query.lock(:for_update)
      |> Ash.read_one!(actor: %System{})
      |> Ash.load!([:spent_cents, :held_cents], actor: %System{})

    if project.spent_cents + project.held_cents + estimate <= project.spend_cap_cents,
      do: :ok,
      else:
        {:error,
         field: :estimate_cents, message: "The project's spend cap does not cover this step"}
  end
end

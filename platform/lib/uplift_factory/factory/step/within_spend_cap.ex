defmodule UpliftFactory.Factory.Step.WithinSpendCap do
  @moduledoc """
  A step that costs money starts only when its project's spend cap covers it:
  what the project has committed (`committed_cents`: what its steps and
  attempts have cost and what its unfinished steps and running attempts hold)
  and this step's estimate together stay within the cap.

  It runs in the transaction that queues the step, after locking the project's
  row, as an attempt's start does (`UpliftFactory.Factory.Attempt.Reserve`), so
  two steps or attempts at once cannot both take the last of the cap.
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
      |> Ash.load!(:committed_cents, actor: %System{})

    if Decimal.gt?(Decimal.add(project.committed_cents, estimate), project.spend_cap_cents) do
      {:error,
       field: :estimate_cents, message: "The project's spend cap does not cover this step"}
    else
      :ok
    end
  end
end

defmodule UpliftFactory.Factory.Attempt.Reserve do
  @moduledoc """
  An attempt starts only when its project's spend cap covers the most it can
  cost (`UpliftFactory.Factory.Measurement.reservation/2`): what the project's
  steps and attempts have cost, what its steps still to finish and its running
  attempts hold, and this attempt's most together stay within the cap. The
  attempt then holds that most (`reserved_cents`) until it finishes, when its
  cost takes its place.

  It runs in the transaction that starts the attempt, after locking the
  project's row, so attempts starting at once, retries among them, cannot
  together take more than the cap.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Measurement, Project}

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.before_action(changeset, fn %{data: attempt} = changeset ->
      reservation = Measurement.reservation(attempt.inputs, attempt.config)
      job_id = attempt.job_id

      project =
        Project
        |> Ash.Query.filter(exists(jobs, id == ^job_id))
        |> Ash.Query.lock(:for_update)
        |> Ash.read_one!(actor: %System{})
        |> Ash.load!(:committed_cents, actor: %System{})

      if Decimal.gt?(Decimal.add(project.committed_cents, reservation), project.spend_cap_cents) do
        Ash.Changeset.add_error(changeset,
          field: :reserved_cents,
          message: "The project's spend cap does not cover this attempt"
        )
      else
        Ash.Changeset.force_change_attribute(changeset, :reserved_cents, reservation)
      end
    end)
  end
end

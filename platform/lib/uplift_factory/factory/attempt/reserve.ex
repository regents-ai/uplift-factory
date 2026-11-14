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

  Each try of a running attempt may spend up to what it holds, and a try that
  ends in an error after the model answered has spent it
  (`UpliftFactory.Factory.Attempt.Spend`), so each try runs only while the cap
  still covers what the project has committed, this attempt's earlier tries
  and its hold among it (`covers_try?/1`).
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Measurement, Project}

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.before_action(changeset, fn %{data: attempt} = changeset ->
      reservation = Measurement.reservation(attempt.inputs, attempt.config)
      project = attempt |> project() |> Ash.Query.lock(:for_update) |> committed()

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

  @doc """
  Whether the spend cap of the running `attempt`'s project covers another try
  of it. Every other start was checked with this attempt's spend and hold
  counted, so no lock is needed: the next try spends at most what it holds.
  """
  @spec covers_try?(UpliftFactory.Factory.Attempt.t()) :: boolean()
  def covers_try?(attempt) do
    project = attempt |> project() |> committed()
    not Decimal.gt?(project.committed_cents, project.spend_cap_cents)
  end

  defp project(%{job_id: job_id}), do: Ash.Query.filter(Project, exists(jobs, id == ^job_id))

  defp committed(query),
    do: query |> Ash.read_one!(actor: %System{}) |> Ash.load!(:committed_cents, actor: %System{})
end

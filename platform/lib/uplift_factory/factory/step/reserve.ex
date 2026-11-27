defmodule UpliftFactory.Factory.Step.Reserve do
  @moduledoc """
  A step that costs money is queued with an allowance (`allowance_cents`): what
  its project's spend cap still has free, the cap less what the project has
  committed (`committed_cents`), and never more than the step's estimate. Its
  tool spends within it, refusing any request it cannot cover
  (`runners/skill_improvement/allowance.py`), and the step holds it until it
  finishes, when its cost takes its place.

  A step whose allowance does not cover even one of its requests at their
  limits (`UpliftFactory.Factory.Improver.request/1`) is refused: nothing runs.

  It runs in the transaction that queues the step, after locking the project's
  row, as an attempt's start does (`UpliftFactory.Factory.Attempt.Reserve`), so
  two steps or attempts at once cannot both take the last of the cap.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Project, SpendJournal}

  @impl true
  def change(changeset, _opts, _context) do
    Ash.Changeset.before_action(changeset, fn changeset ->
      job_id = Ash.Changeset.get_attribute(changeset, :job_id)
      kind = Ash.Changeset.get_attribute(changeset, :kind)
      estimate = Ash.Changeset.get_attribute(changeset, :estimate_cents)
      inputs = Ash.Changeset.get_attribute(changeset, :inputs)

      project =
        Project
        |> Ash.Query.filter(exists(jobs, id == ^job_id))
        |> Ash.Query.lock(:for_update)
        |> Ash.read_one!(actor: %System{})
        |> Ash.load!(:committed_cents, actor: %System{})

      allowance =
        Decimal.min(Decimal.sub(project.spend_cap_cents, project.committed_cents), estimate)

      if Decimal.lt?(allowance, SpendJournal.minimum(kind, inputs)) do
        Ash.Changeset.add_error(changeset,
          field: :allowance_cents,
          message: "The project's spend cap does not cover even one of this step's requests"
        )
      else
        Ash.Changeset.force_change_attribute(changeset, :allowance_cents, allowance)
      end
    end)
  end
end

defmodule UpliftFactory.Factory.Project.CoversCommitted do
  @moduledoc """
  A project's new spend cap must cover what the project has already committed
  (`committed_cents`: what its steps and attempts have cost and what its
  unfinished steps and running attempts hold). It is read after locking the
  project's row, as a costly step's queueing does
  (`UpliftFactory.Factory.Step.WithinSpendCap`), so a cap lowered while a step
  or attempt starts cannot fall below what it takes.
  """

  use Ash.Resource.Validation

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Project

  @impl true
  def validate(%{data: %Project{id: id}} = changeset, _opts, _context) do
    cap = Ash.Changeset.get_attribute(changeset, :spend_cap_cents)

    project =
      Project
      |> Ash.Query.filter(id == ^id)
      |> Ash.Query.lock(:for_update)
      |> Ash.read_one!(actor: %System{})
      |> Ash.load!(:committed_cents, actor: %System{})

    if Decimal.lt?(Decimal.new(cap), project.committed_cents) do
      {:error,
       field: :spend_cap_cents,
       message:
         "The spend cap cannot be below what the project has already committed: " <>
           "#{project.committed_cents |> Decimal.round(2) |> Decimal.normalize() |> Decimal.to_string(:normal)} cents"}
    else
      :ok
    end
  end
end

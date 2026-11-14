defmodule UpliftFactory.Factory.Step.Start do
  @moduledoc """
  Starts a step the way its kind needs (`UpliftFactory.Factory.Step.Kind`): a
  measuring step is planned (`UpliftFactory.Factory.Step.Plan`), any other runs
  its tool once (`UpliftFactory.Factory.Step.Run`).

  The kind is looked up when the step starts, not when the resource compiles,
  so the step resource does not recompile whenever a kind's module changes.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Factory.Step.{Kind, Plan, Run}

  @impl true
  def change(%{data: %{kind: kind}} = changeset, opts, context) do
    if kind in Kind.measuring(),
      do: Plan.change(changeset, opts, context),
      else: Run.change(changeset, opts, context)
  end
end

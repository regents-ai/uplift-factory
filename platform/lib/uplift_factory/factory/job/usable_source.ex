defmodule UpliftFactory.Factory.Job.UsableSource do
  @moduledoc """
  An environment's coverage is agreed only on material its intake check found
  usable (`UpliftFactory.Factory.SourceCheck`): nothing is made from material
  with findings. Material that falls short is fixed and taken in as a new job.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System

  @impl true
  def validate(%{data: job}, _opts, _context) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.find(steps, &(&1.kind == :source_check)) do
      %{summary: %{"usable" => true}} ->
        :ok

      _not_usable ->
        {:error,
         message: "The intake check found this material not usable; fix it and take it in again"}
    end
  end
end

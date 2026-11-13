defmodule UpliftFactory.Factory.Job.UsableCases do
  @moduledoc """
  An eval's success is agreed only on cases its intake check found usable
  (`UpliftFactory.Factory.CaseCheck`): nothing is built from material with
  findings. Material that falls short is fixed and taken in as a new job.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System

  @impl true
  def validate(%{data: job}, _opts, _context) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.find(steps, &(&1.kind == :case_check)) do
      %{summary: %{"usable" => true}} ->
        :ok

      _not_usable ->
        {:error,
         message: "The intake check found these cases not usable; fix them and take them in again"}
    end
  end
end

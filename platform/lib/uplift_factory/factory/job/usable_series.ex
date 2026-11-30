defmodule UpliftFactory.Factory.Job.UsableSeries do
  @moduledoc """
  A forecasting job's terms can be agreed only when its intake step found its
  time-series dataset usable (strictly monotonic timestamps, finite targets,
  minimum history length, zero future-leaking columns).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System

  @impl true
  def validate(%{data: job}, _opts, _context) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.find(steps, &(&1.kind == :forecast_intake)) do
      %{summary: %{"usable" => true}} ->
        :ok

      _unusable ->
        {:error,
         message:
           "This job's forecasting dataset did not pass its intake check; fix the findings and open a new job"}
    end
  end
end

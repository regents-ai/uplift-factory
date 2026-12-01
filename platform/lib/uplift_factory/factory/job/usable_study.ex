defmodule UpliftFactory.Factory.Job.UsableStudy do
  @moduledoc """
  A Model-Climb job's terms can be agreed only when its pre-GPU intake &
  soundness gate (`:model_climb_intake`) found the study usable (pinned parent
  checkpoint hash, zero train/eval benchmark leakage, valid track invariants).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System

  @impl true
  def validate(%{data: job}, _opts, _context) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.find(steps, &(&1.kind == :model_climb_intake)) do
      %{summary: %{"usable" => true}} ->
        :ok

      _unusable ->
        {:error,
         message:
           "This job's Model-Climb study did not pass its pre-GPU soundness check; fix the findings and open a new job"}
    end
  end
end

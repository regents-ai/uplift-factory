defmodule UpliftFactory.Factory.Job.Line do
  @moduledoc """
  A job moves along its own line's chain only: an action of the Skills line
  takes only a job of a Skill project, and one of the Evals line only a job of
  an eval project (`kind`).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System

  @impl true
  def validate(%{data: job}, opts, _context) do
    kind = Keyword.fetch!(opts, :kind)

    case Ash.load!(job, :project, actor: %System{}).project do
      %{kind: ^kind} -> :ok
      %{kind: other} -> {:error, message: "This job is #{line(other)} job, not #{line(kind)} job"}
    end
  end

  defp line(:eval), do: "an eval"
  defp line(:environment), do: "an environment"
  defp line(kind), do: "a #{kind}"
end

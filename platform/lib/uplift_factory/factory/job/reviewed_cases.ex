defmodule UpliftFactory.Factory.Job.ReviewedCases do
  @moduledoc """
  A review rejects only cases the job took in, named by their ids (the case
  files' names without `.json`), and leaves at least as many cases as the
  intake check needs (`UpliftFactory.Factory.CaseCheck.min_cases/0`), so one
  case is still not most of the score.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{CaseCheck, Workspace}

  @impl true
  def validate(%{data: job} = changeset, _opts, _context) do
    rejected = changeset |> Ash.Changeset.get_argument(:rejected) |> Enum.uniq()
    cases = cases(job)
    left = length(cases) - length(rejected)
    min_cases = CaseCheck.min_cases()

    case rejected -- cases do
      [] when left >= min_cases ->
        :ok

      [] ->
        {:error,
         field: :rejected,
         message: "Rejecting these leaves #{left} cases; a suite needs at least #{min_cases}"}

      unknown ->
        {:error,
         field: :rejected, message: "The job took in no case named #{Enum.join(unknown, ", ")}"}
    end
  end

  # The job's own copy of its cases, inside its project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp cases(job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})

    [project.workspace, Workspace.intake(job.id, "eval"), "cases", "*.json"]
    |> Path.join()
    |> Path.wildcard()
    |> Enum.map(&Path.basename(&1, ".json"))
  end
end

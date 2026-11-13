defmodule UpliftFactory.Factory.Job.EvalSource do
  @moduledoc """
  A model job opens on a reported eval job's cases only for a model project,
  and only from a job of an eval project that is `reported`: one whose cases
  passed their intake, were reviewed and were built into a suite.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Job, Project}

  @impl true
  def validate(changeset, _opts, _context) do
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    eval_job_id = Ash.Changeset.get_attribute(changeset, :eval_job_id)

    with :ok <- project(project_id) do
      eval_job(eval_job_id)
    end
  end

  defp project(project_id) do
    case Ash.get(Project, project_id, actor: %System{}) do
      {:ok, %Project{kind: :model}} ->
        :ok

      {:ok, %Project{kind: other}} ->
        {:error,
         field: :project_id, message: "This is #{line(other)} project, not a model project"}

      {:error, _not_found} ->
        {:error, field: :project_id, message: "No project has this id"}
    end
  end

  defp eval_job(eval_job_id) do
    case Ash.get(Job, eval_job_id, load: :project, actor: %System{}) do
      {:ok, %Job{project: %{kind: :eval}, state: :reported}} ->
        :ok

      {:ok, %Job{project: %{kind: :eval}, state: state}} ->
        {:error,
         field: :eval_job_id,
         message: "This eval job is #{state}; only a reported eval job's cases are taken in"}

      {:ok, %Job{}} ->
        {:error, field: :eval_job_id, message: "This is not an eval job"}

      {:error, _not_found} ->
        {:error, field: :eval_job_id, message: "No job has this id"}
    end
  end

  defp line(:eval), do: "an eval"
  defp line(:environment), do: "an environment"
  defp line(kind), do: "a #{kind}"
end

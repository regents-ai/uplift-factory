defmodule UpliftFactory.Factory.Job.TakeTasks do
  @moduledoc """
  Takes the tasks an operator supplies for an environment job in: copies the
  folder into the project's workspace before the transaction opens, under
  `jobs/<job>/intake/tasks-<n>`, `n` counting the job's supplies from 1, and
  keeps that path on the job (`tasks`). A supply that is not saved leaves no
  copy behind.

  Each supply goes into a folder that must not be there yet, so a supply never
  overwrites the tasks an earlier check ran on. The check runs on the copy, so
  the folder it came from can change or go away.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Job, Project, Workspace}

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&copy_in/1)
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # The copy's path is built from the project's checked name and the job's id.
  # The tasks folder is on this machine, named by an operator, the only caller
  # the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(%{data: job} = changeset) do
    %Job{project: %Project{workspace: workspace}, steps: steps} =
      Ash.load!(job, [:project, :steps], actor: %System{})

    supply = Enum.count(steps, &(&1.kind == :task_check)) + 1
    tasks = Workspace.intake(job.id, "tasks-#{supply}")
    copy = Path.join(workspace, tasks)

    case File.mkdir(copy) do
      :ok ->
        File.cp_r!(Ash.Changeset.get_argument(changeset, :tasks), copy)

        changeset
        |> Ash.Changeset.force_change_attribute(:tasks, tasks)
        |> Ash.Changeset.put_context(:tasks_copy, copy)

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :tasks,
          message: "Another supply of tasks for this job is under way"
        )
    end
  end

  defp remove_unsaved(%{context: %{tasks_copy: copy}}, {:error, _error} = result) do
    File.rm_rf!(copy)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

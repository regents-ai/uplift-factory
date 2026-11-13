defmodule UpliftFactory.Factory.Job.AgreeSuccess do
  @moduledoc """
  Records what success means for a job (`UpliftFactory.Factory.Success`) and
  takes its tasks in: copies the task files into the project's workspace, under
  `jobs/<job>/intake/tasks`, before the transaction opens, then queues the
  baseline step in the transaction, so the agreement and its step are saved
  together. An agreement that is not saved leaves no copy behind.

  An agreement is made once. The copy goes into a folder that must not be there
  yet, and the job is saved only while it still waits for its agreement, so two
  agreements made at once cannot both be kept, nor one overwrite the other's
  tasks. The baseline runs on the copy, so the folder it came from can change or
  go away.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Baseline, Job, Project, Workspace}
  alias UpliftFactory.Factory.Job.TaskFiles
  alias UpliftFactory.Factory.Step.Kind

  @impl true
  def change(%{data: job} = changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:success, %{
      statement: Ash.Changeset.get_argument(changeset, :statement),
      tasks: Workspace.intake(job.id, "tasks"),
      pass_bar: Ash.Changeset.get_argument(changeset, :pass_bar),
      agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
      agreed_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
    |> Ash.Changeset.before_transaction(&copy_in/1)
    |> Ash.Changeset.after_action(&queue_baseline/2)
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # The copy's path is built from the project's checked name and the job's id.
  # The task folder is on this machine, named by an operator, the only caller
  # the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(%{data: job} = changeset) do
    %Job{project: %Project{workspace: workspace}} = Ash.load!(job, :project, actor: %System{})
    copy = Path.join(workspace, Workspace.intake(job.id, "tasks"))

    case File.mkdir(copy) do
      :ok ->
        for file <- TaskFiles.files(Ash.Changeset.get_argument(changeset, :tasks)),
            do: File.cp!(file, Path.join(copy, Path.basename(file)))

        Ash.Changeset.put_context(changeset, :tasks_copy, copy)

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :tasks,
          message: "This job's success is already agreed"
        )
    end
  end

  defp queue_baseline(_changeset, job) do
    Kind.queue!(
      :baseline,
      job.id,
      Baseline.inputs(Workspace.intake(job.id, "skill"), job.success.tasks)
    )

    {:ok, job}
  end

  defp remove_unsaved(%{context: %{tasks_copy: copy}}, {:error, _error} = result) do
    File.rm_rf!(copy)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

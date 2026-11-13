defmodule UpliftFactory.Factory.Job.AgreeSuccess do
  @moduledoc """
  Records what success means for a job (`UpliftFactory.Factory.Success`) and
  takes its tasks in: copies the learning tasks and the unseen tasks into the
  project's workspace, under `jobs/<job>/intake/learning-tasks` and
  `jobs/<job>/intake/unseen-tasks`, before the transaction opens. The job's
  `:agree` action queues the baseline step in the same transaction, so the
  agreement and its step are saved together. An agreement that is not saved
  leaves no copy behind.

  An agreement is made once. The copies go into folders that must not be there
  yet, and the job is saved only while it still waits for its agreement, so two
  agreements made at once cannot both be kept, nor one overwrite the other's
  tasks. The steps run on the copies, so the folders they came from can change
  or go away.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Job, Project, Workspace}
  alias UpliftFactory.Factory.Job.TaskFiles

  @sets %{learning_tasks: "learning-tasks", unseen_tasks: "unseen-tasks"}

  @impl true
  def change(%{data: job} = changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.force_change_attribute(:success, %{
      statement: Ash.Changeset.get_argument(changeset, :statement),
      learning_tasks: Workspace.intake(job.id, @sets.learning_tasks),
      unseen_tasks: Workspace.intake(job.id, @sets.unseen_tasks),
      pass_bar: Ash.Changeset.get_argument(changeset, :pass_bar),
      agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
      agreed_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
    |> Ash.Changeset.before_transaction(&copy_in/1)
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # Each copy's path is built from the project's checked name and the job's id.
  # The task folders are on this machine, named by an operator, the only caller
  # the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(%{data: job} = changeset) do
    %Job{project: %Project{workspace: workspace}} = Ash.load!(job, :project, actor: %System{})

    copies =
      Map.new(@sets, fn {set, name} ->
        {set, Path.join(workspace, Workspace.intake(job.id, name))}
      end)

    case File.mkdir(copies.learning_tasks) do
      :ok ->
        File.mkdir!(copies.unseen_tasks)

        for {set, copy} <- copies,
            file <- TaskFiles.files(Ash.Changeset.get_argument(changeset, set)),
            do: File.cp!(file, Path.join(copy, Path.basename(file)))

        Ash.Changeset.put_context(changeset, :tasks_copies, Map.values(copies))

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :learning_tasks,
          message: "This job's success is already agreed"
        )
    end
  end

  defp remove_unsaved(%{context: %{tasks_copies: copies}}, {:error, _error} = result) do
    Enum.each(copies, &File.rm_rf!/1)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

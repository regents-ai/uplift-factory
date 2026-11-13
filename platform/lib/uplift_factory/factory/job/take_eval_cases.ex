defmodule UpliftFactory.Factory.Job.TakeEvalCases do
  @moduledoc """
  Takes a reported eval job's cases into a model job: copies the eval job's
  `description.md` and the cases its review did not reject into the model
  project's workspace, under `jobs/<job>/intake/eval`, the same place and shape
  as an eval folder taken in (`UpliftFactory.Factory.Job.OpenIntake`), before
  the transaction opens. A job that is not saved leaves no copy behind.

  The model job's steps run on the copy, so the eval job's own files are never
  changed.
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

  # Both paths are built from the projects' checked names and the jobs' ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(changeset) do
    job_id = Ash.Changeset.get_attribute(changeset, :id)

    %Project{workspace: workspace} =
      Ash.get!(Project, Ash.Changeset.get_attribute(changeset, :project_id), actor: %System{})

    %Job{project: eval_project, review: review} =
      eval_job =
      Ash.get!(Job, Ash.Changeset.get_attribute(changeset, :eval_job_id),
        load: :project,
        actor: %System{}
      )

    source = Path.join(eval_project.workspace, Workspace.intake(eval_job.id, "eval"))
    copy = Path.join(workspace, Workspace.intake(job_id, "eval"))

    File.mkdir_p!(Path.join(copy, "cases"))
    File.cp!(Path.join(source, "description.md"), Path.join(copy, "description.md"))

    for file <- Path.wildcard(Path.join([source, "cases", "*.json"])),
        Path.basename(file, ".json") not in review.rejected,
        do: File.cp!(file, Path.join([copy, "cases", Path.basename(file)]))

    Ash.Changeset.put_context(changeset, :job_dir, Path.join([workspace, "jobs", job_id]))
  end

  defp remove_unsaved(%{context: %{job_dir: job_dir}}, {:error, _error} = result) do
    File.rm_rf!(job_dir)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

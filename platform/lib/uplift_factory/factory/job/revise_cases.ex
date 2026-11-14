defmodule UpliftFactory.Factory.Job.ReviseCases do
  @moduledoc """
  Revises a Skill job's cases that its scoring check found failing
  (`:revise_cases`): records the revision on the job (`case_revisions`,
  `UpliftFactory.Factory.CaseRevision`) and, in the same transaction, once
  the job is saved and its next check queued, rewrites each fixed case's file
  in its set's folder with its new answer or wrong answer, and moves each
  dropped case's file out of its set into `dropped-cases/`. Every case stays in
  the set the agreement split it into.

  The job is saved only while it still waits for its cases, so two revisions
  made at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Job.CaseFiles
  alias UpliftFactory.Factory.SkillTerms

  @sets [:working, :selection, :final]

  @impl true
  def change(%{data: job} = changeset, _opts, _context) do
    fixes = Ash.Changeset.get_argument(changeset, :fixes)
    dropped = Ash.Changeset.get_argument(changeset, :dropped)

    revision = %{
      fixed: fixes |> Map.keys() |> Enum.sort(),
      dropped: dropped |> Enum.uniq() |> Enum.sort(),
      reason: Ash.Changeset.get_argument(changeset, :reason),
      revised_by: Ash.Changeset.get_argument(changeset, :revised_by),
      revised_at: DateTime.utc_now()
    }

    changeset
    |> Ash.Changeset.force_change_attribute(:case_revisions, job.case_revisions ++ [revision])
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_cases))
    |> Ash.Changeset.after_action(fn _changeset, job ->
      revise!(job, fixes, revision.dropped)
      {:ok, job}
    end)
  end

  @doc """
  The cases the job `job` has in its sets now, by id: each one's set and file.
  """
  @spec current(UpliftFactory.Factory.Job.t()) :: %{String.t() => {atom(), Path.t()}}
  def current(job), do: cases(job, workspace(job))

  # Each folder's path is built from the project's checked name and the job's id.
  defp cases(job, workspace) do
    for set <- @sets,
        file <- workspace |> Path.join(SkillTerms.folder(job.id, set)) |> CaseFiles.files(),
        into: %{},
        do: {CaseFiles.id(file), {set, file}}
  end

  # Each file is one of the job's own case files, in its workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp revise!(job, fixes, dropped) do
    workspace = workspace(job)
    cases = cases(job, workspace)

    for {id, fix} <- fixes do
      {_set, file} = cases[id]
      case_file = file |> CaseFiles.read() |> Map.delete("id") |> Map.merge(fix)
      File.write!(file, Jason.encode!(case_file, pretty: true) <> "\n")
    end

    if dropped != [] do
      apart = Path.join(workspace, SkillTerms.folder(job.id, :dropped))
      File.mkdir_p!(apart)

      for id <- dropped do
        {_set, file} = cases[id]
        File.rename!(file, Path.join(apart, Path.basename(file)))
      end
    end

    :ok
  end

  defp workspace(job) do
    %{project: %{workspace: workspace}} = Ash.load!(job, :project, actor: %System{})
    workspace
  end
end

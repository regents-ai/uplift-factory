defmodule UpliftFactory.Factory.Job.TakeSkillCases do
  @moduledoc """
  Splits a Skill job's agreed cases and takes them in: records the split, the
  rules, the final test's sizing and the improver the job agreed
  (`UpliftFactory.Factory.Improver.agreed/1`, which may refuse it) on the job (`skill_terms`,
  `UpliftFactory.Factory.SkillTerms`), and copies each set's case files into
  its own folder of the project's workspace, `jobs/<job>/intake/working-cases`,
  `selection-cases` and `final-cases`, before the transaction opens. An
  agreement that is not saved leaves no copy behind.

  The copies go into folders that must not be there yet, so a second agreement
  cannot overwrite the first's cases. The steps run on the copies, so the
  folder they came from can change or go away.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Improver, Job, ManagedOrder, Project, SkillTerms}
  alias UpliftFactory.Factory.Job.CaseFiles

  require ManagedOrder

  @sets [:working, :selection, :final]

  @impl true
  def change(changeset, _opts, _context) do
    case changeset |> Ash.Changeset.get_argument(:improver) |> Improver.agreed() do
      {:ok, improver} -> take(changeset, improver)
      {:error, message} -> Ash.Changeset.add_error(changeset, field: :improver, message: message)
    end
  end

  defp take(%{data: job} = changeset, improver) do
    files = changeset |> Ash.Changeset.get_argument(:cases) |> CaseFiles.files()

    terms =
      SkillTerms.agreed(
        job.id,
        Enum.map(files, &CaseFiles.id/1),
        Ash.Changeset.get_argument(changeset, :selection),
        Ash.Changeset.get_argument(changeset, :final),
        Ash.Changeset.get_argument(changeset, :repeats),
        improver,
        rounds: Ash.Changeset.get_argument(changeset, :rounds),
        edit_budget: Ash.Changeset.get_argument(changeset, :edit_budget)
      )

    terms =
      if job.runbook && ManagedOrder.is_colab_skill_offer(job.runbook.skills_pilot_offer),
        do: %{terms | candidates: ["original", "colab"]},
        else: terms

    changeset
    |> Ash.Changeset.force_change_attribute(:skill_terms, terms)
    |> Ash.Changeset.before_transaction(&copy_in(&1, files, terms))
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # Each copy's path is built from the project's checked name and the job's id.
  # The case folder is on this machine, named by an operator, the only caller
  # the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(%{data: job} = changeset, files, terms) do
    %Job{project: %Project{workspace: workspace}} = Ash.load!(job, :project, actor: %System{})
    copies = Map.new(@sets, &{&1, Path.join(workspace, SkillTerms.folder(job.id, &1))})

    case File.mkdir(copies.working) do
      :ok ->
        File.mkdir!(copies.selection)
        File.mkdir!(copies.final)
        set = for set <- @sets, id <- Map.fetch!(terms, set), into: %{}, do: {id, set}

        for file <- files,
            do: File.cp!(file, Path.join(copies[set[CaseFiles.id(file)]], Path.basename(file)))

        Ash.Changeset.put_context(changeset, :case_copies, Map.values(copies))

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :cases,
          message: "This job's success is already agreed"
        )
    end
  end

  defp remove_unsaved(%{context: %{case_copies: copies}}, {:error, _error} = result) do
    Enum.each(copies, &File.rm_rf!/1)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

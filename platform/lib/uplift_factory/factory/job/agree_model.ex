defmodule UpliftFactory.Factory.Job.AgreeModel do
  @moduledoc """
  Records what success means for a model job
  (`UpliftFactory.Factory.ModelSuccess`) and splits its cases, once: the
  agreed share of them (`held_out`, rounded) is held out to measure the model,
  the rest may be used for training. The split is the same for the same job
  and cases, whoever agrees: the cases are ordered by the sha256 of the job's
  id and the case's id, and the first ones are held out.

  The training cases are copied, with the job's `description.md`, into
  `jobs/<job>/intake/training`, and the held-out cases into
  `jobs/<job>/intake/held-out/cases`, before the transaction opens; the steps
  that prepare training are given the training folder alone. The copies go
  into folders that must not be there yet, so a second agreement cannot
  overwrite the first's split, and an agreement that is not saved leaves no
  copy behind.

  An agreement is made once: the job is saved only while it still waits for
  its agreement, so two agreements made at once cannot both be kept.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Job, Project, Workspace}

  @doc "How many of `cases` cases holding out the share `share` keeps back."
  @spec held_out_count(non_neg_integer(), float()) :: non_neg_integer()
  def held_out_count(cases, share), do: round(cases * share)

  @impl true
  def change(%{data: job} = changeset, _opts, _context) do
    %Job{project: %Project{workspace: workspace}} = Ash.load!(job, :project, actor: %System{})
    intake = Path.join(workspace, Workspace.intake(job.id, "eval"))

    {held_out, training} =
      split(job.id, ids(intake), Ash.Changeset.get_argument(changeset, :held_out))

    changeset
    |> Ash.Changeset.force_change_attribute(:model_success, %{
      statement: Ash.Changeset.get_argument(changeset, :statement),
      candidate_model: Ash.Changeset.get_argument(changeset, :candidate_model),
      candidate_weights: Ash.Changeset.get_argument(changeset, :candidate_weights),
      reference_model: Ash.Changeset.get_argument(changeset, :reference_model),
      training_bar: Ash.Changeset.get_argument(changeset, :training_bar),
      replacement_bar: Ash.Changeset.get_argument(changeset, :replacement_bar),
      repeats: Ash.Changeset.get_argument(changeset, :repeats),
      training_cases: training,
      held_out_cases: held_out,
      agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
      agreed_at: DateTime.utc_now()
    })
    |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
    |> Ash.Changeset.before_transaction(&copy_in(&1, workspace, intake, training, held_out))
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # The cases the intake took in, which its qualification found fit.
  # sobelow_skip ["Traversal.FileModule"]
  defp ids(intake) do
    [intake, "cases", "*.json"]
    |> Path.join()
    |> Path.wildcard()
    |> Enum.map(&Path.basename(&1, ".json"))
  end

  defp split(job_id, ids, share) do
    {held_out, training} =
      ids
      |> Enum.sort_by(&:crypto.hash(:sha256, job_id <> ":" <> &1))
      |> Enum.split(held_out_count(length(ids), share))

    {Enum.sort(held_out), Enum.sort(training)}
  end

  # Each copy's path is built from the project's checked name and the job's id.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(%{data: job} = changeset, workspace, intake, training, held_out) do
    training_dir = Path.join(workspace, Workspace.intake(job.id, "training"))
    held_out_dir = Path.join(workspace, Workspace.intake(job.id, "held-out"))

    case File.mkdir(training_dir) do
      :ok ->
        File.mkdir!(held_out_dir)
        File.cp!(Path.join(intake, "description.md"), Path.join(training_dir, "description.md"))
        copy_cases(intake, training, training_dir)
        copy_cases(intake, held_out, held_out_dir)
        Ash.Changeset.put_context(changeset, :split_copies, [training_dir, held_out_dir])

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :held_out,
          message: "This job's success is already agreed"
        )
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp copy_cases(intake, ids, dir) do
    File.mkdir!(Path.join(dir, "cases"))

    for id <- ids,
        do:
          File.cp!(
            Path.join([intake, "cases", id <> ".json"]),
            Path.join([dir, "cases", id <> ".json"])
          )
  end

  defp remove_unsaved(%{context: %{split_copies: copies}}, {:error, _error} = result) do
    Enum.each(copies, &File.rm_rf!/1)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

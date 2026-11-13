defmodule UpliftFactory.Factory.Step.Run do
  @moduledoc """
  Runs a step's tool and records how it went. The step's kind
  (`UpliftFactory.Factory.Step.Kind`) says which tool, with what arguments, how
  to read its report and how the job moves on; this does the rest the same way
  for every kind.

  The tool runs before the step's transaction opens, so no database connection
  is held while it works, in a fresh folder for the step inside the project's
  workspace, `jobs/<job>/steps/<step>/`. What it printed is kept there, with
  every path inside the workspace made relative to it, in `output.log`; the
  report is the file meant to be read, written by the tool or, from what the
  tool wrote, by the step's kind.

  Then, in one transaction, the step keeps its result, each file in its folder
  gets an `UpliftFactory.Factory.Artifact` record with its sha256 and size, and
  the job moves on.

  A run that is stopped at its time limit or writes no report fails the attempt,
  and the step's background job tries again.
  """

  use Ash.Resource.Change

  alias Ash.Error.Unknown.UnknownError
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace

  @output "output.log"

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&run/1)
    |> Ash.Changeset.after_action(&record/2)
  end

  @doc "The folder `step` runs in, relative to its project's workspace."
  @spec folder(UpliftFactory.Factory.Step.t()) :: Path.t()
  def folder(step), do: Path.join(["jobs", step.job_id, "steps", step.id])

  # The step's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp run(%{data: step} = changeset) do
    %{job: %{project: %{workspace: workspace}} = job} =
      Ash.load!(step, [job: [:project, :steps]], actor: %System{})

    kind = Kind.module(step.kind)
    tool = kind.tool()
    folder = folder(step)
    dir = Path.join(workspace, folder)
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    started_at = DateTime.utc_now()
    result = tool.runner.run(tool, kind.args(step.inputs, workspace, dir), dir, [])
    result = %{result | output: Workspace.relative(result.output, workspace)}
    File.write!(Path.join(dir, @output), result.output)

    with :ok <- finished(result, tool),
         {:ok, summary, report} <- kind.report(dir, job, result.output) do
      artifacts =
        for file <- Enum.uniq([@output, report | result.files]) do
          path = Path.join(dir, file)

          %{
            step_id: step.id,
            kind: kind(file, report),
            path: Path.join(folder, file),
            sha256: sha256(path),
            size_bytes: File.stat!(path).size
          }
        end

      changeset
      |> Ash.Changeset.force_change_attributes(%{
        started_at: started_at,
        finished_at: DateTime.utc_now(),
        exit_status: result.exit_status,
        summary: summary
      })
      |> Ash.Changeset.put_context(:run, %{job: job, kind: kind, artifacts: artifacts})
    else
      {:error, reason} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: reason))
    end
  end

  defp record(%{context: %{run: %{job: job, kind: kind, artifacts: artifacts}}}, step) do
    Enum.each(artifacts, &Factory.record_artifact!(&1, actor: %System{}))
    kind.finish(job)
    {:ok, step}
  end

  defp finished(%{exit_status: :timeout}, tool),
    do: {:error, "#{tool.name} ran past its time limit of #{div(tool.time_limit, 1000)} seconds"}

  defp finished(_result, _tool), do: :ok

  defp kind(@output, _report), do: :output
  defp kind(report, report), do: :report
  defp kind(_file, _report), do: :file

  # Each path is a regular file the tool left in the step's folder.
  # sobelow_skip ["Traversal.FileModule"]
  defp sha256(path) do
    path
    |> File.stream!(65_536)
    |> Enum.reduce(:crypto.hash_init(:sha256), &:crypto.hash_update(&2, &1))
    |> :crypto.hash_final()
    |> Base.encode16(case: :lower)
  end
end

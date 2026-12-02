defmodule UpliftFactory.Factory.Step.Run do
  @moduledoc """
  Runs a step's tool and records how it went. The step's kind
  (`UpliftFactory.Factory.Step.Kind`) says which tool, with what arguments, how
  to read its report and how the job moves on; this does the rest the same way
  for every kind.

  The tool runs before the step's transaction opens, so no database connection
  is held while it works, in a fresh folder for the step inside the project's
  workspace, `jobs/<job>/steps/<step>/`, reading nothing else in the
  workspaces but what its kind names (`reads/1`), and given what its improver
  needs, if it has one: its key's variable and its port
  (`UpliftFactory.Factory.Improver.runs_with/1`), the step's allowance and its
  record (`UpliftFactory.Factory.Improver.allowance/1`), and its time limit
  (`UpliftFactory.Factory.Improver.limited/2`). What it printed is kept there,
  with every path inside the workspace made relative to it, in `output.log`;
  the report is the file meant to be read, written by the tool or, from what
  the tool wrote, by the step's kind.

  Then, in one transaction, the step keeps its result and what it cost (its
  improver's tokens at its price, `UpliftFactory.Factory.Improver.cost/2`), each file in its folder
  gets an `UpliftFactory.Factory.Artifact` record with its sha256 and size, and
  the job moves on. A report that says why the step failed (`error`), which an
  improving step writes when its improver's reply was declined, cut off or
  broken off, or the plain rewrite's allowance is too small for its request,
  is kept the same way, with what the replies cost, and fails the job
  instead: a paid reply is never asked for again.

  A run that is stopped at its time limit or writes no report fails the attempt,
  and the step's background job tries again, unless the step costs money. A
  paid step spends its allowance once:

  - A run of it that ends without its report, stopped at its time limit,
    killed or failing, fails the step and its job at once, keeping what the
    tool's record says its improver's requests used
    (`UpliftFactory.Factory.Improver.recorded/1`), a request still waiting for
    its reply at its most, and is not tried again.
  - A run of it that finds the record of an earlier run in its folder does not
    run its tool: that run's end was never kept (its machine stopped, and
    Oban's Lifeline took its background job back, say, or the step's
    transaction failed and Oban tried again), so the step fails the same way,
    keeping what the record says that run spent. A folder with no record had
    nothing sent from it, and the step runs.
  """

  use Ash.Resource.Change

  alias Ash.Error.Unknown.UnknownError
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Artifact, Improver, SpendJournal}
  alias UpliftFactory.Factory.Step.{Fail, Kind}
  alias UpliftFactory.Factory.Workspace

  @output "output.log"
  @again "An earlier run of this step left a spend journal and its end was never kept, so it is not run again"

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&run/1)
    |> Ash.Changeset.after_action(&record/2)
  end

  @doc "The folder `step` runs in, relative to its project's workspace."
  @spec folder(UpliftFactory.Factory.Step.t()) :: Path.t()
  def folder(step), do: Path.join(["jobs", step.job_id, "steps", step.id])

  defp run(%{data: step} = changeset) do
    %{job: %{project: %{workspace: workspace}} = job} =
      Ash.load!(step, [job: [:project, :steps]], actor: %System{})

    kind = Kind.runner(step.kind)
    dir = Path.join(workspace, folder(step))

    case run(step, kind, job, workspace, dir) do
      {:ok, ran} ->
        changeset
        |> Ash.Changeset.force_change_attributes(%{
          started_at: ran.started_at,
          finished_at: DateTime.utc_now(),
          exit_status: ran.exit_status,
          summary: ran.summary,
          cost_cents: SpendJournal.cost(step.kind, step.inputs, ran.summary)
        })
        |> Ash.Changeset.put_context(:run, %{
          job: job,
          kind: kind,
          artifacts: artifacts(step, ran.files, ran.report, dir)
        })

      {:error, reason} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: reason))
    end
  end

  # A paid step whose folder holds its write-ahead spend journal has run before.
  # Never wipe the folder or spawn a duplicate VM/request; reap any orphaned
  # Colab runtime first and reconcile actual spend into the failed step.
  # sobelow_skip ["Traversal.FileModule"]
  defp run(step, kind, job, workspace, dir) do
    if not managed?(step) and step.costs_money and
         File.exists?(Path.join(dir, SpendJournal.record())) do
      _ = SpendJournal.reap_orphan_colab(dir)
      ran = %{started_at: nil, exit_status: nil, files: Workspace.files(dir)}
      {:ok, failed(step, ran, @again, dir)}
    else
      run_tool(step, kind, job, workspace, dir)
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp run_tool(%{costs_money: paid} = step, kind, job, workspace, dir) do
    if not managed?(step), do: File.rm_rf!(dir)
    File.mkdir_p!(dir)

    base_tool =
      if function_exported?(kind, :tool, 1), do: kind.tool(step.inputs), else: kind.tool()

    tool = Improver.limited(base_tool, step.inputs)
    started_at = DateTime.utc_now()
    reads = step.inputs |> kind.reads() |> Enum.map(&Path.join(workspace, &1))
    options = [reads: reads] ++ Improver.runs_with(step.inputs)
    args = kind.args(step.inputs, workspace, dir) ++ Improver.allowance(step)
    result = tool.runner.run(tool, args, dir, options)
    result = %{result | output: Workspace.relative(result.output, workspace)}

    result =
      if managed?(step),
        do: %{result | files: Enum.reject(result.files, &String.starts_with?(&1, "."))},
        else: result

    File.write!(Path.join(dir, @output), result.output)

    ran = %{
      started_at: started_at,
      exit_status: exit_status(result.exit_status),
      files: Enum.uniq([@output | result.files])
    }

    with :ok <- finished(result, tool),
         {:ok, summary, report} <- kind.report(dir, job, result.output) do
      files = Enum.uniq([report | ran.files])
      {:ok, Map.merge(ran, %{files: files, summary: summary, report: report})}
    else
      {:error, reason} when paid ->
        _ = SpendJournal.reap_orphan_colab(dir)
        {:ok, failed(step, ran, reason, dir)}

      {:error, reason} ->
        {:error, reason}
    end
  end

  # A paid step that failed keeps why, and what its spend journal in `dir` says
  # was spent: nothing when nothing was allocated or sent.
  defp failed(step, ran, reason, dir) do
    Map.merge(ran, %{
      summary: Map.put(SpendJournal.recorded(step.kind, dir), "error", reason),
      report: SpendJournal.record()
    })
  end

  defp managed?(%{kind: :training_gpu, inputs: %{"lane" => "model"}}), do: true
  defp managed?(%{kind: kind}), do: kind in [:skill_colab, :managed_search]

  defp record(%{context: %{run: %{job: job, kind: kind, artifacts: artifacts}}}, step) do
    record!(artifacts)
    move_on(step.summary, kind, job)
    {:ok, step}
  end

  defp move_on(%{"error" => _reason}, _kind, job), do: Fail.fail_job(job)
  defp move_on(_summary, kind, job), do: kind.finish(job)

  @doc """
  An `UpliftFactory.Factory.Artifact`'s attributes for each of `files`, paths
  in `step`'s folder `dir`: what it printed (`output.log`), its `report`, or
  another file, each with its sha256 and size.
  """
  @spec artifacts(UpliftFactory.Factory.Step.t(), [Path.t()], String.t(), Path.t()) :: [map()]
  def artifacts(step, files, report, dir) do
    for file <- files do
      path = Path.join(dir, file)

      %{
        step_id: step.id,
        kind: kind(file, report),
        path: Path.join(folder(step), file),
        sha256: sha256(path),
        size_bytes: File.stat!(path).size
      }
    end
  end

  @doc "Records each artifact, as the machine."
  @spec record!([map()]) :: :ok
  def record!(artifacts) do
    Ash.bulk_create!(artifacts, Artifact, :record,
      actor: %System{},
      return_errors?: true,
      stop_on_error?: true
    )

    :ok
  end

  defp finished(%{exit_status: :timeout}, tool), do: {:error, Kind.timed_out(tool)}

  defp finished(_result, _tool), do: :ok

  # A run stopped at its time limit has no exit status of its own.
  defp exit_status(:timeout), do: nil
  defp exit_status(status), do: status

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

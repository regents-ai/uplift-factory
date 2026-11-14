defmodule UpliftFactory.Factory.Attempt.Run do
  @moduledoc """
  Runs an attempt's one case through the pinned measuring tool and records how
  it went, then asks its step to complete.

  The tool runs before the attempt's transaction opens, so no database
  connection is held while it works, in a fresh folder for the attempt inside
  its step's, `jobs/<job>/steps/<step>/attempts/<attempt>/`, with the same
  sandbox, network rule and time limit as every measurement
  (`UpliftFactory.Factory.Measurement.tool/0`). What it printed is kept there,
  with every path inside the workspace made relative to it, in `output.log`,
  beside its result (`attempt.json`) and every message (`traces.jsonl`).

  Then, in one transaction, the attempt is finished with its outcome, reply,
  weights, tokens and cost (its tokens at its model's price), and its step's
  completion is queued (`UpliftFactory.Factory.Step`, `:complete`). A run that
  is stopped at its time limit or writes no result fails the try, and the
  attempt's background job tries again.
  """

  use Ash.Resource.Change

  alias Ash.Error.Unknown.UnknownError
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Measurement, Workspace}
  alias UpliftFactory.Factory.Step.Kind

  @output "output.log"

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&run/1)
    |> Ash.Changeset.after_action(&complete/2)
  end

  @doc "The folder `attempt` runs in, relative to its project's workspace."
  @spec folder(UpliftFactory.Factory.Attempt.t()) :: Path.t()
  def folder(attempt),
    do: Path.join(["jobs", attempt.job_id, "steps", attempt.step_id, "attempts", attempt.id])

  # The attempt's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp run(%{data: attempt} = changeset) do
    %{job: %{project: %{workspace: workspace}}} =
      Ash.load!(attempt, [job: :project], actor: %System{})

    tool = Measurement.tool()
    dir = Path.join(workspace, folder(attempt))
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    args = Measurement.attempt_args(attempt.inputs, attempt.config, workspace)
    result = tool.runner.run(tool, args, dir, [])
    output = Workspace.relative(result.output, workspace)
    File.write!(Path.join(dir, @output), output)

    case {result.exit_status, File.read(Path.join(dir, Measurement.attempt_report()))} do
      {0, {:ok, json}} ->
        attributes = json |> Jason.decode!() |> attributes(attempt.config)

        Ash.Changeset.force_change_attributes(
          changeset,
          Map.put(attributes, :finished_at, DateTime.utc_now())
        )

      {:timeout, _result} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: Kind.timed_out(tool)))

      {_status, _result} ->
        Ash.Changeset.add_error(
          changeset,
          UnknownError.exception(error: Kind.last_line(output, tool))
        )
    end
  end

  defp attributes(result, config) do
    %{
      outcome: if(result["solved"], do: :passed, else: :failed),
      score: result["reward"],
      answer: result["answer"],
      reply: result["reply"],
      weights: result["weights"],
      prompt_tokens: result["prompt_tokens"],
      completion_tokens: result["completion_tokens"],
      cost_cents: Measurement.cost(config, result["prompt_tokens"], result["completion_tokens"])
    }
  end

  defp complete(_changeset, attempt) do
    %{step: step} = Ash.load!(attempt, :step, actor: %System{})
    AshOban.run_trigger(step, :complete)
    {:ok, attempt}
  end
end

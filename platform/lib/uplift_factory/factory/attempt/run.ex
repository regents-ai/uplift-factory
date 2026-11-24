defmodule UpliftFactory.Factory.Attempt.Run do
  @moduledoc """
  Runs an attempt's one case through the pinned measuring tool and records how
  it went, then asks its step to complete.

  The tool runs before the attempt's transaction opens, so no database
  connection is held while it works, in a fresh folder for the attempt inside
  its step's, `jobs/<job>/steps/<step>/attempts/<attempt>/`, with the same
  sandbox, network rule and time limit as every measurement
  (`UpliftFactory.Factory.Measurement.tool/0`), reading nothing else in the
  workspaces but its case set and its arm's Skill
  (`UpliftFactory.Factory.Measurement.attempt_reads/2`). What it printed is kept there,
  with every path inside the workspace made relative to it, in `output.log`,
  beside its result (`attempt.json`) and every message (`traces.jsonl`).
  The case file must match its planned fingerprint before the tool starts
  and before its result is accepted.

  Each try runs only while the project's spend cap covers it
  (`UpliftFactory.Factory.Attempt.Reserve.covers_try?/1`). Then, in one
  transaction, the attempt is finished with its outcome, reply and weights, the
  try's tokens and cost (its tokens at its model's price) added to its earlier
  tries' (`UpliftFactory.Factory.Attempt.Spend`), and its step's completion is
  queued (`UpliftFactory.Factory.Step`, `:complete`). A run that is stopped at
  its time limit or ends with no result fails the try, and the attempt's
  background job tries again; when the model had answered by then, the tokens
  it reported are kept first (`:spend`), since they were spent.
  """

  use Ash.Resource.Change

  alias Ash.Error.Unknown.UnknownError
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Attempt.{Reserve, Spend}
  alias UpliftFactory.Factory.{EnvironmentBaseline, Measurement, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.Uv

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

  defp run(%{data: attempt} = changeset) do
    if Reserve.covers_try?(attempt) do
      ask(changeset)
    else
      Ash.Changeset.add_error(changeset,
        field: :reserved_cents,
        message: "The project's spend cap does not cover another try of this attempt"
      )
    end
  end

  defp ask(%{data: %{inputs: %{"harbor" => true}} = attempt} = changeset) do
    %{job: %{project: %{workspace: workspace}}} =
      Ash.load!(attempt, [job: :project], actor: %System{})

    ask_harbor(changeset, workspace)
  end

  defp ask(%{data: attempt} = changeset) do
    %{job: %{project: %{workspace: workspace}}} =
      Ash.load!(attempt, [job: :project], actor: %System{})

    if Measurement.case_unchanged?(attempt.inputs, workspace),
      do: ask_case(changeset, workspace),
      else: changed_case(changeset)
  end

  # The attempt's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp ask_harbor(%{data: attempt} = changeset, workspace) do
    tool = EnvironmentBaseline.tool()
    dir = Path.join(workspace, folder(attempt))
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    inputs = attempt.inputs
    config = attempt.config

    soundness =
      if inputs["soundness"],
        do: ["--soundness", Path.join(workspace, inputs["soundness"])],
        else: []

    args =
      [
        tool |> Uv.environment() |> Path.join(config["runner"]),
        "--tasks",
        Path.join(workspace, inputs["tasks"]),
        "--task",
        inputs["task"],
        "--repeat",
        Integer.to_string(attempt.repeat),
        "--pass-bar",
        to_string(inputs["pass_bar"]),
        "--mode",
        inputs["mode"],
        "--model",
        config["model"],
        "--ollama",
        config["ollama"],
        "--report",
        Measurement.attempt_report()
      ] ++ soundness

    reads =
      [inputs["tasks"], inputs["soundness"]]
      |> Enum.reject(&is_nil/1)
      |> Enum.map(&Path.join(workspace, &1))

    result = tool.runner.run(tool, args, dir, reads: reads)
    output = Workspace.relative(result.output, workspace)
    File.write!(Path.join(dir, @output), output)

    case {result.exit_status, File.read(Path.join(dir, Measurement.attempt_report()))} do
      {0, {:ok, json}} ->
        decoded = Jason.decode!(json)
        meta = Map.take(decoded, ~w(harbor docker containers file_hashes settings ask))

        attributes =
          attempt
          |> Spend.spent(decoded["prompt_tokens"] || 0, decoded["completion_tokens"] || 0)
          |> Map.merge(%{
            outcome: if(decoded["solved"], do: :passed, else: :failed),
            score: decoded["reward"],
            reply: Jason.encode!(meta),
            weights: decoded["weights"],
            finished_at: DateTime.utc_now()
          })

        Ash.Changeset.force_change_attributes(changeset, attributes)

      {:timeout, _result} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: Kind.timed_out(tool)))

      {_status, _result} ->
        failed(changeset, output, tool)
    end
  end

  # The attempt's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp ask_case(%{data: attempt} = changeset, workspace) do
    tool = Measurement.tool()
    dir = Path.join(workspace, folder(attempt))
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    args = Measurement.attempt_args(attempt.inputs, attempt.config, workspace)
    reads = Measurement.attempt_reads(attempt.inputs, workspace)
    result = tool.runner.run(tool, args, dir, reads: reads)
    output = Workspace.relative(result.output, workspace)
    File.write!(Path.join(dir, @output), output)

    case {result.exit_status, File.read(Path.join(dir, Measurement.attempt_report()))} do
      {0, {:ok, json}} ->
        record(changeset, Jason.decode!(json), workspace)

      {:timeout, _result} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: Kind.timed_out(tool)))

      {_status, {:ok, json}} ->
        %{"prompt_tokens" => prompt, "completion_tokens" => completion} = Jason.decode!(json)
        Factory.spend_attempt!(attempt, prompt, completion, actor: %System{})
        failed(changeset, output, tool)

      {_status, _result} ->
        failed(changeset, output, tool)
    end
  end

  defp record(%{data: attempt} = changeset, result, workspace) do
    if Measurement.case_unchanged?(attempt.inputs, workspace) do
      attributes = Map.put(attributes(result, attempt), :finished_at, DateTime.utc_now())
      Ash.Changeset.force_change_attributes(changeset, attributes)
    else
      Factory.spend_attempt!(attempt, result["prompt_tokens"], result["completion_tokens"],
        actor: %System{}
      )

      changed_case(changeset)
    end
  end

  defp changed_case(changeset) do
    Ash.Changeset.add_error(
      changeset,
      UnknownError.exception(error: "The case file no longer matches the planned fingerprint")
    )
  end

  defp failed(changeset, output, tool),
    do:
      Ash.Changeset.add_error(
        changeset,
        UnknownError.exception(error: Kind.last_line(output, tool))
      )

  defp attributes(result, attempt) do
    attempt
    |> Spend.spent(result["prompt_tokens"], result["completion_tokens"])
    |> Map.merge(%{
      outcome: if(result["solved"], do: :passed, else: :failed),
      score: result["reward"],
      answer: result["answer"],
      reply: result["reply"],
      weights: result["weights"]
    })
  end

  defp complete(_changeset, attempt) do
    %{step: step} = Ash.load!(attempt, :step, actor: %System{})
    AshOban.run_trigger(step, :complete)
    {:ok, attempt}
  end
end

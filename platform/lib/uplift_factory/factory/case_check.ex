defmodule UpliftFactory.Factory.CaseCheck do
  @moduledoc """
  An eval's intake step: whether the material it took in can become a suite
  (`runners/eval_build/check.py`). It reads `description.md` and every case in
  `cases/`, and finds: a description that says nothing, a case that is not one
  JSON object with a `prompt` and its `answer`, an answer with whitespace around
  it (no trimmed reply could match it), a prompt in two cases (counted twice, or
  contradicting itself), and fewer than ten usable cases. It needs no network,
  no model and no key.

  Material with findings is a finished step, not a failed one: the step keeps
  the findings and `usable: false` in its summary, and the job's success cannot
  be agreed (`UpliftFactory.Factory.Job.UsableCases`). The step fails only when
  the check writes no report.

  Once it has run, its job waits for a person to agree what success means.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "uplift-factory-eval-build",
    version: "0.1.0",
    command: "python",
    environment: "eval_build",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  # Fewer, and one case is most of the score.
  @min_cases 10
  @report "intake.json"

  @impl true
  def tool, do: @tool

  @doc "The fewest usable cases a suite is built from."
  @spec min_cases() :: pos_integer()
  def min_cases, do: @min_cases

  # The material the job took in, relative to the workspace.
  @impl true
  def inputs(job),
    do: %{"material" => Workspace.intake(job.id, "eval"), "min_cases" => @min_cases}

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("check.py"),
      "--material",
      Path.join(workspace, inputs["material"]),
      "--min-cases",
      Integer.to_string(inputs["min_cases"]),
      "--report",
      @report
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # The report names cases by their ids, never by their paths.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, Jason.decode!(json), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_intake!(job, actor: %System{})
end

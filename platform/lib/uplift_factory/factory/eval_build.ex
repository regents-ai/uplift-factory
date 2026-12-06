defmodule UpliftFactory.Factory.EvalBuild do
  @moduledoc """
  An eval's build step: its cases packaged as a Prime Intellect Verifiers
  environment (`runners/eval_build/build.py`), in the package shape Verifiers
  documents and the Environments Hub takes, without publishing it. The cases
  the job's review rejected (`UpliftFactory.Factory.Review`) are left out.

  Into its folder the step writes `environment/`: the package `<project>-eval`
  (`pyproject.toml`, a README with the work, the cases, the scoring and the
  agreed meaning of a pass, and `src/<module>/`, the taskset with its cases). An
  attempt passes when its reply, trimmed, is exactly the case's answer; no judge
  model scores anything. Verifiers' own model-free check (`vf-validate`) then
  runs on every case, the known-good answer must pass and an untouched attempt
  must fail (`validation/`), and Hatchling, the package's build backend, builds
  its wheel (`dist/`). A package that does not pass the check on every case
  fails the step. It needs no network, no model and no key.

  The step's summary keeps the package's name, version and module, the
  Verifiers and Hatchling versions, the number of cases, the rejected cases, the
  check's counts and
  the wheel's path in the step's folder. Once it has run, the job moves on to
  its baseline.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.5.0",
    command: "python",
    environment: "eval_build",
    runner: Uv,
    time_limit: :timer.minutes(10),
    network: :none
  }

  @report "build.json"

  @impl true
  def tool, do: @tool

  # The material the job took in, relative to the workspace, the cases its
  # review rejected, the package's name and the agreed meaning of a pass, which
  # the package's README states.
  @impl true
  def inputs(job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})

    %{
      "material" => Workspace.intake(job.id, "eval"),
      "rejected" => job.review.rejected,
      "package" => project.name <> "-eval",
      "statement" => job.success.statement
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("build.py"),
      "--material",
      Path.join(workspace, inputs["material"]),
      "--package",
      inputs["package"],
      "--statement",
      inputs["statement"],
      "--report",
      @report
    ] ++ Enum.flat_map(inputs["rejected"], &["--reject", &1])
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # The report names the package's files relative to the step's folder.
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
  def finish(job), do: Factory.finish_build!(job, actor: %System{})
end

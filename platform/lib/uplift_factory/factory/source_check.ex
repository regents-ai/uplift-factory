defmodule UpliftFactory.Factory.SourceCheck do
  @moduledoc """
  An environment's intake step: whether the Skill or repository folder it took
  in is usable and whole on this machine (`runners/environment_check/source.py`).
  It says which kind of material it is, and finds: a Skill whose SKILL.md says
  nothing or a folder with no files, a link that leads out of the folder, a
  repository with submodules, and a file left as a large-file pointer, whose
  content would be fetched over the network. It needs no network, no model and
  no key.

  Material with findings is a finished step, not a failed one: the step keeps
  the findings and `usable: false` in its summary, and the job's coverage
  cannot be agreed (`UpliftFactory.Factory.Job.UsableSource`). The step fails
  only when the check writes no report.

  Once it has run, its job waits for a person to agree what the environment
  must cover.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "uplift-factory-environment-check",
    version: "0.1.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @report "source.json"

  @impl true
  def tool, do: @tool

  # The material the job took in, relative to the workspace.
  @impl true
  def inputs(job), do: %{"material" => Workspace.intake(job.id, "source")}

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("source.py"),
      "--material",
      Path.join(workspace, inputs["material"]),
      "--report",
      @report
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # The report names the material's files relative to its folder.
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

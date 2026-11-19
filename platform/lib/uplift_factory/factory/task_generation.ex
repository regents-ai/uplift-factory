defmodule UpliftFactory.Factory.TaskGeneration do
  @moduledoc """
  Builds Harbor tasks from the environment source's explicitly listed CSV
  examples. The worker reads only the intake copy, uses fixed transformations
  and a fixed verifier, and runs no customer code. A missing or unusable
  case list sends the job back to wait for supplied tasks. A generated set
  still goes through the usual task check and soundness trials.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Step, Workspace}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "uplift-factory-csv-tasks",
    version: "1.0.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @report "generation.json"
  @tasks "tasks"

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(job),
    do: %{"material" => Workspace.intake(job.id, "source"), "wanted" => job.coverage.tasks}

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("generate_csv.py"),
      "--source",
      Path.join(workspace, inputs["material"]),
      "--image",
      inputs["image"],
      "--wanted",
      Integer.to_string(inputs["wanted"]),
      "--report",
      @report,
      "--tasks",
      @tasks
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # The step folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, Jason.decode!(json), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.max_by(
           Enum.filter(steps, &(&1.kind == :task_generation)),
           & &1.inserted_at,
           DateTime
         ) do
      %{summary: %{"usable" => true}} = step ->
        Factory.check_generated_tasks!(job, tasks(step), actor: %System{})

      _findings ->
        Factory.refuse_tasks!(job, actor: %System{})
    end
  end

  @doc "The generated tasks' relative folder in the project's workspace."
  @spec tasks(Step.t()) :: Path.t()
  def tasks(step), do: Path.join(Run.folder(step), @tasks)
end

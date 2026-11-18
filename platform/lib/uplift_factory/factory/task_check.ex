defmodule UpliftFactory.Factory.TaskCheck do
  @moduledoc """
  An environment's check of the tasks an operator supplied
  (`runners/environment_check/tasks.py`): each task folder loaded with Harbor's
  own task loader (Harbor 0.26.0), as Harbor would load it to run it. It finds
  a task Harbor refuses, one that asks nothing, one with no known-good solution
  (`solution/solve.sh`), one whose environment, agent or check may reach the
  network (each must be Harbor's `no-network`), one whose container is not an
  image named by digest, or that would be built or run beside other
  containers, one in more than one step or with its check in a container of its
  own, and fewer usable tasks than the job's coverage agreed. It runs no task,
  starts no container, and needs no network, no model and no key.

  Tasks with findings are a finished step, not a failed one: the step keeps the
  findings and `usable: false` in its summary, and the job waits for its tasks
  again. Usable tasks go on to their soundness check
  (`UpliftFactory.Factory.Soundness`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "harbor",
    version: "0.26.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @report "tasks.json"

  @impl true
  def tool, do: @tool

  # The tasks the job took in last, relative to the workspace, and how many were agreed.
  @impl true
  def inputs(job), do: %{"tasks" => job.tasks, "wanted" => job.coverage.tasks}

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("tasks.py"),
      "--tasks",
      Path.join(workspace, inputs["tasks"]),
      "--wanted",
      Integer.to_string(inputs["wanted"]),
      "--report",
      @report
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["tasks"]]

  # The report names tasks by their folders' names, never by their paths.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, Jason.decode!(json), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  # The step has just recorded its summary in this transaction.
  @impl true
  def finish(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.max_by(Enum.filter(steps, &(&1.kind == :task_check)), & &1.inserted_at, DateTime) do
      %{summary: %{"usable" => true}} -> Factory.accept_tasks!(job, actor: %System{})
      _findings -> Factory.refuse_tasks!(job, actor: %System{})
    end
  end
end

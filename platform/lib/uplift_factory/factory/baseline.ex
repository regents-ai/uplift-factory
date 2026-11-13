defmodule UpliftFactory.Factory.Baseline do
  @moduledoc """
  A Skill's baseline step: how an agent does on the learning tasks and on the
  unseen tasks, each set scored apart, without the Skill and with it as it
  arrived. Prime Intellect's Verifiers runs each task once in each arm against
  a small open model Ollama serves on this machine
  (`runners/skill_measure/measure.py`), with the same settings in both:
  temperature 0, at most 4096 tokens, the model's thinking left on. The arm
  with the Skill sends its SKILL.md as the system message. It needs no key and
  costs nothing.

  The tool reaches only this machine's own addresses, and is given only the
  model's name and Ollama's address, both recorded in the step's inputs
  (`:factory_ollama`). When Ollama is not running or does not have the model,
  the step fails saying which; no other model is tried.

  A task solved is a reply that, trimmed, is exactly its answer, and an arm's
  score on a set is the share of its tasks it solved. The step's summary keeps
  each arm's score on each set and each task's result in each arm; the report
  (`baseline.json`) also keeps every reply and the weights' digest, and
  `traces.jsonl` every message sent and received. Once it has run, the job
  moves on to the improvement.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "skill_measure",
    runner: Uv,
    time_limit: :timer.minutes(30),
    network: :loopback
  }

  @report "baseline.json"

  @impl true
  def tool, do: @tool

  # The Skill the job took in and its agreed tasks, relative to the workspace, with
  # the model and the address it is served at.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "learning_tasks" => job.success.learning_tasks,
      "unseen_tasks" => job.success.unseen_tasks,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("measure.py"),
      "--tasks",
      "learning=" <> Path.join(workspace, inputs["learning_tasks"]),
      "--tasks",
      "unseen=" <> Path.join(workspace, inputs["unseen_tasks"]),
      "--without-skill",
      "--skill",
      "with_skill=" <> Path.join(workspace, inputs["skill"]),
      "--model",
      inputs["model"],
      "--ollama",
      inputs["ollama"],
      "--report",
      @report
    ]
  end

  # The report names no paths: tasks by their ids, and the model's replies.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, json |> Jason.decode!() |> summary(), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_baseline!(job, actor: %System{})

  @doc """
  A measurement's summary: the model, its weights, the number of tasks in each
  set, each arm's score on each set, and which tasks each arm solved.
  """
  @spec summary(map()) :: map()
  def summary(report) do
    arms = Map.keys(report["arms"])

    report
    |> Map.take(~w(model weights tasks arms))
    |> Map.put(
      "results",
      Enum.map(report["results"], fn result ->
        Map.merge(
          Map.take(result, ~w(task_set task)),
          Map.new(arms, &{&1, result[&1]["solved"]})
        )
      end)
    )
  end
end

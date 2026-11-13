defmodule UpliftFactory.Factory.Baseline do
  @moduledoc """
  A Skill's baseline step: how an agent does on the agreed tasks without the
  Skill and with it as it arrived. Prime Intellect's Verifiers runs each task
  once in each arm against a small open model Ollama serves on this machine
  (`runners/skill_baseline/baseline.py`), with the same settings in both:
  temperature 0, at most 512 tokens, no thinking. The arm with the Skill sends
  its SKILL.md as the system message. It needs no key and costs nothing.

  The tool reaches only this machine's own addresses, and is given only the
  model's name and Ollama's address, both recorded in the step's inputs
  (`:factory_ollama`). When Ollama is not running or does not have the model,
  the step fails saying which; no other model is tried.

  A task solved is a reply that, trimmed, is exactly its answer, and an arm's
  score is the share of the tasks it solved. The step's summary keeps both
  scores and each task's result in each arm; the report (`baseline.json`) also
  keeps every reply and the weights' digest, and `traces.jsonl` every message
  sent and received. Once it has run, the job's next step is the improvement.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "skill_baseline",
    runner: Uv,
    time_limit: :timer.minutes(20),
    network: :loopback
  }

  @report "baseline.json"

  @impl true
  def tool, do: @tool

  @doc """
  The step's inputs for the Skill at `skill` and the tasks at `tasks`, both
  relative to the workspace, with the model and the address it is served at.
  """
  @spec inputs(Path.t(), Path.t()) :: map()
  def inputs(skill, tasks) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{"skill" => skill, "tasks" => tasks, "model" => ollama[:model], "ollama" => ollama[:address]}
  end

  @impl true
  def args(
        %{"skill" => skill, "tasks" => tasks, "model" => model, "ollama" => ollama},
        workspace,
        _dir
      ) do
    [
      @tool |> Uv.environment() |> Path.join("baseline.py"),
      "--tasks",
      Path.join(workspace, tasks),
      "--skill",
      Path.join(workspace, skill),
      "--model",
      model,
      "--ollama",
      ollama
    ]
  end

  # The report names no paths: tasks by their ids, and the model's replies.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _workspace, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, json |> Jason.decode!() |> summary(), @report}
      {:error, :enoent} -> {:error, last_line(output)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_baseline!(job, actor: %System{})

  defp summary(report) do
    report
    |> Map.take(~w(model weights tasks without_skill with_skill))
    |> Map.put(
      "results",
      Enum.map(report["results"], fn result ->
        %{
          "task" => result["task"],
          "without_skill" => result["without_skill"]["solved"],
          "with_skill" => result["with_skill"]["solved"]
        }
      end)
    )
  end

  # The tool's last line says why it stopped: what is missing, or the error it raised.
  defp last_line(output) do
    output
    |> String.split("\n", trim: true)
    |> List.last("#{@tool.name} wrote no report and printed nothing")
  end
end

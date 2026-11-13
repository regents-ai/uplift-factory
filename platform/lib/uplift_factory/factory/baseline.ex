defmodule UpliftFactory.Factory.Baseline do
  @moduledoc """
  A Skill's baseline step: how an agent does on the learning tasks and on the
  unseen tasks, each set scored apart, without the Skill and with it as it
  arrived. Prime Intellect's Verifiers asks each task the agreed number of
  times (`repeats`) in each arm against a small open model Ollama serves on
  this machine (`runners/measure/measure.py`), with the same settings in both:
  the model's own sampling defaults, at most 4096 tokens, the model's thinking
  left on. The arm with the Skill sends its SKILL.md as the system message. It
  needs no key and costs nothing.

  The tool reaches only this machine's own addresses, and is given only the
  model's name and Ollama's address, both recorded in the step's inputs
  (`:factory_ollama`). When Ollama is not running or does not have the model,
  the step fails saying which; no other model is tried.

  An attempt solves its task when its reply, trimmed, is exactly the answer,
  and an arm's score on a set is the share of its attempts that did. The two
  arms are compared on each set with the Cochran-Mantel-Haenszel test, each
  task its own stratum, which says whether the difference is larger than the
  repeats alone produce. The step's summary keeps the settings, each arm's
  solved attempts on each set, the comparisons and how many attempts at each
  task each arm solved; the report (`baseline.json`) also keeps every reply and
  the weights' digest, and `traces.jsonl` every message sent and received. Once
  it has run, the job moves on to the improvement.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "measure",
    runner: Uv,
    time_limit: :timer.minutes(60),
    network: :loopback
  }

  @report "baseline.json"

  @impl true
  def tool, do: @tool

  # The Skill the job took in and its agreed tasks, relative to the workspace, the
  # repeats, and the model and the address it is served at.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "learning_tasks" => job.skill_tasks.learning,
      "unseen_tasks" => job.skill_tasks.unseen,
      "repeats" => job.success.repeats,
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
      "--arm",
      "without_skill",
      "--arm",
      "with_skill=" <> Path.join(workspace, inputs["skill"])
    ] ++ Measurement.args(inputs, @report)
  end

  # The report names no paths: tasks by their ids, and the model's replies.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, json |> Jason.decode!() |> Measurement.summary(), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_baseline!(job, actor: %System{})
end

defmodule UpliftFactory.Factory.ForecastIntake do
  @moduledoc """
  A forecasting job's intake step: checks the series folder the job took in
  (`runners/forecasting/intake_check.py`) for `description.md`, `series.csv`,
  valid ISO-8601 timestamps, strict per-series monotonicity, finite targets,
  minimum history length, and zero future-leaking column names.

  Runs offline (`network: :none`) and costs nothing. Once it finishes, the job
  waits in `:awaiting_success` for a person to agree the walk-forward terms
  (`:agree_forecasting`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "forecasting-intake",
    version: "0.1.0",
    command: "python",
    environment: "forecasting",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @report "intake.json"

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(job), do: %{"dataset" => Workspace.intake(job.id, "forecasting")}

  @impl true
  def args(%{"dataset" => dataset}, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("intake_check.py"),
      "--dataset",
      Path.join(workspace, dataset),
      "--report",
      @report
    ]
  end

  @impl true
  def reads(%{"dataset" => dataset}), do: [dataset]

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

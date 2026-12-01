defmodule UpliftFactory.Factory.ModelClimbIntake do
  @moduledoc """
  A Model-Climb job's pre-GPU intake & soundness gate
  (`runners/model_climb/preflight.py`): checks `description.md`, `study.json`,
  optional `dead_ends.json`, pinned parent checkpoint hashes, strict train/eval
  leakage separation, and track-specific invariants (`frozen_prefixes` /
  `target_layers` for `:weights`; `bundle_byte_cap` / `audit_count` /
  `speed_multiplier_cap` for `:architecture`).

  Runs offline (`network: :none`) and costs nothing. Once it finishes, the job
  waits in `:awaiting_success` for a person to agree the climb terms
  (`:agree_model_climb`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "model-climb-intake",
    version: "0.1.0",
    command: "python",
    environment: "model_climb",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @report "intake.json"

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(job), do: %{"study" => Workspace.intake(job.id, "model_climb")}

  @impl true
  def args(%{"study" => study}, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("preflight.py"),
      "--study",
      Path.join(workspace, study),
      "--report",
      @report
    ]
  end

  @impl true
  def reads(%{"study" => study}), do: [study]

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

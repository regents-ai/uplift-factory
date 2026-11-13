defmodule UpliftFactory.Factory.ModelBaseline do
  @moduledoc """
  A model job's baseline, before any training: the candidate model and the
  reference model on the held-out cases alone, each case asked the agreed
  number of times (`repeats`), through Prime Intellect's Verifiers with the
  factory's one-reply harness and the settings every measurement shares
  (`runners/measure/models.py`, `UpliftFactory.Factory.Measurement`). Both
  models must be served by Ollama on this machine; nothing is pulled. It needs
  no key and costs nothing; the tool reaches only this machine's own addresses.

  A candidate Ollama does not serve fails the step. A reference it does not
  serve is recorded as not measured, with the reason ("no reference model on
  this machine"), and no comparison is made; when both are measured, the
  candidate is compared with the reference by the Cochran-Mantel-Haenszel test.

  The step's summary keeps each model and its weights, or why it was not
  measured, each measured model's solved attempts, the comparison and how many
  attempts at each case each solved; `baseline.json` keeps every reply, and
  `traces.jsonl` every message. Once it has run, the job moves on to packaging
  its training cases (`UpliftFactory.Factory.TrainingPackage`).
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

  @measured "baseline.json"
  # The task set, as the measuring tool names it.
  @set "held_out"

  @impl true
  def tool, do: @tool

  @doc "The name the held-out cases are measured under."
  @spec set() :: String.t()
  def set, do: @set

  # The held-out cases, relative to the workspace, the two models, the repeats
  # and Ollama's address.
  @impl true
  def inputs(job) do
    success = job.model_success

    %{
      "held_out" => Path.join(Workspace.intake(job.id, "held-out"), "cases"),
      "candidate" => success.candidate_model,
      "reference" => success.reference_model,
      "repeats" => success.repeats,
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("models.py"),
      "--tasks",
      "#{@set}=" <> Path.join(workspace, inputs["held_out"]),
      "--candidate",
      inputs["candidate"],
      "--reference",
      inputs["reference"],
      "--repeats",
      Integer.to_string(inputs["repeats"]),
      "--ollama",
      inputs["ollama"],
      "--report",
      @measured
    ]
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        measured = Jason.decode!(json)

        {:ok, measured |> Measurement.summary() |> Map.put("models", measured["models"]),
         @measured}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_model_baseline!(job, actor: %System{})

  @doc ~S|A model's solved held-out attempts, or why it was not measured.|
  @spec measured(map(), String.t()) :: String.t()
  def measured(summary, role) do
    case summary["models"][role] do
      %{"not_measured" => reason} -> "not measured: " <> reason
      _measured -> Measurement.solved(summary, role, @set)
    end
  end
end

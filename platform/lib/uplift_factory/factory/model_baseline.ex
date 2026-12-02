defmodule UpliftFactory.Factory.ModelBaseline do
  @moduledoc """
  A model job's baseline, before any training: the candidate model and the
  reference model on the held-out cases alone, each case asked the agreed
  number of times (`repeats`), one attempt at a time, through Prime Intellect's
  Verifiers with the factory's one-reply harness and the settings every
  measurement shares (`UpliftFactory.Factory.Measurement`). The exact local
  training snapshot is imported into a job-specific Ollama model before any
  attempt. The plan records the source-file digests and Ollama's manifest digest.
  Nothing is pulled. It needs no key and costs nothing.

  A candidate Ollama does not serve fails the step. A reference it does not
  serve is recorded as not measured, with the reason ("no reference model on
  this machine"), and no comparison is made; when both are measured, the
  candidate is compared with the reference by the Cochran-Mantel-Haenszel test.

  The step's summary keeps each model and its weights, or why it was not
  measured, each measured model's solved attempts, the comparison and how many
  attempts at each case each solved; `baseline.json` keeps every reply, and
  each attempt's folder every message. Once it has run, the job moves on to
  packaging its training cases (`UpliftFactory.Factory.TrainingPackage`).
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, Training, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.Uv

  @measured "baseline.json"
  @source "source.json"
  # The case set, as the measurement names it.
  @set "held_out"
  @not_served "no reference model on this machine"

  @impl true
  def tool, do: Measurement.tool()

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
      "candidate_weights" => success.candidate_weights,
      "baseline_model" => "uplift/baseline:#{job.id}",
      "reference" => success.reference_model,
      "repeats" => success.repeats,
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  # The reference first, so the candidate is compared with it.
  @impl true
  def design(inputs) do
    %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "sets" => [Measurement.tasks(@set, inputs["held_out"])],
      "arms" => [
        Measurement.arm("reference", inputs["reference"], unserved: @not_served),
        Measurement.arm("candidate", inputs["baseline_model"], priced_as: inputs["candidate"])
      ]
    }
  end

  @doc "Imports the pinned local snapshot and gives the source and served digest for this job."
  @spec prepare(map(), Path.t()) :: {:ok, map()} | {:error, String.t()}
  def prepare(inputs, dir) do
    tool = Training.tool()

    args = [
      tool |> Uv.environment() |> Path.join("serve.py"),
      "--weights",
      inputs["candidate_weights"],
      "--name",
      inputs["baseline_model"],
      "--ollama",
      inputs["ollama"],
      "--report",
      @source
    ]

    case tool.runner.run(tool, args, dir, env: ["HF_HUB_CACHE"]) do
      %{exit_status: 0} -> read_source(inputs, dir)
      %{exit_status: :timeout} -> {:error, Kind.timed_out(tool)}
      %{output: output} -> {:error, Kind.last_line(output, tool)}
    end
  end

  # The step's folder is built from its project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp read_source(inputs, dir) do
    model = inputs["baseline_model"]
    repository = inputs["candidate_weights"]

    with {:ok, raw} <- File.read(Path.join(dir, @source)),
         {:ok,
          %{
            "served" => %{"model" => ^model, "weights" => "sha256:" <> digest},
            "source" => %{"repository" => ^repository, "revision" => revision, "files" => files}
          } = source}
         when byte_size(digest) == 64 and is_binary(revision) and is_map(files) <-
           Jason.decode(raw) do
      {:ok, source}
    else
      _ -> {:error, "The baseline import did not record its source weights"}
    end
  end

  @doc "Checks the model at the chosen alias against what this step imported."
  @spec check_source(map() | nil, map()) :: :ok | {:error, String.t()}
  def check_source(
        %{"served" => %{"model" => model, "weights" => "sha256:" <> _ = digest}},
        weights
      ) do
    if weights[model] == digest, do: :ok, else: missing_source()
  end

  def check_source(_source, _weights), do: missing_source()

  defp missing_source,
    do: {:error, "The baseline did not measure the model imported from its source weights"}

  @impl true
  def report(dir, _job, %Measurement{plan: plan, weights: weights} = measurement) do
    with :ok <- check_source(plan["model_source"], weights) do
      report_verified(dir, measurement, plan["model_source"])
    end
  end

  defp report_verified(dir, %Measurement{plan: plan, weights: weights} = measurement, source) do
    models =
      Map.new(plan["arms"], fn
        %{"name" => name, "model" => model, "not_measured" => nil} ->
          {name, %{"model" => model, "weights" => weights[model]}}

        %{"name" => name, "model" => model, "not_measured" => reason} ->
          {name, %{"model" => model, "weights" => nil, "not_measured" => reason}}
      end)

    measured =
      measurement
      |> Measurement.measured()
      |> Map.merge(%{"models" => models, "model_source" => source})

    Measurement.write!(dir, @measured, measured)

    {:ok,
     measured |> Measurement.summary() |> Map.merge(Map.take(measured, ~w(models model_source))),
     @measured}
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

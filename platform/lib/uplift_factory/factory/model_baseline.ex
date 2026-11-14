defmodule UpliftFactory.Factory.ModelBaseline do
  @moduledoc """
  A model job's baseline, before any training: the candidate model and the
  reference model on the held-out cases alone, each case asked the agreed
  number of times (`repeats`), one attempt at a time, through Prime Intellect's
  Verifiers with the factory's one-reply harness and the settings every
  measurement shares (`UpliftFactory.Factory.Measurement`). Both models must be
  served by Ollama on this machine; nothing is pulled. It needs no key and
  costs nothing; the tool reaches only this machine's own addresses.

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
  alias UpliftFactory.Factory.{Measurement, Workspace}

  @measured "baseline.json"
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
        Measurement.arm("candidate", inputs["candidate"])
      ]
    }
  end

  @impl true
  def report(dir, _job, %Measurement{plan: plan, weights: weights} = measurement) do
    models =
      Map.new(plan["arms"], fn
        %{"name" => name, "model" => model, "not_measured" => nil} ->
          {name, %{"model" => model, "weights" => weights[model]}}

        %{"name" => name, "model" => model, "not_measured" => reason} ->
          {name, %{"model" => model, "weights" => nil, "not_measured" => reason}}
      end)

    measured = measurement |> Measurement.measured() |> Map.put("models", models)
    Measurement.write!(dir, @measured, measured)
    {:ok, measured |> Measurement.summary() |> Map.put("models", models), @measured}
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

defmodule UpliftFactory.Factory.Training do
  @moduledoc """
  A model job's training, once a person has approved it
  (`UpliftFactory.Factory.TrainingApproval`): a LoRA adapter trained on this
  Mac's own GPU (`runners/model_training/train.py`), with Hugging Face's TRL
  and PEFT, on the plan the job's training plan step wrote
  (`UpliftFactory.Factory.TrainingPlan`): its weights, LoRA rank and alpha,
  steps, rows per step and token limit, and its training rows. It is given
  that plan alone, so no held-out case can reach it. The learning rate is the
  one approved; what else the plan leaves to prime-rl's defaults, the run
  takes from them. It is a small local run, not a GPU run with prime-rl.

  The weights are read from this machine's Hugging Face cache and checked
  against the exact files recorded by the baseline. Nothing is downloaded
  during the job. The trained adapter,
  merged into the weights, is served by Ollama on this machine under the job's
  own name (`uplift/<project>:<job>`), the only address the tool reaches. It
  needs no key and costs nothing.

  Into its folder it writes the adapter (`adapter/`) and `training.json`: the
  settings as run, each step's loss, how long it took, the machine and the
  packages' versions, each adapter file's sha256, and the trained model with
  its weights' digest, which is the step's summary. Once it has run, the
  trained model is measured on the held-out cases
  (`UpliftFactory.Factory.ModelFinalTest`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "trl",
    version: "1.18.1",
    command: "python",
    environment: "model_training",
    runner: Uv,
    time_limit: :timer.minutes(30),
    network: :loopback
  }

  @report "training.json"

  @impl true
  def tool, do: @tool

  # The plan's folder, relative to the workspace, the approved learning rate,
  # the name the trained model is served under and Ollama's address.
  @impl true
  def inputs(job) do
    %{project: project, steps: steps} = Ash.load!(job, [:project, :steps], actor: %System{})
    plan = Enum.find(steps, &(&1.kind == :training_plan))
    baseline = Enum.find(steps, &(&1.kind == :model_baseline))

    %{
      "plan" => Path.join(Run.folder(plan), Path.dirname(plan.summary["plan"]["settings"])),
      "source" => baseline.summary["model_source"]["source"],
      "learning_rate" => job.training_approval.learning_rate,
      "model" => "uplift/#{project.name}:#{job.id}",
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("train.py"),
      "--plan",
      Path.join(workspace, inputs["plan"]),
      "--source",
      Jason.encode!(inputs["source"]),
      "--learning-rate",
      Float.to_string(inputs["learning_rate"]),
      "--name",
      inputs["model"],
      "--ollama",
      inputs["ollama"],
      "--report",
      @report
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["plan"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> verified_report(job, Jason.decode!(json))
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  defp verified_report(job, summary) do
    baseline = Enum.find(job.steps, &(&1.kind == :model_baseline))
    weights = summary["weights"]

    case baseline.summary["model_source"]["source"] do
      %{} = source when source == weights -> {:ok, summary, @report}
      _ -> {:error, "Training did not report the source weights recorded by the baseline"}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_training!(job, actor: %System{})
end

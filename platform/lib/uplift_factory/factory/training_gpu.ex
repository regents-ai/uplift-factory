defmodule UpliftFactory.Factory.TrainingGpu do
  @moduledoc """
  A model job's prime-rl v0.12.0 training on an ephemeral Google Colab NVIDIA
  GPU (`L4`, `G4`, `A100`, or `H100`), once a person approves training with
  `backend: :colab` (`UpliftFactory.Factory.TrainingApproval`).

  Runs `runners/colab_gpu/train_prime_rl.py` through `UpliftFactory.Runner.Colab`
  in the `:factory_gpu` Oban queue: uploads the job's training plan alone
  (`plan/sft.toml` and `plan/dataset/train.jsonl`, plus the built Verifiers
  training wheel when `mode: :rl`) so held-out cases never leave the machine,
  executes `prime-rl` on the approved NVIDIA GPU, records the GPU hardware and
  measured Compute Units used from `colab usage`, tears down the VM on exit or
  cancellation, and merges + serves the downloaded LoRA adapter locally via
  Ollama with the same source-weight provenance check as local training.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.SpendJournal
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Factory.Training
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @tool %Tool{
    name: "prime-rl",
    version: "0.12.0",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.hours(4),
    network: :loopback
  }

  @report "training.json"

  @impl true
  def tool, do: @tool

  def tool(%{"lane" => "model"}),
    do: %{UpliftFactory.Factory.SkillColab.tool() | name: "managed-colab-model"}

  def tool(_inputs), do: @tool

  @doc "Estimated max Colab GPU spend in cents for this training step."
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"lane" => "model"} = inputs),
    do: UpliftFactory.Factory.SkillColab.estimate(inputs)

  def estimate(inputs), do: SpendJournal.colab_estimate(inputs["gpu"], @tool.time_limit)

  @doc "Minimum Colab GPU allowance in cents required to start training."
  @spec minimum(map()) :: Decimal.t()
  def minimum(%{"lane" => "model"}), do: Decimal.new(0)
  def minimum(inputs), do: SpendJournal.colab_minimum(inputs["gpu"])

  @doc "Actual Colab GPU cost in cents from recorded compute-unit telemetry."
  @spec cost(map(), map()) :: Decimal.t()
  def cost(%{"lane" => "model"} = inputs, summary),
    do: UpliftFactory.Factory.SkillColab.cost(inputs, summary)

  def cost(_inputs, summary), do: SpendJournal.colab_cost(summary)

  @doc "Reads the Colab write-ahead spend journal in `dir`."
  @spec recorded(Path.t()) :: map()
  def recorded(dir) do
    case UpliftFactory.Factory.SkillColab.recorded(dir) do
      %{"accounted_cents" => _} = s -> s
      _ -> SpendJournal.colab_recorded(dir)
    end
  end

  @impl true
  def inputs(job) do
    %{project: project, steps: steps} = Ash.load!(job, [:project, :steps], actor: %System{})
    plan = Enum.find(steps, &(&1.kind == :training_plan))
    package = Enum.find(steps, &(&1.kind == :training_package))
    baseline = Enum.find(steps, &(&1.kind == :model_baseline))
    approval = job.training_approval

    inputs = %{
      "plan" => Path.join(Run.folder(plan), Path.dirname(plan.summary["plan"]["settings"])),
      "training_wheel" => Path.join(Run.folder(package), package.summary["wheel"]),
      "env_id" => package.summary["package"],
      "source" => baseline.summary["model_source"]["source"],
      "learning_rate" => approval.learning_rate,
      "gpu" => Atom.to_string(approval.gpu),
      "mode" => Atom.to_string(approval.mode || :sft),
      "optimizer" => Atom.to_string(approval.optimizer || :adamw),
      "model" => "uplift/#{project.name}:#{job.id}",
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }

    if job.runbook && job.runbook.managed_offer == "models-pilot-v3" do
      gpu = inputs["gpu"]
      policies = Application.get_env(:uplift_factory, :managed_model_colab_policies, %{})

      Map.merge(inputs, %{
        "lane" => "model",
        "gpu" => gpu,
        "policy" => Map.get(policies, gpu, %{}),
        "rows" => Path.join(Run.folder(plan), plan.summary["plan"]["dataset"]),
        "cap_cents" => job.runbook.max_gpu_cents,
        "job_id" => job.id,
        "order_id" => job.external_order_id,
        "model_training_runner" => Uv.environment(Training.tool())
      })
    else
      inputs
    end
  end

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def args(%{"lane" => "model"} = inputs, workspace, dir) do
    path = Path.join(dir, ".spec.json")

    File.write!(
      path,
      Jason.encode!(
        inputs
        |> UpliftFactory.Factory.AttemptNotes.bind_order()
        |> Map.update!("rows", &Path.join(workspace, &1))
      )
    )

    [Path.join(Uv.environment(@tool), "skills_loop.py"), "--spec", path]
  end

  def args(inputs, workspace, _dir) do
    rl_args =
      if inputs["mode"] == "rl" do
        [
          "--training-wheel",
          Path.join(workspace, inputs["training_wheel"]),
          "--env-id",
          inputs["env_id"]
        ]
      else
        []
      end

    opt_args =
      case inputs["optimizer"] do
        opt when is_binary(opt) and opt != "" -> ["--optimizer", opt]
        _ -> []
      end

    [
      @tool |> Uv.environment() |> Path.join("train_prime_rl.py"),
      "--plan",
      Path.join(workspace, inputs["plan"]),
      "--source",
      Jason.encode!(inputs["source"]),
      "--learning-rate",
      Float.to_string(inputs["learning_rate"]),
      "--gpu",
      inputs["gpu"],
      "--mode",
      inputs["mode"]
    ] ++
      opt_args ++
      rl_args ++
      [
        "--name",
        inputs["model"],
        "--ollama",
        inputs["ollama"],
        "--model-training-runner",
        Uv.environment(Training.tool()),
        "--report",
        @report
      ]
  end

  @impl true
  def reads(%{"mode" => "rl"} = inputs), do: [inputs["plan"], inputs["training_wheel"]]
  def reads(inputs), do: [inputs["plan"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    managed = job.runbook && job.runbook.managed_offer == "models-pilot-v3"
    report = if managed, do: "improvement.json", else: @report

    case File.read(Path.join(dir, report)) do
      {:ok, json} ->
        summary = Jason.decode!(json)

        summary =
          if managed, do: UpliftFactory.Factory.AttemptNotes.attach(summary, dir), else: summary

        if managed and is_binary(summary["error"]),
          do: {:ok, summary, report},
          else: verified_report(job, summary, report)

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  defp verified_report(job, summary, report) do
    baseline = Enum.find(job.steps, &(&1.kind == :model_baseline))
    weights = summary["weights"]

    case baseline.summary["model_source"]["source"] do
      %{} = source when source == weights -> {:ok, summary, report}
      _ -> {:error, "Training did not report the source weights recorded by the baseline"}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_training!(job, actor: %System{})
end

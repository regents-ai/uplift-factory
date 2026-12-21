defmodule UpliftFactory.Factory.CodebaseRl do
  @moduledoc """
  Runs Techtree Tier 1 Codebase RL (`codebase-rl-v1`) on the `:factory_gpu`
  Oban queue (`max_attempts: 1`, write-ahead `SpendJournal` + live `max_cu`
  hard brake + orphan Colab reaping).

  Executes `runners/codebase_rl/run_tier1_job.py` through `UpliftFactory.Runner.Colab`
  against the customer's `codebase-rl/request.json` intake directory, coordinating:

  1. Offline Docker Harbor chronological mining & soundness verification via `sandboxd`.
  2. Ephemeral Google Colab GPU rollouts (`G4 96 GB` / `H100` / `A100` / `L4`) with
     inline `AutoFA` + `NVIDIA-Nemotron-3.5-Decision-8B-NVFP4` anti-reward-hacking judge.
  3. Async Dr.GRPO / IPO / REINFORCE-K LoRA training and blind chronological `held_out_eval`
     reporting, emitting COGS-free `summary.json`, `report.md`, `splits_manifest.json`,
     and verified adapter artifacts.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{SpendJournal, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @tool %Tool{
    name: "codebase-rl",
    version: "0.1.0",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.hours(4),
    network: :loopback
  }

  @summary "summary.json"
  @report "report.md"
  @default_standard_model "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"
  @default_moe_model "Qwen/Qwen3-30B-A3B"

  @impl true
  def tool, do: @tool

  @doc "Estimated max Colab GPU spend in cents capped by `max_cu`."
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"gpu" => gpu, "max_cu" => max_cu}) when is_number(max_cu) and max_cu > 0 do
    by_time = SpendJournal.colab_estimate(gpu, @tool.time_limit)
    by_cap = SpendJournal.colab_cost(%{"colab" => %{"compute_units_used" => max_cu}})
    if Decimal.compare(by_cap, by_time) == :lt, do: by_cap, else: by_time
  end

  def estimate(inputs), do: SpendJournal.colab_estimate(inputs["gpu"], @tool.time_limit)

  @doc "Minimum Colab GPU allowance in cents required to start."
  @spec minimum(map()) :: Decimal.t()
  def minimum(inputs), do: SpendJournal.colab_minimum(inputs["gpu"])

  @doc "Actual Colab GPU cost in cents from recorded compute-unit telemetry."
  @spec cost(map(), map()) :: Decimal.t()
  def cost(_inputs, summary), do: SpendJournal.colab_cost(summary)

  @doc "Reads the Colab write-ahead spend journal in `dir`."
  @spec recorded(Path.t()) :: map()
  def recorded(dir), do: SpendJournal.colab_recorded(dir)

  @impl true
  def inputs(job) do
    runbook = job.runbook || %{}
    tier = if runbook[:model_tier] == "moe", do: "moe", else: "standard"
    default_model = if tier == "moe", do: @default_moe_model, else: @default_standard_model
    default_cu = if tier == "moe", do: 250.0, else: 100.0

    %{
      "material" => Workspace.intake(job.id, "codebase_rl"),
      "job_id" => job.id,
      "model_tier" => tier,
      "base_model" => non_empty(runbook[:preferred_model], default_model),
      "gpu" => non_empty(runbook[:recommended_gpu], "G4"),
      "max_cu" => default_cu
    }
  end

  @impl true
  def args(inputs, workspace, dir) do
    script =
      @tool
      |> Uv.environment()
      |> Path.join("../codebase_rl/run_tier1_job.py")
      |> Path.expand()

    [
      script,
      "--intake",
      Path.join(workspace, inputs["material"]),
      "--out-dir",
      dir,
      "--job-id",
      inputs["job_id"] || "tier1-job",
      "--base-model",
      inputs["base_model"] || @default_standard_model,
      "--gpu",
      inputs["gpu"] || "G4",
      "--max-cu",
      Float.to_string((inputs["max_cu"] || 100.0) / 1),
      "--report",
      @summary
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    summary_path = Path.join(dir, @summary)
    report_path = Path.join(dir, @report)

    with {:ok, raw} <- File.read(summary_path),
         {:ok, decoded} when is_map(decoded) <- Jason.decode(raw),
         true <- File.regular?(report_path) do
      {:ok, decoded, @report}
    else
      _ -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_codebase_rl!(job, actor: %SystemActor{})

  defp non_empty(val, _fallback) when is_binary(val) and val != "", do: val
  defp non_empty(_, fallback), do: fallback
end

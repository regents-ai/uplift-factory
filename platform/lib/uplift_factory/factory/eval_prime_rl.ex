defmodule UpliftFactory.Factory.EvalPrimeRl do
  @moduledoc """
  A reported eval job's full prime-rl evaluation step:

  - With `backend: "plan_only"`, writes `plan/eval.toml` for prime-rl v0.12.0
    and validates it offline against the job's built Verifiers environment with
    prime-rl's own `EvalConfig` loader (`runners/training_plan/eval_plan.py`),
    costing zero compute units.
  - With `backend: "colab"`, dispatches the job's built Verifiers wheel to an
    ephemeral Google Colab NVIDIA GPU runtime (`L4`, `G4`, `A100`, or `H100`)
    via `UpliftFactory.Runner.Colab` (`runners/colab_gpu/run_prime_rl_eval.py`),
    serves the target model via co-located vLLM, runs `prime-rl`'s `eval`
    entrypoint, parses structured `summary` and `autofa` receipt metadata,
    records measured GPU specs and Compute Units used strictly factory-internally,
    and tears down the VM on exit or cancellation.

  Runs in the `:factory_gpu` Oban queue so GPU evals never block local Ollama
  or Docker work. Leaves the job `reported` once it finishes or fails.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.SpendJournal
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @plan_tool %Tool{
    name: "prime-rl",
    version: "0.12.0",
    command: "python",
    environment: "training_plan",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @colab_tool %Tool{
    name: "prime-rl",
    version: "0.12.0",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.hours(2),
    network: :loopback
  }

  @report "prime-rl-eval.json"

  @impl true
  def tool, do: @colab_tool

  @doc "Chooses the offline plan validator or the Colab GPU runner from step inputs."
  @spec tool(map()) :: Tool.t()
  def tool(%{"backend" => backend}) when backend in ["plan_only", :plan_only], do: @plan_tool
  def tool(_inputs), do: @colab_tool

  @doc "Estimated max Colab GPU spend in cents (`0` for offline plan validation)."
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"backend" => backend}) when backend in ["plan_only", :plan_only],
    do: Decimal.new(0)

  def estimate(inputs), do: SpendJournal.colab_estimate(inputs["gpu"], @colab_tool.time_limit)

  @doc "Minimum Colab GPU allowance in cents (`0` for offline plan validation)."
  @spec minimum(map()) :: Decimal.t()
  def minimum(%{"backend" => backend}) when backend in ["plan_only", :plan_only],
    do: Decimal.new(0)

  def minimum(inputs), do: SpendJournal.colab_minimum(inputs["gpu"])

  @doc "Actual Colab GPU cost in cents from recorded compute-unit telemetry."
  @spec cost(map(), map()) :: Decimal.t()
  def cost(%{"backend" => backend}, _summary) when backend in ["plan_only", :plan_only],
    do: Decimal.new(0)

  def cost(_inputs, summary), do: SpendJournal.colab_cost(summary)

  @doc "Reads the Colab write-ahead spend journal in `dir`."
  @spec recorded(Path.t()) :: map()
  def recorded(dir), do: SpendJournal.colab_recorded(dir)

  @impl true
  def inputs(job) do
    %{project: project, steps: steps} = Ash.load!(job, [:project, :steps], actor: %System{})
    build = Enum.find(steps, &(&1.kind == :eval_build))

    %{
      "environment" => Path.join(Run.folder(build), build.summary["environment"]),
      "wheel" => Path.join(Run.folder(build), build.summary["wheel"]),
      "package" => build.summary["package"],
      "repeats" => job.success.repeats,
      "pass_bar" => job.success.pass_bar,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "run_name" => project.name <> "-eval"
    }
  end

  @impl true
  def args(%{"backend" => backend} = inputs, workspace, _dir)
      when backend in ["plan_only", :plan_only] do
    [
      @plan_tool |> Uv.environment() |> Path.join("eval_plan.py"),
      "--environment",
      Path.join(workspace, inputs["environment"]),
      "--model",
      inputs["model"],
      "--repeats",
      Integer.to_string(inputs["repeats"]),
      "--run-name",
      inputs["run_name"],
      "--report",
      @report
    ]
  end

  def args(inputs, workspace, _dir) do
    base = [
      @colab_tool |> Uv.environment() |> Path.join("run_prime_rl_eval.py"),
      "--wheel",
      Path.join(workspace, inputs["wheel"]),
      "--package",
      inputs["package"],
      "--model",
      inputs["model"],
      "--repeats",
      Integer.to_string(inputs["repeats"]),
      "--run-name",
      inputs["run_name"],
      "--gpu",
      to_string(inputs["gpu"]),
      "--report",
      @report
    ]

    base =
      if is_number(inputs["pass_bar"]),
        do: base ++ ["--pass-bar", Float.to_string(inputs["pass_bar"] / 1)],
        else: base

    if inputs["scorer"] == "brier", do: base ++ ["--calibrate-brier"], else: base
  end

  @impl true
  def reads(%{"backend" => backend} = inputs) when backend in ["plan_only", :plan_only],
    do: [inputs["environment"]]

  def reads(inputs), do: [inputs["wheel"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        raw = Jason.decode!(json)

        case raw do
          %{"backend" => "plan_only", "settings" => %{"valid" => false, "message" => message}} ->
            {:error, message}

          %{"backend" => "colab"} ->
            {:ok, normalize_colab_report(raw), @report}

          _valid ->
            {:ok, raw, @report}
        end

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @colab_tool)}
    end
  end

  @doc "Returns a customer-safe view of a prime-rl eval summary with zero CU/cost fields."
  @spec customer_summary(map()) :: map()
  def customer_summary(%{} = summary) do
    summary
    |> Map.drop(["colab"])
    |> Map.take(
      ~w(backend prime_rl model gpu seconds outputs result_files summary autofa plan settings)
    )
  end

  @impl true
  def finish(job), do: Factory.finish_prime_rl_eval!(job, actor: %System{})

  defp normalize_colab_report(raw) do
    summary = normalize_eval_summary(raw["summary"])
    autofa = normalize_autofa(raw["autofa"])

    raw
    |> maybe_put("summary", summary)
    |> maybe_put("autofa", autofa)
  end

  defp normalize_eval_summary(%{} = summary) do
    summary
    |> Map.take(~w(cases solved attempts pass_rate mean_reward pass_bar pass_bar_met results))
    |> maybe_put("brier_calibration", summary["brier_calibration"])
  end

  defp normalize_eval_summary(_other), do: nil

  defp normalize_autofa(%{} = autofa) do
    Map.take(autofa, ~w(schema clean flagged_count rollouts_checked rules digest))
  end

  defp normalize_autofa(_other), do: nil

  defp maybe_put(map, _key, nil), do: map
  defp maybe_put(map, key, val), do: Map.put(map, key, val)
end

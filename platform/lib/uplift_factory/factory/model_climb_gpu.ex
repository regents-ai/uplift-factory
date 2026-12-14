defmodule UpliftFactory.Factory.ModelClimbGpu do
  @moduledoc """
  A Model-Climb job's ephemeral Google Colab GPU step on the `:factory_gpu`
  Oban queue (`max_attempts: 1`, write-ahead `SpendJournal` + live `max_cu`
  hard brake + SHA-256 chunked artifact download):

  - For `track: :weights`: runs `runners/colab_gpu/train_nullspace_rlvr.py`
    (surgical output-projection vLLM-RLVR with frozen readout layers, ARC/MMLU
    null-space projection, multi-seed shrinkage soup, and bit-for-bit verified
    `delta.submission.v1` `dense-diff` patch).
  - For `track: :architecture`: runs `runners/colab_gpu/pack_arch_bundle.py`
    (U8-safe native W8A8 FP8 + DeltaNet BF16 shielding + frequency-weighted
    Hybrid INT6/INT5 embedding + STE-W8A8 norm/decay calibration + 1,000-pos
    Phase B audit + `delta.submission.v2` bundle).
  - For `track: :inference`: runs `runners/colab_gpu/run_inference_opt.py`
    (training-free MoE dynamic norm-topk routing, 4-way A/B/C/D & lambda
    ablation, adaptive recurrence, and blind Placebo Improvement controls).

  Both emit a signed `techtree.model-climb.proof.v1alpha1` document, a
  `techtree.experiments.v1` catalog entry, `dead_ends.json`, and `report.md`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{ModelClimbLocal, SpendJournal, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @tool %Tool{
    name: "model-climb-gpu",
    version: "0.1.0",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.hours(4),
    network: :loopback
  }

  @measured "model_climb.json"
  @report "report.md"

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
  def inputs(%{model_climb_terms: terms} = job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})

    base = %{
      "study" => Workspace.intake(job.id, "model_climb"),
      "title" => project.title,
      "statement" => terms.statement,
      "track" => Atom.to_string(terms.track),
      "gpu" => Atom.to_string(terms.gpu || :auto),
      "max_cu" => terms.max_cu,
      "rollout_max_tokens" => terms.rollout_max_tokens,
      "improvement_bar" => terms.improvement_bar,
      "level" => terms.level
    }

    case Map.get(terms, :recipe_dir) do
      dir when is_binary(dir) and dir != "" -> Map.put(base, "recipe_dir", dir)
      _ -> base
    end
  end

  @impl true
  def args(inputs, workspace, dir) do
    script =
      case inputs["track"] do
        "architecture" -> "pack_arch_bundle.py"
        "inference" -> "run_inference_opt.py"
        _ -> "train_nullspace_rlvr.py"
      end

    track_args =
      if inputs["track"] in ["weights", "inference"],
        do: ["--max-tokens", Integer.to_string(inputs["rollout_max_tokens"])],
        else: []

    recipe_args =
      case inputs["recipe_dir"] do
        recipe when is_binary(recipe) and recipe != "" ->
          ["--recipe-dir", Path.join(workspace, recipe)]

        _ ->
          []
      end

    [
      @tool |> Uv.environment() |> Path.join(script),
      "--study",
      Path.join(workspace, inputs["study"]),
      "--title",
      inputs["title"],
      "--statement",
      inputs["statement"],
      "--gpu",
      inputs["gpu"],
      "--max-cu",
      Float.to_string(inputs["max_cu"]),
      "--improvement-bar",
      Float.to_string(inputs["improvement_bar"]),
      "--level",
      Float.to_string(inputs["level"]),
      "--out-dir",
      dir,
      "--report",
      @measured
    ] ++ track_args ++ recipe_args
  end

  @impl true
  def reads(%{"study" => study, "recipe_dir" => recipe_dir})
      when is_binary(recipe_dir) and recipe_dir != "",
      do: [study, recipe_dir]

  def reads(%{"study" => study}), do: [study]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        data = Jason.decode!(json)

        File.write!(
          Path.join(dir, @report),
          ModelClimbLocal.markdown(job, Map.drop(data, ["colab"]))
        )

        {:ok, data, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_model_climb!(job, actor: %System{})
end

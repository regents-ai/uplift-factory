defmodule UpliftFactory.Factory.TaskGeneration do
  @moduledoc """
  Generates Harbor 0.27.0 tasks from the environment job's intake source:

  - `generator: :csv` (default): deterministic generator for `csv-dedupe/1`
    manifests (`runners/environment_check/generate_csv.py`, no network).
  - `generator: :llm`: generalized Harbor task synthesis for any Skill or
    repository source using the local Ollama model
    (`runners/environment_check/generate_tasks.py`, loopback only).
  - `generator: :colab`: Linux generation stage on an ephemeral Google Colab
    VM (`runners/colab_gpu/generate_env.py`, via `UpliftFactory.Runner.Colab`)
    supporting `skill2env` / `repo2rlenv` workflows normalized into strict
    offline `network_mode = "no-network"` Harbor 1.4 tasks.

  Every generated task set still passes through the offline `task_check` and
  Docker `soundness` trials before any baseline runs.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{SpendJournal, Step, Workspace}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @csv_tool %Tool{
    name: "techtree-csv-tasks",
    version: "1.0.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @llm_tool %Tool{
    name: "techtree-llm-tasks",
    version: "1.0.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(15),
    network: :loopback
  }

  @colab_tool %Tool{
    name: "colab-env-gen",
    version: "1.0.0",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.hours(1),
    network: :loopback
  }

  @report "generation.json"
  @tasks "tasks"

  @impl true
  def tool, do: @csv_tool

  @doc "Selects the generator tool (CSV offline, local Ollama LLM, or Colab Linux) from step inputs."
  @spec tool(map()) :: Tool.t()
  def tool(%{"generator" => gen}) when gen in ["llm", :llm], do: @llm_tool
  def tool(%{"generator" => gen}) when gen in ["colab", :colab], do: @colab_tool
  def tool(_inputs), do: @csv_tool

  @doc "Estimated max Colab spend in cents (`0` for local CSV or Ollama generators)."
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"generator" => gen} = inputs) when gen in ["colab", :colab],
    do: SpendJournal.colab_estimate(inputs["gpu"], @colab_tool.time_limit)

  def estimate(_inputs), do: Decimal.new(0)

  @doc "Minimum Colab allowance in cents (`0` for local generators)."
  @spec minimum(map()) :: Decimal.t()
  def minimum(%{"generator" => gen} = inputs) when gen in ["colab", :colab],
    do: SpendJournal.colab_minimum(inputs["gpu"])

  def minimum(_inputs), do: Decimal.new(0)

  @doc "Actual Colab cost in cents from recorded compute-unit telemetry."
  @spec cost(map(), map()) :: Decimal.t()
  def cost(%{"generator" => gen}, summary) when gen in ["colab", :colab],
    do: SpendJournal.colab_cost(summary)

  def cost(_inputs, _summary), do: Decimal.new(0)

  @doc "Reads the Colab write-ahead spend journal in `dir`."
  @spec recorded(Path.t()) :: map()
  def recorded(dir), do: SpendJournal.colab_recorded(dir)

  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "material" => Workspace.intake(job.id, "source"),
      "wanted" => job.coverage.tasks,
      "statement" => job.coverage.statement,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def args(%{"generator" => gen} = inputs, workspace, _dir) when gen in ["llm", :llm] do
    [
      @llm_tool |> Uv.environment() |> Path.join("generate_tasks.py"),
      "--source",
      Path.join(workspace, inputs["material"]),
      "--statement",
      inputs["statement"],
      "--image",
      inputs["image"],
      "--wanted",
      Integer.to_string(inputs["wanted"]),
      "--model",
      inputs["model"],
      "--ollama",
      inputs["ollama"],
      "--tasks",
      @tasks,
      "--report",
      @report
    ]
  end

  def args(%{"generator" => gen} = inputs, workspace, _dir) when gen in ["colab", :colab] do
    gpu_args = if inputs["gpu"], do: ["--gpu", to_string(inputs["gpu"])], else: []
    method = to_string(inputs["method"] || "auto")

    [
      @colab_tool |> Uv.environment() |> Path.join("generate_env.py"),
      "--source",
      Path.join(workspace, inputs["material"]),
      "--statement",
      inputs["statement"],
      "--image",
      inputs["image"],
      "--wanted",
      Integer.to_string(inputs["wanted"]),
      "--method",
      method
    ] ++
      gpu_args ++
      [
        "--tasks",
        @tasks,
        "--report",
        @report
      ]
  end

  def args(inputs, workspace, _dir) do
    [
      @csv_tool |> Uv.environment() |> Path.join("generate_csv.py"),
      "--source",
      Path.join(workspace, inputs["material"]),
      "--image",
      inputs["image"],
      "--wanted",
      Integer.to_string(inputs["wanted"]),
      "--report",
      @report,
      "--tasks",
      @tasks
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["material"]]

  # The step folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, Jason.decode!(json), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @csv_tool)}
    end
  end

  @impl true
  def finish(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    case Enum.max_by(
           Enum.filter(steps, &(&1.kind == :task_generation)),
           & &1.inserted_at,
           DateTime
         ) do
      %{summary: %{"usable" => true}} = step ->
        Factory.check_generated_tasks!(job, tasks(step), actor: %System{})

      _findings ->
        Factory.refuse_tasks!(job, actor: %System{})
    end
  end

  @doc "The generated tasks' relative folder in the project's workspace."
  @spec tasks(Step.t()) :: Path.t()
  def tasks(step), do: Path.join(Run.folder(step), @tasks)
end

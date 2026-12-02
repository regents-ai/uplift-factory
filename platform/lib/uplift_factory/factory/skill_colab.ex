defmodule UpliftFactory.Factory.SkillColab do
  @moduledoc "Revises a manually started Skills order on fully reserved personal Colab T4 runtimes."
  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{AttemptNotes, CopiedCases, SkillTerms, Workspace}
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @impl true
  def tool,
    do: %Tool{
      name: "personal-colab-skills",
      version: "1",
      command: "python",
      environment: "colab_gpu",
      runner: Colab,
      time_limit: :timer.hours(24),
      network: :loopback
    }

  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    receipt = Enum.find(steps, &(&1.kind == :baseline)).summary["qualification"]
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "tasks" => SkillTerms.folder(job.id, :working),
      "model" => ollama[:model],
      "ollama" => ollama[:address],
      "job_id" => job.id,
      "order_id" => job.external_order_id,
      "cap_cents" => job.runbook.max_gpu_cents,
      "repeats" => job.success.repeats,
      "policy" => Application.get_env(:uplift_factory, :skills_colab_policy, %{}),
      "baseline_solved" => receipt["solved"],
      "baseline_attempts" => receipt["attempts"]
    }
  end

  @impl true
  def reads(inputs), do: [inputs["skill"], inputs["tasks"]]

  def estimate(inputs), do: Decimal.new(inputs["cap_cents"])
  def minimum(_inputs), do: Decimal.new(0)
  def cost(_inputs, summary), do: Decimal.new(summary["accounted_cents"] || 0)

  # All paths below belong to the step and its isolated workspace.
  # sobelow_skip ["Traversal.FileModule"]
  def recorded(dir) do
    with {:ok, bytes} <- File.read(Path.join(dir, "spend.json")),
         {:ok, result} <- Jason.decode(bytes),
         do:
           result
           |> Map.drop(["best", "best_score", "pending"])
           |> interrupted_receipt()
           |> AttemptNotes.attach(dir),
         else: (_ -> %{})
  end

  def interrupted_receipt(%{"accounted_cents" => cents} = summary) when is_integer(cents) do
    if is_binary(summary["stop_reason"]),
      do: summary,
      else: Map.put(summary, "stop_reason", "interrupted")
  end

  def interrupted_receipt(summary), do: summary

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def args(inputs, workspace, dir) do
    spec =
      inputs
      |> AttemptNotes.bind_order()
      |> Map.update!("skill", &Path.join(workspace, &1))
      |> Map.update!("tasks", &Path.join(workspace, &1))

    path = Path.join(dir, ".spec.json")
    File.write!(path, Jason.encode!(spec))
    [Path.join(Uv.environment(tool()), "skills_loop.py"), "--spec", path]
  end

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def report(dir, job, _output) do
    with {:ok, bytes} <- File.read(Path.join(dir, "improvement.json")),
         {:ok, summary} <- Jason.decode(bytes) do
      summary =
        if summary["error"],
          do: summary,
          else: Map.put(summary, "copied", CopiedCases.copied(job, Path.join(dir, "candidate")))

      {:ok, AttemptNotes.attach(summary, dir), "improvement.json"}
    else
      _error -> {:error, "Colab did not finish a readable report."}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_improvement!(job, actor: %System{})
end

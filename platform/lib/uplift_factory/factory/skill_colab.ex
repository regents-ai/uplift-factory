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

    raw_policy = Application.get_env(:uplift_factory, :skills_colab_policy, %{})
    eval_hf_model = job.runbook.eval_hf_model
    target_gpu = resolve_target_gpu(job.runbook.recommended_gpu, eval_hf_model)
    {gpu, policy} = select_certified_policy(raw_policy, target_gpu)
    search_mode = if job.runbook.max_gpu_cents >= 500, do: "deep", else: "standard"

    base = %{
      "skill" => Workspace.intake(job.id, "skill"),
      "tasks" => SkillTerms.folder(job.id, :working),
      "model" => ollama[:model],
      "ollama" => ollama[:address],
      "job_id" => job.id,
      "order_id" => job.external_order_id,
      "cap_cents" => job.runbook.max_gpu_cents,
      "repeats" => job.success.repeats,
      "gpu" => gpu,
      "policy" => policy,
      "search_mode" => search_mode,
      "baseline_solved" => receipt["solved"],
      "baseline_attempts" => receipt["attempts"]
    }

    base
    |> maybe_put_input("preferred_model", job.runbook.preferred_model)
    |> maybe_put_input("eval_hf_model", eval_hf_model)
    |> maybe_put_input("proposer_model", eval_hf_model)
    |> maybe_put_colab_eval_mode(eval_hf_model)
    |> maybe_put_input("collateral_urls", job.runbook.collateral_urls)
    |> maybe_put_input("input_fileverse_url", job.runbook.input_fileverse_url)
  end

  defp maybe_put_colab_eval_mode(map, model) when is_binary(model) and model != "",
    do: Map.put(map, "eval_mode", "colab_local")

  defp maybe_put_colab_eval_mode(map, _), do: map

  defp resolve_target_gpu(rec, _eval_hf_model) when rec in ["T4", "L4", "A100", "H100", "G4"],
    do: rec

  defp resolve_target_gpu(_rec, eval_hf_model) when is_binary(eval_hf_model) do
    lower = String.downcase(eval_hf_model)

    cond do
      String.contains?(lower, ["35b", "32b", "14b"]) -> "A100"
      String.contains?(lower, ["8b", "9b", "7b"]) -> "L4"
      true -> "T4"
    end
  end

  defp resolve_target_gpu(_rec, _eval_hf_model), do: "T4"

  # Supports both legacy single-GPU policy maps (%{"tier" => "T4", ...}) and
  # per-GPU maps (%{"T4" => %{...}, "L4" => %{...}, "A100" => %{...}}).
  # May upgrade a T4 request to L4 if only L4 is certified, but never silently
  # downgrades an L4/A100 model onto a smaller VRAM GPU that would OOM.
  defp select_certified_policy(%{"tier" => _} = single, target_gpu) do
    cert_gpu = Map.get(single, "gpu") || Map.get(single, "tier") || "T4"

    if target_gpu == "T4" and cert_gpu in ["T4", "L4"] do
      {cert_gpu, Map.put(single, "gpu", cert_gpu)}
    else
      {target_gpu, Map.put_new(single, "gpu", cert_gpu)}
    end
  end

  defp select_certified_policy(%{} = by_gpu, target_gpu) when map_size(by_gpu) > 0 do
    candidates =
      case target_gpu do
        "T4" -> ["T4", "L4", "A100"]
        "L4" -> ["L4", "A100"]
        "A100" -> ["A100", "H100"]
        other -> [other]
      end

    case Enum.find(candidates, &is_map(Map.get(by_gpu, &1))) do
      nil ->
        {target_gpu, %{}}

      chosen ->
        {chosen, by_gpu |> Map.fetch!(chosen) |> Map.put("gpu", chosen)}
    end
  end

  defp select_certified_policy(_empty, target_gpu), do: {target_gpu, %{}}

  defp maybe_put_input(map, _key, nil), do: map
  defp maybe_put_input(map, _key, ""), do: map
  defp maybe_put_input(map, _key, []), do: map
  defp maybe_put_input(map, key, val), do: Map.put(map, key, val)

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

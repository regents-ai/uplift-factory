defmodule UpliftFactory.Factory.SkillColab do
  @moduledoc "Revises a manually started Skills order on fully reserved personal Colab T4 runtimes."
  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{AttemptNotes, CopiedCases, SkillTerms, TargetProfile, Workspace}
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
    target_profile = TargetProfile.resolve(job.runbook.preferred_model, eval_hf_model)
    target_gpu = resolve_target_gpu(job.runbook.recommended_gpu, eval_hf_model, target_profile)
    {gpu, policy} = TargetProfile.select_certified_policy(raw_policy, target_gpu)
    search_mode = if job.runbook.max_gpu_cents >= 500, do: "deep", else: "standard"

    {proposer_provider, proposer_model, proposer_key_env} =
      resolve_proposer_config(gpu, job.runbook.preferred_model)

    batch_certify? = TargetProfile.certifying_target_for_job(job, ollama) != nil

    target_eval_contract =
      TargetProfile.contract(
        job.runbook.preferred_model,
        eval_hf_model,
        target_profile,
        ollama[:model],
        batch_certify?
      )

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
      "proposer_model" => proposer_model,
      "target_eval_contract" => target_eval_contract,
      "baseline_solved" => receipt["solved"],
      "baseline_attempts" => receipt["attempts"]
    }

    base
    |> maybe_put_input("proposer_provider", proposer_provider)
    |> maybe_put_input("proposer_key_env", proposer_key_env)
    |> maybe_put_input("preferred_model", job.runbook.preferred_model)
    |> maybe_put_input("target_harness", job.runbook.target_harness)
    |> maybe_put_input("target_effort", job.runbook.target_effort)
    |> maybe_put_input("env_mode", job.runbook.env_mode)
    |> maybe_put_input("proposed_skill", proposed_skill_rel(job))
    |> maybe_put_input("adoption_gate_request", gate_request_rel(job))
    |> maybe_put_input("repo_url", job.runbook.repo_url)
    |> maybe_put_input("case_format", job.runbook.case_format)
    |> maybe_put_input("eval_hf_model", eval_hf_model)
    |> maybe_put_input("eval_hf_revision", target_profile && target_profile["revision"])
    |> maybe_put_input("target_profile", target_profile)
    |> maybe_put_eval_mode(target_profile, eval_hf_model)
    |> maybe_put_input("collateral_urls", job.runbook.collateral_urls)
    |> maybe_put_input("input_fileverse_url", job.runbook.input_fileverse_url)
  end

  @doc "Returns the tested immutable target profile for a supported model ID or HF checkpoint."
  @spec target_profile(String.t() | nil, String.t() | nil) :: map() | nil
  def target_profile(preferred_model, eval_hf_model),
    do: TargetProfile.resolve(preferred_model, eval_hf_model)

  defp resolve_proposer_config(gpu, preferred_model) do
    pref = String.downcase(to_string(preferred_model || ""))
    has_gemini? = env_present?("GEMINI_API_KEY")
    has_anthropic? = env_present?("ANTHROPIC_API_KEY")

    cond do
      String.contains?(pref, "gemini") and has_gemini? ->
        {"gemini", "gemini-4-neon", "GEMINI_API_KEY"}

      has_anthropic? ->
        model =
          Application.get_env(:uplift_factory, :skills_colab_frontier_proposer) ||
            "claude-opus-5-5"

        {"anthropic", model, "ANTHROPIC_API_KEY"}

      has_gemini? ->
        {"gemini", "gemini-4-neon", "GEMINI_API_KEY"}

      true ->
        {nil, fallback_local_proposer(gpu), nil}
    end
  end

  defp env_present?(var) do
    case Elixir.System.get_env(var) do
      val when is_binary(val) -> String.trim(val) != ""
      _ -> false
    end
  end

  defp fallback_local_proposer(gpu) do
    case Application.get_env(:uplift_factory, :skills_colab_proposer_model) do
      m when is_binary(m) and m != "" ->
        String.trim(m)

      _ ->
        if gpu in ["L4", "A100", "H100"],
          do: "Qwen/Qwen3-8B",
          else: "Qwen/Qwen3-4B-Instruct-2507"
    end
  end

  defp maybe_put_eval_mode(map, %{"engine" => "frontier_api"}, _eval_hf_model),
    do: Map.put(map, "eval_mode", "frontier_api")

  defp maybe_put_eval_mode(map, %{"engine" => "transformers"}, _eval_hf_model),
    do: Map.put(map, "eval_mode", "colab_local")

  defp maybe_put_eval_mode(map, _profile, model) when is_binary(model) and model != "",
    do: Map.put(map, "eval_mode", "colab_local")

  defp maybe_put_eval_mode(map, _profile, _model), do: map

  # Use tested target_profile GPU floor first; fail closed for unprofiled HF models
  # instead of guessing via substring heuristics that can OOM a 14B+ checkpoint.
  defp resolve_target_gpu(_rec, _eval_hf_model, %{"required_gpu" => req_gpu})
       when req_gpu in ["T4", "L4", "A100", "H100"],
       do: req_gpu

  defp resolve_target_gpu(_rec, eval_hf_model, nil)
       when is_binary(eval_hf_model) and eval_hf_model != "",
       do: "UNPROFILED"

  defp resolve_target_gpu(rec, _eval_hf_model, _profile)
       when rec in ["T4", "L4", "A100", "H100", "G4"],
       do: rec

  defp resolve_target_gpu(_rec, _eval_hf_model, _profile), do: "T4"

  # sobelow_skip ["Traversal.FileModule"]
  defp proposed_skill_rel(job) do
    rel = Workspace.intake(job.id, "proposed-skill")

    if (job.project && is_binary(job.project.workspace)) and
         File.regular?(Path.join([job.project.workspace, rel, "SKILL.md"])) do
      rel
    else
      nil
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp gate_request_rel(job) do
    rel = Path.join(["jobs", job.id, "intake", "adoption_gate_request.json"])

    if (job.project && is_binary(job.project.workspace)) and
         File.regular?(Path.join(job.project.workspace, rel)) do
      rel
    else
      nil
    end
  end

  defp maybe_put_input(map, _key, nil), do: map
  defp maybe_put_input(map, _key, ""), do: map
  defp maybe_put_input(map, _key, []), do: map
  defp maybe_put_input(map, key, val), do: Map.put(map, key, val)

  @impl true
  def reads(inputs) do
    base = [inputs["skill"], inputs["tasks"]]

    base
    |> maybe_prepend_read(inputs["proposed_skill"])
    |> maybe_prepend_read(inputs["adoption_gate_request"])
  end

  defp maybe_prepend_read(list, val) when is_binary(val) and val != "", do: list ++ [val]
  defp maybe_prepend_read(list, _val), do: list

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
      |> maybe_join_workspace("proposed_skill", workspace)
      |> maybe_join_workspace("adoption_gate_request", workspace)

    path = Path.join(dir, ".spec.json")
    File.write!(path, Jason.encode!(spec))
    [Path.join(Uv.environment(tool()), "skills_loop.py"), "--spec", path]
  end

  defp maybe_join_workspace(map, key, workspace) do
    case Map.get(map, key) do
      rel when is_binary(rel) and rel != "" -> Map.put(map, key, Path.join(workspace, rel))
      _ -> map
    end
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

defmodule UpliftFactory.Factory.GoalCampaign do
  @moduledoc """
  Elixir bridge to the autonomous goal-driven model factory (`runners/model_goal/`).

  Plans hardware-aware base model selection (Qwen3.5-9B, Nemotron-3-Nano-4B/30B-A3B,
  Gemma-3-12B, Qwen3/4-MoE), curates & scrubs corpora with NeMo Curator / DataDesigner
  recipes and strict held-out detector firewalls, materializes Stage 1-4 SFT ->
  On-Policy DPO -> Prime-RL/NeMo-RL GRPO -> ModelOpt scripts, and enforces
  simultaneous multi-gate verification (+50% eval or -50% tokens / beating a target
  reference model like Prose on SlopBench, Pangram, and GPTZero).
  """

  @runners_root Path.expand("../../../../runners", __DIR__)

  @type plan_opts :: [
          goal: String.t(),
          domain: String.t(),
          reference_model: String.t(),
          objective: String.t(),
          hardware: String.t(),
          max_hours: number(),
          max_usd: number(),
          base_model: String.t() | nil,
          publish_hf_repo: String.t() | nil,
          out: Path.t()
        ]

  @doc "Plans a hardware-aware goal blueprint and returns the decoded JSON map."
  # `out` is an internal caller-supplied output path for the CLI runner.
  # sobelow_skip ["Traversal.FileModule"]
  @spec plan(plan_opts()) :: {:ok, map()} | {:error, String.t()}
  def plan(opts) do
    goal = Keyword.fetch!(opts, :goal)
    out = Keyword.fetch!(opts, :out) |> Path.expand()

    args =
      [
        "-m",
        "model_goal.cli",
        "plan",
        "--goal",
        goal,
        "--domain",
        Keyword.get(opts, :domain, "auto"),
        "--reference-model",
        Keyword.get(opts, :reference_model, ""),
        "--objective",
        Keyword.get(opts, :objective, "pareto_10x"),
        "--hardware",
        Keyword.get(opts, :hardware, "G4"),
        "--max-hours",
        to_string(Keyword.get(opts, :max_hours, 24.0)),
        "--max-usd",
        to_string(Keyword.get(opts, :max_usd, 40.0)),
        "--out",
        out
      ] ++
        maybe_arg("--base-model", Keyword.get(opts, :base_model)) ++
        maybe_arg("--publish-hf-repo", Keyword.get(opts, :publish_hf_repo))

    case run_python(args) do
      {:ok, _stdout} ->
        {:ok, out |> File.read!() |> Jason.decode!()}

      {:error, reason} ->
        {:error, reason}
    end
  end

  @doc "Plans, scrubs/decontaminates the corpus, and materializes all Stage 1-4 scripts/configs."
  # `work_dir` is an internal workspace directory for campaign artifacts.
  # sobelow_skip ["Traversal.FileModule"]
  @spec prepare(keyword()) :: {:ok, map()} | {:error, String.t()}
  def prepare(opts) do
    goal = Keyword.fetch!(opts, :goal)
    input = Keyword.fetch!(opts, :input) |> Path.expand()
    work_dir = Keyword.fetch!(opts, :work_dir) |> Path.expand()

    args =
      [
        "-m",
        "model_goal.cli",
        "prepare",
        "--goal",
        goal,
        "--domain",
        Keyword.get(opts, :domain, "auto"),
        "--reference-model",
        Keyword.get(opts, :reference_model, ""),
        "--objective",
        Keyword.get(opts, :objective, "pareto_10x"),
        "--hardware",
        Keyword.get(opts, :hardware, "G4"),
        "--max-hours",
        to_string(Keyword.get(opts, :max_hours, 24.0)),
        "--max-usd",
        to_string(Keyword.get(opts, :max_usd, 40.0)),
        "--input",
        input,
        "--work-dir",
        work_dir
      ] ++
        maybe_arg("--held-out", Keyword.get(opts, :held_out)) ++
        maybe_arg("--base-model", Keyword.get(opts, :base_model)) ++
        maybe_arg("--publish-hf-repo", Keyword.get(opts, :publish_hf_repo))

    case run_python(args) do
      {:ok, _stdout} ->
        state_path = Path.join(work_dir, "campaign_state.json")
        {:ok, state_path |> File.read!() |> Jason.decode!()}

      {:error, reason} ->
        {:error, reason}
    end
  end

  defp maybe_arg(_flag, nil), do: []
  defp maybe_arg(_flag, ""), do: []
  defp maybe_arg(flag, value), do: [flag, to_string(value)]

  # Executes python3 directly without a shell using fixed module args.
  # sobelow_skip ["CI.System"]
  defp run_python(args) do
    python = System.find_executable("python3") || "python3"
    env = [{"PYTHONPATH", @runners_root}]

    case System.cmd(python, args, env: env, stderr_to_stdout: true) do
      {output, 0} -> {:ok, output}
      {output, code} -> {:error, "model_goal exited with status #{code}: #{String.trim(output)}"}
    end
  end
end

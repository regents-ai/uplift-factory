defmodule UpliftFactory.Factory.TargetEval do
  @moduledoc """
  Runs a single isolated batch evaluation of a measuring step (`Baseline`,
  `Selection`, or `FinalTest`) against a non-Ollama `target_profile`:

  - `"colab_transformers"`: allocates ONE ephemeral personal Colab GPU runtime
    (`T4`/`L4`/`A100`), evaluates all `(arm, case, repeat)` entries against the
    exact pinned Hugging Face checkpoint and settings, and confirms `colab stop`.
  - `"frontier_api"`: evaluates directly against the declared frontier provider
    API (`anthropic`, `gemini`, `openai`, `openrouter`, `prime`), forwarding
    ONLY the single allowlisted API key environment variable into the sandbox.

  Inside the workspace, Seatbelt `:reads` is strictly limited to the step's own
  case folder and the arm Skill folders — held-out splits never leak across steps.
  """

  alias UpliftFactory.Factory.{Measurement, Workspace}
  alias UpliftFactory.Runner.{Colab, Tool, Uv}

  @tool %Tool{
    name: "target-eval",
    version: "1",
    command: "python",
    environment: "colab_gpu",
    runner: Colab,
    time_limit: :timer.minutes(35),
    network: :loopback
  }

  @spec_file ".target_eval_spec.json"
  @report_file "batch_results.json"

  @doc "Pinned runner tool metadata for unified target-profile batch evaluation."
  @spec tool() :: Tool.t()
  def tool, do: @tool

  @doc """
  Executes one isolated batch measurement in `dir` for `design` (which must
  contain `"target_eval"`) and returns `{:ok, batch_result}` or `{:error, reason}`.
  """
  # `dir` and `workspace` are derived from validated project/job/step IDs.
  # sobelow_skip ["Traversal.FileModule"]
  @spec run_batch(map(), Path.t(), Path.t(), keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_batch(%{"target_eval" => target_eval} = design, workspace, dir, opts \\ []) do
    [set] = design["sets"]
    spec = build_spec(design, set, target_eval, workspace, opts)
    spec_path = Path.join(dir, @spec_file)
    report_path = Path.join(dir, @report_file)
    File.write!(spec_path, Jason.encode!(spec))

    reads = batch_reads(set["folder"], design["arms"], workspace)
    env_vars = Enum.filter(Map.get(target_eval, "env_vars", []), &(is_binary(&1) and &1 != ""))

    args = [
      Path.join(Uv.environment(@tool), "target_eval.py"),
      "--spec",
      spec_path,
      "--report",
      report_path
    ]

    result = @tool.runner.run(@tool, args, dir, reads: reads, env: env_vars)
    output = Workspace.relative(result.output, workspace)
    File.write!(Path.join(dir, "output.log"), output)

    decode_batch_result(result.exit_status, report_path, output)
  end

  defp build_spec(design, set, target_eval, workspace, opts) do
    %{
      "job_id" => opts[:job_id],
      "step_id" => opts[:step_id],
      "step_kind" => opts[:step_kind] && Atom.to_string(opts[:step_kind]),
      "set_name" => set["name"],
      "cases" => load_cases(Path.join(workspace, set["folder"])),
      "arms" => build_arms(design["arms"], workspace),
      "repeats" => design["repeats"],
      "scorer" => design["scorer"] || "exact",
      "target_profile" => target_eval["target_profile"],
      "gpu" => target_eval["gpu"],
      "policy" => target_eval["policy"]
    }
  end

  # `set_dir` is a validated step case folder inside the project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp load_cases(set_dir) do
    set_dir
    |> File.ls!()
    |> Enum.filter(&(Path.extname(&1) == ".json"))
    |> Enum.sort()
    |> Enum.map(fn file ->
      raw = set_dir |> Path.join(file) |> File.read!() |> Jason.decode!()
      %{"id" => Path.rootname(file), "prompt" => raw["prompt"], "answer" => raw["answer"]}
    end)
  end

  defp build_arms(arms, workspace) do
    Enum.map(arms, fn arm ->
      skill_path = arm["skill"] && Path.join([workspace, arm["skill"], "SKILL.md"])
      %{"name" => arm["name"], "model" => arm["model"], "skill_path" => skill_path}
    end)
  end

  defp batch_reads(set_folder, arms, workspace) do
    [set_folder | Enum.map(arms, & &1["skill"])]
    |> Enum.reject(&is_nil/1)
    |> Enum.uniq()
    |> Enum.map(&Path.join(workspace, &1))
  end

  defp decode_batch_result(:timeout, _report_path, _output),
    do: {:error, "Target evaluation timed out before finishing."}

  # `report_path` is inside the isolated step directory created by `run_batch/4`.
  # sobelow_skip ["Traversal.FileModule"]
  defp decode_batch_result(0, report_path, output) do
    with {:ok, bytes} <- File.read(report_path),
         {:ok, %{"attempts" => attempts, "weights" => weights} = decoded}
         when is_list(attempts) and is_binary(weights) <- Jason.decode(bytes) do
      {:ok, decoded}
    else
      {:error, _} -> {:error, last_output_line(output)}
      _ -> {:error, "Target evaluation returned an unreadable batch report."}
    end
  end

  defp decode_batch_result(_status, _report_path, output),
    do: {:error, last_output_line(output)}

  defp last_output_line(output) do
    output
    |> String.split("\n", trim: true)
    |> List.last()
    |> Kernel.||("Target evaluation failed without a report.")
  end

  @doc """
  Builds `{:ok, plan, finished_attempt_attrs}` from `design` and `batch_result`
  using the exact same `Measurement` case fingerprints and schema that
  `Step.Complete` and `SkillTrace` expect.
  """
  # `workspace` is the project's validated workspace directory.
  # sobelow_skip ["Traversal.FileModule"]
  @spec build_plan_and_attempts(map(), map(), Path.t()) ::
          {:ok, map(), [map()]} | {:error, String.t()}
  def build_plan_and_attempts(design, batch_result, workspace) do
    weights_tag = batch_result["weights"]
    served = Map.new(design["arms"], &{&1["model"], weights_tag})

    with {:ok, plan, planned_attempts} <- Measurement.plan(design, served, workspace) do
      settings = Map.merge(plan["settings"], batch_result["settings"] || %{})

      plan =
        plan
        |> Map.put("settings", settings)
        |> Map.put("target_eval_engine", batch_result["engine"])
        |> Map.put("target_eval_model", batch_result["model"])
        |> Map.put("target_eval_profile", get_in(design, ["target_eval", "target_profile"]))

      assemble_finished_attempts(plan, planned_attempts, batch_result, settings, weights_tag)
    end
  end

  defp assemble_finished_attempts(plan, planned_attempts, batch_result, settings, weights_tag) do
    by_key =
      Map.new(batch_result["attempts"], fn row ->
        {{row["arm"], row["case_set"], row["case_id"], row["repeat"]}, row}
      end)

    case find_missing_attempt(planned_attempts, by_key) do
      nil ->
        now = DateTime.utc_now()

        finished =
          Enum.map(
            planned_attempts,
            &finish_attempt(&1, by_key, settings, batch_result["engine"], weights_tag, now)
          )

        {:ok, plan, finished}

      missing ->
        {:error,
         "Target evaluation missed attempt #{missing.arm}/#{missing.case_set}/#{missing.case_id}##{missing.repeat}"}
    end
  end

  defp find_missing_attempt(planned_attempts, by_key) do
    Enum.find(planned_attempts, fn att ->
      not Map.has_key?(by_key, {att.arm, att.case_set, att.case_id, att.repeat})
    end)
  end

  defp finish_attempt(att, by_key, settings, engine, weights_tag, now) do
    row = Map.fetch!(by_key, {att.arm, att.case_set, att.case_id, att.repeat})

    config =
      att.config
      |> Map.merge(settings)
      |> Map.put("eval_engine", engine)

    att
    |> Map.put(:config, config)
    |> Map.put(:config_sha256, Measurement.digest_map(config))
    |> Map.merge(%{
      outcome: if(row["solved"], do: :passed, else: :failed),
      score: row["reward"] * 1.0,
      answer: row["answer"],
      reply: row["reply"],
      weights: row["weights"] || weights_tag,
      prompt_tokens: row["prompt_tokens"] || 0,
      completion_tokens: row["completion_tokens"] || 0,
      started_at: parse_iso(row["started_at"], now),
      finished_at: parse_iso(row["finished_at"], now)
    })
  end

  defp parse_iso(val, fallback) when is_binary(val) do
    case DateTime.from_iso8601(val) do
      {:ok, dt, _offset} -> dt
      _ -> fallback
    end
  end

  defp parse_iso(_, fallback), do: fallback
end

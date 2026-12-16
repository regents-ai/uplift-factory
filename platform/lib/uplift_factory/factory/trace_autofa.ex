defmodule UpliftFactory.Factory.TraceAutoFA do
  @moduledoc """
  Runs Techtree Automated Failure Analysis (`trace-autofa-v1`), powered by pinned
  `NVIDIA/AutoFA` (Apache-2.0 code; CC-BY-4.0 docs/prompts/taxonomy) and Scale AI's
  Interaction-Centric Agent Failure Taxonomy v1 (`arXiv:2607.28802`, CC-BY-4.0).

  Executes inside `UpliftFactory.Runner.Uv` (`sandbox-exec`, `network: :none` by default)
  against customer-uploaded Harbor, NeMo Gym, `nemo-relay/1`, or Verifiers trace bundles,
  writing COGS-free `report.md`, `ADOPTION.md`, `summary.json`, `taxonomy.json`,
  `cheating_preflight.json`, `efficiency.json`, `rubric_detections.json`,
  `uplift_routing.json`, and AST-audited `detectors/*.py` into the step folder.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "trace-autofa",
    version: "0.1.0",
    command: "python",
    environment: "autofa",
    runner: Uv,
    time_limit: :timer.minutes(20),
    network: :none
  }

  @report "report.md"
  @summary "summary.json"
  @default_pass_bar 0.70

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(job) do
    runbook = job.runbook || %{}

    %{
      "material" => Workspace.intake(job.id, "trace_autofa"),
      "mode" => parse_mode(runbook[:env_mode]),
      "harness" => non_empty(runbook[:case_format], "custom"),
      "preferred_model" => non_empty(runbook[:preferred_model], "gemini-4-neon"),
      "pass_bar" => @default_pass_bar
    }
  end

  @impl true
  def args(inputs, workspace, dir) do
    [
      @tool |> Uv.environment() |> Path.join("run_autofa.py"),
      "diagnose",
      "--input",
      Path.join(workspace, inputs["material"]),
      "--out-dir",
      dir,
      "--mode",
      inputs["mode"] || "classify",
      "--harness",
      inputs["harness"] || "custom",
      "--model",
      inputs["preferred_model"] || "gemini-4-neon",
      "--pass-bar",
      Float.to_string((inputs["pass_bar"] || @default_pass_bar) / 1)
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
  def finish(job), do: Factory.finish_trace_autofa!(job, actor: %SystemActor{})

  @doc "Runs an offline `screen` diagnosis directly on a local trace directory/JSONL file."
  @spec screen_traces(keyword()) :: {:ok, map()} | {:error, String.t()}
  def screen_traces(opts) do
    input = opts |> Keyword.fetch!(:input) |> Path.expand()
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    harness = Keyword.get(opts, :harness, "custom")
    model = Keyword.get(opts, :model, "gemini-4-neon")
    scrub_args = if Keyword.get(opts, :scrub_secrets, false), do: ["--scrub-secrets"], else: []

    script = Path.join(Uv.environment(@tool), "run_autofa.py")

    args =
      [
        script,
        "diagnose",
        "--input",
        input,
        "--out-dir",
        out,
        "--mode",
        "screen",
        "--harness",
        harness,
        "--model",
        model
      ] ++ scrub_args

    run_python_json(args)
  end

  # sobelow_skip ["CI.System"]
  defp run_python_json(args) do
    python = System.find_executable("python3") || "python3"

    case System.cmd(python, args, stderr_to_stdout: true) do
      {output, 0} ->
        case Jason.decode(output) do
          {:ok, decoded} -> {:ok, decoded}
          {:error, _} -> {:error, "trace_autofa emitted unreadable JSON: #{String.trim(output)}"}
        end

      {output, code} ->
        {:error, "trace_autofa exited with status #{code}: #{String.trim(output)}"}
    end
  end

  defp parse_mode("trace_autofa:" <> mode)
       when mode in ["screen", "classify", "discover", "verify-detectors"],
       do: mode

  defp parse_mode(_), do: "classify"

  defp non_empty(val, _fallback) when is_binary(val) and val != "", do: val
  defp non_empty(_, fallback), do: fallback
end

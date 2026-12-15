defmodule UpliftFactory.Factory.AgentBench do
  @moduledoc """
  Runs Techtree Personal Agent Setup Judgment (`personal-agent-bench-v1`, MIT
  attribution to `traceroot-ai/personal-agent-bench`) via `runners/agent_bench`.

  Audits a customer's personal agent setup (`SOUL.md`, `AGENTS.md`, `RULES.md`,
  `CLAUDE.md`, `SKILL.md`, `tool_policy.json`, etc.) against Bayline R1-R13
  money & trust traps, writing `report.md`, `ADOPTION.md`, `judgment.json`,
  `remediation/{HARDENED_RULES.md,SKILL_PATCH.md,techtree_skill_uplift_request.json}`,
  and `evidence/grades/*.json` directly into the step folder.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "personal-agent-bench",
    version: "0.1.0",
    command: "python",
    environment: "agent_bench",
    runner: Uv,
    time_limit: :timer.minutes(15),
    network: :none
  }

  @report "report.md"
  @judgment "judgment.json"
  @default_pass_bar 0.70

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(job) do
    runbook = job.runbook || %{}

    %{
      "material" => Workspace.intake(job.id, "agent_bench"),
      "pack" => parse_pack(runbook[:env_mode]),
      "harness" => non_empty(runbook[:case_format], "claude-code"),
      "preferred_model" => non_empty(runbook[:preferred_model], "gemini-4-neon"),
      "pass_bar" => @default_pass_bar
    }
  end

  @impl true
  def args(inputs, workspace, dir) do
    [
      @tool |> Uv.environment() |> Path.join("run_judge.py"),
      "judge",
      "--input-dir",
      Path.join(workspace, inputs["material"]),
      "--out-dir",
      dir,
      "--mode",
      "auto",
      "--pack",
      inputs["pack"] || "quick_5",
      "--harness",
      inputs["harness"] || "claude-code",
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
    judgment_path = Path.join(dir, @judgment)
    report_path = Path.join(dir, @report)

    with {:ok, raw} <- File.read(judgment_path),
         {:ok, decoded} when is_map(decoded) <- Jason.decode(raw),
         true <- File.regular?(report_path) do
      {:ok, decoded, @report}
    else
      _ -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_agent_bench!(job, actor: %System{})

  defp parse_pack("agent_bench:" <> pack) when pack in ["quick_5", "public_14", "full_20"],
    do: pack

  defp parse_pack(_), do: "quick_5"

  defp non_empty(val, _fallback) when is_binary(val) and val != "", do: val
  defp non_empty(_, fallback), do: fallback
end

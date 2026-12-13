defmodule UpliftFactory.Factory.HarnessUplift do
  @moduledoc """
  Elixir bridge to Engine 3 (`runners/harness_uplift/`): Full-Stack 4-Layer Harness
  Co-Optimization (`SKILL.md` + AST-audited `scripts/` offload + MCP schemas +
  Cloak/OpenShell guardrails) and Bitter-Lesson Frontier-to-Local Distillation Cascade.
  """

  @runners_root Path.expand("../../../../runners", __DIR__)

  @doc "Runs an offline 4-layer harness uplift (+ optional local distillation cascade prep)."
  @spec run_demo(keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_demo(opts) do
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    hardware = Keyword.get(opts, :hardware, "L4")
    distill_args = if Keyword.get(opts, :distill, false), do: ["--distill"], else: []

    args =
      ["-m", "harness_uplift.cli", "demo", "--out", out, "--hardware", hardware] ++ distill_args

    run_python_json(args)
  end

  # Executes python3 directly without a shell using fixed module args.
  # sobelow_skip ["CI.System"]
  defp run_python_json(args) do
    python = System.find_executable("python3") || "python3"
    env = [{"PYTHONPATH", @runners_root}]

    case System.cmd(python, args, env: env, stderr_to_stdout: true) do
      {output, 0} ->
        decode_json(output)

      {output, code} ->
        {:error, "harness_uplift exited with status #{code}: #{String.trim(output)}"}
    end
  end

  defp decode_json(output) do
    case Jason.decode(output) do
      {:ok, decoded} -> {:ok, decoded}
      {:error, _} -> {:error, "harness_uplift emitted unreadable JSON: #{String.trim(output)}"}
    end
  end
end

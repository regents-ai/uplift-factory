defmodule UpliftFactory.Factory.MicroRsi do
  @moduledoc """
  Elixir bridge to Engine 4A (`runners/micro_rsi/`): Continuous Micro-RSI Autopilot
  chaining Privacy Trace Refinery -> 4-Layer Harness Uplift -> Red-Team & Epistemic
  SplitFirewall -> Signed PR/Adoption Proposal Package (never silent auto-deploy).
  """

  @runners_root Path.expand("../../../../runners", __DIR__)

  @doc "Runs one bounded offline Continuous Micro-RSI Autopilot cycle into `:out`."
  @spec run_demo(keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_demo(opts) do
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    deployment_id = Keyword.get(opts, :deployment_id, "acme_billing_agent")
    domain = Keyword.get(opts, :domain, "billing_ops")

    args = [
      "-m",
      "micro_rsi.cli",
      "demo",
      "--deployment-id",
      deployment_id,
      "--domain",
      domain,
      "--out",
      out
    ]

    run_python_json(args)
  end

  # Executes python3 directly without a shell using fixed module args.
  # sobelow_skip ["CI.System"]
  defp run_python_json(args) do
    python = System.find_executable("python3") || "python3"
    env = [{"PYTHONPATH", @runners_root}]

    case System.cmd(python, args, env: env, stderr_to_stdout: true) do
      {output, 0} -> decode_json(output)
      {output, code} -> {:error, "micro_rsi exited with status #{code}: #{String.trim(output)}"}
    end
  end

  defp decode_json(output) do
    case Jason.decode(output) do
      {:ok, decoded} -> {:ok, decoded}
      {:error, _} -> {:error, "micro_rsi emitted unreadable JSON: #{String.trim(output)}"}
    end
  end
end

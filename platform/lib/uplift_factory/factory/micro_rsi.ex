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

  @doc "Runs one bounded Micro-RSI cycle directly from a Regents Cloak / `nemo-relay/1` JSONL log."
  @spec run_cloak(keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_cloak(opts) do
    jsonl = opts |> Keyword.fetch!(:jsonl) |> Path.expand()
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    deployment_id = Keyword.get(opts, :deployment_id, "cloak_prod_agent")
    domain = Keyword.get(opts, :domain, "cloak_agent_ops")
    cycle_index = opts |> Keyword.get(:cycle_index, 1) |> to_string()
    min_cluster_size = opts |> Keyword.get(:min_cluster_size, 1) |> to_string()
    org_terms = Keyword.get(opts, :org_terms, [])
    blocked_tools = Keyword.get(opts, :blocked_tools, [])

    org_args = Enum.flat_map(org_terms, &["--org-term", to_string(&1)])
    tool_args = Enum.flat_map(blocked_tools, &["--blocked-tool", to_string(&1)])

    args =
      [
        "-m",
        "micro_rsi.cli",
        "run-cloak",
        "--jsonl",
        jsonl,
        "--deployment-id",
        deployment_id,
        "--domain",
        domain,
        "--cycle-index",
        cycle_index,
        "--min-cluster-size",
        min_cluster_size,
        "--out",
        out
      ] ++ org_args ++ tool_args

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

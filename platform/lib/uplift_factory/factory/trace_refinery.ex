defmodule UpliftFactory.Factory.TraceRefinery do
  @moduledoc """
  Elixir bridge to Engine 2 (`runners/refinery/`): Privacy-Preserving Production
  Trace-to-Task Refinery with Isomorphic Structural Anonymization and dual-mode
  export (`private_diffusion` vs. `lab_license_pack`).
  """

  @runners_root Path.expand("../../../../runners", __DIR__)

  @doc "Refines a JSONL trace file into a privacy-audited, red-team-verified bundle."
  @spec refine(keyword()) :: {:ok, map()} | {:error, String.t()}
  def refine(opts) do
    traces = opts |> Keyword.fetch!(:traces) |> Path.expand()
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    mode = Keyword.get(opts, :mode, "private_diffusion")
    org_terms = Keyword.get(opts, :org_terms, [])

    org_args = Enum.flat_map(org_terms, &["--org-term", to_string(&1)])

    args =
      ["-m", "refinery.cli", "refine", "--traces", traces, "--mode", mode, "--out", out] ++
        org_args

    run_python_json(args)
  end

  @doc "Ingests a Regents Cloak / `nemo-relay/1` JSONL transcript through Cloak-Shield and refines it."
  @spec refine_cloak(keyword()) :: {:ok, map()} | {:error, String.t()}
  def refine_cloak(opts) do
    jsonl = opts |> Keyword.fetch!(:jsonl) |> Path.expand()
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    mode = Keyword.get(opts, :mode, "private_diffusion")
    org_terms = Keyword.get(opts, :org_terms, [])
    blocked_tools = Keyword.get(opts, :blocked_tools, [])

    org_args = Enum.flat_map(org_terms, &["--org-term", to_string(&1)])
    tool_args = Enum.flat_map(blocked_tools, &["--blocked-tool", to_string(&1)])

    args =
      ["-m", "refinery.cli", "refine-cloak", "--jsonl", jsonl, "--mode", mode, "--out", out] ++
        org_args ++ tool_args

    run_python_json(args)
  end

  @doc "Runs the offline sample refinery pipeline into `:out`."
  @spec run_demo(keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_demo(opts) do
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    mode = Keyword.get(opts, :mode, "lab_license_pack")
    run_python_json(["-m", "refinery.cli", "demo", "--mode", mode, "--out", out])
  end

  # Executes python3 directly without a shell using fixed module args.
  # sobelow_skip ["CI.System"]
  defp run_python_json(args) do
    python = System.find_executable("python3") || "python3"
    env = [{"PYTHONPATH", @runners_root}]

    case System.cmd(python, args, env: env, stderr_to_stdout: true) do
      {output, 0} -> decode_json(output)
      {output, code} -> {:error, "refinery exited with status #{code}: #{String.trim(output)}"}
    end
  end

  defp decode_json(output) do
    case Jason.decode(output) do
      {:ok, decoded} -> {:ok, decoded}
      {:error, _} -> {:error, "refinery emitted unreadable JSON: #{String.trim(output)}"}
    end
  end
end

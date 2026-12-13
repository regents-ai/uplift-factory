defmodule UpliftFactory.Factory.FrontierSelfPlay do
  @moduledoc """
  Elixir bridge to Engine 1 (`runners/self_play/`): Frontier ZPD Self-Play Curriculum,
  4-Stage Adversarial Verifier Red-Teaming, and Techtree Exchange Pack export.
  """

  @runners_root Path.expand("../../../../runners", __DIR__)

  @doc "Runs an offline Frontier ZPD Self-Play ratchet + Exchange Pack export into `:out`."
  @spec run_demo(keyword()) :: {:ok, map()} | {:error, String.t()}
  def run_demo(opts) do
    out = opts |> Keyword.fetch!(:out) |> Path.expand()
    slug = Keyword.get(opts, :slug, "frontier_zpd_demo")
    domain = Keyword.get(opts, :domain, "data_reconciliation")
    generations = opts |> Keyword.get(:generations, 2) |> to_string()

    args = [
      "-m",
      "self_play.cli",
      "demo",
      "--slug",
      slug,
      "--domain",
      domain,
      "--generations",
      generations,
      "--out",
      out
    ]

    run_python_json(args)
  end

  @doc "Runs the 4-stage adversarial red-team fortress on a serialized TaskCandidate JSON file."
  @spec red_team_task(Path.t(), Path.t()) :: {:ok, map()} | {:error, String.t()}
  def red_team_task(task_json_path, report_out_path) do
    args = [
      "-m",
      "self_play.cli",
      "red-team",
      "--task-json",
      Path.expand(task_json_path),
      "--out",
      Path.expand(report_out_path)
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
      {output, code} -> {:error, "self_play exited with status #{code}: #{String.trim(output)}"}
    end
  end

  defp decode_json(output) do
    case Jason.decode(output) do
      {:ok, decoded} -> {:ok, decoded}
      {:error, _} -> {:error, "self_play emitted unreadable JSON: #{String.trim(output)}"}
    end
  end
end

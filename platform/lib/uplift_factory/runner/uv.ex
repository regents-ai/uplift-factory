defmodule UpliftFactory.Runner.Uv do
  @moduledoc """
  Runs a Python tool with `uv` from its pinned environment, `runners/<environment>/`:
  a pyproject.toml and the uv.lock that pins every wheel by address and sha256.
  `uv run --frozen --offline` never resolves or downloads anything, so a wheel
  missing from this machine's uv cache fails the run; `uv sync --frozen` in that
  folder fetches them once.

  The process starts through MuonTrap, so it is stopped when it runs past the
  tool's time limit or when the Elixir process that started it exits, as a
  cancelled or timed-out background job does. Its environment is bare: `PATH`
  is `/usr/bin:/bin`, `HOME` is this user's home (where uv keeps its cache and
  Python), and only the settings named in `allowed_env` are passed on from the
  server's own environment.
  """

  @behaviour UpliftFactory.Runner

  @path "/usr/bin:/bin"

  @impl true
  def run(tool, args, dir, allowed_env) do
    {output, exit_status} =
      MuonTrap.cmd(
        uv(),
        [
          "run",
          "--frozen",
          "--offline",
          "--no-config",
          "--project",
          environment(tool),
          "--",
          tool.command | args
        ],
        cd: dir,
        env: env(allowed_env),
        stderr_to_stdout: true,
        timeout: tool.time_limit
      )

    %{exit_status: exit_status, output: output, files: files(dir)}
  end

  defp uv, do: System.find_executable("uv") || raise("uv is not on this machine's PATH")

  defp environment(tool),
    do: :uplift_factory |> Application.fetch_env!(:factory_runners) |> Path.join(tool.environment)

  # Every setting of the server's own environment is removed unless the step names it.
  defp env(allowed_env) do
    parent = System.get_env()

    kept =
      parent
      |> Map.take(allowed_env)
      |> Map.merge(%{"PATH" => @path, "HOME" => System.user_home!()})

    removed = for {name, _value} <- parent, not Map.has_key?(kept, name), do: {name, nil}
    removed ++ Map.to_list(kept)
  end

  defp files(dir) do
    dir
    |> Path.join("**")
    |> Path.wildcard(match_dot: true)
    |> Enum.filter(&File.regular?/1)
    |> Enum.map(&Path.relative_to(&1, dir))
    |> Enum.sort()
  end
end

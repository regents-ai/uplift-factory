defmodule UpliftFactory.Runner.Uv do
  @moduledoc """
  Runs a Python tool with `uv` from its pinned environment, `runners/<environment>/`:
  a pyproject.toml and the uv.lock that pins every wheel by address and sha256.
  `uv run --frozen --offline` never resolves or downloads anything, so a wheel
  missing from this machine's uv cache fails the run; `uv sync --frozen` in that
  folder fetches them once.

  The process starts through MuonTrap, so it is stopped when it runs past the
  tool's time limit or when the Elixir process that started it exits, as a
  cancelled or timed-out background job does: first asked to stop (SIGTERM,
  which uv passes on to the tool), then, if it has not within 30 seconds,
  killed. A tool that starts containers removes them in that time.
  Its environment is bare: `PATH` is `/usr/bin:/bin`, `HOME` is this user's home
  (where uv keeps its cache and Python), and only the settings named in `:env`
  are passed on from the server's own environment.

  It runs inside macOS's sandbox (`sandbox-exec`), which refuses every network
  connection the tool's `network` does not allow: with `:none`, all of them;
  with `:loopback`, all but those to and from this machine's own addresses;
  with `:containers`, those and Docker's own socket (`:factory_docker`), and
  no other socket. A `:containers` tool reaches that Docker Engine alone
  (`DOCKER_HOST`), with Docker's command first on its `PATH`. A refused
  connection never leaves the machine, and an outside name does not even
  resolve. A run given `:ports` may also reach those remote TCP ports, on any
  address (the sandbox cannot name a remote host), and resolve names, as an
  improving step reaches its improver (`UpliftFactory.Factory.Improver`).

  The same sandbox keeps the tool to its own files inside the workspaces
  (`UpliftFactory.Factory.Workspace.root/0`): it reads and writes its working
  folder, reads the paths named in `:reads`, and reads nothing else there,
  another project's, another job's or a part of its own job its step may not
  see. Of the folders above its working folder it may list the names, as a
  tool that opens each folder of its path in turn needs, and open nothing in
  them. Outside the workspaces it reads what its user may: its pinned
  environment, uv's cache, the system's own files.
  """

  @behaviour UpliftFactory.Runner

  alias UpliftFactory.Factory.Workspace

  @path "/usr/bin:/bin"

  @deny_all "(version 1)(allow default)(deny network*)"
  @loopback """
  (allow network-bind network-inbound (local ip "localhost:*"))\
  (allow network-outbound (remote ip "localhost:*"))\
  """

  # The system's name resolver, which a tool that reaches a remote port asks.
  @resolver "/private/var/run/mDNSResponder"

  @stop_within 30_000

  @impl true
  def run(tool, args, dir, options) do
    {output, exit_status} =
      MuonTrap.cmd(
        executable("sandbox-exec"),
        [
          "-p",
          sandbox(tool.network) <>
            ports(Keyword.get(options, :ports, [])) <>
            files(dir, Keyword.get(options, :reads, [])),
          executable("uv"),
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
        env: env(Keyword.get(options, :env, []), tool.network),
        stderr_to_stdout: true,
        timeout: tool.time_limit,
        delay_to_sigkill: @stop_within
      )

    %{exit_status: exit_status, output: output, files: Workspace.files(dir)}
  end

  @doc "How long a tool asked to stop has before it is killed, in milliseconds."
  @spec stop_within() :: pos_integer()
  def stop_within, do: @stop_within

  @doc "The folder that pins `tool`'s environment."
  @spec environment(UpliftFactory.Runner.Tool.t()) :: Path.t()
  def environment(tool),
    do: :uplift_factory |> Application.fetch_env!(:factory_runners) |> Path.join(tool.environment)

  defp sandbox(:none), do: @deny_all
  defp sandbox(:loopback), do: @deny_all <> @loopback

  defp sandbox(:containers),
    do:
      @deny_all <>
        @loopback <>
        ~s|(allow network-outbound (remote unix-socket (path-literal "#{socket()}")))|

  defp socket,
    do: :uplift_factory |> Application.fetch_env!(:factory_docker) |> Keyword.fetch!(:socket)

  # A remote port on any address, with names resolved: the sandbox names a
  # remote host only as `*` or `localhost`.
  defp ports([]), do: ""

  defp ports(ports),
    do:
      Enum.map_join(ports, &~s|(allow network-outbound (remote tcp "*:#{&1}"))|) <>
        ~s|(allow network-outbound (remote unix-socket (path-literal "#{@resolver}")))|

  # The later rule wins: nothing in the workspaces; then each folder above the
  # working folder, itself alone, as a tool that opens each folder of its path in
  # turn to write safely needs (SkillEvaluator does), which shows the names in it
  # and nothing inside them; then the working folder; then each read.
  defp files(dir, reads) do
    "(deny file-read-data file-write* (subpath #{quoted(Workspace.root())}))" <>
      Enum.map_join(above(dir), &"(allow file-read-data (literal #{quoted(&1)}))") <>
      "(allow file-read-data file-write* (subpath #{quoted(dir)}))" <>
      Enum.map_join(reads, &"(allow file-read-data (subpath #{quoted(&1)}))")
  end

  defp above(dir),
    do: dir |> Path.dirname() |> Stream.iterate(&Path.dirname/1) |> Enum.take_while(&(&1 != "/"))

  defp quoted(path), do: ~s("#{String.replace(path, ["\\", "\""], &("\\" <> &1))}")

  defp executable(name),
    do: System.find_executable(name) || raise("#{name} is not on this machine's PATH")

  # Every setting of the server's own environment is removed unless the step names it.
  defp env(allowed_env, network) do
    parent = System.get_env()

    kept =
      parent
      |> Map.take(allowed_env)
      |> Map.merge(%{"PATH" => @path, "HOME" => System.user_home!()})
      |> Map.merge(docker(network))

    removed = for {name, _value} <- parent, not Map.has_key?(kept, name), do: {name, nil}
    removed ++ Map.to_list(kept)
  end

  defp docker(:containers),
    do: %{
      "PATH" => Path.dirname(executable("docker")) <> ":" <> @path,
      "DOCKER_HOST" => "unix://" <> socket()
    }

  defp docker(_network), do: %{}
end

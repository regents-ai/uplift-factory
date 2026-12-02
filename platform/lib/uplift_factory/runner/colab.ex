defmodule UpliftFactory.Runner.Colab do
  @moduledoc """
  Runs a factory tool that dispatches work to an ephemeral Google Colab NVIDIA
  GPU runtime through the local `colab` CLI (`runners/colab_gpu/`).

  It keeps the same workspace isolation, bare environment and MuonTrap lifecycle
  as `UpliftFactory.Runner.Uv`:

  - Inside the workspaces it reads and writes its step folder alone and reads
    only the paths named in `:reads`, so held-out cases never reach training.
  - Its environment is bare: `PATH` holds only the folders of `colab`, `uv` and
    `/usr/bin:/bin`, `HOME` lets `colab` read its local OAuth session and `uv`
    read its cache, and only variables explicitly named in `:env` pass through.
  - Its macOS sandbox allows outbound HTTPS (`443`) with name resolution for the
    Colab API and loopback addresses for local Ollama verification, denying all
    other outbound ports unless named in `:ports`.
  - Stopping the Elixir process (timeout or job cancellation) sends SIGTERM with
    a 30-second grace window so the runner's `finally` / signal handler runs
    `colab stop` before SIGKILL, preventing orphaned GPU runtimes.
  """

  @behaviour UpliftFactory.Runner

  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.Uv

  @path "/usr/bin:/bin"
  @deny_all "(version 1)(allow default)(deny network*)"
  @loopback """
  (allow network-bind network-inbound (local ip "localhost:*"))\
  (allow network-outbound (remote ip "localhost:*"))\
  """
  @resolver "/private/var/run/mDNSResponder"
  @stop_within 30_000

  @impl true
  def run(tool, args, dir, options) do
    colab_bin = executable("colab")
    uv_bin = executable("uv")

    {output, exit_status} =
      MuonTrap.cmd(
        executable("sandbox-exec"),
        [
          "-p",
          sandbox(Keyword.get(options, :ports, [])) <>
            docker_socket_access(tool.network) <>
            files(dir, Keyword.get(options, :reads, [])),
          uv_bin,
          "run",
          "--frozen",
          "--offline",
          "--no-config",
          "--project",
          Uv.environment(tool),
          "--",
          tool.command | args
        ],
        cd: dir,
        env: env(Keyword.get(options, :env, []), colab_bin, uv_bin, tool.network),
        stderr_to_stdout: true,
        timeout: tool.time_limit,
        delay_to_sigkill: @stop_within
      )

    %{exit_status: exit_status, output: output, files: Workspace.files(dir)}
  end

  defp sandbox(extra_ports) do
    ports = Enum.uniq([443 | extra_ports])

    @deny_all <>
      @loopback <>
      Enum.map_join(ports, &~s|(allow network-outbound (remote tcp "*:#{&1}"))|) <>
      ~s|(allow network-outbound (remote unix-socket (path-literal "#{@resolver}")))|
  end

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

  defp docker_socket_access(:containers),
    do: ~s|(allow network-outbound (remote unix-socket (path-literal #{quoted(socket())})))|

  defp docker_socket_access(_network), do: ""

  defp socket,
    do: Application.fetch_env!(:uplift_factory, :factory_docker) |> Keyword.fetch!(:socket)

  defp env(allowed_env, colab_bin, uv_bin, network) do
    parent = System.get_env()

    path =
      [Path.dirname(colab_bin), Path.dirname(uv_bin), @path]
      |> Enum.uniq()
      |> Enum.join(":")

    kept =
      parent
      |> Map.take(allowed_env)
      |> Map.merge(%{"PATH" => path, "HOME" => System.user_home!()})

    kept =
      if network == :containers,
        do:
          Map.merge(kept, %{
            "PATH" => Path.dirname(executable("docker")) <> ":" <> path,
            "DOCKER_HOST" => "unix://" <> socket()
          }),
        else: kept

    removed = for {name, _value} <- parent, not Map.has_key?(kept, name), do: {name, nil}
    removed ++ Map.to_list(kept)
  end
end

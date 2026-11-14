defmodule UpliftFactory.Runner.UvTest do
  # Invariant: a tool runs as an operating-system process that
  # - is stopped when it runs past its time limit;
  # - is stopped when the Elixir process that started it exits, as a cancelled
  #   or timed-out background job's does;
  # - sees PATH, HOME and the settings its step names, and nothing else of the
  #   server's own environment;
  # - reaches only the network its tool names: nothing; this machine's own
  #   addresses; or those and Docker's own socket, through Docker's command
  #   pointed at that one Engine. Never an outside address or another socket,
  #   but on the ports its step names, on any address.
  # - inside the workspaces, reads and writes its own folder, reads the paths
  #   named for it, lists the folders above its own, and can neither read, list
  #   nor write anything else there.
  use ExUnit.Case, async: false

  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @runners Path.expand("../../support/runners", __DIR__)
  @probe Path.join(@runners, "probe/probe.py")
  @tool %Tool{
    name: "probe",
    version: "0.1.0",
    command: "python",
    environment: "probe",
    runner: Uv,
    time_limit: :timer.seconds(30),
    network: :none
  }

  setup do
    runners = Application.fetch_env!(:uplift_factory, :factory_runners)
    Application.put_env(:uplift_factory, :factory_runners, @runners)

    dir =
      Path.join(System.tmp_dir!(), "uplift-factory-runner-#{System.unique_integer([:positive])}")

    File.mkdir_p!(dir)

    on_exit(fn ->
      Application.put_env(:uplift_factory, :factory_runners, runners)
      File.rm_rf!(dir)
    end)

    %{dir: dir, pid_file: Path.join(dir, "probe.pid")}
  end

  test "a tool that runs past its time limit is stopped", %{dir: dir, pid_file: pid_file} do
    tool = %{@tool | time_limit: :timer.seconds(3)}

    assert %{exit_status: :timeout} = Uv.run(tool, [@probe, "sleep", pid_file], dir, [])
    assert stopped?(File.read!(pid_file))
  end

  test "a tool stops when the process that started it exits", %{dir: dir, pid_file: pid_file} do
    job = Task.async(fn -> Uv.run(@tool, [@probe, "sleep", pid_file], dir, []) end)
    os_pid = written(pid_file)

    Task.shutdown(job, :brutal_kill)
    assert stopped?(os_pid)
  end

  test "a tool sees only PATH, HOME and the settings its step names", %{dir: dir} do
    System.put_env(%{
      "UPLIFT_FACTORY_TEST_KEY" => "not-for-tools",
      "UPLIFT_FACTORY_TEST_NAMED" => "named"
    })

    on_exit(fn ->
      Enum.each(~w(UPLIFT_FACTORY_TEST_KEY UPLIFT_FACTORY_TEST_NAMED), &System.delete_env/1)
    end)

    assert %{exit_status: 0, files: ["env.json"]} =
             Uv.run(@tool, [@probe, "env"], dir, env: ["UPLIFT_FACTORY_TEST_NAMED"])

    env = dir |> Path.join("env.json") |> File.read!() |> Jason.decode!()
    assert env["UPLIFT_FACTORY_TEST_NAMED"] == "named"
    assert env["HOME"] == System.user_home!()
    # uv puts the environment's own bin folder first.
    assert String.ends_with?(env["PATH"], ":/usr/bin:/bin")
    refute Map.has_key?(env, "UPLIFT_FACTORY_TEST_KEY")
    refute Map.has_key?(env, "MIX_ENV")
  end

  test "a tool that runs containers reaches Docker's own Engine, by its command", %{dir: dir} do
    socket = Application.fetch_env!(:uplift_factory, :factory_docker)[:socket]

    assert %{exit_status: 0} = Uv.run(%{@tool | network: :containers}, [@probe, "env"], dir, [])
    env = dir |> Path.join("env.json") |> File.read!() |> Jason.decode!()
    assert env["DOCKER_HOST"] == "unix://" <> socket
    assert String.ends_with?(env["PATH"], Path.dirname(System.find_executable("docker")) <> ":/usr/bin:/bin")

    assert %{exit_status: 0} = Uv.run(@tool, [@probe, "env"], dir, [])
    refute dir |> Path.join("env.json") |> File.read!() |> Jason.decode!() |> Map.has_key?("DOCKER_HOST")
  end

  test "a tool reaches only the network its step names", %{dir: dir} do
    {:ok, listener} = :gen_tcp.listen(0, ip: {127, 0, 0, 1}, active: false)
    on_exit(fn -> :gen_tcp.close(listener) end)
    {:ok, port} = :inet.port(listener)

    # Another socket on this machine, which no tool may reach.
    other = Path.join(dir, "other.sock")
    {:ok, unix} = :gen_tcp.listen(0, ifaddr: {:local, other}, active: false)
    on_exit(fn -> :gen_tcp.close(unix) end)
    docker = Application.fetch_env!(:uplift_factory, :factory_docker)[:socket]

    reached =
      for network <- [:none, :loopback, :containers], into: %{} do
        assert %{exit_status: 0} =
                 Uv.run(%{@tool | network: network}, [@probe, "net", "#{port}", docker, other], dir, [])

        {network, dir |> Path.join("net.json") |> File.read!() |> Jason.decode!()}
      end

    blocked = %{"local" => "blocked", "outside" => "blocked", "docker" => "blocked", "socket" => "blocked"}

    assert reached == %{
             none: blocked,
             loopback: %{blocked | "local" => "reached"},
             containers: %{blocked | "local" => "reached", "docker" => "reached"}
           }
  end

  test "a tool given a port reaches it on any address, and nothing else beyond its network", %{dir: dir} do
    {:ok, listener} = :gen_tcp.listen(0, ip: {127, 0, 0, 1}, active: false)
    on_exit(fn -> :gen_tcp.close(listener) end)
    {:ok, port} = :inet.port(listener)
    other = Path.join(dir, "other.sock")
    {:ok, unix} = :gen_tcp.listen(0, ifaddr: {:local, other}, active: false)
    on_exit(fn -> :gen_tcp.close(unix) end)
    docker = Application.fetch_env!(:uplift_factory, :factory_docker)[:socket]

    # The probe tries the outside address on port 9: allowed, it is not blocked,
    # only never answered. This machine's other port stays blocked.
    assert %{exit_status: 0} = Uv.run(@tool, [@probe, "net", "#{port}", docker, other], dir, ports: [9])

    assert dir |> Path.join("net.json") |> File.read!() |> Jason.decode!() == %{
             "local" => "blocked",
             "outside" => "unreachable",
             "docker" => "blocked",
             "socket" => "blocked"
           }
  end

  test "inside the workspaces, a tool reads and writes its own folder, reads what is named for it, and nothing else",
       %{dir: outside} do
    workspace = Path.join(Workspace.root(), "uv-test-#{System.unique_integer([:positive])}")
    on_exit(fn -> File.rm_rf!(workspace) end)

    [own, named, other] = for name <- ~w(own named other), do: Path.join(workspace, name)
    for folder <- [own, named, other], do: File.mkdir_p!(folder)
    for folder <- [named, other, outside], do: File.write!(Path.join(folder, "case.json"), "{}")
    [named_case, other_case, outside_case] = for folder <- [named, other, outside], do: Path.join(folder, "case.json")

    assert %{exit_status: 0} =
             Uv.run(
               @tool,
               [@probe, "files", own, workspace, named, named_case, other, other_case, outside_case],
               own,
               reads: [named]
             )

    assert own |> Path.join("files.json") |> File.read!() |> Jason.decode!() == %{
             own => %{"read" => "read", "write" => "written"},
             # A folder above its own: the names in it, and nothing written there.
             workspace => %{"read" => "read", "write" => "blocked"},
             named => %{"read" => "read", "write" => "blocked"},
             named_case => %{"read" => "read", "write" => "blocked"},
             other => %{"read" => "blocked", "write" => "blocked"},
             other_case => %{"read" => "blocked", "write" => "blocked"},
             outside_case => %{"read" => "read", "write" => "written"}
           }
  end

  # The probe writes its process id once it is running; uv takes a moment to start it.
  defp written(pid_file, tries \\ 200) do
    case File.read(pid_file) do
      {:ok, os_pid} when os_pid != "" ->
        os_pid

      _not_yet when tries > 0 ->
        Process.sleep(50)
        written(pid_file, tries - 1)
    end
  end

  # A stopped process is gone within a few seconds: SIGTERM, then SIGKILL.
  defp stopped?(os_pid, tries \\ 100) do
    case System.cmd("kill", ["-0", os_pid], stderr_to_stdout: true) do
      {_gone, status} when status != 0 ->
        true

      {_running, 0} when tries > 0 ->
        Process.sleep(50)
        stopped?(os_pid, tries - 1)

      {_running, 0} ->
        false
    end
  end
end

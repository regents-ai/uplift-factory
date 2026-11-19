defmodule UpliftFactory.Factory.EnvironmentDockerTest do
  # Invariant: an environment job runs end to end through the job queue, from
  # its source check to its report, with Harbor's own trials in containers on
  # this machine's Docker, against the model Ollama serves here.
  # - The soundness check refuses a task asking for a network and a task whose
  #   image is not on this machine before anything starts: Docker starts no
  #   container. The task check finds the first itself, so the check is run
  #   directly; the second passes the task check, and its refusal leaves the job
  #   waiting for its tasks again.
  # - Every container a step starts is read back from Docker with network mode
  #   `none`, one for each trial, and none is left; the containers Docker's own
  #   events show starting during the step are exactly those.
  # - A container another program starts during a step fails the step's attempt:
  #   as one container too many, and, sharing a trial's container's network, as
  #   a container whose network mode is not `none`.
  # - Every sample task is sound. The baseline attempts each the agreed number of
  #   times, one reply each, keeps each reply, and writes the report; the job is
  #   reported, and the report command gives the report's full path.
  # - Every file a step left is kept as an artifact with its sha256 and size. The
  #   factory's own files name no folder of this machine; Harbor's own records of
  #   each trial, under `trials/`, name the folders Harbor ran in.
  #
  # Runs the real, pinned tools on Docker and against local Ollama, so only when
  # asked for: with Docker running and the sample's image already on this
  # machine (`docker pull` of the image the sample tasks name, by digest), Ollama
  # running with `nemotron-3-nano:4b` pulled, and the wheels in this machine's uv
  # cache (`uv sync --frozen` in `runners/environment_check`),
  # `mix test --include docker`. No other program may start a container while it
  # runs: Docker counts every one.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Soundness, Step}
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.OllamaStub
  alias UpliftFactory.Owner
  alias UpliftFactory.ReportCommand
  alias UpliftFactory.Runner.Uv

  @moduletag :docker
  @moduletag timeout: :timer.minutes(60)

  @sample Path.expand("../../../../samples/environments/csv-dedupe", __DIR__)
  @generated Path.expand("../../../../samples/environments/generated-csv", __DIR__)
  @image "python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90"
  @missing "python@sha256:" <> String.duplicate("0", 64)
  @sound ["dedupe-by-key", "dedupe-exact", "dedupe-trimmed"]
  @repeats 2
  @actor %UpliftFactory.Actors.System{}
  @terms %{
    statement: "Removing duplicate CSV rows.",
    tasks: 3,
    sound_bar: 1.0,
    repeats: @repeats,
    agreed_by: "Ada"
  }

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(60)
      )

    project =
      Factory.open_project!(
        "environment-docker-test-#{Ecto.UUID.generate()}",
        :environment,
        Owner.params(),
        actor: @actor
      )

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project}
  end

  @tag :generated_csv_multi_turn
  test "generated CSV tasks are sound and the multi-turn agent uses output from its own container",
       %{project: project} do
    model = "environment-fixture"
    address = OllamaStub.start!(model: model, reply: &csv_reply/1)
    current = Application.fetch_env!(:uplift_factory, :factory_ollama)

    Application.put_env(
      :uplift_factory,
      :factory_ollama,
      Keyword.merge(current, model: model, address: address)
    )

    on_exit(fn -> Application.put_env(:uplift_factory, :factory_ollama, current) end)

    job = Factory.open_environment!(project.id, @generated, actor: @actor)
    run(job, :source_check)

    terms = Map.merge(@terms, %{repeats: 1, baseline_mode: :multi_turn})

    job.id
    |> Factory.get_job!(actor: @actor)
    |> Factory.agree_environment!(terms, actor: @actor)
    |> Factory.generate_tasks!(@image, actor: @actor)

    assert %{"usable" => true, "tasks" => @sound} = run(job, :task_generation).summary
    assert %{"usable" => true} = run(job, :task_check).summary
    assert %{"sound_tasks" => @sound} = run(job, :soundness).summary
    {baseline, started} = watching(fn -> run(job, :environment_baseline) end)

    assert %{"mode" => "multi_turn", "passed" => 3, "attempts" => 3} = baseline.summary
    assert state(job) == :reported
    no_network(project, baseline, "baseline.json", started, 3)

    for _turn <- 1..9, do: assert_receive({:ollama_stub, ^model})
    refute_receive {:ollama_stub, ^model}
  end

  # The frozen local fixture needs the actual first command's output to decide
  # what to write. Harbor's real verifier, not this fixture, assigns the score.
  defp csv_reply(%{"messages" => [_instruction]}),
    do: Jason.encode!(%{script: "cat /app/input.csv"})

  defp csv_reply(%{
         "messages" => [_instruction, _script, %{"content" => "Container result: " <> result}]
       }) do
    %{"stdout" => contents, "exit_status" => 0} = Jason.decode!(result)

    answer =
      case String.split(contents, "\n", parts: 2) do
        ["order_id,total", _rows] ->
          "order_id,total\no-1,4\no-2,9\no-1,8\n"

        ["sku,description", _rows] ->
          "sku,description\np-1,Widget\np-2,\"Gasket, large\"\np-3,Spring\n"

        ["handle,plan", _rows] ->
          "handle,plan\norchard,monthly\nwoodland,annual\ncoast,monthly\n"
      end

    Jason.encode!(%{script: "printf '%s' '#{answer}' > /app/result.csv"})
  end

  defp csv_reply(%{"messages" => _messages}), do: Jason.encode!(%{done: true})

  test "the soundness check refuses a task asking for a network or naming an image not on this machine, before anything starts",
       %{project: project} do
    dir = Path.join(project.workspace, "soundness")
    File.mkdir_p!(dir)
    tasks = Path.join(project.workspace, "refused-tasks")
    File.cp_r!(Path.join(@sample, "tasks"), tasks)
    change(tasks, "dedupe-exact", ~s("no-network"), ~s("public"))
    change(tasks, "dedupe-by-key", @image, @missing)
    inputs = %{"tasks" => "refused-tasks", "sound_bar" => 1.0}

    {result, started} =
      watching(fn ->
        Uv.run(Soundness.tool(), Soundness.args(inputs, project.workspace, dir), dir,
          reads: [tasks]
        )
      end)

    assert result.exit_status == 0, result.output
    assert started == []

    assert %{"refused" => refused, "tasks" => [], "containers" => nil} =
             dir |> Path.join("soundness.json") |> File.read!() |> Jason.decode!()

    assert refused |> Enum.map(& &1["task"]) |> Enum.sort() == ["dedupe-by-key", "dedupe-exact"]
  end

  test "an environment job runs from its source check to its report, every container with no network",
       %{project: project} do
    job = Factory.open_environment!(project.id, Path.join(@sample, "skill"), actor: @actor)
    run(job, :source_check)
    job.id |> Factory.get_job!(actor: @actor) |> Factory.agree_environment!(@terms, actor: @actor)

    # An image not on this machine: the task check cannot know; the soundness
    # check refuses it before anything starts.
    missing = Path.join(project.workspace, "missing-image")
    File.cp_r!(Path.join(@sample, "tasks"), missing)
    change(missing, "dedupe-trimmed", @image, @missing)
    supply(job, missing)
    run(job, :task_check)
    {refused, started} = watching(fn -> run(job, :soundness) end)
    assert started == []
    assert [%{"task" => "dedupe-trimmed"}] = refused.summary["refused"]
    assert state(job) == :awaiting_tasks

    supply(job, Path.join(@sample, "tasks"))
    run(job, :task_check)
    assert state(job) == :soundness

    # A container another program starts while the step runs fails its
    # attempt: one with no network, as one too many, and one sharing a trial's
    # container's network, which has none but is not network mode `none`.
    assert intruded(job, :none) =~ "Docker started 7 containers for 6 trials"

    assert intruded(job, :shared) =~
             ~r/a container ran with a network other than none: \S+ \(container:[0-9a-f]{64}\)/

    {sound, started} = watching(fn -> run(job, :soundness) end)
    assert state(job) == :environment_baseline
    no_network(project, sound, "soundness.json", started, 2 * length(@sound))
    assert %{"sound_tasks" => @sound, "refused" => [], "enough" => true} = sound.summary

    for task <- sound.summary["tasks"],
        do: assert(%{"oracle" => 1.0, "nop" => +0.0, "sound" => true, "image" => @image} = task)

    {baseline, started} = watching(fn -> run(job, :environment_baseline) end)
    assert state(job) == :reported
    no_network(project, baseline, "baseline.json", started, @repeats * length(@sound))

    assert %{"repeats" => @repeats, "attempts" => attempts, "passed" => passed, "tasks" => tasks} =
             baseline.summary

    assert attempts == @repeats * length(@sound)
    assert Enum.map(tasks, & &1["task"]) == @sound
    assert Enum.all?(tasks, &(length(&1["rewards"]) == @repeats))
    assert passed == tasks |> Enum.map(& &1["passed"]) |> Enum.sum()
    folder = Path.join(project.workspace, Step.Run.folder(baseline))

    for task <- @sound, attempt <- 1..@repeats do
      reply = Path.join([folder, "one-reply", "#{task}__#{attempt}", "reply.json"])

      assert %{"message" => _, "reply" => _, "script" => _} =
               reply |> File.read!() |> Jason.decode!()
    end

    report = Enum.find(baseline.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"

    for step <- [refused, sound, baseline], artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      unless artifact.path =~ "/trials/", do: refute(file =~ project.workspace)
    end

    assert ReportCommand.paths(job.id, ["Report"]) == %{
             "Report" => Path.join(project.workspace, report.path)
           }
  end

  # The step's own reading of Docker: one container for each trial, each read
  # back with network mode `none`, and none left. The containers Docker's own
  # events show starting during the step are exactly the ones it read, and none
  # of them is still there.
  defp no_network(project, step, measured, started, trials) do
    assert step.summary["containers"] == %{"started" => trials, "network" => "none", "left" => 0}

    %{"containers" => %{"containers" => read}} =
      [project.workspace, Step.Run.folder(step), measured]
      |> Path.join()
      |> File.read!()
      |> Jason.decode!()

    assert Enum.all?(read, &(&1["network"] == "none"))
    assert read |> Enum.map(& &1["id"]) |> Enum.sort() == Enum.sort(started)
    {present, 0} = System.cmd("docker", ["ps", "--all", "--quiet", "--no-trunc"])
    assert MapSet.disjoint?(MapSet.new(String.split(present)), MapSet.new(started))
  end

  # Runs `fun`, and gives what it gave back with the ids of the containers
  # Docker started meanwhile, read from Docker's own events as they happen:
  # Docker keeps only its last 256 events to look back on, fewer than a step's
  # trials make.
  defp watching(fun) do
    starts = starts(["--since", now()])
    result = fun.()
    {result, stop(starts)}
  end

  defp now, do: :erlang.float_to_binary(System.os_time(:microsecond) / 1_000_000, decimals: 6)

  # Runs the job's soundness step while another program starts a container of
  # the sample's image, once the step's first trial has started its own: with
  # no network, or sharing that trial's container's network. Gives the reason
  # the step's attempt failed; the step stays unfinished and the job where it was.
  defp intruded(job, network) do
    trial = "dedupe-by-key__oracle__env-main-1"

    intruder =
      Task.async(fn ->
        starts = starts(["--filter", "container=#{trial}"])

        id =
          receive do
            {^starts, {:data, id}} -> String.trim(id)
          after
            :timer.minutes(5) -> flunk("Docker did not start #{trial}")
          end

        mode = if network == :shared, do: "container:#{id}", else: "none"

        {_output, 0} =
          System.cmd("docker", [
            "run",
            "--rm",
            "--network",
            mode,
            "--pull",
            "never",
            @image,
            "sleep",
            "2"
          ])

        stop(starts)
      end)

    error = catch_error(perform_job(Run, args(step(job, :soundness))))
    Task.await(intruder, :timer.minutes(5))
    assert %Step{finished_at: nil} = step(job, :soundness)
    assert state(job) == :soundness
    Exception.message(error)
  end

  # Docker's stream of the ids of the containers it starts, one a line.
  defp starts(filters) do
    Port.open({:spawn_executable, System.find_executable("docker")}, [
      :binary,
      :exit_status,
      args:
        ["events", "--filter", "type=container", "--filter", "event=start"] ++
          filters ++ ["--format", "{{.Actor.ID}}"]
    ])
  end

  # Ends the stream, and gives the ids it has not given yet.
  defp stop(starts) do
    {:os_pid, pid} = Port.info(starts, :os_pid)
    {_output, 0} = System.cmd("kill", [Integer.to_string(pid)])
    starts |> read("") |> String.split("\n", trim: true)
  end

  defp read(starts, ids) do
    receive do
      {^starts, {:data, more}} -> read(starts, ids <> more)
      {^starts, {:exit_status, _status}} -> ids
    end
  end

  defp change(tasks, task, from, to) do
    toml = Path.join([tasks, task, "task.toml"])
    File.write!(toml, String.replace(File.read!(toml), from, to))
  end

  defp supply(job, tasks),
    do: job.id |> Factory.get_job!(actor: @actor) |> Factory.supply_tasks!(tasks, actor: @actor)

  defp state(job), do: Factory.get_job!(job.id, actor: @actor).state

  # Runs the job's latest step of `kind` as its background job would, and gives
  # it back with its artifacts.
  defp run(job, kind) do
    perform_job(Run, args(step(job, kind)))
    finished = step(job, kind)
    assert %{exit_status: 0, finished_at: %DateTime{}} = finished
    finished
  end

  defp step(job, kind) do
    job.id
    |> Factory.get_job!(load: [steps: :artifacts], actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime)
  end

  defp args(%Step{} = step), do: %{"primary_key" => %{"id" => step.id}, "job_id" => step.job_id}
end

defmodule UpliftFactory.Factory.EnvironmentChainTest do
  # Invariant: an environment job runs through the job queue from its source
  # check to the check of its supplied tasks, with the real, pinned tools.
  # - The source check finds the sample Skill usable and whole.
  # - Harbor's own loader finds every sample task usable, and the job's soundness
  #   check is queued.
  # - Tasks Harbor refuses, tasks with no known-good solution, tasks that may
  #   reach the network, tasks whose container would be built and too few usable
  #   tasks are findings, each naming its tasks, and the job waits for its tasks
  #   again.
  # - Every file a step left is kept as an artifact with its sha256 and size, and
  #   none names a folder of this machine.
  # - The Harbor internals the no-network environment replaces are still the ones
  #   it was read against, in the Harbor version pinned.
  #
  # Runs the real, pinned checks, so only when asked for: with the wheels in this
  # machine's uv cache (`uv sync --frozen` in `runners/environment_check`),
  # `mix test --include environment_check`.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Step, TaskCheck}
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.Runner.Uv

  @moduletag :environment_check
  @moduletag timeout: :timer.minutes(10)

  @sample Path.expand("../../../../samples/environments/csv-dedupe", __DIR__)
  @actor %System{}
  @terms %{statement: "Removing duplicate CSV rows.", tasks: 3, sound_bar: 1.0, agreed_by: "Ada"}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(10)
      )

    project =
      Factory.open_project!("environment-chain-test-#{Ecto.UUID.generate()}", :environment,
        Owner.params(),
        actor: @actor
      )

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = Factory.open_environment!(project.id, Path.join(@sample, "skill"), actor: @actor)
    %{project: project, job: job}
  end

  test "an environment job runs from its source check to its checked tasks",
       %{project: project, job: job} do
    source = run(job, :source_check)
    assert %{"kind" => "skill", "files" => 1, "usable" => true, "findings" => []} = source.summary

    job.id |> Factory.get_job!(actor: @actor) |> Factory.agree_environment!(@terms, actor: @actor)

    # A broken copy of the sample's tasks: one Harbor refuses, one with no
    # solution and a container to build, one that may reach the network.
    broken = Path.join(project.workspace, "broken-tasks")
    File.cp_r!(Path.join(@sample, "tasks"), broken)
    File.write!(Path.join([broken, "dedupe-exact", "task.toml"]), "schema_version = [")
    File.rm!(Path.join([broken, "dedupe-by-key", "solution", "solve.sh"]))
    File.write!(Path.join([broken, "dedupe-by-key", "environment", "Dockerfile"]), "FROM scratch\n")
    toml = Path.join([broken, "dedupe-trimmed", "task.toml"])
    File.write!(toml, String.replace(File.read!(toml), ~s("no-network"), ~s("public")))

    job.id |> Factory.get_job!(actor: @actor) |> Factory.supply_tasks!(broken, actor: @actor)
    refused = run(job, :task_check)
    assert Factory.get_job!(job.id, actor: @actor).state == :awaiting_tasks

    assert %{"tasks" => 3, "wanted" => 3, "usable_tasks" => [], "usable" => false} =
             refused.summary

    assert refused.summary["findings"] |> Map.new(&{&1["check"], &1["tasks"]}) == %{
             "harbor" => ["dedupe-exact"],
             "solution" => ["dedupe-by-key"],
             "network" => ["dedupe-trimmed"],
             "image" => ["dedupe-by-key"],
             "too_few" => []
           }

    job.id
    |> Factory.get_job!(actor: @actor)
    |> Factory.supply_tasks!(Path.join(@sample, "tasks"), actor: @actor)

    checked = run(job, :task_check)
    assert Factory.get_job!(job.id, actor: @actor).state == :soundness
    soundness = step(job, :soundness)
    assert soundness.finished_at == nil
    assert_enqueued(worker: Run, args: args(soundness))

    assert %{
             "harbor" => "0.26.0",
             "tasks" => 3,
             "usable_tasks" => ["dedupe-by-key", "dedupe-exact", "dedupe-trimmed"],
             "usable" => true,
             "findings" => []
           } = checked.summary

    for step <- [source, refused, checked], artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end
  end

  # Each Harbor version may change what the no-network environment replaces, so
  # a version change fails here until that file is read again against it.
  @tag :tmp_dir
  test "the Harbor internals the no-network environment replaces are the ones it was read against",
       %{tmp_dir: dir} do
    tool = TaskCheck.tool()
    result = Uv.run(tool, [tool |> Uv.environment() |> Path.join("internals.py")], dir, [])
    assert result.exit_status == 0, result.output
  end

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

defmodule UpliftFactory.Factory.AgreementTest do
  # Invariant: what success means is agreed once per job, after its Skill check
  # and before anything else.
  # - Agreeing records the statement, the tasks, the pass bar and who agreed,
  #   copies the task files into the workspace, moves the job to baseline and
  #   queues its baseline step, all together.
  # - Once recorded, the agreement and its tasks never change: a second agreement
  #   is refused and leaves the first, its copy and its one step as they were.
  # - A job agrees only while it waits for its agreement, and only on a folder of
  #   task files; a refused agreement leaves no agreement, no copy and no step.
  # - The baseline, once measured, moves the job to awaiting_improvement, and
  #   only from baseline.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Step, Success}
  alias UpliftFactory.Factory.Step.Workers.Run

  @skill Path.expand("../../../../samples/skills/hello-world-starter-v1", __DIR__)
  @tasks Path.expand("../../../../samples/tasks/hello-world", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("agreement-test-#{Ecto.UUID.generate()}", :skill, actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = Factory.open_job!(project.id, @skill, actor: @actor)
    %{project: project, job: job}
  end

  test "agreeing records what success means, takes the tasks in and queues the baseline",
       %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)

    assert {:ok, %Job{state: :baseline, success: %Success{} = success}} =
             Factory.agree(job, terms(), actor: @actor)

    assert %{statement: "Each word gets its token.", pass_bar: 0.75, agreed_by: "Ada"} = success
    assert %DateTime{} = success.agreed_at
    assert success.tasks == "jobs/#{job.id}/intake/tasks"
    assert copied(project, job) == originals()

    assert [_check, %Step{kind: :baseline, costs_money: false, finished_at: nil} = baseline] =
             steps(job)

    assert {baseline.tool, baseline.tool_version} == {"verifiers", "0.4.1"}

    assert baseline.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "tasks" => success.tasks,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(
      worker: Run,
      queue: :factory,
      args: %{"primary_key" => %{"id" => baseline.id}, "job_id" => job.id}
    )
  end

  test "an agreement is made once and never changes", %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)
    agreed = Factory.agree!(job, terms(), actor: @actor)

    other = Path.join(project.workspace, "other-tasks")
    File.mkdir_p!(other)
    File.write!(Path.join(other, "one.json"), ~s({"prompt": "Say yes.", "answer": "yes"}))

    for job <- [agreed, job] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.agree(
                 job,
                 %{terms() | tasks: other, statement: "Changed.", pass_bar: 0.1},
                 actor: @actor
               )
    end

    assert Factory.get_job!(job.id, actor: @actor).success == agreed.success
    assert copied(project, job) == originals()
    assert [_check, %Step{kind: :baseline}] = steps(job)
  end

  test "a job agrees only while it waits, and only on a folder of task files",
       %{project: project, job: job} do
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree(job, terms(), actor: @actor)

    job = Factory.finish_intake!(job, actor: @actor)
    unfinished = Path.join(project.workspace, "unfinished-tasks")
    File.mkdir_p!(unfinished)
    File.write!(Path.join(unfinished, "one.json"), ~s({"prompt": "Say yes."}))

    for refused <- [
          %{terms() | tasks: @skill},
          %{terms() | tasks: unfinished},
          %{terms() | pass_bar: 1.5},
          %{terms() | statement: nil},
          %{terms() | agreed_by: nil}
        ] do
      assert {:error, %Ash.Error.Invalid{}} = Factory.agree(job, refused, actor: @actor)
    end

    assert %Job{state: :awaiting_success, success: nil} = Factory.get_job!(job.id, actor: @actor)
    refute File.exists?(Path.join([project.workspace, "jobs", job.id, "intake", "tasks"]))
    assert [%Step{kind: :skill_check}] = steps(job)
  end

  test "a measured baseline moves its job on to the improvement", %{job: job} do
    job = Factory.finish_intake!(job, actor: @actor)
    job = Factory.agree!(job, terms(), actor: @actor)

    assert {:ok, %Job{state: :awaiting_improvement} = job} =
             Factory.finish_baseline(job, actor: @actor)

    for move <- [&Factory.finish_intake/2, &Factory.finish_baseline/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)
  end

  defp terms do
    %{statement: "Each word gets its token.", tasks: @tasks, pass_bar: 0.75, agreed_by: "Ada"}
  end

  defp originals, do: contents(@tasks)

  defp copied(project, job),
    do: contents(Path.join([project.workspace, "jobs", job.id, "intake", "tasks"]))

  defp contents(folder) do
    for file <- File.ls!(folder), into: %{}, do: {file, File.read!(Path.join(folder, file))}
  end

  defp steps(job) do
    job.id
    |> Factory.get_job!(load: :steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end
end

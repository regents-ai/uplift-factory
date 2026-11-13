defmodule UpliftFactory.Factory.AgreementTest do
  # Invariant: what success means is agreed once per job, after its Skill check
  # and before anything else, and the job then moves itself along the chain.
  # - Agreeing records the statement, the pass bar, the repeats (3 unless given)
  #   and who agreed, and the learning and unseen tasks, copies both task folders
  #   into the workspace, moves the job to baseline and queues its baseline step
  #   with the repeats, all together.
  # - Once recorded, the agreement and its tasks never change: a second agreement
  #   is refused and leaves the first, its copies and its one step as they were.
  # - A job agrees only while it waits for its agreement, only on two folders of
  #   task files, and only when no prompt is in both; a refused agreement leaves
  #   no agreement, no copy and no step.
  # - Each step, once run, moves the job on and queues the next step in the same
  #   transaction: baseline, improvement, final test, then reported, in that
  #   order only. The improvement is given the learning tasks alone: neither its
  #   inputs nor the tool's arguments name the unseen tasks.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Job, SkillTasks, Step, Success}
  alias UpliftFactory.Factory.Step.Workers.Run

  @skill Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @learning Path.expand("../../../../samples/tasks/release-slug/learning", __DIR__)
  @unseen Path.expand("../../../../samples/tasks/release-slug/unseen", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("agreement-test-#{Ecto.UUID.generate()}", :skill, actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = Factory.open_skill!(project.id, @skill, actor: @actor)
    %{project: project, job: job}
  end

  test "agreeing records what success means, takes the tasks in and queues the baseline",
       %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)

    assert {:ok, %Job{state: :baseline, success: %Success{} = success, skill_tasks: tasks}} =
             Factory.agree_skill(job, terms(), actor: @actor)

    assert %{
             statement: "Each title gets its release slug.",
             pass_bar: 0.8,
             repeats: 3,
             agreed_by: "Ada"
           } = success

    assert %DateTime{} = success.agreed_at
    assert %SkillTasks{} = tasks
    assert tasks.learning == "jobs/#{job.id}/intake/learning-tasks"
    assert tasks.unseen == "jobs/#{job.id}/intake/unseen-tasks"
    assert copied(project, tasks.learning) == contents(@learning)
    assert copied(project, tasks.unseen) == contents(@unseen)

    assert [_check, %Step{kind: :baseline, costs_money: false, finished_at: nil} = baseline] =
             steps(job)

    assert {baseline.tool, baseline.tool_version} == {"verifiers", "0.4.1"}

    assert baseline.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "learning_tasks" => tasks.learning,
             "unseen_tasks" => tasks.unseen,
             "repeats" => 3,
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
    agreed = Factory.agree_skill!(job, terms(), actor: @actor)
    other = task_folder(project, "other-tasks", %{"one" => {"Say yes.", "yes"}})

    for job <- [agreed, job] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.agree_skill(
                 job,
                 %{terms() | learning_tasks: other, statement: "Changed.", pass_bar: 0.1},
                 actor: @actor
               )
    end

    assert %Job{success: success, skill_tasks: tasks} = Factory.get_job!(job.id, actor: @actor)
    assert {success, tasks} == {agreed.success, agreed.skill_tasks}
    assert copied(project, tasks.learning) == contents(@learning)
    assert copied(project, tasks.unseen) == contents(@unseen)
    assert [_check, %Step{kind: :baseline}] = steps(job)
  end

  test "a job agrees only while it waits, on two folders of task files that share no prompt",
       %{project: project, job: job} do
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_skill(job, terms(), actor: @actor)

    job = Factory.finish_intake!(job, actor: @actor)
    unfinished = Path.join(project.workspace, "unfinished-tasks")
    File.mkdir_p!(unfinished)
    File.write!(Path.join(unfinished, "one.json"), ~s({"prompt": "Say yes."}))

    [learnt | _rest] = @learning |> Path.join("*.json") |> Path.wildcard()
    %{"prompt" => prompt, "answer" => answer} = learnt |> File.read!() |> Jason.decode!()
    repeated = task_folder(project, "repeated-tasks", %{"again" => {prompt, answer}})

    for refused <- [
          %{terms() | learning_tasks: @skill},
          %{terms() | unseen_tasks: @skill},
          %{terms() | unseen_tasks: unfinished},
          %{terms() | unseen_tasks: repeated},
          %{terms() | unseen_tasks: @learning},
          %{terms() | pass_bar: 1.5},
          Map.put(terms(), :repeats, 0),
          %{terms() | statement: nil},
          %{terms() | agreed_by: nil}
        ] do
      assert {:error, %Ash.Error.Invalid{}} = Factory.agree_skill(job, refused, actor: @actor)
    end

    assert %Job{state: :awaiting_success, success: nil, skill_tasks: nil} =
             Factory.get_job!(job.id, actor: @actor)
    assert File.ls!(Path.join([project.workspace, "jobs", job.id, "intake"])) == ["skill"]
    assert [%Step{kind: :skill_check}] = steps(job)
  end

  test "each step moves its job on and queues the next; the improvement never sees the unseen tasks",
       %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)
    job = Factory.agree_skill!(job, Map.put(terms(), :repeats, 5), actor: @actor)

    assert {:ok, %Job{state: :improvement} = job} = Factory.finish_baseline(job, actor: @actor)
    assert [_check, _baseline, %Step{kind: :improvement} = improvement] = steps(job)
    assert {improvement.tool, improvement.tool_version} == {"skillopt", "0.2.0+45f65ca"}

    assert improvement.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "tasks" => job.skill_tasks.learning,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434",
             "rounds" => 1,
             "edit_budget" => 4
           }

    dir = Path.join(project.workspace, Step.Run.folder(improvement))
    args = Improvement.args(improvement.inputs, project.workspace, dir)
    refute Enum.any?(Map.values(improvement.inputs) ++ args, &(to_string(&1) =~ "unseen"))
    assert Path.expand(Enum.at(args, 2), dir) == Path.join(project.workspace, job.skill_tasks.learning)

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => improvement.id}})

    assert {:ok, %Job{state: :final_test} = job} = Factory.finish_improvement(job, actor: @actor)
    assert [_check, _baseline, _improvement, %Step{kind: :final_test} = final] = steps(job)

    assert final.inputs == %{
             "original" => "jobs/#{job.id}/intake/skill",
             "candidate" => Path.join(Step.Run.folder(improvement), "candidate"),
             "tasks" => job.skill_tasks.unseen,
             "repeats" => 5,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => final.id}})

    assert {:ok, %Job{state: :reported} = job} = Factory.finish_final_test(job, actor: @actor)

    for move <- [
          &Factory.finish_intake/2,
          &Factory.finish_baseline/2,
          &Factory.finish_improvement/2,
          &Factory.finish_final_test/2,
          &Factory.fail_job/2,
          &Factory.cancel_job/2
        ] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    assert length(steps(job)) == 4
  end

  test "a job moves along the chain only in order", %{job: job} do
    job = Factory.finish_intake!(job, actor: @actor)
    job = Factory.agree_skill!(job, terms(), actor: @actor)

    for move <- [&Factory.finish_improvement/2, &Factory.finish_final_test/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    job = Factory.finish_baseline!(job, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.finish_final_test(job, actor: @actor)
    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)
  end

  defp terms do
    %{
      statement: "Each title gets its release slug.",
      learning_tasks: @learning,
      unseen_tasks: @unseen,
      pass_bar: 0.8,
      agreed_by: "Ada"
    }
  end

  defp task_folder(project, name, tasks) do
    folder = Path.join(project.workspace, name)
    File.mkdir_p!(folder)

    for {id, {prompt, answer}} <- tasks,
        do: File.write!(Path.join(folder, "#{id}.json"), Jason.encode!(%{prompt: prompt, answer: answer}))

    folder
  end

  defp copied(project, folder), do: contents(Path.join(project.workspace, folder))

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

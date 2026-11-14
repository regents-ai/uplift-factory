defmodule UpliftFactory.Factory.JobTest do
  # Invariant: a job moves only along the chain's transitions.
  # - Opening one on a Skill folder copies the folder into the project's workspace
  #   and queues its quality check in the same transaction; a refused one leaves
  #   no job, no copy and no background job.
  # - Its intake moves it to awaiting_success once; a job under way can fail or be
  #   cancelled; a stopped job stays as it stopped.
  # - Cancelling a job cancels its steps' background jobs, so none of them runs,
  #   and its attempts still queued or running.
  # - Pausing a job cancels its background jobs still waiting, and one that
  #   reaches it anyway does nothing; resuming queues what is still to run, never
  #   a finished attempt.
  # - A step whose tool writes no report is tried again; after its last attempt it
  #   records why, as the tool's last line, and fails its job.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  import Ecto.Query, only: [from: 2]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Job, Step}
  alias UpliftFactory.Factory.Step.Run, as: StepRun
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @sample Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    %{project: project("job-test")}
  end

  test "opening a job copies the Skill in and queues its quality check", %{project: project} do
    assert {:ok, %Job{state: :intake} = job} =
             Factory.open_skill(project.id, @sample, actor: @actor)

    copy = Path.join([project.workspace, "jobs", job.id, "intake", "skill", "SKILL.md"])
    assert File.read!(copy) == File.read!(Path.join(@sample, "SKILL.md"))

    assert [%Step{kind: :skill_check, costs_money: false, finished_at: nil} = step] = steps(job)
    assert {step.tool, step.tool_version} == {"skillevaluator", "0.9.0"}
    assert step.inputs == %{"skill" => "jobs/#{job.id}/intake/skill", "min_score" => 70}

    assert_enqueued(
      worker: Run,
      queue: :factory,
      args: %{"primary_key" => %{"id" => step.id}, "job_id" => job.id}
    )
  end

  test "a job opens only on a Skill project and a folder that holds SKILL.md", %{project: project} do
    eval = project("job-test-eval", :eval)

    assert {:error, %Ash.Error.Invalid{}} = Factory.open_skill(eval.id, @sample, actor: @actor)

    assert {:error, %Ash.Error.Invalid{}} =
             Factory.open_skill(project.id, Path.dirname(@sample), actor: @actor)

    assert Ash.read!(Job, actor: @actor) == []
    refute File.exists?(Path.join(project.workspace, "jobs"))
    refute File.exists?(Path.join(eval.workspace, "jobs"))
    refute_enqueued(worker: Run)
  end

  test "a job moves only along its transitions", %{project: project} do
    job = Factory.open_skill!(project.id, @sample, actor: @actor)

    assert {:error, %Ash.Error.Invalid{}} = Factory.finish_baseline(job, actor: @actor)
    assert {:ok, %Job{state: :awaiting_success} = job} = Factory.finish_intake(job, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.finish_intake(job, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.finish_baseline(job, actor: @actor)
    assert {:ok, %Job{state: :failed} = job} = Factory.fail_job(job, actor: @actor)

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

    assert Factory.get_job!(job.id, actor: @actor).state == :failed
  end

  test "cancelling a job cancels its steps' background jobs", %{project: project} do
    job = Factory.open_skill!(project.id, @sample, actor: @actor)
    [step] = steps(job)

    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)

    assert ["cancelled"] ==
             UpliftFactory.Repo.all(
               from(j in Oban.Job,
                 where: j.worker == ^Oban.Worker.to_string(Run),
                 select: j.state
               ),
               prefix: "uplift_factory_app"
             )

    assert %{success: 0, failure: 0} = Oban.drain_queue(queue: :factory)
    assert [%Step{id: id, finished_at: nil}] = steps(job)
    assert id == step.id
  end

  test "cancelling a measuring job cancels its attempts and every background job of it",
       %{project: project} do
    {job, _step, [first | _rest] = attempts} = PlannedBaseline.plan!(project)
    assert {:ok, %Attempt{}} = perform_job(Attempt.Workers.Start, attempt_args(first))
    assert %Attempt{state: :running} = get_attempt(first)

    assert {:ok, %Job{state: :cancelled}} =
             Factory.cancel_job(Factory.get_job!(job.id, actor: @actor), actor: @actor)

    for attempt <- attempts do
      assert %Attempt{state: :cancelled, finished_at: %DateTime{}} = get_attempt(attempt)
    end

    assert job.id |> background_states() |> Enum.uniq() == ["cancelled"]
    assert %{success: 0, failure: 0} = Oban.drain_queue(queue: :factory)
  end

  test "a paused job starts and runs nothing new until it is resumed, and never a finished attempt again",
       %{project: project} do
    {job, _step, [running, finished, queued | _rest]} = PlannedBaseline.plan!(project)
    assert {:ok, %Attempt{}} = perform_job(Attempt.Workers.Start, attempt_args(running))
    Ash.Seed.update!(finished, %{state: :finished, outcome: :passed, finished_at: DateTime.utc_now()})

    assert {:ok, %Job{paused_at: %DateTime{}} = paused} =
             Factory.pause_job(Factory.get_job!(job.id, actor: @actor), actor: @actor)

    assert {:error, %Ash.Error.Invalid{}} = Factory.pause_job(paused, actor: @actor)
    refute_enqueued(worker: Attempt.Workers.Start)
    refute_enqueued(worker: Attempt.Workers.Run)

    # A background job that reaches the paused job anyway does nothing.
    assert {:cancel, _no_longer_applies} = perform_job(Attempt.Workers.Run, attempt_args(running))
    assert {:cancel, _no_longer_applies} = perform_job(Attempt.Workers.Start, attempt_args(queued))
    assert %Attempt{state: :running} = get_attempt(running)
    assert %Attempt{state: :queued} = get_attempt(queued)

    assert {:ok, %Job{paused_at: nil} = resumed} = Factory.resume_job(paused, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.resume_job(resumed, actor: @actor)
    assert_enqueued(worker: Attempt.Workers.Run, args: attempt_args(running))
    assert_enqueued(worker: Attempt.Workers.Start, args: attempt_args(queued))
    refute_enqueued(worker: Attempt.Workers.Start, args: attempt_args(finished))
    refute_enqueued(worker: Attempt.Workers.Run, args: attempt_args(finished))
  end

  # Each failed attempt is logged as an error; the log is kept out of the test output.
  @tag capture_log: true
  test "a step whose tool writes no report fails on its last attempt, and its job with it",
       %{project: project} do
    job = Factory.open_skill!(project.id, @sample, actor: @actor)
    [step] = steps(job)
    args = %{"primary_key" => %{"id" => step.id}, "job_id" => job.id}

    # No pinned environment is there, so the tool never starts and writes no report.
    runners = Application.fetch_env!(:uplift_factory, :factory_runners)

    Application.put_env(
      :uplift_factory,
      :factory_runners,
      Path.join(project.workspace, "no-runners")
    )

    on_exit(fn -> Application.put_env(:uplift_factory, :factory_runners, runners) end)

    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args, attempt: 1, max_attempts: 3) end
    assert [%Step{finished_at: nil, summary: nil}] = steps(job)
    assert Factory.get_job!(job.id, actor: @actor).state == :intake

    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args, attempt: 3, max_attempts: 3) end
    assert [%Step{finished_at: %DateTime{}, summary: %{"error" => why}} = failed] = steps(job)
    assert Factory.get_job!(job.id, actor: @actor).state == :failed

    # The reason kept is the tool's own last line, and nothing of where the error was raised.
    output = File.read!(Path.join([project.workspace, StepRun.folder(failed), "output.log"]))
    assert why == output |> String.split("\n", trim: true) |> List.last()
  end

  defp project(prefix, kind \\ :skill) do
    project = Factory.open_project!("#{prefix}-#{Ecto.UUID.generate()}", kind, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp steps(job), do: Factory.get_job!(job.id, load: :steps, actor: @actor).steps

  defp get_attempt(attempt), do: Factory.get_attempt!(attempt.id, actor: @actor)

  defp attempt_args(attempt),
    do: %{"primary_key" => %{"id" => attempt.id}, "job_id" => attempt.job_id}

  defp background_states(job_id) do
    UpliftFactory.Repo.all(
      from(j in Oban.Job, where: fragment("?->>'job_id' = ?", j.args, ^job_id), select: j.state),
      prefix: "uplift_factory_app"
    )
  end
end

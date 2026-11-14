defmodule UpliftFactory.Factory.AttemptTest do
  # Invariant: each attempt of a measuring step runs as its own background jobs,
  # and the step's results come from the latest attempt at each case, arm and
  # repeat.
  # - An attempt starts as `running` and runs its tool; a try that writes no
  #   result is tried again, and after the last one the attempt finishes with an
  #   `error`, the tool's last line as why, and its job is paused.
  # - While the job is paused, nothing of it starts or runs.
  # - Only the latest attempt there, ended in an error, can be retried, once; the
  #   retry asks the same case with the same inputs and settings.
  # - Resuming queues every attempt still to run, never a finished one.
  # - The step completes from its attempts, counting a retried attempt's retry
  #   alone; resumed with an attempt still in error, its measurement cannot
  #   stand and the job fails.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Job, Step}
  alias UpliftFactory.Factory.Attempt.Run, as: AttemptRun
  alias UpliftFactory.Factory.Attempt.Workers.{Run, Start}
  alias UpliftFactory.Factory.Step.Workers.Complete
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    project = Factory.open_project!("attempt-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    {job, step, attempts} = PlannedBaseline.plan!(project)
    %{project: project, job: job, step: step, attempts: attempts}
  end

  # Each failed try is logged as an error; the log is kept out of the test output.
  @tag capture_log: true
  test "an attempt in error pauses its job; its retry runs once the job resumes, and counts alone",
       %{project: project, job: job, step: step, attempts: [first, second | _rest] = attempts} do
    no_runners(project)

    assert {:ok, %Attempt{}} = perform_job(Start, args(first))
    assert %Attempt{state: :running, started_at: %DateTime{}} = get(first)
    assert_enqueued(worker: Run, args: args(first))

    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args(first), attempt: 1, max_attempts: 3) end
    assert %Attempt{state: :running, outcome: nil} = get(first)
    assert is_nil(get_job(job).paused_at)

    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args(first), attempt: 3, max_attempts: 3) end

    assert %Attempt{state: :finished, outcome: :error, error_kind: :run, error_message: why} =
             errored = get(first)

    # The reason kept is the tool's own last line.
    output = File.read!(Path.join([project.workspace, AttemptRun.folder(errored), "output.log"]))
    assert why == output |> String.split("\n", trim: true) |> List.last()

    # Paused: nothing waiting starts, and nothing queued is started.
    assert %Job{paused_at: %DateTime{}} = get_job(job)
    refute_enqueued(worker: Start)
    assert {:cancel, _no_longer_applies} = perform_job(Start, args(second))
    assert %Attempt{state: :queued} = get(second)

    # Only the latest attempt, ended in an error, is retried, and only once.
    assert {:error, %Ash.Error.Invalid{}} = Factory.retry_attempt(second.id, actor: @actor)
    assert {:ok, retry} = Factory.retry_attempt(first.id, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.retry_attempt(first.id, actor: @actor)

    assert %Attempt{state: :queued, retry_of_id: retry_of} = retry
    assert retry_of == first.id
    same = [:case_set, :case_id, :arm, :repeat, :inputs_sha256, :config_sha256]
    assert Map.take(retry, same) == Map.take(first, same)

    # Resuming queues every attempt still to run, never the finished one.
    Factory.resume_job!(get_job(job), actor: @actor)
    started = all_enqueued(worker: Start) |> Enum.map(& &1.args["primary_key"]["id"]) |> Enum.sort()
    still_to_run = (Enum.map(attempts, & &1.id) -- [first.id]) ++ [retry.id]
    assert started == Enum.sort(still_to_run)

    # The retry solves its task and every other attempt does not: the step counts
    # the retry alone, and the job moves on.
    for attempt <- [retry | tl(attempts)], do: finish(attempt, attempt.id == retry.id)
    assert {:ok, %Step{finished_at: %DateTime{}, summary: summary}} = perform_job(Complete, args(step))
    cases = length(step.plan["sets"] |> Enum.find(&(&1["name"] == first.case_set)) |> Map.fetch!("cases"))

    assert summary["arms"][first.arm][first.case_set] == %{
             "solved" => 1,
             "attempts" => cases,
             "score" => 1 / cases
           }

    assert get_job(job).state == :rewrite
  end

  @tag capture_log: true
  test "resumed with an attempt still in error, the measurement cannot stand and the job fails",
       %{project: project, job: job, step: step, attempts: [first | rest]} do
    no_runners(project)
    perform_job(Start, args(first))
    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args(first), attempt: 3, max_attempts: 3) end

    Factory.resume_job!(get_job(job), actor: @actor)
    for attempt <- rest, do: finish(attempt, true)
    assert {:ok, %Step{finished_at: %DateTime{}, summary: %{"error" => why}}} =
             perform_job(Complete, args(step))

    assert why =~ get(first).error_message
    assert get_job(job).state == :failed
  end

  # No pinned environment is there, so the tool never starts and writes no result.
  defp no_runners(project) do
    runners = Application.fetch_env!(:uplift_factory, :factory_runners)
    Application.put_env(:uplift_factory, :factory_runners, Path.join(project.workspace, "no-runners"))
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_runners, runners) end)
  end

  # An attempt finished as its run records it; running the real tool is the
  # end-to-end tests' work (chain_test.exs).
  defp finish(attempt, solved) do
    Ash.Seed.update!(get(attempt), %{
      state: :finished,
      outcome: if(solved, do: :passed, else: :failed),
      score: if(solved, do: 1.0, else: 0.0),
      reply: "a-reply",
      answer: "an-answer",
      weights: PlannedBaseline.weights(),
      prompt_tokens: 10,
      completion_tokens: 10,
      finished_at: DateTime.utc_now()
    })
  end

  defp get(attempt), do: Factory.get_attempt!(attempt.id, actor: @actor)
  defp get_job(job), do: Factory.get_job!(job.id, actor: @actor)

  defp args(%{job_id: job_id, id: id}), do: %{"primary_key" => %{"id" => id}, "job_id" => job_id}
end

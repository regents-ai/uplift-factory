defmodule UpliftFactory.Factory.EvalJobTest do
  # Invariant: an eval job moves only along the Evals line's chain.
  # - Opening one on an eval folder copies the folder into the project's
  #   workspace and queues its case check in the same transaction; a refused one
  #   leaves no job, no copy and no background job.
  # - Its success is agreed only once its case check found the cases usable, and
  #   only with the Evals line's agreement; a Skill job takes only the Skills
  #   line's. A refused agreement leaves no agreement and no step.
  # - Once agreed, it waits for its case review; the review rejects only cases
  #   the job took in, leaves at least ten, and queues the build without them.
  #   A refused review leaves no review and no step.
  # - Once reviewed, each step moves the job on and queues the next in the same
  #   transaction: build, baseline, then reported, in that order only.
  # - Only a reported eval job is rerun, each time as a new step with the model
  #   named; once the rerun has run or failed, the job is reported again.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Step}
  alias UpliftFactory.Factory.Step.Workers.Run

  @eval Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @skill Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @actor %System{}
  @terms %{
    statement: "The reply is exactly the label.",
    pass_bar: 0.9,
    agreed_by: "Ada"
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    %{project: project("eval-job-test", :eval)}
  end

  test "opening an eval job copies the material in and queues its case check",
       %{project: project} do
    assert {:ok, %Job{state: :intake} = job} = Factory.open_eval(project.id, @eval, actor: @actor)

    copy = Path.join([project.workspace, "jobs", job.id, "intake", "eval"])
    assert File.read!(Path.join(copy, "description.md")) == File.read!(Path.join(@eval, "description.md"))
    assert File.ls!(Path.join(copy, "cases")) |> Enum.sort() == File.ls!(Path.join(@eval, "cases")) |> Enum.sort()

    assert [%Step{kind: :case_check, costs_money: false, finished_at: nil} = step] = steps(job)
    assert step.inputs == %{"material" => "jobs/#{job.id}/intake/eval", "min_cases" => 10}

    assert_enqueued(
      worker: Run,
      queue: :factory,
      args: %{"primary_key" => %{"id" => step.id}, "job_id" => job.id}
    )
  end

  test "an eval job opens only on an eval project and a folder with description.md and cases/",
       %{project: project} do
    skill = project("eval-job-test-skill", :skill)
    no_cases = Path.join(project.workspace, "no-cases")
    File.mkdir_p!(no_cases)
    File.cp!(Path.join(@eval, "description.md"), Path.join(no_cases, "description.md"))

    assert {:error, %Ash.Error.Invalid{}} = Factory.open_eval(skill.id, @eval, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_eval(project.id, @skill, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_eval(project.id, no_cases, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_skill(project.id, @skill, actor: @actor)

    assert Ash.read!(Job, actor: @actor) == []
    refute File.exists?(Path.join(project.workspace, "jobs"))
    refute File.exists?(Path.join(skill.workspace, "jobs"))
    refute_enqueued(worker: Run)
  end

  test "an eval's success is agreed only on cases its check found usable", %{project: project} do
    job = Factory.open_eval!(project.id, @eval, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(job, @terms, actor: @actor)

    # Its check has not written a summary, so nothing says the cases are usable.
    job = Factory.finish_intake!(job, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(job, @terms, actor: @actor)

    found(job, false)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(job, @terms, actor: @actor)

    assert %Job{state: :awaiting_success, success: nil} = Factory.get_job!(job.id, actor: @actor)
    assert [%Step{kind: :case_check}] = steps(job)
  end

  test "each line takes only its own agreement", %{project: project} do
    eval_job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    found(eval_job, true)

    skill = project("eval-job-test-skill", :skill)
    skill_job = skill.id |> Factory.open_skill!(@skill, actor: @actor) |> Factory.finish_intake!(actor: @actor)

    skill_terms =
      Map.merge(@terms, %{
        learning_tasks: Path.expand("../../../../samples/tasks/release-slug/learning", __DIR__),
        unseen_tasks: Path.expand("../../../../samples/tasks/release-slug/unseen", __DIR__)
      })

    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_skill(eval_job, skill_terms, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(skill_job, @terms, actor: @actor)

    for job <- [eval_job, skill_job] do
      assert %Job{state: :awaiting_success, success: nil} = Factory.get_job!(job.id, actor: @actor)
    end
  end

  test "an agreed eval job waits for its case review, which rejects only its own cases",
       %{project: project} do
    job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    found(job, true)

    assert {:ok, %Job{state: :awaiting_review, success: success, review: nil} = job} =
             Factory.agree_eval(job, @terms, actor: @actor)

    assert %{statement: "The reply is exactly the label.", pass_bar: 0.9, repeats: 3} = success
    assert [%Step{kind: :case_check}] = steps(job)

    # The sample has 12 cases: rejecting three leaves fewer than ten.
    for rejected <- [["no-such-case"], ["dark-mode", "office-hours", "slack-alerts"]] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.review_cases(job, %{reviewed_by: "Grace", rejected: rejected}, actor: @actor)
    end

    assert {:error, %Ash.Error.Invalid{}} = Factory.review_cases(job, %{}, actor: @actor)
    assert %Job{state: :awaiting_review, review: nil} = Factory.get_job!(job.id, actor: @actor)
    assert [%Step{kind: :case_check}] = steps(job)
  end

  test "a reviewed eval job queues its build, then its baseline, then is reported",
       %{project: project} do
    job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    found(job, true)
    job = Factory.agree_eval!(job, @terms, actor: @actor)

    review = %{reviewed_by: "Grace", notes: "Two labels overlap.", rejected: ["office-hours", "dark-mode", "office-hours"]}

    assert {:ok, %Job{state: :build, review: recorded} = job} =
             Factory.review_cases(job, review, actor: @actor)

    assert %{reviewed_by: "Grace", notes: "Two labels overlap.", rejected: ["dark-mode", "office-hours"]} =
             recorded

    assert [_check, %Step{kind: :eval_build} = build] = steps(job)
    assert {build.tool, build.tool_version} == {"verifiers", "0.4.1"}

    assert build.inputs == %{
             "material" => "jobs/#{job.id}/intake/eval",
             "rejected" => ["dark-mode", "office-hours"],
             "package" => project.name <> "-eval",
             "statement" => "The reply is exactly the label."
           }

    assert {:error, %Ash.Error.Invalid{}} = Factory.review_cases(job, review, actor: @actor)

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => build.id}})

    for move <- [&Factory.finish_eval_baseline/2, &Factory.finish_baseline/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    # The build's summary names its package's folder and module, which the baseline is given.
    summarise(build, %{"environment" => "environment", "module" => "eval_module"})

    assert {:ok, %Job{state: :eval_baseline} = job} = Factory.finish_build(job, actor: @actor)
    assert [_check, _build, %Step{kind: :eval_baseline} = baseline] = steps(job)

    assert baseline.inputs == %{
             "environment" => Path.join(Step.Run.folder(build), "environment"),
             "cases" => Path.join(Step.Run.folder(build), "environment/src/eval_module/cases"),
             "repeats" => 3,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => baseline.id}})
    assert {:ok, %Job{state: :reported}} = Factory.finish_eval_baseline(job, actor: @actor)
  end

  test "a reported eval job is rerun as a new step on the model named, and reported again",
       %{project: project} do
    job = reported(project)
    [build] = Enum.filter(steps(job), &(&1.kind == :eval_build))

    assert {:ok, %Job{state: :rerun} = job} = Factory.rerun_eval(job, "qwen3:0.6b", actor: @actor)
    assert [rerun] = Enum.filter(steps(job), &(&1.kind == :eval_rerun))
    assert {rerun.tool, rerun.tool_version} == {"verifiers", "0.4.1"}

    assert rerun.inputs == %{
             "environment" => Path.join(Step.Run.folder(build), "environment"),
             "cases" => Path.join(Step.Run.folder(build), "environment/src/eval_module/cases"),
             "repeats" => 3,
             "model" => "qwen3:0.6b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => rerun.id}})
    assert {:error, %Ash.Error.Invalid{}} = Factory.rerun_eval(job, "qwen3:0.6b", actor: @actor)
    assert {:ok, %Job{state: :reported} = job} = Factory.finish_rerun(job, actor: @actor)

    assert {:ok, %Job{state: :rerun}} = Factory.rerun_eval(job, "nemotron-3-nano:4b", actor: @actor)
    assert job |> steps() |> Enum.count(&(&1.kind == :eval_rerun)) == 2
  end

  test "only a reported eval job is rerun", %{project: project} do
    job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.rerun_eval(job, "nemotron-3-nano:4b", actor: @actor)

    skill = project("eval-job-test-skill", :skill)
    skill_job = skill.id |> Factory.open_skill!(@skill, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    UpliftFactory.Repo.update!(Ecto.Changeset.change(skill_job, state: :reported))

    assert {:error, %Ash.Error.Invalid{}} =
             skill_job.id |> Factory.get_job!(actor: @actor) |> Factory.rerun_eval("nemotron-3-nano:4b", actor: @actor)

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} =
               project |> reported() |> Factory.rerun_eval("nemotron-3-nano:4b", actor: actor)
    end

    refute Enum.any?(Ash.read!(Step, actor: @actor), &(&1.kind == :eval_rerun))
  end

  # Each failed attempt is logged as an error; the log is kept out of the test output.
  @tag capture_log: true
  test "a rerun that fails on its last attempt leaves its job reported", %{project: project} do
    job = project |> reported() |> Factory.rerun_eval!("nemotron-3-nano:4b", actor: @actor)
    [rerun] = Enum.filter(steps(job), &(&1.kind == :eval_rerun))

    # No pinned environment is there, so the tool never starts and writes no report.
    runners = Application.fetch_env!(:uplift_factory, :factory_runners)
    Application.put_env(:uplift_factory, :factory_runners, Path.join(project.workspace, "no-runners"))
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_runners, runners) end)

    args = %{"primary_key" => %{"id" => rerun.id}, "job_id" => job.id}
    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args, attempt: 3, max_attempts: 3) end

    assert [%Step{finished_at: %DateTime{}, summary: %{"error" => _why}}] =
             Enum.filter(steps(job), &(&1.kind == :eval_rerun))

    assert Factory.get_job!(job.id, actor: @actor).state == :reported
  end

  test "only an operator or the machine opens an eval job or agrees its success",
       %{project: project} do
    job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    found(job, true)

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} = Factory.open_eval(project.id, @eval, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Factory.agree_eval(job, @terms, actor: actor)
    end

    job = Factory.agree_eval!(job, @terms, actor: @actor)

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} =
               Factory.review_cases(job, %{reviewed_by: "Grace"}, actor: actor)
    end

    assert [%Job{state: :awaiting_review, review: nil}] = Ash.read!(Job, actor: @actor)

  end

  # An eval job through its chain to `reported`, its build's summary naming its
  # package's folder, as the build's run would.
  defp reported(project) do
    job = project.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    found(job, true)

    job =
      job
      |> Factory.agree_eval!(@terms, actor: @actor)
      |> Factory.review_cases!(%{reviewed_by: "Grace"}, actor: @actor)

    [build] = Enum.filter(steps(job), &(&1.kind == :eval_build))
    summarise(build, %{"environment" => "environment", "module" => "eval_module"})

    job
    |> Factory.finish_build!(actor: @actor)
    |> Factory.finish_eval_baseline!(actor: @actor)
  end

  # Records what the job's case check found, as its run would.
  defp found(job, usable) do
    [check] = Enum.filter(steps(job), &(&1.kind == :case_check))
    summarise(check, %{"usable" => usable})
  end

  # Only a step's run records its summary, and running the real tools is the
  # end-to-end tests' work (eval_chain_test.exs), so this writes it straight to
  # the step's row.
  defp summarise(step, summary),
    do: UpliftFactory.Repo.update!(Ecto.Changeset.change(step, summary: summary))

  defp project(prefix, kind) do
    project = Factory.open_project!("#{prefix}-#{Ecto.UUID.generate()}", kind, actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp steps(job) do
    job.id
    |> Factory.get_job!(load: :steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end
end

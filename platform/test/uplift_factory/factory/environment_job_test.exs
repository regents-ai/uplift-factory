defmodule UpliftFactory.Factory.EnvironmentJobTest do
  # Invariant: an environment job moves only along the Environments line's chain.
  # - Opening one on a Skill or repository folder copies the folder into the
  #   project's workspace and queues its source check in the same transaction; a
  #   folder holding a file that keeps a secret is refused before anything is
  #   copied, and a refused one leaves no job, no copy and no background job.
  # - Its coverage is agreed only once its source check found the material
  #   usable, and only with the Environments line's agreement.
  # - Once agreed, it waits for tasks; each supply is copied into a folder of its
  #   own and queues the task check in the same transaction. Usable tasks queue
  #   their soundness check, tasks with findings leave it waiting for tasks again.
  # - The soundness check sends refused tasks back to waiting for tasks, reports
  #   a job with too few sound tasks with no baseline, and otherwise queues the
  #   baseline on the sound tasks with the agreed repeats and sound bar; only the
  #   machine moves the job on.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Step}
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner

  @sample Path.expand("../../../../samples/environments/csv-dedupe", __DIR__)
  @skill Path.join(@sample, "skill")
  @tasks Path.join(@sample, "tasks")
  @generated Path.expand("../../../../samples/environments/generated-csv", __DIR__)
  @image "python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90"
  @eval Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @actor %System{}
  @terms %{
    statement: "Removing duplicate CSV rows.",
    tasks: 3,
    sound_bar: 1.0,
    agreed_by: "Ada"
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    %{project: project("environment-job-test", :environment)}
  end

  test "opening an environment job copies the material in and queues its source check",
       %{project: project} do
    assert {:ok, %Job{state: :intake} = job} =
             Factory.open_environment(project.id, @skill, actor: @actor)

    copy = Path.join([project.workspace, "jobs", job.id, "intake", "source"])
    assert File.read!(Path.join(copy, "SKILL.md")) == File.read!(Path.join(@skill, "SKILL.md"))

    assert [%Step{kind: :source_check, costs_money: false} = step] = steps(job)
    assert {step.tool, step.tool_version} == {"uplift-factory-environment-check", "0.1.0"}
    assert step.inputs == %{"material" => "jobs/#{job.id}/intake/source"}

    assert_enqueued(
      worker: Run,
      queue: :factory,
      args: %{"primary_key" => %{"id" => step.id}, "job_id" => job.id}
    )
  end

  test "an environment job opens only on an environment project and a folder with no secrets",
       %{project: project} do
    eval = project("environment-job-test-eval", :eval)
    repository = Path.join(project.workspace, "repository")
    File.mkdir_p!(Path.join(repository, "config"))
    File.write!(Path.join(repository, "main.py"), "print('hello')\n")
    File.write!(Path.join(repository, ".env.example"), "TOKEN=\n")
    File.write!(Path.join([repository, "config", ".env.local"]), "")

    assert {:error, %Ash.Error.Invalid{}} =
             Factory.open_environment(eval.id, @skill, actor: @actor)

    for folder <- [repository, Path.join(project.workspace, "missing")] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.open_environment(project.id, folder, actor: @actor)
    end

    assert {:error, %Ash.Error.Invalid{}} = Factory.open_eval(project.id, @eval, actor: @actor)
    assert Ash.read!(Job, actor: @actor) == []
    refute File.exists?(Path.join(project.workspace, "jobs"))
    refute_enqueued(worker: Run)

    # A template of names without values is not a secret.
    File.rm!(Path.join([repository, "config", ".env.local"]))
    assert {:ok, %Job{}} = Factory.open_environment(project.id, repository, actor: @actor)
  end

  test "coverage is agreed only on material its check found usable, and only on this line",
       %{project: project} do
    job = Factory.open_environment!(project.id, @skill, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_environment(job, @terms, actor: @actor)

    job = Factory.finish_intake!(job, actor: @actor)
    found(job, :source_check, false)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_environment(job, @terms, actor: @actor)

    eval = project("environment-job-test-eval", :eval)

    eval_job =
      eval.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)

    found(eval_job, :case_check, true)

    assert {:error, %Ash.Error.Invalid{}} =
             Factory.agree_environment(eval_job, @terms, actor: @actor)

    found(job, :source_check, true)
    eval_terms = %{statement: "A pass.", pass_bar: 0.5, agreed_by: "Ada"}
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(job, eval_terms, actor: @actor)

    assert {:ok, %Job{state: :awaiting_tasks, coverage: coverage, success: nil}} =
             Factory.agree_environment(job, @terms, actor: @actor)

    assert %{statement: "Removing duplicate CSV rows.", tasks: 3, sound_bar: 1.0, repeats: 3} =
             coverage

    assert [%Step{kind: :source_check}] = steps(job)
  end

  test "each supply of tasks is copied in and checked; usable tasks wait for soundness",
       %{project: project} do
    job = agreed(project)
    assert {:error, %Ash.Error.Invalid{}} = Factory.supply_tasks(job, @skill, actor: @actor)

    assert {:ok, %Job{state: :task_check, tasks: tasks} = job} =
             Factory.supply_tasks(job, @tasks, actor: @actor)

    assert tasks == "jobs/#{job.id}/intake/tasks-1"

    assert project.workspace |> Path.join(tasks) |> File.ls!() |> Enum.sort() ==
             Enum.sort(File.ls!(@tasks))

    assert [_source, %Step{kind: :task_check} = check] = steps(job)
    assert {check.tool, check.tool_version} == {"harbor", "0.26.0"}
    assert check.inputs == %{"tasks" => tasks, "wanted" => 3}
    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => check.id}})
    assert {:error, %Ash.Error.Invalid{}} = Factory.supply_tasks(job, @tasks, actor: @actor)

    # Findings: the job waits for its tasks again, and the next supply has its own folder.
    found(job, :task_check, false)
    assert {:ok, %Job{state: :awaiting_tasks} = job} = Factory.refuse_tasks(job, actor: @actor)

    assert {:ok, %Job{state: :task_check, tasks: again} = job} =
             Factory.supply_tasks(job, @tasks, actor: @actor)

    assert again == "jobs/#{job.id}/intake/tasks-2"
    assert File.dir?(Path.join(project.workspace, tasks))
    assert [_source, _first, %Step{kind: :task_check, inputs: %{"tasks" => ^again}}] = steps(job)

    assert {:ok, %Job{state: :soundness} = job} = Factory.accept_tasks(job, actor: @actor)
    assert [_source, _first, _second, %Step{kind: :soundness} = soundness] = steps(job)
    assert {soundness.tool, soundness.tool_version} == {"harbor", "0.26.0"}
    assert soundness.inputs == %{"tasks" => again, "sound_bar" => 1.0}
    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => soundness.id}})
    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)
  end

  test "the soundness check sends refused tasks back, stops with too few sound tasks, or queues the baseline",
       %{project: project} do
    # Refused before anything started: the job waits for its tasks again.
    job = soundness(project)
    assert {:ok, %Job{state: :awaiting_tasks}} = by_the_machine(job, &Factory.refuse_tasks/2)

    # Too few sound tasks: the job is reported, with no baseline.
    job = soundness(project)
    assert {:ok, %Job{state: :reported} = job} = by_the_machine(job, &Factory.stop_soundness/2)
    refute Enum.any?(steps(job), &(&1.kind == :environment_baseline))

    # Enough: the baseline is queued on the sound tasks, with the agreed repeats and sound bar.
    job = soundness(project)
    sound = ["dedupe-by-key", "dedupe-exact"]
    step = job |> steps() |> Enum.filter(&(&1.kind == :soundness)) |> List.last()
    UpliftFactory.Repo.update!(Ecto.Changeset.change(step, summary: %{"sound_tasks" => sound}))

    assert {:ok, %Job{state: :environment_baseline} = job} =
             by_the_machine(job, &Factory.finish_soundness/2)

    baseline = job |> steps() |> List.last()
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    assert %Step{kind: :environment_baseline, tool: "harbor", tool_version: "0.26.0"} = baseline

    assert baseline.inputs == %{
             "tasks" => job.tasks,
             "sound_tasks" => sound,
             "soundness" => Path.join(Step.Run.folder(step), "soundness.json"),
             "repeats" => 3,
             "mode" => "one_reply",
             "pass_bar" => 1.0,
             "model" => ollama[:model],
             "ollama" => ollama[:address]
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => baseline.id}})

    assert {:ok, %Job{state: :reported}} =
             by_the_machine(job, &Factory.finish_environment_baseline/2)
  end

  test "generation queues the common Harbor checks and freezes the agreed baseline mode",
       %{project: project} do
    job =
      project.id
      |> Factory.open_environment!(@generated, actor: @actor)
      |> Factory.finish_intake!(actor: @actor)

    found(job, :source_check, true)

    job =
      Factory.agree_environment!(job, Map.put(@terms, :baseline_mode, :multi_turn), actor: @actor)

    assert job.coverage.baseline_mode == :multi_turn

    assert {:ok, %Job{state: :task_generation} = job} =
             Factory.generate_tasks(job, @image, actor: @actor)

    generation = List.last(steps(job))
    assert generation.inputs["image"] == @image
    assert generation.inputs["wanted"] == 3
    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => generation.id}})
    assert {:error, %Ash.Error.Invalid{}} = Factory.supply_tasks(job, @tasks, actor: @actor)

    found(job, :task_generation, true)
    UpliftFactory.Factory.TaskGeneration.finish(job)
    job = Factory.get_job!(job.id, actor: @actor)
    assert job.state == :task_check
    assert job.tasks == "#{Step.Run.folder(generation)}/tasks"
    assert %Step{kind: :task_check, inputs: %{"tasks" => tasks}} = List.last(steps(job))
    assert tasks == job.tasks
  end

  test "only an operator or the machine opens an environment job, agrees it or supplies tasks",
       %{project: project} do
    job = agreed(project)

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} =
               Factory.open_environment(project.id, @skill, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} = Factory.supply_tasks(job, @tasks, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Factory.generate_tasks(job, @image, actor: actor)
    end

    assert [%Job{state: :awaiting_tasks, tasks: nil}] = Ash.read!(Job, actor: @actor)
  end

  defp agreed(project) do
    job =
      project.id
      |> Factory.open_environment!(@skill, actor: @actor)
      |> Factory.finish_intake!(actor: @actor)

    found(job, :source_check, true)
    Factory.agree_environment!(job, @terms, actor: @actor)
  end

  # Moves the job as only the machine may: no one signed out or signed in moves it.
  defp by_the_machine(job, move) do
    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} = move.(job, actor: actor)
    end

    move.(job, actor: @actor)
  end

  # A job whose supplied tasks were found usable, waiting on its soundness check.
  defp soundness(project) do
    job = project |> agreed() |> Factory.supply_tasks!(@tasks, actor: @actor)
    found(job, :task_check, true)
    Factory.accept_tasks!(job, actor: @actor)
  end

  # Records what the job's latest check of `kind` found, as its run would. Only a
  # step's run records its summary, and running the real tools is the end-to-end
  # tests' work (environment_chain_test.exs), so this writes it straight to the
  # step's row.
  defp found(job, kind, usable) do
    step = job |> steps() |> Enum.filter(&(&1.kind == kind)) |> List.last()
    UpliftFactory.Repo.update!(Ecto.Changeset.change(step, summary: %{"usable" => usable}))
  end

  defp project(prefix, kind) do
    project =
      Factory.open_project!("#{prefix}-#{Ecto.UUID.generate()}", kind, Owner.params(),
        actor: @actor
      )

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

defmodule UpliftFactory.Factory.ModelJobTest do
  # Invariant: a model job moves only along the Models line's chain, and its
  # held-out cases never reach a step that prepares training.
  # - It opens on an eval folder, or on the cases of a reported eval job less
  #   the cases its review rejected, only for a model project; its intake is the
  #   Evals line's check, then its qualification against the thresholds.
  # - Its success is agreed only on cases found fit, with a reference other than
  #   the candidate and a split leaving enough cases on both sides; the split is
  #   recorded once, the same for the same job, and copied into two folders.
  # - Each step moves the job on and queues the next in the same transaction:
  #   baseline, training environment, training plan, then it waits for a person
  #   to approve training. No step it queues costs money, and a costly step is
  #   refused while the project's spend cap is nothing.
  # - Only an operator or the machine opens one or agrees its success.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Qualify, Step}
  alias UpliftFactory.Factory.Step.{Kind, Workers.Run}
  alias UpliftFactory.Owner

  @sample Path.expand("../../../../samples/models/expense-categories", __DIR__)
  @eval Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @actor %System{}
  @terms %{
    statement: "The small model files each line as the finance team does.",
    candidate_model: "nemotron-3-nano:4b",
    candidate_weights: "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
    reference_model: "gpt-oss:120b",
    training_bar: 0.1,
    replacement_bar: 0.9,
    held_out: 0.3,
    agreed_by: "Ada"
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    %{project: project("model-job-test", :model)}
  end

  test "opening a model job copies the cases in and queues the Evals line's check",
       %{project: project} do
    assert {:ok, %Job{state: :intake, eval_job_id: nil} = job} =
             Factory.open_model(project.id, @sample, actor: @actor)

    assert cases(project, "jobs/#{job.id}/intake/eval") == File.ls!(Path.join(@sample, "cases")) |> Enum.sort()
    assert [%Step{kind: :model_intake, costs_money: false} = step] = steps(job)
    assert step.inputs == %{"material" => "jobs/#{job.id}/intake/eval", "min_cases" => 10}
    assert {step.tool, step.tool_version} == {"uplift-factory-eval-build", "0.1.0"}
    assert_enqueued(worker: Run, queue: :factory, args: %{"primary_key" => %{"id" => step.id}})

    eval = project("model-job-test-eval", :eval)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_model(eval.id, @sample, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_model(project.id, project.workspace, actor: @actor)
    refute File.exists?(Path.join(eval.workspace, "jobs"))
  end

  test "a model job takes a reported eval job's cases, less those its review rejected",
       %{project: project} do
    eval = project("model-job-test-eval", :eval)
    eval_job = reviewed_eval(eval)

    # Not reported yet: its cases are not taken.
    assert {:error, %Ash.Error.Invalid{}} =
             Factory.open_model_from_eval(project.id, eval_job.id, actor: @actor)

    eval_job = reported(eval_job)

    assert {:error, %Ash.Error.Invalid{}} = Factory.open_model_from_eval(eval.id, eval_job.id, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_model_from_eval(project.id, Ecto.UUID.generate(), actor: @actor)
    refute File.exists?(Path.join(project.workspace, "jobs"))

    assert {:ok, %Job{state: :intake, eval_job_id: eval_job_id} = job} =
             Factory.open_model_from_eval(project.id, eval_job.id, actor: @actor)

    assert eval_job_id == eval_job.id
    copy = "jobs/#{job.id}/intake/eval"
    assert cases(project, copy) == (File.ls!(Path.join(@eval, "cases")) -- ["dark-mode.json"]) |> Enum.sort()

    assert File.read!(Path.join([project.workspace, copy, "description.md"])) ==
             File.read!(Path.join(@eval, "description.md"))

    assert [%Step{kind: :model_intake}] = steps(job)
    assert {:error, %Ash.Error.Invalid{}} = Factory.open_model_from_eval(project.id, job.id, actor: @actor)
  end

  test "the intake moves a model job to its qualification, against the thresholds",
       %{project: project} do
    job = Factory.open_model!(project.id, @sample, actor: @actor)
    summarise(step(job, :model_intake), %{"usable" => true})

    assert {:ok, %Job{state: :qualify} = job} = Factory.finish_model_intake(job, actor: @actor)

    qualify = step(job, :qualify)
    intake = step(job, :model_intake)

    assert qualify.inputs ==
             Map.merge(Qualify.thresholds(), %{
               "material" => "jobs/#{job.id}/intake/eval",
               "intake" => Path.join(Step.Run.folder(intake), "intake.json")
             })

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => qualify.id}})
    assert {:ok, %Job{state: :awaiting_success}} = Factory.finish_qualify(job, actor: @actor)
  end

  test "a model job's success is agreed only on fit cases, a second model and enough on both sides",
       %{project: project} do
    job = qualified(project, false)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_model(job, @terms, actor: @actor)

    job = qualified(project, true)

    refusals = [
      %{@terms | reference_model: @terms.candidate_model},
      # 18 held out leaves 18 for training, fewer than 20.
      %{@terms | held_out: 0.5},
      # 7 held out is fewer than 10.
      %{@terms | held_out: 0.2},
      %{@terms | candidate_weights: "not a repository"},
      %{@terms | training_bar: 1.5}
    ]

    for terms <- refusals,
        do: assert({:error, %Ash.Error.Invalid{}} = Factory.agree_model(job, terms, actor: @actor))

    assert %Job{state: :awaiting_success, model_success: nil} = Factory.get_job!(job.id, actor: @actor)
    refute File.exists?(Path.join([project.workspace, "jobs", job.id, "intake", "training"]))

    eval = project("model-job-test-eval", :eval)
    eval_job = eval.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_model(eval_job, @terms, actor: @actor)
  end

  test "agreeing splits the cases once and queues the baseline on the held-out cases alone",
       %{project: project} do
    job = qualified(project, true)

    assert {:ok, %Job{state: :model_baseline, model_success: success} = job} =
             Factory.agree_model(job, @terms, actor: @actor)

    all = @sample |> Path.join("cases") |> File.ls!() |> Enum.map(&Path.basename(&1, ".json")) |> Enum.sort()
    assert length(success.held_out_cases) == 11
    assert length(success.training_cases) == 25
    assert Enum.sort(success.training_cases ++ success.held_out_cases) == all
    assert MapSet.disjoint?(MapSet.new(success.training_cases), MapSet.new(success.held_out_cases))
    assert %{repeats: 3, candidate_weights: "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16", agreed_by: "Ada"} = success

    assert ids(project, "jobs/#{job.id}/intake/training/cases") == success.training_cases
    assert ids(project, "jobs/#{job.id}/intake/held-out/cases") == success.held_out_cases

    baseline = step(job, :model_baseline)

    assert baseline.inputs == %{
             "held_out" => "jobs/#{job.id}/intake/held-out/cases",
             "candidate" => "nemotron-3-nano:4b",
             "reference" => "gpt-oss:120b",
             "repeats" => 3,
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => baseline.id}})

    # Made once: a second agreement is refused and the split stays.
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_model(job, @terms, actor: @actor)
    assert Factory.get_job!(job.id, actor: @actor).model_success.held_out_cases == success.held_out_cases

    # The same job and cases split the same way, whoever agrees.
    other = qualified(project, true)
    agreed = Factory.agree_model!(other, %{@terms | agreed_by: "Grace"}, actor: @actor)
    assert length(agreed.model_success.held_out_cases) == 11
    assert split_again(other.id, all) == agreed.model_success.held_out_cases
  end

  test "the held-out cases are never given to the steps that prepare training",
       %{project: project} do
    job = project |> qualified(true) |> Factory.agree_model!(@terms, actor: @actor)
    held_out = job.model_success.held_out_cases

    assert {:ok, %Job{state: :training_package} = job} = Factory.finish_model_baseline(job, actor: @actor)
    package = step(job, :training_package)

    assert package.inputs == %{
             "material" => "jobs/#{job.id}/intake/training",
             "rejected" => [],
             "package" => project.name <> "-train",
             "statement" => @terms.statement
           }

    assert {:ok, %Job{state: :training_plan} = job} = Factory.finish_training_package(job, actor: @actor)
    plan = step(job, :training_plan)

    assert plan.inputs == %{
             "training" => "jobs/#{job.id}/intake/training",
             "model" => "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
             "run_name" => project.name <> "-sft"
           }

    for step <- [package, plan] do
      args = Kind.runner(step.kind).args(step.inputs, project.workspace, project.workspace)
      given = Map.values(step.inputs) ++ args

      refute Enum.any?(given, &(to_string(&1) =~ "held-out"))
      refute Enum.any?(given, fn value -> Enum.any?(held_out, &(to_string(value) =~ &1)) end)
    end

    training = Path.join([project.workspace, "jobs", job.id, "intake", "training"])
    assert MapSet.disjoint?(MapSet.new(ids(project, Path.relative_to(training, project.workspace) <> "/cases")), MapSet.new(held_out))
    assert File.ls!(training) |> Enum.sort() == ["cases", "description.md"]

    assert {:ok, %Job{state: :awaiting_training_approval} = job} =
             Factory.finish_training_plan(job, actor: @actor)

    assert Enum.map(steps(job), & &1.kind) ==
             [:model_intake, :qualify, :model_baseline, :training_package, :training_plan]

    refute Enum.any?(steps(job), & &1.costs_money)
  end

  test "a costly step on a model job waiting for training approval is refused by the spend cap",
       %{project: project} do
    job = waiting_for_approval(project)
    assert project.spend_cap_cents == 0

    assert {:error, %Ash.Error.Invalid{}} =
             Factory.queue_step(
               %{
                 job_id: job.id,
                 kind: :training_plan,
                 tool: "prime-rl",
                 tool_version: "0.10.0",
                 # One request of at most 100 cents.
                 inputs: %{
                   "improver" => %{"price" => %{"prompt" => "0", "completion" => "1000000"}},
                   "limit" => %{"calls" => 1, "prompt_tokens" => 0, "completion_tokens" => 100}
                 },
                 costs_money: true,
                 estimate_cents: 100
               },
               actor: @actor
             )

    assert length(steps(job)) == 5
    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)
  end

  test "only an operator or the machine opens a model job or agrees its success, and only the machine moves it on",
       %{project: project} do
    job = qualified(project, true)
    eval_job = "model-job-test-eval" |> project(:eval) |> reviewed_eval() |> reported()

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} = Factory.open_model(project.id, @sample, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} =
               Factory.open_model_from_eval(project.id, eval_job.id, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} = Factory.agree_model(job, @terms, actor: actor)
    end

    assert %Job{state: :awaiting_success, model_success: nil} = Factory.get_job!(job.id, actor: @actor)

    # Only a step's own job moves a model job on.
    planning =
      project
      |> qualified(true)
      |> Factory.agree_model!(@terms, actor: @actor)
      |> Factory.finish_model_baseline!(actor: @actor)
      |> Factory.finish_training_package!(actor: @actor)

    for actor <- [nil, %UpliftFactory.Actors.Human{human_account_id: 1}] do
      assert {:error, %Ash.Error.Forbidden{}} = Factory.finish_training_plan(planning, actor: actor)
    end
  end

  # An eval job with its case check's summary, agreed and reviewed, one case rejected.
  defp reviewed_eval(eval) do
    job = eval.id |> Factory.open_eval!(@eval, actor: @actor) |> Factory.finish_intake!(actor: @actor)
    summarise(step(job, :case_check), %{"usable" => true})

    job
    |> Factory.agree_eval!(%{statement: "The label.", pass_bar: 0.9, agreed_by: "Ada"}, actor: @actor)
    |> Factory.review_cases!(%{reviewed_by: "Grace", rejected: ["dark-mode"]}, actor: @actor)
  end

  defp reported(eval_job) do
    summarise(step(eval_job, :eval_build), %{"environment" => "environment", "module" => "eval_module"})
    eval_job |> Factory.finish_build!(actor: @actor) |> Factory.finish_eval_baseline!(actor: @actor)
  end

  # A model job through its intake and qualification, its qualification's
  # summary saying whether the sample's 36 cases are fit, as its run would.
  defp qualified(project, fit) do
    job =
      project.id
      |> Factory.open_model!(@sample, actor: @actor)
      |> Factory.finish_model_intake!(actor: @actor)

    summarise(step(job, :qualify), %{"fit" => fit, "facts" => %{"cases" => 36}})
    Factory.finish_qualify!(job, actor: @actor)
  end

  defp waiting_for_approval(project) do
    project
    |> qualified(true)
    |> Factory.agree_model!(@terms, actor: @actor)
    |> Factory.finish_model_baseline!(actor: @actor)
    |> Factory.finish_training_package!(actor: @actor)
    |> Factory.finish_training_plan!(actor: @actor)
  end

  # The split as the agreement documents it: cases ordered by the sha256 of the
  # job's id and theirs, the first 11 held out.
  defp split_again(job_id, ids) do
    ids |> Enum.sort_by(&:crypto.hash(:sha256, job_id <> ":" <> &1)) |> Enum.take(11) |> Enum.sort()
  end

  # Only a step's run records its summary, and running the real tools is the
  # end-to-end tests' work (model_chain_test.exs), so this writes it straight to
  # the step's row.
  defp summarise(step, summary),
    do: UpliftFactory.Repo.update!(Ecto.Changeset.change(step, summary: summary))

  defp cases(project, folder), do: project.workspace |> Path.join(folder) |> Path.join("cases") |> File.ls!() |> Enum.sort()

  defp ids(project, folder),
    do: project.workspace |> Path.join(folder) |> File.ls!() |> Enum.map(&Path.basename(&1, ".json")) |> Enum.sort()

  defp project(prefix, kind) do
    project = Factory.open_project!("#{prefix}-#{Ecto.UUID.generate()}", kind, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp step(job, kind), do: job |> steps() |> Enum.find(&(&1.kind == kind))

  defp steps(job) do
    job.id
    |> Factory.get_job!(load: :steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end
end

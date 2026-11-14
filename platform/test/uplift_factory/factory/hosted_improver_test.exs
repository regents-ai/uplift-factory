defmodule UpliftFactory.Factory.HostedImproverTest do
  # Invariant: a Skill job may agree a hosted improver, one that needs a key,
  # with no other change than naming it, and nothing paid is ever called here:
  # the hosted improver is a stub on this machine (`UpliftFactory.ImproverStub`)
  # that answers only its made-up key.
  # - The agreement is refused, and nothing runs, when the improver's key is not
  #   set, when the factory has no price for its model, or when its address
  #   carries a user name or password. The key itself is kept nowhere: the job
  #   keeps the name of the variable that holds it.
  # - A revision step that costs money is queued only within its project's
  #   spend cap, holding its allowance; refused by the cap, it goes ahead once
  #   an operator raises the cap.
  # - The plain rewrite asks the improver with its key, and costs its tokens at
  #   its price, within its allowance; the key is in nothing it wrote. Without
  #   the key when it runs, it fails saying so.
  # - A measuring step's tool never sees the key's variable.
  # - The package's report names the improver's model, and its cost counts the
  #   improver's tokens; the package holds neither the key, nor its variable's
  #   name, nor the improver's address.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Improver, Job, Measurement, Package, Step}
  alias UpliftFactory.{ImproverStub, Owner, PlannedBaseline, StepJobs}

  @actor %UpliftFactory.Actors.System{}
  @key_env "HOSTED_IMPROVER_TEST_KEY"
  @key "made-up-key-not-a-real-one"
  @model "stub-improver-1"
  # Cents per million tokens: made up, so the improver's tokens cost something.
  @price %{prompt: "300", completion: "1500"}
  @skill "---\nname: release-slug\ndescription: Turns a release title into its slug.\n---\n\nRevised by the stub.\n"
  @probe Path.expand("../../support/runners/probe", __DIR__)

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    address = ImproverStub.start!(key: @key, model: @model, skill: @skill)

    put_env(:factory_improvers, fn improvers ->
      Map.put(improvers, "hosted", %{
        protocol: :openai_compatible,
        address: address,
        model: @model,
        key_env: @key_env,
        thinking_tokens: 6144,
        time_limits: %{rewrite: :timer.minutes(25), improvement: :timer.minutes(45)},
        temperature: 0.7,
        top_p: nil,
        seed: nil
      })
    end)

    put_env(:factory_prices, &Map.put(&1, @model, @price))
    System.put_env(@key_env, @key)
    on_exit(fn -> System.delete_env(@key_env) end)
    %{address: address, project: project(10_000)}
  end

  test "a hosted improver is agreed only with its key set, its price known and an address without credentials",
       %{project: project, address: address} do
    job = project.id |> Factory.open_skill!(PlannedBaseline.skill(), actor: @actor) |> Factory.finish_intake!(actor: @actor)

    System.delete_env(@key_env)
    assert refused(job) =~ "The improver's key is not set: #{@key_env}"

    System.put_env(@key_env, @key)
    put_env(:factory_prices, &Map.delete(&1, @model))
    assert refused(job) =~ "The factory has no price for #{@model}"

    put_env(:factory_prices, &Map.put(&1, @model, @price))
    put_env(:factory_improvers, &put_in(&1, ["hosted", :address], String.replace(address, "//", "//user:secret@")))
    assert refused(job) =~ "no user name or password"

    assert %Job{state: :awaiting_success, skill_terms: nil} = Factory.get_job!(job.id, actor: @actor)
    assert [%Step{kind: :skill_check}] = steps(job)

    put_env(:factory_improvers, &put_in(&1, ["hosted", :address], address))
    job = Factory.agree_skill!(job, hosted(), actor: @actor)

    assert %{name: "hosted", address: ^address, model: @model, key_env: @key_env, temperature: 0.7, top_p: nil, seed: nil} =
             Map.from_struct(job.skill_terms.improver)

    refute inspect(job) =~ @key
  end

  # The baseline's completion is tried again after the refusal; the log is kept out of the test output.
  @tag capture_log: true
  test "a revision refused by the spend cap goes ahead once the cap is raised", %{project: project} do
    {job, baseline} = measured_baseline(project)
    rewrite = Factory.get_job!(job.id, actor: @actor) |> rewrite_estimate()

    # Less than a cent short of the rewrite's estimate: the baseline's completion
    # cannot move the job on to it, and is to be tried again.
    short = rewrite |> Decimal.round(0, :floor) |> Decimal.to_integer()
    assert {:ok, project} = Factory.set_spend_cap(project, short, actor: @actor)
    error = assert_raise Ash.Error.Invalid, fn -> complete(baseline, 1) end
    assert Exception.message(error) =~ "spend cap does not cover even one of this step's requests"
    assert %Job{state: :baseline} = Factory.get_job!(job.id, actor: @actor)
    refute_received {:improver_stub, _method, _path, _authorization}

    # Raised by the operator before the next try, the cap covers it: the rewrite
    # is queued, allowed and holding its whole estimate, and runs; the cap then
    # covers SkillOpt's revision too.
    assert {:ok, project} = Factory.set_spend_cap(project, 10_000, actor: @actor)
    assert {:ok, _baseline} = complete(baseline, 2)
    job = Factory.get_job!(job.id, actor: @actor)
    step = PlannedBaseline.step(job, :rewrite)

    assert %Step{costs_money: true} = step
    assert Decimal.equal?(step.estimate_cents, rewrite)
    assert Decimal.equal?(step.allowance_cents, rewrite)
    assert Decimal.equal?(held(project), rewrite)

    :ok = StepJobs.run!(step)
    assert_received {:improver_stub, "POST", "/v1/chat/completions", ["Bearer " <> @key]}
    assert %Job{state: :improvement} = Factory.get_job!(job.id, actor: @actor)
    assert Decimal.equal?(PlannedBaseline.step(job, :rewrite).cost_cents, Decimal.new("1.56"))
    improvement = PlannedBaseline.step(job, :improvement)
    assert Decimal.equal?(improvement.allowance_cents, improvement.estimate_cents)
    assert Decimal.equal?(held(project), improvement.allowance_cents)
  end

  @tag capture_log: true
  test "a revision the spend cap still refuses at the baseline's last try fails its job", %{project: project} do
    {job, baseline} = measured_baseline(project)
    assert {:ok, _project} = Factory.set_spend_cap(project, 1, actor: @actor)

    assert_raise Ash.Error.Invalid, fn -> complete(baseline, 3) end
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    assert PlannedBaseline.step(job, :baseline).summary["error"] =~ "spend cap does not cover even one of this step's requests"
    refute_received {:improver_stub, _method, _path, _authorization}
  end

  test "the plain rewrite asks the hosted improver with its key and costs its tokens at its price",
       %{project: project} do
    job = project |> PlannedBaseline.agreed!(hosted()) |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)
    :ok = job |> PlannedBaseline.step(:rewrite) |> StepJobs.run!()

    # The improver was checked for its model, then asked once, each time with the key.
    assert_received {:improver_stub, "GET", "/v1/models", ["Bearer " <> @key]}
    assert_received {:improver_stub, "POST", "/v1/chat/completions", ["Bearer " <> @key]}
    refute_received {:improver_stub, _method, _path, _authorization}

    step = PlannedBaseline.step(job, :rewrite)
    {prompt, completion} = ImproverStub.tokens()
    limit = step.inputs["limit"]["completion_tokens"]
    tokens = %{"prompt_tokens" => prompt, "completion_tokens" => completion}

    assert step.summary["improver"] == %{
             "model" => @model,
             "settings" => %{"temperature" => 0.7, "max_tokens" => limit},
             "tokens" => Map.put(tokens, "calls", 1),
             "allowance" => %{
               "cents" => step.allowance_cents |> Decimal.normalize() |> Decimal.to_string(:normal),
               "spent_cents" => "1.56",
               "sent" => 1,
               "refused" => 0
             },
             "requests" => [%{"max_tokens" => limit, "tokens" => tokens, "worst_case" => []}]
           }

    # 1200 prompt tokens at 300 cents a million and 800 completion tokens at 1500: 1.56 cents.
    assert Decimal.equal?(step.cost_cents, Decimal.new("1.56"))
    assert Decimal.equal?(Factory.get_job!(job.id, load: :cost_cents, actor: @actor).cost_cents, Decimal.new("1.56"))
    assert File.read!(Path.join([project.workspace, Step.Run.folder(step), "rewrite", "SKILL.md"])) == @skill

    # The key is in nothing the step kept.
    refute inspect(step) =~ @key
    for file <- written(project, step), do: refute(File.read!(file) =~ @key)
  end

  @tag capture_log: true
  test "a rewrite whose key is gone when it runs fails saying so, at its first try, costing nothing", %{project: project} do
    job = project |> PlannedBaseline.agreed!(hosted()) |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)
    System.delete_env(@key_env)

    assert {:ok, %Step{}} = perform_job(Step.Workers.Run, args(PlannedBaseline.step(job, :rewrite)))

    refute_received {:improver_stub, _method, _path, _authorization}
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    step = PlannedBaseline.step(job, :rewrite)
    assert step.summary["error"] =~ "The improver's key is not set: #{@key_env}"
    assert Decimal.equal?(step.cost_cents, 0)
  end

  @tag tmp_dir: true
  test "a measuring step's tool never sees the improver's key", %{project: project, tmp_dir: tmp_dir} do
    job = project |> PlannedBaseline.agreed!(hosted()) |> PlannedBaseline.checked!()
    {_step, [attempt | _attempts]} = PlannedBaseline.plan_step!(project, PlannedBaseline.step(job, :baseline))
    stand_in_measure(tmp_dir)

    assert {:ok, %Attempt{}} = perform_job(Attempt.Workers.Start, args(attempt))
    assert {:ok, %Attempt{}} = perform_job(Attempt.Workers.Run, args(attempt))

    seen = [project.workspace, Attempt.Run.folder(attempt), "env.json"] |> Path.join() |> File.read!() |> Jason.decode!()
    assert Map.has_key?(seen, "PATH")
    refute Map.has_key?(seen, @key_env)
    refute seen |> Map.values() |> Enum.any?(&(&1 =~ @key))
  end

  test "the package's report names the hosted improver's model and counts its cost, and holds nothing of its key or address",
       %{project: project, address: address} do
    job = project |> PlannedBaseline.agreed!(hosted()) |> PlannedBaseline.checked!()
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :baseline), &(&1.arm == "with_skill"))
    job = PlannedBaseline.revised!(project, Factory.get_job!(job.id, actor: @actor))
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :selection), &(&1.arm == "rewrite"))
    job = Factory.get_job!(job.id, actor: @actor)
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :final_test), &(&1.arm == "rewrite"))

    assert {:ok, package} = Factory.build_package(job.id, actor: @actor)
    archive = project.workspace |> Path.join(package.path) |> File.read!()
    name = Package.name(Factory.get_job!(job.id, load: :project, actor: @actor))
    {:ok, entries} = :erl_tar.extract({:binary, archive}, [:compressed, :memory])
    files = Map.new(entries, fn {entry, data} -> {entry |> List.to_string() |> String.trim_leading(name <> "/"), data} end)

    assert files["report.md"] =~ "A plain rewrite: #{@model}, asked once"
    assert files["report.md"] =~ "The two revisions asked #{@model} 11 times."

    # The revisions' improver tokens at its price: the rewrite's 100 and 200,
    # SkillOpt's optimiser's 1000 and 2000; the tested model on this machine costs nothing.
    cost = Decimal.add(cost(100, 200), cost(1000, 2000))
    assert Decimal.equal?(Decimal.new(Jason.decode!(files["manifest.json"])["summary"]["cost_cents"]), cost)

    tar = :zlib.gunzip(archive)
    for secret <- [@key, @key_env, address], do: refute(tar =~ secret)
  end

  # A hosted job's baseline planned, each attempt finished, waiting for its
  # completion: the job and the step.
  defp measured_baseline(project) do
    job = project |> PlannedBaseline.agreed!(hosted()) |> PlannedBaseline.checked!()
    {baseline, attempts} = PlannedBaseline.plan_step!(project, PlannedBaseline.step(job, :baseline))
    for attempt <- attempts, do: PlannedBaseline.finish!(attempt, attempt.arm == "with_skill")
    {job, baseline}
  end

  # The baseline's completion, as its background job's `try` of three runs it.
  defp complete(step, try), do: perform_job(Step.Workers.Complete, args(step), attempt: try, max_attempts: 3)

  # The rewrite's estimate, were it queued now: one request at its limits, at the improver's price.
  defp rewrite_estimate(job), do: job |> Factory.Rewrite.inputs() |> Improver.estimate()

  defp cost(prompt, completion),
    do: Measurement.cost(%{"price" => %{"prompt" => @price.prompt, "completion" => @price.completion}}, prompt, completion)

  defp hosted, do: Map.put(PlannedBaseline.terms(), :improver, "hosted")

  defp refused(job) do
    assert {:error, %Ash.Error.Invalid{} = error} = Factory.agree_skill(job, hosted(), actor: @actor)
    Exception.message(error)
  end

  # Every file in the step's own folder.
  defp written(project, step),
    do: [project.workspace, Step.Run.folder(step), "**"] |> Path.join() |> Path.wildcard(match_dot: true) |> Enum.filter(&File.regular?/1)

  # A measuring tool standing in for the real one, in `tmp_dir`: the probe's
  # environment with a `measure.py` that writes the environment it was given
  # beside its report, and a solved attempt as its report.
  defp stand_in_measure(tmp_dir) do
    measure = Path.join([tmp_dir, "runners", "measure"])
    File.mkdir_p!(measure)
    for file <- ~w(pyproject.toml uv.lock), do: File.cp!(Path.join(@probe, file), Path.join(measure, file))

    report =
      Jason.encode!(%{
        reply: "an-answer",
        answer: "an-answer",
        reward: 1.0,
        solved: true,
        weights: PlannedBaseline.weights(),
        prompt_tokens: 1,
        completion_tokens: 1,
        error: nil
      })

    File.write!(Path.join(measure, "measure.py"), """
    import json, os, sys
    report = sys.argv[sys.argv.index("--report") + 1]
    with open(os.path.join(os.path.dirname(os.path.abspath(report)), "env.json"), "w") as out:
        json.dump(dict(os.environ), out)
    with open(report, "w") as out:
        out.write(#{inspect(report)})
    """)

    put_env(:factory_runners, fn _runners -> Path.dirname(measure) end)
  end

  # Changes the application's `key` with `change` for this test alone.
  defp put_env(key, change) do
    previous = Application.fetch_env!(:uplift_factory, key)
    Application.put_env(:uplift_factory, key, change.(previous))
    on_exit(fn -> Application.put_env(:uplift_factory, key, previous) end)
  end

  defp project(spend_cap_cents) do
    name = "hosted-improver-test-#{Ecto.UUID.generate()}"
    project = Factory.open_project!(name, :skill, Owner.params(%{spend_cap_cents: spend_cap_cents}), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp held(project),
    do: Ash.get!(Factory.Project, project.id, load: :held_cents, actor: @actor).held_cents

  defp steps(job) do
    job.id
    |> Factory.get_job!(load: :steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end

  defp args(%{job_id: job_id, id: id}), do: %{"primary_key" => %{"id" => id}, "job_id" => job_id}
end

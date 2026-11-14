defmodule UpliftFactory.Factory.ChainTest do
  # Invariant: once success is agreed, a Skill job runs end to end through the
  # job queue against the model Ollama serves on this machine, to its report.
  # - The scoring check scores every case of the three sets with no model; a
  #   case whose wrong answer scores as passing holds the job until it is fixed,
  #   and the check run again lets the job on.
  # - The baseline asks each working case the agreed number of times without the
  #   Skill and as many with it, and compares the arms.
  # - The plain rewrite and SkillOpt's improvement each write their revision into
  #   their own folder, from the working cases alone; the Skill the job took in
  #   is unchanged.
  # - The selection measures the candidates not refused for copying the working
  #   cases on the selection cases and selects by the agreed rule; the final test measures the selected Skill and
  #   the original on the final cases, gives the verdict by the agreed rule, says
  #   whether the selected Skill met the pass bar, and writes the report; the
  #   job is then reported.
  # - Every measurement samples with the model's own defaults and records them,
  #   with the repeats; each is one attempt for each case, arm and repeat, each
  #   its own background job, and its step's numbers are its attempts'.
  # - Each attempt costs its recorded tokens at its model's price; each revision
  #   its improver's tokens, the same model's, within its allowance and its
  #   estimate; and the job's cost is theirs together.
  # - Every file a step left is kept as an artifact with its sha256 and size, and
  #   none names a folder of this machine.
  # - The report command gives the report's and the selected Skill's full paths.
  # - The job's package, unpacked into an empty folder of its own, repeats the
  #   final test with uv and Ollama alone, as its README says, and its chance
  #   test and verdict are the factory's on its own numbers.
  # Without Ollama, or without its model, the step fails naming what is missing,
  # and its job with it.
  #
  # Runs the real, pinned Verifiers and SkillOpt against local Ollama, so only
  # when asked for: with the wheels in this machine's uv cache (`uv sync --frozen`
  # in `runners/measure` and `runners/skill_improvement`), Ollama running
  # and `nemotron-3-nano:4b` pulled, `mix test --include ollama`.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.ReportCommand
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, CopiedCases, FinalTest, Improver, Measurement, Selection, Step}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline
  alias UpliftFactory.StepJobs

  @moduletag :ollama
  @moduletag timeout: :timer.minutes(120)

  @skill Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @cases Path.expand("../../../../samples/skill-cases/release-slug", __DIR__)
  @broken "why-tests-fail"
  @pass_bar 0.8
  @repeats 2
  @settings %{
    "temperature" => 1.0,
    "top_p" => 0.95,
    "max_tokens" => 4096,
    "thinking" => true,
    "repeats" => @repeats
  }
  # Nothing is paid: a price for the local model, so each attempt and each
  # revision by the local improver holds and costs something within the
  # project's spend cap.
  @price %{prompt: "100", completion: "200"}
  @actor %System{}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(120)
      )

    prices = Application.fetch_env!(:uplift_factory, :factory_prices)
    model = Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    Application.put_env(:uplift_factory, :factory_prices, %{model => @price})
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_prices, prices) end)

    project =
      Factory.open_project!(
        "chain-test-#{Ecto.UUID.generate()}",
        :skill,
        Owner.params(%{spend_cap_cents: 10_000}),
        actor: @actor
      )

    on_exit(fn -> File.rm_rf!(project.workspace) end)

    # The Skill check has its own end-to-end test; this one starts after it.
    job =
      project.id
      |> Factory.open_skill!(@skill, actor: @actor)
      |> Factory.finish_intake!(actor: @actor)

    %{project: project, job: job}
  end

  test "a Skill job runs from its scoring check to its report", %{project: project, job: job} do
    # One case's wrong answer is its right one, so its score cannot tell them apart.
    cases = Path.join(project.workspace, "cases")
    File.cp_r!(@cases, cases)
    broken = Path.join(cases, @broken <> ".json")
    %{"wrong" => wrong} = case_file = broken |> File.read!() |> Jason.decode!()
    File.write!(broken, Jason.encode!(%{case_file | "wrong" => case_file["answer"]}))

    job = agree(job, cases)
    terms = job.skill_terms
    check = run(job, :scoring_check)
    assert Factory.get_job!(job.id, actor: @actor).state == :awaiting_cases
    assert check.summary["sets"] == %{"working" => 12, "selection" => 4, "final" => 4}
    assert [%{"case" => @broken, "problems" => [_problem]}] = check.summary["failing"]

    job =
      Factory.revise_cases!(
        Factory.get_job!(job.id, actor: @actor),
        %{fixes: %{@broken => %{"wrong" => wrong}}, revised_by: "Ada"},
        actor: @actor
      )

    assert run(job, :scoring_check).summary["failing"] == []

    baseline = run(job, :baseline)
    rewrite = run(job, :rewrite)
    improvement = run(job, :improvement)
    selection = run(job, :selection)
    final = run(job, :final_test)

    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    # The baseline: both arms on the working cases.
    assert baseline.summary["tasks"] == %{"working" => 12}
    assert_scores(baseline.summary, ~w(without_skill with_skill), %{"working" => terms.working})
    assert_compared(baseline.summary, "working", ~w(without_skill with_skill))

    # The revisions: each in its own folder, from the working cases alone, beside the untouched original.
    original = Path.join([project.workspace, "jobs", job.id, "intake", "skill", "SKILL.md"])
    assert File.read!(original) == File.read!(Path.join(@skill, "SKILL.md"))
    assert rewrite.summary["failures"] -- terms.working == []
    assert %{"rounds" => %{"budget" => 1}, "tasks" => 12, "edit_budget" => 4} = improvement.summary

    for {step, folder, summary} <- [{rewrite, "rewrite", rewrite.summary}, {improvement, "candidate", improvement.summary}] do
      revision = Path.join([project.workspace, Step.Run.folder(step), folder, "SKILL.md"])
      assert (File.read!(revision) != File.read!(original)) == summary["changed"]

      # Each asked the job's improver, within its limits, and cost its tokens at the price.
      assert %{"model" => model, "tokens" => %{"calls" => calls, "prompt_tokens" => prompt, "completion_tokens" => completion}} =
               summary["improver"]

      assert model == terms.improver.model
      assert calls in 1..step.inputs["limit"]["calls"]
      assert prompt in 1..(calls * step.inputs["limit"]["prompt_tokens"])
      assert completion in 1..(calls * step.inputs["limit"]["completion_tokens"])
      assert step.costs_money
      assert Decimal.equal?(step.cost_cents, Improver.cost(step.inputs, summary))
      assert Decimal.compare(step.cost_cents, step.allowance_cents) != :gt
      assert Decimal.compare(step.allowance_cents, step.estimate_cents) != :gt
    end

    # The selection: the candidates not refused for copying the working cases, on
    # the selection cases, chosen by the rule.
    refused =
      for {name, summary} <- [{"rewrite", rewrite.summary}, {"skillopt", improvement.summary}],
          CopiedCases.refused?(summary),
          do: name

    candidates = ~w(original rewrite skillopt) -- refused
    assert {selection.summary["candidates"], selection.summary["refused"]} == {candidates, refused}
    assert selection.summary["tasks"] == %{"selection" => 4}
    assert_scores(selection.summary, candidates, %{"selection" => terms.selection})
    selected = Selection.select(selection.summary, candidates)
    assert selection.summary["selected"] == selected

    # The final test: the selected Skill and the original on the final cases, and the verdict.
    arms = Enum.uniq(["original", selected])
    assert final.summary["tasks"] == %{"final" => 4}
    assert_scores(final.summary, arms, %{"final" => terms.final})
    if selected != "original", do: assert_compared(final.summary, "final", arms)
    assert final.summary["verdict"] == FinalTest.verdict(final.summary, selected, Measurement.level())
    assert final.summary["pass_bar_met"] == final.summary["arms"][selected]["final"]["score"] >= @pass_bar

    for {step, file} <- [{baseline, "baseline.json"}, {selection, "selection.json"}, {final, "final_test.json"}] do
      json = Enum.find(step.artifacts, &(&1.path == Path.join(Step.Run.folder(step), file)))
      assert read(project, json) |> Jason.decode!() |> Map.fetch!("settings") == @settings
    end

    # One attempt for each case, arm and repeat, each costing its tokens at the price.
    attempts = Ash.read!(Attempt, actor: @actor) |> Enum.filter(&(&1.job_id == job.id))
    assert length(attempts) == (12 * 2 + 4 * length(candidates) + 4 * length(arms)) * @repeats

    for attempt <- attempts do
      assert %Attempt{state: :finished, outcome: outcome, prompt_tokens: prompt, completion_tokens: completion} =
               attempt

      assert outcome in [:passed, :failed]
      assert prompt > 0 and completion > 0
      assert Decimal.equal?(attempt.cost_cents, Measurement.cost(attempt.config, prompt, completion))
      assert Decimal.compare(attempt.cost_cents, Measurement.reservation(attempt.inputs, attempt.config)) != :gt
    end

    # The job's cost is its attempts' and its revisions' together.
    cost = (attempts ++ [rewrite, improvement]) |> Enum.map(& &1.cost_cents) |> Enum.reduce(Decimal.new(0), &Decimal.add/2)
    assert Decimal.equal?(Factory.get_job!(job.id, load: :cost_cents, actor: @actor).cost_cents, cost)

    report = Enum.find(final.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"

    for step <- [check, baseline, rewrite, improvement, selection, final], artifact <- step.artifacts do
      file = read(project, artifact)
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    # The report command points at the job's report and the selected Skill, in full.
    assert ReportCommand.paths(job.id, ["Report", "Skill"]) == %{
             "Report" => Path.join(project.workspace, report.path),
             "Skill" => Path.join([project.workspace, selection.summary["skill"], "SKILL.md"])
           }

    # The handover, as the customer has it: the package unpacked into an empty
    # folder outside the repository and the workspace, where it makes one folder
    # named as the archive, and its final test repeated as rerun/README.md says,
    # with uv and Ollama alone.
    {:ok, package} = Factory.build_package(job.id, actor: @actor)
    customer = Path.join(Elixir.System.tmp_dir!(), "customer-#{Ecto.UUID.generate()}")
    File.mkdir_p!(customer)
    on_exit(fn -> File.rm_rf!(customer) end)

    archive = String.to_charlist(Path.join(project.workspace, package.path))
    :ok = :erl_tar.extract(archive, [:compressed, cwd: String.to_charlist(customer)])
    name = Path.basename(package.path, ".tar.gz")
    assert File.ls!(customer) == [name]
    unpacked = Path.join(customer, name)
    assert File.read!(Path.join([unpacked, "rerun", "README.md"])) =~ "uv run --frozen python final_test.py"

    assert {_output, 0} =
             Elixir.System.cmd("uv", ~w(run --frozen python final_test.py),
               cd: Path.join(unpacked, "rerun"),
               env: [{"VIRTUAL_ENV", nil}],
               stderr_to_stdout: true
             )

    manifest = unpacked |> Path.join("manifest.json") |> File.read!() |> Jason.decode!()
    rerun = unpacked |> Path.join("rerun/result.json") |> File.read!() |> Jason.decode!()
    assert {rerun["model"], rerun["repeats"]} == {manifest["setup"]["model"], @repeats}
    assert Enum.map(rerun["cases"], & &1["id"]) == terms.final
    assert rerun["original"]["attempts"] == length(terms.final) * @repeats

    # Its chance test and verdict are the factory's, on its own numbers.
    solved = fn key -> Map.new(rerun["cases"], &{&1["id"], {&1[key], @repeats}}) end

    if selected == "original" do
      assert {rerun["p_value"], rerun["verdict"]} == {nil, "not_improved"}
    else
      p = Measurement.p_value(solved.("original_solved"), solved.("selected_solved"))
      assert_in_delta rerun["p_value"], p, 1.0e-12

      verdict =
        cond do
          p >= Measurement.level() -> "inconclusive"
          rerun["difference"] > 0 -> "improved"
          true -> "not_improved"
        end

      assert rerun["verdict"] == verdict
    end
  end

  # A failed attempt is logged as an error; the log is kept out of the test output.
  @tag capture_log: true
  test "without Ollama, the baseline fails naming the address it tried", %{job: job} do
    {:ok, listener} = :gen_tcp.listen(0, ip: {127, 0, 0, 1})
    {:ok, port} = :inet.port(listener)
    :gen_tcp.close(listener)
    address = "http://127.0.0.1:#{port}"
    put_ollama(address: address)

    {job, step} = fail_baseline(job)
    assert job.state == :failed
    assert step.summary["error"] =~ address
  end

  @tag capture_log: true
  test "without the model, the baseline fails naming the model", %{job: job} do
    model = "uplift-factory-missing-model:0b"
    put_ollama(model: model)

    {job, step} = fail_baseline(job)
    assert job.state == :failed
    assert step.summary["error"] =~ model
  end

  defp agree(job, cases) do
    terms = %{
      statement: "Each title gets its release slug.",
      cases: cases,
      selection: 0.2,
      final: 0.2,
      pass_bar: @pass_bar,
      repeats: @repeats,
      agreed_by: "Ada"
    }

    Factory.agree_skill!(job, terms, actor: @actor)
  end

  # Runs the job's latest step of `kind` as its background jobs would, and gives
  # it back with its artifacts. A measuring step has no exit status of its own:
  # each attempt's tool has one.
  defp run(job, kind) do
    job |> step(kind) |> StepJobs.run!()
    finished = step(job, kind)
    assert %{finished_at: %DateTime{}} = finished
    assert finished.exit_status == if(kind in Kind.measuring(), do: nil, else: 0)
    finished
  end

  # The scoring check is recorded as passed: these tests start at the baseline.
  defp fail_baseline(job) do
    step = job |> agree(@cases) |> PlannedBaseline.checked!() |> step(:baseline)

    assert_raise Ash.Error.Unknown, fn ->
      perform_job(Run, args(step), attempt: 3, max_attempts: 3)
    end

    {Factory.get_job!(job.id, actor: @actor), step(job, :baseline)}
  end

  defp assert_scores(summary, arms, ids) do
    assert summary |> Map.fetch!("arms") |> Map.keys() |> Enum.sort() == Enum.sort(arms)

    for {set, set_ids} <- ids do
      results = Enum.filter(summary["results"], &(&1["task_set"] == set))
      assert Enum.map(results, & &1["task"]) == set_ids

      for arm <- arms do
        assert Enum.all?(results, &(&1[arm] in 0..@repeats))
        solved = results |> Enum.map(& &1[arm]) |> Enum.sum()
        attempts = length(set_ids) * @repeats

        assert summary["arms"][arm][set] ==
                 %{"solved" => solved, "attempts" => attempts, "score" => solved / attempts}
      end
    end
  end

  # The arms are compared on the set, the second against the first, with the
  # difference in solved attempts and whether it is within chance.
  defp assert_compared(summary, set, [reference, arm] = arms) do
    comparison = Measurement.comparison(summary, set, reference, arm)

    assert comparison["difference"] ==
             summary["arms"][arm][set]["solved"] - summary["arms"][reference][set]["solved"]

    assert comparison["p_value"] >= 0 and comparison["p_value"] <= 1
    assert comparison["within_chance"] == comparison["p_value"] >= 0.05
    assert comparison["arms"] == arms
  end

  defp step(job, kind) do
    job.id
    |> Factory.get_job!(load: [steps: :artifacts], actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime)
  end

  defp read(project, artifact), do: File.read!(Path.join(project.workspace, artifact.path))

  defp args(%Step{} = step), do: %{"primary_key" => %{"id" => step.id}, "job_id" => step.job_id}

  defp put_ollama(settings) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    Application.put_env(:uplift_factory, :factory_ollama, Keyword.merge(ollama, settings))
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_ollama, ollama) end)
  end
end

defmodule UpliftFactory.Factory.ChainTest do
  # Invariant: once success is agreed, a Skill job runs end to end through the
  # job queue against the model Ollama serves on this machine, to its report.
  # - The baseline asks each learning and unseen task the agreed number of times
  #   without the Skill and as many with it, keeps each arm's solved attempts on
  #   each set apart, and compares the arms on each set.
  # - Every measurement samples with the model's own defaults and records them,
  #   with the repeats.
  # - The improvement runs SkillOpt on the learning tasks alone and writes a
  #   candidate Skill into its own folder; the Skill the job took in is unchanged.
  # - The final test runs the original and the candidate on the unseen tasks with
  #   the baseline's settings, compares them, says whether the candidate met the
  #   pass bar, and writes the report; the job is then reported.
  # - Each measurement is one attempt for each task, arm and repeat, each its own
  #   background job, and its step's numbers are its attempts'.
  # - Each attempt costs its recorded tokens at its model's price, and the job's
  #   cost is its attempts' together.
  # - Every file a step left is kept as an artifact with its sha256 and size, and
  #   none names a folder of this machine.
  # - The report command gives the report's and the candidate's full paths.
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
  alias UpliftFactory.Factory.{Attempt, Measurement, Step}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.StepJobs

  @moduletag :ollama
  @moduletag timeout: :timer.minutes(90)

  @skill Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @learning Path.expand("../../../../samples/tasks/release-slug/learning", __DIR__)
  @unseen Path.expand("../../../../samples/tasks/release-slug/unseen", __DIR__)
  @pass_bar 0.8
  @repeats 2
  @settings %{
    "temperature" => 1.0,
    "top_p" => 0.95,
    "max_tokens" => 4096,
    "thinking" => true,
    "repeats" => @repeats
  }
  # Nothing is paid: a price for the local model, so each attempt holds and costs
  # something within the project's spend cap.
  @price %{prompt: "100", completion: "200"}
  @actor %System{}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(90)
      )

    prices = Application.fetch_env!(:uplift_factory, :factory_prices)
    model = Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    Application.put_env(:uplift_factory, :factory_prices, %{model => @price})
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_prices, prices) end)

    project =
      Factory.open_project!(
        "chain-test-#{Ecto.UUID.generate()}",
        :skill,
        %{spend_cap_cents: 10_000},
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

  test "a Skill job runs from its baseline to its report", %{project: project, job: job} do
    job = agree(job)
    baseline = run(job, :baseline)
    improvement = run(job, :improvement)
    final = run(job, :final_test)

    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    # The baseline: both arms on both sets.
    ids = %{"learning" => ids(@learning), "unseen" => ids(@unseen)}
    assert baseline.summary["tasks"] == %{"learning" => 10, "unseen" => 10}
    assert_scores(baseline.summary, ~w(without_skill with_skill), ids)
    assert_compared(baseline.summary, ~w(learning unseen), ~w(without_skill with_skill))

    # The improvement: the learning tasks only, a candidate beside the untouched original.
    assert %{"rounds" => %{"budget" => 1}, "tasks" => 10, "edit_budget" => 4} =
             improvement.summary

    candidate = Path.join([project.workspace, Step.Run.folder(improvement), "candidate", "SKILL.md"])
    original = Path.join([project.workspace, "jobs", job.id, "intake", "skill", "SKILL.md"])
    assert File.read!(original) == File.read!(Path.join(@skill, "SKILL.md"))
    assert (File.read!(candidate) != File.read!(original)) == improvement.summary["changed"]

    # The final test: both Skills on the unseen tasks, and the verdict.
    assert final.summary["tasks"] == %{"unseen" => 10}
    assert_scores(final.summary, ~w(original candidate), Map.take(ids, ["unseen"]))
    assert_compared(final.summary, ~w(unseen), ~w(original candidate))
    candidate_score = final.summary["arms"]["candidate"]["unseen"]["score"]
    assert final.summary["pass_bar_met"] == candidate_score >= @pass_bar

    for {step, file} <- [{baseline, "baseline.json"}, {final, "final_test.json"}] do
      json = Enum.find(step.artifacts, &(&1.path == Path.join(Step.Run.folder(step), file)))
      assert read(project, json) |> Jason.decode!() |> Map.fetch!("settings") == @settings
    end

    # One attempt for each task, arm and repeat, each costing its tokens at the price.
    attempts = Ash.read!(Attempt, actor: @actor) |> Enum.filter(&(&1.job_id == job.id))
    assert length(attempts) == (10 + 10) * 2 * @repeats + 10 * 2 * @repeats

    for attempt <- attempts do
      assert %Attempt{state: :finished, outcome: outcome, prompt_tokens: prompt, completion_tokens: completion} =
               attempt

      assert outcome in [:passed, :failed]
      assert prompt > 0 and completion > 0
      assert Decimal.equal?(attempt.cost_cents, Measurement.cost(attempt.config, prompt, completion))
      assert Decimal.compare(attempt.cost_cents, Measurement.reservation(attempt.inputs, attempt.config)) != :gt
    end

    cost = attempts |> Enum.map(& &1.cost_cents) |> Enum.reduce(Decimal.new(0), &Decimal.add/2)
    assert Decimal.equal?(Factory.get_job!(job.id, load: :cost_cents, actor: @actor).cost_cents, cost)

    report = Enum.find(final.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"

    for step <- [baseline, improvement, final], artifact <- step.artifacts do
      file = read(project, artifact)
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    # The report command points at the job's report and its candidate, in full.
    assert ReportCommand.paths(job.id, ["Report", "Skill"]) == %{
             "Report" => Path.join(project.workspace, report.path),
             "Skill" => candidate
           }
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

  defp agree(job) do
    terms = %{
      statement: "Each title gets its release slug.",
      learning_tasks: @learning,
      unseen_tasks: @unseen,
      pass_bar: @pass_bar,
      repeats: @repeats,
      agreed_by: "Ada"
    }

    Factory.agree_skill!(job, terms, actor: @actor)
  end

  # Runs the job's step of `kind` as its background jobs would, and gives it back
  # with its artifacts. A measuring step has no exit status of its own: each
  # attempt's tool has one.
  defp run(job, kind) do
    job |> step(kind) |> StepJobs.run!()
    finished = step(job, kind)
    assert %{finished_at: %DateTime{}} = finished
    assert finished.exit_status == if(kind in Kind.measuring(), do: nil, else: 0)
    finished
  end

  defp fail_baseline(job) do
    step = job |> agree() |> step(:baseline)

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

  # Each set's arms are compared once, the second against the first, with the
  # difference in solved attempts and whether it is within chance.
  defp assert_compared(summary, sets, [reference, arm] = arms) do
    assert length(summary["comparisons"]) == length(sets)

    for set <- sets do
      comparison = Measurement.comparison(summary, set, reference, arm)

      assert comparison["difference"] ==
               summary["arms"][arm][set]["solved"] - summary["arms"][reference][set]["solved"]

      assert comparison["p_value"] >= 0 and comparison["p_value"] <= 1
      assert comparison["within_chance"] == comparison["p_value"] >= 0.05
      assert comparison["arms"] == arms
    end
  end

  defp step(job, kind) do
    job.id
    |> Factory.get_job!(load: [steps: :artifacts], actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.find(&(&1.kind == kind))
  end

  defp ids(folder), do: folder |> File.ls!() |> Enum.map(&Path.rootname/1) |> Enum.sort()

  defp read(project, artifact), do: File.read!(Path.join(project.workspace, artifact.path))

  defp args(%Step{} = step), do: %{"primary_key" => %{"id" => step.id}, "job_id" => step.job_id}

  defp put_ollama(settings) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    Application.put_env(:uplift_factory, :factory_ollama, Keyword.merge(ollama, settings))
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_ollama, ollama) end)
  end
end

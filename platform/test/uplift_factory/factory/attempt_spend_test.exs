defmodule UpliftFactory.Factory.AttemptSpendTest do
  # Invariant: an attempt starts only while its project's spend cap covers what
  # the project has spent and holds and the most the attempt can cost, which it
  # holds until it finishes and its cost, its tokens at its model's price, takes
  # the place of what it held.
  # - Attempts starting at once, a retry among them, never take more than the
  #   cap, each in its own transaction on its own connection.
  # - A finished attempt frees what it held beyond its cost.
  # - A try that fails after the model answered keeps what it spent, and the
  #   attempt's cost is every try's together; the next try runs only while the
  #   cap still covers it.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Measurement, Project}
  alias UpliftFactory.Factory.Attempt.Workers.{Run, Start}
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @actor %System{}
  # Nothing is paid: a price for the local model, so its attempts hold and cost
  # something. At most 4096 completion tokens at 1000 cents a million, 4.096
  # cents an attempt.
  @price %{prompt: "0", completion: "1000"}
  @most Decimal.new("4.096")
  @probe Path.expand("../../support/runners/probe", __DIR__)

  setup do
    prices = Application.fetch_env!(:uplift_factory, :factory_prices)
    model = Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    Application.put_env(:uplift_factory, :factory_prices, %{model => @price})
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_prices, prices) end)
    :ok
  end

  test "attempts starting at once, a retry among them, never take more than the spend cap" do
    # The race needs separate connections that really commit.
    UpliftFactory.RealCommits.start()
    project = project(50)
    {_job, _step, [spent, errored | queued]} = PlannedBaseline.plan!(project)
    assert Decimal.equal?(Measurement.reservation(spent.inputs, spent.config), @most)

    # One attempt cost 10 cents; another ended in an error and is retried.
    cost = Measurement.cost(spent.config, 100, 10_000)
    assert Decimal.equal?(cost, 10)
    Ash.Seed.update!(spent, %{state: :finished, outcome: :failed, cost_cents: cost, finished_at: DateTime.utc_now()})
    Ash.Seed.update!(errored, %{state: :finished, outcome: :error, finished_at: DateTime.utc_now()})
    retry = Factory.retry_attempt!(errored.id, actor: @actor)

    results =
      [retry | queued]
      |> Task.async_stream(&Factory.start_attempt(&1, actor: @actor), max_concurrency: 5, timeout: 30_000)
      |> Enum.map(fn {:ok, result} -> result end)

    # 40 of the 50 cents are left: nine attempts fit, the tenth would not.
    started = for {:ok, %Attempt{state: :running} = attempt} <- results, do: attempt
    refused = for {:error, %Ash.Error.Invalid{}} <- results, do: :refused
    assert length(started) == 9
    assert length(refused) == length(queued) + 1 - 9

    assert Decimal.equal?(committed(project), Decimal.add(10, Decimal.mult(9, @most)))

    # One finishes for 1 cent of the 4.096 it held: one more fits, and no other.
    [done | _running] = started
    Ash.Seed.update!(done, %{state: :finished, outcome: :passed, cost_cents: 1, finished_at: DateTime.utc_now()})
    waiting = for attempt <- [retry | queued], attempt.id not in Enum.map(started, & &1.id), do: attempt
    assert [{:ok, _one_more}, {:error, %Ash.Error.Invalid{}}] = waiting |> Enum.take(2) |> Enum.map(&Factory.start_attempt(&1, actor: @actor))
    assert Decimal.compare(committed(project), project.spend_cap_cents) != :gt
  end

  # Each failed try is logged as an error; the log is kept out of the test output.
  @tag capture_log: true, tmp_dir: true
  test "a try that fails after the model answered keeps what it spent; the next adds its own",
       %{tmp_dir: tmp_dir} do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    project = project(50)
    {_job, _step, [attempt | _queued]} = PlannedBaseline.plan!(project)
    runners = stand_in_runners(tmp_dir)
    perform_job(Start, args(attempt))

    # 2000 completion tokens at 1000 cents a million: 2 cents, spent though the try failed.
    stand_in(runners, 1, spent(100, 2000))
    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args(attempt), attempt: 1, max_attempts: 3) end
    assert %Attempt{state: :running, prompt_tokens: 100, completion_tokens: 2000, cost_cents: cost} = get(attempt)
    assert Decimal.equal?(cost, 2)
    assert Decimal.equal?(committed(project), Decimal.add(2, @most))

    stand_in(runners, 0, solved(100, 1000))
    assert {:ok, _attempt} = perform_job(Run, args(attempt), attempt: 2, max_attempts: 3)

    assert %Attempt{state: :finished, outcome: :passed, prompt_tokens: 200, completion_tokens: 3000, cost_cents: cost} =
             get(attempt)

    assert Decimal.equal?(cost, 3)
    assert Decimal.equal?(committed(project), 3)
  end

  @tag capture_log: true, tmp_dir: true
  test "a try runs only while the spend cap still covers it, its earlier tries' spend counted",
       %{tmp_dir: tmp_dir} do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    # Room for one attempt's 4.096 cents, not for that and 2 cents spent.
    project = project(5)
    {_job, _step, [attempt | _queued]} = PlannedBaseline.plan!(project)
    runners = stand_in_runners(tmp_dir)
    perform_job(Start, args(attempt))

    stand_in(runners, 1, spent(100, 2000))
    assert_raise Ash.Error.Unknown, fn -> perform_job(Run, args(attempt), attempt: 1, max_attempts: 3) end

    # The next tries do not run: had one, it would have spent again.
    assert_raise Ash.Error.Invalid, fn -> perform_job(Run, args(attempt), attempt: 2, max_attempts: 3) end
    assert_raise Ash.Error.Invalid, fn -> perform_job(Run, args(attempt), attempt: 3, max_attempts: 3) end

    assert %Attempt{state: :finished, outcome: :error, error_kind: :run, prompt_tokens: 100, cost_cents: cost} =
             get(attempt)

    assert Decimal.equal?(cost, 2)
    assert Decimal.equal?(committed(project), 2)
  end

  # A measuring tool standing in for the real one, in `tmp_dir`, outside the
  # workspaces as the real runners are: the probe's environment, which needs no
  # network, with a `measure.py` that writes `report` as its result and exits
  # with `status`, as the real one does once the model has reported its tokens.
  defp stand_in_runners(tmp_dir) do
    runners = Path.join(tmp_dir, "runners")
    File.mkdir_p!(Path.join(runners, "measure"))
    for file <- ~w(pyproject.toml uv.lock), do: File.cp!(Path.join(@probe, file), Path.join([runners, "measure", file]))
    previous = Application.fetch_env!(:uplift_factory, :factory_runners)
    Application.put_env(:uplift_factory, :factory_runners, runners)

    on_exit(fn -> Application.put_env(:uplift_factory, :factory_runners, previous) end)
    runners
  end

  defp stand_in(runners, status, report) do
    File.write!(Path.join([runners, "measure", "measure.py"]), """
    import sys
    with open(sys.argv[sys.argv.index("--report") + 1], "w") as out:
        out.write(#{inspect(Jason.encode!(report))})
    print("stand-in: exited with #{status}", file=sys.stderr)
    sys.exit(#{status})
    """)
  end

  defp spent(prompt, completion),
    do: Map.merge(solved(prompt, completion), %{solved: false, error: "the rollout ended in an error"})

  defp solved(prompt, completion) do
    %{
      reply: "an-answer",
      answer: "an-answer",
      reward: 1.0,
      solved: true,
      weights: PlannedBaseline.weights(),
      prompt_tokens: prompt,
      completion_tokens: completion,
      error: nil
    }
  end

  defp get(attempt), do: Factory.get_attempt!(attempt.id, actor: @actor)
  defp args(%{job_id: job_id, id: id}), do: %{"primary_key" => %{"id" => id}, "job_id" => job_id}

  defp committed(project),
    do: Ash.get!(Project, project.id, load: :committed_cents, actor: @actor).committed_cents

  defp project(spend_cap_cents) do
    name = "attempt-spend-test-#{Ecto.UUID.generate()}"
    project = Factory.open_project!(name, :skill, Owner.params(%{spend_cap_cents: spend_cap_cents}), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end
end

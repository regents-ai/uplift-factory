defmodule UpliftFactory.Factory.AttemptSpendTest do
  # Invariant: an attempt starts only while its project's spend cap covers what
  # the project has spent and holds and the most the attempt can cost, which it
  # holds until it finishes and its cost, its tokens at its model's price, takes
  # the place of what it held.
  # - Attempts starting at once, a retry among them, never take more than the
  #   cap, each in its own transaction on its own connection.
  # - A finished attempt frees what it held beyond its cost.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Measurement, Project}
  alias UpliftFactory.PlannedBaseline

  @actor %System{}
  # Nothing is paid: a price for the local model, so its attempts hold and cost
  # something. At most 4096 completion tokens at 1000 cents a million, 4.096
  # cents an attempt.
  @price %{prompt: "0", completion: "1000"}
  @most Decimal.new("4.096")

  # The race needs separate connections that really commit.
  setup do
    UpliftFactory.RealCommits.start()
    prices = Application.fetch_env!(:uplift_factory, :factory_prices)
    model = Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    Application.put_env(:uplift_factory, :factory_prices, %{model => @price})
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_prices, prices) end)
    :ok
  end

  test "attempts starting at once, a retry among them, never take more than the spend cap" do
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

  defp committed(project),
    do: Ash.get!(Project, project.id, load: :committed_cents, actor: @actor).committed_cents

  defp project(spend_cap_cents) do
    name = "attempt-spend-test-#{Ecto.UUID.generate()}"
    project = Factory.open_project!(name, :skill, %{spend_cap_cents: spend_cap_cents}, actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end
end

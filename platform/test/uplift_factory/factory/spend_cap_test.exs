defmodule UpliftFactory.Factory.SpendCapTest do
  # Invariant: a step that costs money is queued with an allowance, what its
  # project's spend cap has free beyond what the project's steps have cost and
  # the allowances of its steps still to finish, never more than its estimate;
  # one whose allowance does not cover even one of its requests is refused.
  # - The cap starts at nothing, so no costly step starts until it is raised.
  # - A costly step must say what it expects to cost; a free step needs no cap.
  # - A finished step counts what it cost, not its allowance; a cancelled job's
  #   unfinished step keeps holding its allowance, as its tool may have spent
  #   some of it before it was stopped.
  # - An operator sets the cap to any whole number of cents that covers what the
  #   project has committed; one below it, or below nothing, is refused and the
  #   cap stays as it was.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improver, Step}
  alias UpliftFactory.Owner

  @sample Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
  end

  test "a costly step is queued with what the cap has free, up to its estimate, and only when that covers a request" do
    capless = job(project(0))
    assert {:error, %Ash.Error.Invalid{}} = queue(capless, 1)
    assert {:ok, %Step{allowance_cents: free}} = queue(capless, 0)
    assert Decimal.equal?(free, 0)

    job = job(project(500))
    assert {:error, %Ash.Error.Invalid{}} = queue(job, 0, true)
    assert {:ok, first} = allowed(job, 3, 300)
    assert {:ok, _second} = allowed(job, 3, 200)
    assert {:error, %Ash.Error.Invalid{} = error} = queue(job, 1)
    assert Exception.message(error) =~ "does not cover even one of this step's requests"
    assert {:ok, _free} = queue(job, 0)

    # The first step finished for 100 of the 300 it held.
    Ash.Seed.update!(first, %{finished_at: DateTime.utc_now(), cost_cents: 100})
    assert {:ok, _} = allowed(job, 3, 200)
    assert {:error, %Ash.Error.Invalid{}} = queue(job, 1)
  end

  test "a cancelled job's unfinished step keeps holding its allowance" do
    project = project(500)
    job = job(project)
    assert {:ok, _} = allowed(job, 5, 500)

    Factory.cancel_job!(job, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = queue(job(project), 1)
  end

  test "the cap is set to cover what the project has committed, never below it" do
    project = project(0)
    assert {:ok, %{spend_cap_cents: 500} = project} = Factory.set_spend_cap(project, 500, actor: @actor)

    job = job(project)
    assert {:ok, step} = allowed(job, 3, 300)

    # 300 cents held by the unfinished step.
    assert {:error, %Ash.Error.Invalid{} = error} = Factory.set_spend_cap(project, 299, actor: @actor)
    assert Exception.message(error) =~ "cannot be below what the project has already committed: 300 cents"
    assert {:error, %Ash.Error.Invalid{}} = Factory.set_spend_cap(project, -1, actor: @actor)
    assert Factory.get_project!(project.name, actor: @actor).spend_cap_cents == 500

    assert {:ok, %{spend_cap_cents: 300}} = Factory.set_spend_cap(project, 300, actor: @actor)

    # Once it finished for 100, the cap may come down to that.
    Ash.Seed.update!(step, %{finished_at: DateTime.utc_now(), cost_cents: 100})
    assert {:ok, %{spend_cap_cents: 100}} = Factory.set_spend_cap(project, 100, actor: @actor)
    assert {:error, %Ash.Error.Invalid{}} = queue(job, 1)
  end

  # Queued with `calls` requests and allowed `cents`.
  defp allowed(job, calls, cents) do
    with {:ok, step} <- queue(job, calls) do
      assert Decimal.equal?(step.allowance_cents, cents)
      {:ok, step}
    end
  end

  # A step of `calls` requests to an improver, each costing at most 100 cents:
  # one that costs money unless it makes none, or `costly` says it does.
  defp queue(job, calls, costly \\ false) do
    inputs = %{
      "improver" => %{"price" => %{"prompt" => "0", "completion" => "1000000"}},
      "limit" => %{"calls" => calls, "prompt_tokens" => 0, "completion_tokens" => 100}
    }

    Factory.queue_step(
      %{
        job_id: job.id,
        kind: :rewrite,
        tool: "paid-tool",
        tool_version: "1.0.0",
        inputs: inputs,
        costs_money: costly or calls > 0,
        estimate_cents: Improver.estimate(inputs)
      },
      actor: @actor
    )
  end

  defp project(spend_cap_cents) do
    name = "spend-cap-test-#{Ecto.UUID.generate()}"

    project =
      Factory.open_project!(name, :skill, Owner.params(%{spend_cap_cents: spend_cap_cents}), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp job(project), do: Factory.open_skill!(project.id, @sample, actor: @actor)
end

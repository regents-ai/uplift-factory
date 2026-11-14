defmodule UpliftFactory.Factory.SpendCapTest do
  # Invariant: a step that costs money is queued only while its project's spend
  # cap covers what the project's steps have cost, the estimates of its steps
  # still to finish, and its own estimate.
  # - The cap starts at nothing, so no costly step starts until it is raised.
  # - A costly step must say what it expects to cost; a free step needs no cap.
  # - A finished step counts what it cost, not its estimate; a cancelled job's
  #   unfinished steps hold nothing.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Owner

  @sample Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
  end

  test "a costly step starts only within its project's spend cap" do
    capless = job(project(0))
    assert {:error, %Ash.Error.Invalid{}} = queue(capless, true, 1)
    assert {:ok, %Step{}} = queue(capless, false, 0)

    job = job(project(500))
    assert {:error, %Ash.Error.Invalid{}} = queue(job, true, 0)
    assert {:ok, first} = queue(job, true, 300)
    assert {:error, %Ash.Error.Invalid{}} = queue(job, true, 201)
    assert {:ok, _last_of_the_cap} = queue(job, true, 200)
    assert {:ok, _free} = queue(job, false, 0)

    # The first step finished for 100 of the 300 it held.
    Ash.Seed.update!(first, %{finished_at: DateTime.utc_now(), cost_cents: 100})
    assert {:error, %Ash.Error.Invalid{}} = queue(job, true, 201)
    assert {:ok, _} = queue(job, true, 200)
  end

  test "a cancelled job's unfinished steps hold nothing" do
    project = project(500)
    job = job(project)
    assert {:ok, _} = queue(job, true, 500)
    assert {:error, %Ash.Error.Invalid{}} = queue(job(project), true, 1)

    Factory.cancel_job!(job, actor: @actor)
    assert {:ok, _} = queue(job(project), true, 500)
  end

  defp queue(job, costs_money, estimate_cents) do
    Factory.queue_step(
      %{
        job_id: job.id,
        kind: :skill_check,
        tool: "paid-tool",
        tool_version: "1.0.0",
        inputs: %{},
        costs_money: costs_money,
        estimate_cents: estimate_cents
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

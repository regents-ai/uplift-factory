defmodule UpliftFactory.Factory.PoliciesTest do
  # Invariant: only the site's operators (a team actor the `admins` setting
  # names) and the machine itself read or act on the factory. Anyone else,
  # signed out included, is refused and changes nothing, on disk or in the
  # database. Only the machine moves a job on.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.{Human, System}
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Artifact, Job, Project, Step}

  @sample Path.expand("../../../../samples/skills/release-slug", __DIR__)
  @system %System{}
  @terms %{
    statement: "Each title gets its release slug.",
    learning_tasks: Path.expand("../../../../samples/tasks/release-slug/learning", __DIR__),
    unseen_tasks: Path.expand("../../../../samples/tasks/release-slug/unseen", __DIR__),
    pass_bar: 0.8,
    agreed_by: "Ada"
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    did = "did:privy:operator-" <> Ecto.UUID.generate()
    put_admins([did])

    project = project()
    job = Factory.open_skill!(project.id, @sample, actor: @system)
    %{did: did, project: project, job: job}
  end

  test "an operator reads and acts on the factory", %{did: did, project: project, job: job} do
    operator = %RegentAgents.Person{privy_user_id: did, role: :admin}

    assert {:ok, %Project{}} = Factory.get_project(project.name, actor: operator)

    assert {:ok, %Job{steps: [_step]}} =
             Factory.get_job(job.id, load: [steps: :artifacts], actor: operator)

    assert {:ok, %Job{state: :intake}} = Factory.open_skill(project.id, @sample, actor: operator)
    assert {:error, %Ash.Error.Forbidden{}} = Factory.finish_intake(job, actor: operator)

    job = Factory.finish_intake!(job, actor: @system)
    assert {:ok, %Job{state: :baseline} = job} = Factory.agree_skill(job, @terms, actor: operator)

    # Each step's move, tried by the operator while the job waits on that step.
    job =
      Enum.reduce(
        [
          &Factory.finish_baseline/2,
          &Factory.finish_improvement/2,
          &Factory.finish_final_test/2
        ],
        job,
        fn move, job ->
          assert {:error, %Ash.Error.Forbidden{}} = move.(job, actor: operator)
          assert {:ok, job} = move.(job, actor: @system)
          job
        end
      )

    assert job.state == :reported

    other = Factory.open_skill!(project.id, @sample, actor: @system)
    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(other, actor: operator)
  end

  test "anyone else is refused and changes nothing", %{did: did, project: project, job: job} do
    waiting = Factory.finish_intake!(job, actor: @system)

    for actor <- [
          nil,
          %Human{human_account_id: 1},
          %RegentAgents.Person{privy_user_id: did},
          %RegentAgents.Person{privy_user_id: "did:privy:not-listed", role: :admin}
        ] do
      assert {:error, %Ash.Error.Forbidden{}} = Factory.get_project(project.name, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} =
               Factory.open_project("refused", :skill, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} = Factory.get_job(job.id, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} =
               Factory.open_skill(project.id, @sample, actor: actor)

      assert {:error, %Ash.Error.Forbidden{}} = Factory.cancel_job(job, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Factory.finish_intake(job, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Factory.agree_skill(waiting, @terms, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Ash.read(Step, actor: actor)
      assert {:error, %Ash.Error.Forbidden{}} = Ash.read(Artifact, actor: actor)
    end

    assert [%Project{id: project_id}] = Ash.read!(Project, actor: @system)
    assert [%Job{id: job_id, state: :awaiting_success, success: nil}] =
             Ash.read!(Job, actor: @system)

    assert {project_id, job_id} == {project.id, job.id}
    assert File.ls!(Path.join(project.workspace, "jobs")) == [job.id]
    assert File.ls!(Path.join([project.workspace, "jobs", job.id, "intake"])) == ["skill"]
  end

  defp project do
    project =
      Factory.open_project!("policies-test-#{Ecto.UUID.generate()}", :skill, actor: @system)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end

  defp put_admins(admins) do
    old = Application.get_env(:regent_agents, :admins)
    Application.put_env(:regent_agents, :admins, admins)

    on_exit(fn ->
      if old,
        do: Application.put_env(:regent_agents, :admins, old),
        else: Application.delete_env(:regent_agents, :admins)
    end)
  end
end

defmodule UpliftFactory.Factory.ScoringCheckTest do
  # Invariant: a Skill job's baseline counts only once every case of its three
  # sets scores right.
  # - A scoring check that finds cases failing holds the job, each named with its
  #   set and what is wrong with it; nothing is measured while it waits.
  # - An operator fixes a held case's answer, wrong answer or both, or drops it
  #   saying why: its file is rewritten in its set, or moved out of the sets; the
  #   revision is recorded on the job after any before it; and the check is
  #   queued again on the same three sets. Every case stays in the set it was
  #   split into, and the split is never changed.
  # - A revision names only cases the job has, fixes with an answer or a wrong
  #   answer as text, never both fixes and drops a case, says why it drops any,
  #   and leaves every set a case. It is made only while the job waits for one,
  #   and of two made at once only one is kept. A refused revision changes
  #   nothing.
  # - Once the check passes, the job goes on to its baseline.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{CaseRevision, Job, ScoringCheck, SkillTerms, Step}
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("scoring-check-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = PlannedBaseline.agreed!(project)
    %{project: project, job: job}
  end

  test "failing cases hold the job until each is fixed or dropped, every revision recorded in order",
       %{project: project, job: job} do
    %SkillTerms{working: [dropped | _working], final: [fixed | _final]} = terms = job.skill_terms
    sets = sets(project, job)

    failing = [
      %{"set" => "final", "case" => fixed, "problems" => ["its wrong answer scores as passing"]},
      %{"set" => "working", "case" => dropped, "problems" => ["its answer does not score as passing"]}
    ]

    job = check!(job, failing)
    assert job.state == :awaiting_cases
    assert ScoringCheck.failing(job) == failing

    # Nothing is measured while the job waits.
    for move <- [&Factory.finish_scoring_check/2, &Factory.finish_baseline/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    assert {:ok, %Job{state: :scoring_check} = job} =
             Factory.revise_cases(
               job,
               %{fixes: %{fixed => %{"wrong" => "a-plainly-wrong-slug"}}, revised_by: "Ada"},
               actor: @actor
             )

    final = Path.join([project.workspace, SkillTerms.folder(job.id, :final), fixed <> ".json"])
    assert read(final) == Map.put(sets[fixed], "wrong", "a-plainly-wrong-slug")

    # The check runs again on the same sets; the case still failing holds the job again.
    [first_check, second_check] = checks(job)
    assert second_check.inputs == first_check.inputs
    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => second_check.id}})
    job = check!(job, tl(failing))
    assert job.state == :awaiting_cases

    job =
      Factory.revise_cases!(
        job,
        %{dropped: [dropped], reason: "Its title has two accepted slugs", revised_by: "Grace"},
        actor: @actor
      )

    assert File.ls!(Path.join(project.workspace, SkillTerms.folder(job.id, :dropped))) == [dropped <> ".json"]
    refute File.exists?(Path.join([project.workspace, SkillTerms.folder(job.id, :working), dropped <> ".json"]))

    assert [
             %CaseRevision{fixed: [^fixed], dropped: [], reason: nil, revised_by: "Ada"},
             %CaseRevision{fixed: [], dropped: [^dropped], reason: "Its title has two accepted slugs", revised_by: "Grace"}
           ] = job.case_revisions

    # Every other case is where the split put it, unchanged; the split is as agreed.
    assert Map.delete(sets(project, job), fixed) == Map.drop(sets, [fixed, dropped])
    assert Factory.get_job!(job.id, actor: @actor).skill_terms == terms

    job = check!(job, [])
    assert job.state == :baseline
    baseline = PlannedBaseline.step(job, :baseline)
    assert baseline.inputs["set"] == SkillTerms.folder(job.id, :working)
    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => baseline.id}})
    assert length(checks(job)) == 3
  end

  test "a revision names the job's own cases, fixes them with text, says why it drops any and leaves every set a case",
       %{project: project, job: job} do
    %SkillTerms{working: [working | _], selection: selection} = job.skill_terms

    # Not waiting for a revision: the check has not run.
    assert {:error, %Ash.Error.Invalid{}} =
             Factory.revise_cases(job, %{fixes: %{working => %{"answer" => "x"}}, revised_by: "Ada"},
               actor: @actor
             )

    job = check!(job, [%{"set" => "working", "case" => working, "problems" => ["its answer does not score as passing"]}])
    sets = sets(project, job)

    for refused <- [
          %{},
          %{fixes: %{"no-such-case" => %{"answer" => "x"}}},
          %{dropped: ["no-such-case"], reason: "Gone"},
          %{fixes: %{working => %{"answer" => "x"}}, dropped: [working], reason: "Both"},
          %{fixes: %{working => %{}}},
          %{fixes: %{working => %{"prompt" => "Say x."}}},
          %{fixes: %{working => %{"answer" => 1}}},
          %{fixes: %{working => "x"}},
          %{dropped: [working]},
          %{dropped: [working], reason: ""},
          %{dropped: selection, reason: "All of them"}
        ] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.revise_cases(job, Map.put(refused, :revised_by, "Ada"), actor: @actor)
    end

    assert {:error, %Ash.Error.Invalid{}} =
             Factory.revise_cases(job, %{fixes: %{working => %{"answer" => "x"}}}, actor: @actor)

    # Two revisions made at once: the first is kept, the second, made on the job as
    # it was, is not.
    fix = %{fixes: %{working => %{"wrong" => "a-plainly-wrong-slug"}}, revised_by: "Ada"}
    assert {:ok, %Job{state: :scoring_check}} = Factory.revise_cases(job, fix, actor: @actor)
    other = %{dropped: [hd(selection)], reason: "At once", revised_by: "Grace"}
    assert {:error, %Ash.Error.Invalid{}} = Factory.revise_cases(job, other, actor: @actor)

    assert %Job{case_revisions: [%CaseRevision{revised_by: "Ada"}]} = Factory.get_job!(job.id, actor: @actor)
    assert sets(project, job) == Map.put(sets, working, Map.put(sets[working], "wrong", "a-plainly-wrong-slug"))
    refute File.exists?(Path.join(project.workspace, SkillTerms.folder(job.id, :dropped)))
    assert length(checks(job)) == 2
  end

  # The job's latest scoring check recorded as its run records it, finding
  # `failing`, and the job moved on as its run moves it: the job.
  defp check!(job, failing) do
    PlannedBaseline.ran!(PlannedBaseline.step(job, :scoring_check), %{
      "scorer" => "skill_tasks.reward: the reply, trimmed, is exactly the answer",
      "sets" => %{"working" => 12, "selection" => 4, "final" => 4},
      "failing" => failing
    })

    job.id |> Factory.get_job!(actor: @actor) |> ScoringCheck.finish()
  end

  defp checks(job) do
    job
    |> Ash.load!(:steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.filter(&match?(%Step{kind: :scoring_check}, &1))
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end

  # Every case the job has in its sets now, by id.
  defp sets(project, job) do
    for set <- [:working, :selection, :final],
        folder = Path.join(project.workspace, SkillTerms.folder(job.id, set)),
        file <- File.ls!(folder),
        into: %{},
        do: {Path.rootname(file), read(Path.join(folder, file))}
  end

  defp read(file), do: file |> File.read!() |> Jason.decode!()
end

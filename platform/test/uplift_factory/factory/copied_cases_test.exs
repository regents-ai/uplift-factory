defmodule UpliftFactory.Factory.CopiedCasesTest do
  # Invariant: a revision of a Skill is rules and guidance, never the cases it
  # learnt from. A plain rewrite or SkillOpt revision whose SKILL.md holds a
  # working case's prompt or right answer, and the Skill as it arrived does
  # not, is refused as a candidate: its step records what it copied, the
  # selection does not measure it, and with both refused the original is kept
  # and the job still runs to its report.
  # - Texts are compared normalised (NFKC, lower case, white space folded); an
  #   answer counts only whole, so one inside a longer word is no copy.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{SkillTerms, Workspace}
  alias UpliftFactory.Factory.Job.CaseFiles
  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("copied-cases-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)

    job = project |> PlannedBaseline.agreed!() |> PlannedBaseline.checked!()
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :baseline), &(&1.arm == "with_skill"))
    job = Factory.get_job!(job.id, actor: @actor)

    working =
      project.workspace
      |> Path.join(SkillTerms.folder(job.id, :working))
      |> CaseFiles.files()
      |> Enum.map(&CaseFiles.read/1)

    %{project: project, job: job, working: working}
  end

  test "with both revisions refused for copying, neither is measured, the original is kept and the job is reported",
       %{project: project, job: job, working: [first, second | _rest]} do
    # The rewrite gives an answer as an example; SkillOpt's revision a prompt,
    # in capitals and broken over lines.
    shouted = second["prompt"] |> String.upcase() |> String.replace(" ", "\n   ")

    job =
      PlannedBaseline.revised!(project, job, %{
        "rewrite" => "For example, reply #{first["answer"]}.",
        "skillopt" => "Example task:\n#{shouted}"
      })

    assert PlannedBaseline.step(job, :rewrite).summary["copied"] == [%{"case" => first["id"], "part" => "answer"}]
    assert PlannedBaseline.step(job, :improvement).summary["copied"] == [%{"case" => second["id"], "part" => "prompt"}]

    selection = PlannedBaseline.step(job, :selection)
    assert selection.inputs["candidates"] == ["original"]
    assert Map.keys(selection.inputs["skills"]) == ["original"]

    selection = PlannedBaseline.measure!(project, selection, fn _attempt -> true end)
    assert selection |> PlannedBaseline.attempts() |> Enum.map(& &1.arm) |> Enum.uniq() == ["original"]

    assert %{"candidates" => ["original"], "refused" => ["rewrite", "skillopt"], "selected" => "original"} =
             selection.summary

    assert selection.summary["skill"] == Workspace.intake(job.id, "skill")

    final = PlannedBaseline.measure!(project, PlannedBaseline.step(job, :final_test), fn _attempt -> true end)
    assert Map.keys(final.summary["arms"]) == ["original"]
    assert final.summary["verdict"] == "not_improved"
    assert Factory.get_job!(job.id, actor: @actor).state == :reported
    assert File.regular?(Path.join([project.workspace, Run.folder(final), "report.md"]))
  end

  test "a refused revision is left out while the other is measured and can be selected",
       %{project: project, job: job, working: [first | _rest]} do
    job =
      PlannedBaseline.revised!(project, job, %{
        "rewrite" => "Some titles, such as the one that becomes #{first["answer"]}, need care.",
        "skillopt" => "Drop the words a, an and the."
      })

    assert [%{"case" => _id, "part" => "answer"}] = PlannedBaseline.step(job, :rewrite).summary["copied"]
    assert PlannedBaseline.step(job, :improvement).summary["copied"] == []

    selection = PlannedBaseline.step(job, :selection)
    assert selection.inputs["candidates"] == ["original", "skillopt"]

    selection = PlannedBaseline.measure!(project, selection, &(&1.arm == "skillopt"))
    assert selection |> PlannedBaseline.attempts() |> Enum.map(& &1.arm) |> Enum.uniq() |> Enum.sort() == ["original", "skillopt"]

    assert %{"candidates" => ["original", "skillopt"], "refused" => ["rewrite"], "selected" => "skillopt"} =
             selection.summary

    assert Factory.get_job!(job.id, actor: @actor).state == :final_test
  end

  test "a text the Skill already held, or an answer inside a longer word, is no copy",
       %{project: project, job: job, working: [first, second | _rest]} do
    # The Skill as it arrived already names the first case's answer.
    original = Path.join([project.workspace, Workspace.intake(job.id, "skill"), "SKILL.md"])
    File.write!(original, "\nKnown slug: #{first["answer"]}\n", [:append])

    job =
      PlannedBaseline.revised!(project, job, %{
        "rewrite" => "Known slug: #{first["answer"]}",
        "skillopt" => "Never write x#{second["answer"]}s."
      })

    assert PlannedBaseline.step(job, :rewrite).summary["copied"] == []
    assert PlannedBaseline.step(job, :improvement).summary["copied"] == []
    assert PlannedBaseline.step(job, :selection).inputs["candidates"] == ["original", "rewrite", "skillopt"]
  end
end

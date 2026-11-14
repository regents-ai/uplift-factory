defmodule UpliftFactory.Factory.SelectionTest do
  # Invariant: a Skill job chooses among its candidates on the selection cases by
  # the rule agreed before anything ran, and tests its choice once, on the final
  # cases, against the original.
  # - The selection measures the original, the plain rewrite and SkillOpt's
  #   revision on the selection cases and selects the one that solves the most
  #   attempts, a tie going to the original, then the rewrite, then SkillOpt's.
  # - The final test measures the selected Skill and the original on the final
  #   cases, the original alone when it was kept. The verdict: improved only when
  #   the selected revision solves more by more than chance; inconclusive within
  #   chance; not improved when the original was kept or the revision did worse
  #   by more than chance. The final cases the revision solved less often than
  #   the original are its regressions; the pass bar is judged on the selected
  #   Skill. The report is written and the job is reported.
  # - A job has one final test. A rerun measures the selected Skill again on the
  #   selection cases alone, compared with the selection's measurement of it, and
  #   leaves the report as it was.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, FinalTest, Improvement, Rewrite, Selection, SkillRerun, SkillTerms}
  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @actor %System{}
  @repeats 3

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("selection-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)

    job =
      project
      |> PlannedBaseline.agreed!(%{PlannedBaseline.terms() | repeats: @repeats})
      |> PlannedBaseline.checked!()

    # The Skill solves the working cases' first repeat, and nothing without it.
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :baseline), &(&1.arm == "with_skill" and &1.repeat == 1))
    job = PlannedBaseline.revised!(project, Factory.get_job!(job.id, actor: @actor))
    %{project: project, job: job}
  end

  test "with no revision solving more than the original, the original is kept and measured alone",
       %{project: project, job: job} do
    selection =
      select!(project, job, %{"original" => [2, 2, 2, 2], "rewrite" => [2, 2, 2, 2], "skillopt" => [3, 3, 1, 0]})

    assert %{"selected" => "original", "candidates" => ~w(original rewrite skillopt)} = selection.summary
    assert selection.summary["skill"] == "jobs/#{job.id}/intake/skill"
    assert solved(selection.summary, "selection") == %{"original" => 8, "rewrite" => 8, "skillopt" => 7}

    final = final!(project, job, %{"original" => [3, 3, 3, 0]})
    assert final.inputs["selected"] == "original"
    assert Map.keys(final.summary["arms"]) == ["original"]
    assert final.summary["comparisons"] == []

    assert %{"verdict" => "not_improved", "regressions" => [], "pass_bar" => 0.8, "pass_bar_met" => false} =
             final.summary

    assert_reported(project, job, final)
  end

  test "the revision that solves the most is selected, a tie going to the earlier, and improves by more than chance",
       %{project: project, job: job} do
    selection =
      select!(project, job, %{"original" => [0, 0, 0, 0], "rewrite" => [3, 3, 3, 3], "skillopt" => [3, 3, 3, 3]})

    rewrite = PlannedBaseline.step(job, :rewrite)
    assert selection.summary["selected"] == "rewrite"
    assert selection.summary["skill"] == Path.join(Run.folder(rewrite), Rewrite.folder())

    final = final!(project, job, %{"original" => [0, 0, 0, 0], "rewrite" => [3, 3, 3, 3]})
    assert {final.inputs["selected"], final.inputs["skill"]} == {"rewrite", selection.summary["skill"]}
    assert solved(final.summary, "final") == %{"original" => 0, "rewrite" => 12}

    assert %{"difference" => 12, "within_chance" => false} = FinalTest.comparison(final.summary, "rewrite")
    assert %{"verdict" => "improved", "regressions" => [], "pass_bar_met" => true} = final.summary
    assert_reported(project, job, final)
  end

  test "within chance the verdict is inconclusive, and the final cases the revision solved less often are its regressions",
       %{project: project, job: job} do
    selection =
      select!(project, job, %{"original" => [1, 1, 1, 1], "rewrite" => [1, 1, 1, 1], "skillopt" => [2, 2, 2, 2]})

    improvement = PlannedBaseline.step(job, :improvement)
    assert selection.summary["selected"] == "skillopt"
    assert selection.summary["skill"] == Path.join(Run.folder(improvement), Improvement.candidate())

    final = final!(project, job, %{"original" => [3, 0, 0, 1], "skillopt" => [0, 3, 3, 1]})
    [regressed | _rest] = job.skill_terms.final

    assert %{"difference" => 3, "within_chance" => true} = FinalTest.comparison(final.summary, "skillopt")
    assert %{"verdict" => "inconclusive", "regressions" => [^regressed], "pass_bar_met" => false} = final.summary
    assert_reported(project, job, final)
  end

  test "a selected revision that does worse by more than chance is not an improvement",
       %{project: project, job: job} do
    select!(project, job, %{"original" => [0, 0, 0, 0], "rewrite" => [0, 0, 0, 0], "skillopt" => [1, 0, 0, 0]})
    final = final!(project, job, %{"original" => [3, 3, 3, 3], "skillopt" => [0, 0, 0, 0]})

    assert %{"difference" => -12, "within_chance" => false} = FinalTest.comparison(final.summary, "skillopt")
    assert final.summary["verdict"] == "not_improved"
    assert final.summary["regressions"] == job.skill_terms.final
    assert_reported(project, job, final)
  end

  test "a job has one final test; a rerun measures the selected Skill again on the selection cases alone",
       %{project: project, job: job} do
    selection =
      select!(project, job, %{"original" => [0, 0, 0, 0], "rewrite" => [3, 3, 2, 1], "skillopt" => [1, 1, 1, 1]})

    final = final!(project, job, %{"original" => [0, 0, 0, 0], "rewrite" => [3, 3, 3, 3]})
    report = Path.join([project.workspace, Run.folder(final), "report.md"])
    written = File.read!(report)
    job = Factory.get_job!(job.id, actor: @actor)

    for move <- [&Factory.finish_selection/2, &Factory.finish_final_test/2, &Factory.finish_improvement/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    model = PlannedBaseline.step(job, :selection).summary["model"]
    assert {:ok, %{state: :rerun} = job} = Factory.rerun_skill(job, model, actor: @actor)
    rerun = PlannedBaseline.step(job, :skill_rerun)

    assert Map.take(rerun.inputs, ~w(set selected skill model)) == %{
             "set" => SkillTerms.folder(job.id, :selection),
             "selected" => "rewrite",
             "skill" => selection.summary["skill"],
             "model" => model
           }

    rerun = PlannedBaseline.measure!(project, rerun, &(&1.repeat <= 2))
    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    # Compared with the selection's measurement of the same Skill: 9 of 12 then, 8 of 12 now.
    assert solved(rerun.summary, "selection") == %{"selection" => 9, "rerun" => 8}
    assert %{"difference" => -1} = SkillRerun.comparison(rerun.summary)
    assert rerun.summary["selection"]["selected"] == "rewrite"

    # Nothing after the final test measured a final case, and the report stands.
    attempts = rerun |> PlannedBaseline.attempts() |> Enum.map(& &1.case_set) |> Enum.uniq()
    assert attempts == ["selection"]
    final_attempts = Enum.filter(Ash.read!(Attempt, actor: @actor), &(&1.job_id == job.id and &1.case_set == "final"))
    assert Enum.all?(final_attempts, &(&1.step_id == final.id))
    assert File.read!(report) == written
    assert job |> steps() |> Enum.count(&(&1.kind == :final_test)) == 1
  end

  # The selection measured, each candidate solving the given number of repeats of
  # each selection case, in the order of their ids: the selection step, and the
  # job at its final test.
  defp select!(project, job, counts) do
    step = PlannedBaseline.measure!(project, PlannedBaseline.step(job, :selection), solving(counts, job.skill_terms.selection))
    assert Factory.get_job!(job.id, actor: @actor).state == :final_test
    assert Selection.select(step.summary, job.skill_terms.candidates) == step.summary["selected"]
    step
  end

  # The final test measured the same way, on the final cases: the final step.
  defp final!(project, job, counts) do
    job = Factory.get_job!(job.id, actor: @actor)
    step = PlannedBaseline.step(job, :final_test)
    assert step.inputs["set"] == SkillTerms.folder(job.id, :final)
    PlannedBaseline.measure!(project, step, solving(counts, job.skill_terms.final))
  end

  defp solving(counts, ids) do
    fn attempt ->
      index = Enum.find_index(ids, &(&1 == attempt.case_id))
      attempt.repeat <= Enum.at(Map.fetch!(counts, attempt.arm), index)
    end
  end

  defp solved(summary, set), do: Map.new(summary["arms"], fn {arm, sets} -> {arm, sets[set]["solved"]} end)

  # The job is reported, its report among the final step's files.
  defp assert_reported(project, job, final) do
    assert Factory.get_job!(job.id, actor: @actor).state == :reported
    assert File.regular?(Path.join([project.workspace, Run.folder(final), "report.md"]))
  end

  defp steps(job), do: job |> Ash.load!(:steps, actor: @actor) |> Map.fetch!(:steps)
end

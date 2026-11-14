defmodule UpliftFactory.Factory.SkillCheckTest do
  # Invariant: a Skill job's intake runs end to end through the job queue.
  # SkillEvaluator's quality check runs on the copy in the workspace; its report
  # is kept with every path relative to the workspace, and each file the step
  # left is recorded with its sha256 and size; the step keeps the findings, and
  # the job then waits for a person to agree what success means. A Skill below
  # the bar is the same: a finished step with findings, not a failure.
  #
  # Runs the real, pinned SkillEvaluator, so only when asked for and with its
  # wheels already in this machine's uv cache: `mix test --include skill_evaluator`.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Owner

  @moduletag :skill_evaluator

  @samples Path.expand("../../../../samples/skills", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
  end

  test "a Skill's intake runs end to end and waits for a person" do
    {step, report} = check("release-slug")

    assert %{exit_status: 0, summary: %{"passed" => true, "findings" => [_ | _]}} = step
    assert report["version"] == step.tool_version
    assert report["overall_passed"]
  end

  test "a Skill below the bar is a finished step with findings" do
    {step, report} = check("unfinished-note")

    assert %{summary: %{"passed" => false, "findings" => [_ | _]}} = step
    assert step.exit_status != 0
    refute report["overall_passed"]
  end

  defp check(sample) do
    project =
      Factory.open_project!("skill-check-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = Factory.open_skill!(project.id, Path.join(@samples, sample), actor: @actor)

    assert %{success: 1} = Oban.drain_queue(queue: :factory)

    assert %{state: :awaiting_success, steps: [step]} =
             Factory.get_job!(job.id, load: [steps: :artifacts], actor: @actor)

    assert %DateTime{} = step.finished_at
    assert step.summary["score"] |> is_number()
    assert step.artifacts |> Enum.map(& &1.kind) |> Enum.sort() == [:output, :report]

    for artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
    end

    report = Enum.find(step.artifacts, &(&1.kind == :report))
    json = File.read!(Path.join(project.workspace, report.path))
    refute json =~ project.workspace
    assert json =~ ~s("jobs/#{job.id}/intake/skill/SKILL.md")

    {step, Jason.decode!(json)}
  end
end

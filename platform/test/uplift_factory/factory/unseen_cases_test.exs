defmodule UpliftFactory.Factory.UnseenCasesTest do
  # Invariant: no step sees a case before its turn.
  # - The baseline, the plain rewrite and SkillOpt's improvement are given the
  #   working cases and nothing else: no selection or final case's text is in
  #   their inputs, their tools' arguments or any file their tools may read.
  # - The selection is given the selection cases and the candidates, and no
  #   final case's text.
  # - Each step's tool cannot read the cases it is not given: the operating
  #   system refuses it.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Measurement, Rewrite, SkillTerms}
  alias UpliftFactory.Factory.Attempt.Run, as: AttemptRun
  alias UpliftFactory.Factory.Job.CaseFiles
  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline
  alias UpliftFactory.Runner.{Tool, Uv}

  @actor %System{}
  @runners Path.expand("../../support/runners", __DIR__)
  @probe %Tool{
    name: "probe",
    version: "0.1.0",
    command: "python",
    environment: "probe",
    runner: Uv,
    time_limit: :timer.seconds(30),
    network: :none
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("unseen-cases-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = project |> PlannedBaseline.agreed!() |> PlannedBaseline.checked!()

    # The Skill fails every working case: each failed attempt leaves its report,
    # with the case's own answer and the reply, as the attempt's run writes it.
    working = cases(project, job, :working)

    baseline =
      PlannedBaseline.measure!(project, PlannedBaseline.step(job, :baseline), fn attempt ->
        report = Path.join([project.workspace, AttemptRun.folder(attempt), Measurement.attempt_report()])
        File.mkdir_p!(Path.dirname(report))
        answer = working[attempt.case_id]["answer"]
        File.write!(report, Jason.encode!(%{case: attempt.case_id, answer: answer, reply: "not-" <> answer}))
        false
      end)

    job = PlannedBaseline.revised!(project, Factory.get_job!(job.id, actor: @actor))
    {selection, _attempts} = PlannedBaseline.plan_step!(project, PlannedBaseline.step(job, :selection))
    %{project: project, job: job, baseline: baseline, selection: selection}
  end

  test "no step before the final test is given a final case, nor one before the selection a selection case",
       %{project: project, job: job, baseline: baseline, selection: selection} do
    [working, selecting, final] = for set <- [:working, :selection, :final], do: texts(cases(project, job, set))
    rewrite = PlannedBaseline.step(job, :rewrite)
    improvement = PlannedBaseline.step(job, :improvement)

    # The rewrite has every failure in view: one for each working case.
    assert length(rewrite.inputs["failures"]) == map_size(cases(project, job, :working))

    for {step, kind} <- [{rewrite, Rewrite}, {improvement, Improvement}] do
      seen = seen(project, step, kind)
      assert Enum.all?(working, &in?(seen, &1))
      refute Enum.any?(selecting ++ final, &in?(seen, &1))
    end

    for attempt <- PlannedBaseline.attempts(baseline) do
      seen = attempt_seen(project, attempt)
      refute Enum.any?(selecting ++ final, &in?(seen, &1))
    end

    attempts = PlannedBaseline.attempts(selection)
    assert attempts |> Enum.map(& &1.arm) |> Enum.uniq() |> Enum.sort() == ~w(original rewrite skillopt)
    seen = Enum.map_join(attempts, &attempt_seen(project, &1)) <> Jason.encode!(selection.inputs)
    assert Enum.all?(selecting, &in?(seen, &1))
    refute Enum.any?(final, &in?(seen, &1))
  end

  test "each step's tool can read the cases it is given and no others",
       %{project: project, job: job, selection: selection} do
    runners = Application.fetch_env!(:uplift_factory, :factory_runners)
    Application.put_env(:uplift_factory, :factory_runners, @runners)
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_runners, runners) end)

    [working, selecting, final] =
      for set <- [:working, :selection, :final], do: Path.join(project.workspace, SkillTerms.folder(job.id, set))

    [final_case | _final] = CaseFiles.files(final)
    [selection_case | _selection] = CaseFiles.files(selecting)
    rewrite = PlannedBaseline.step(job, :rewrite)
    improvement = PlannedBaseline.step(job, :improvement)
    [attempt | _attempts] = PlannedBaseline.attempts(selection)

    for {dir, reads, given, refused} <- [
          {Run.folder(rewrite), Rewrite.reads(rewrite.inputs), [working], [selecting, selection_case, final, final_case]},
          {Run.folder(improvement), Improvement.reads(improvement.inputs), [working],
           [selecting, selection_case, final, final_case]},
          {AttemptRun.folder(attempt), Measurement.attempt_reads(attempt.inputs, ""), [selecting], [final, final_case]}
        ] do
      dir = Path.join(project.workspace, dir)
      File.mkdir_p!(dir)
      reads = Enum.map(reads, &Path.join(project.workspace, &1))

      assert %{exit_status: 0} =
               Uv.run(@probe, [Path.join(@runners, "probe/probe.py"), "files" | given ++ refused], dir, reads: reads)

      files = dir |> Path.join("files.json") |> File.read!() |> Jason.decode!()
      assert Enum.all?(given, &(files[&1]["read"] == "read"))
      assert Enum.all?(refused, &(files[&1]["read"] == "blocked"))
    end
  end

  # Everything a tool's step is given: its inputs, its tool's arguments and
  # every file it may read.
  defp seen(project, step, kind) do
    dir = Path.join(project.workspace, Run.folder(step))

    Jason.encode!(step.inputs) <>
      Enum.join(kind.args(step.inputs, project.workspace, dir), "\n") <>
      files(project, kind.reads(step.inputs))
  end

  defp attempt_seen(project, attempt) do
    Jason.encode!(attempt.inputs) <>
      Enum.join(Measurement.attempt_args(attempt.inputs, attempt.config, project.workspace), "\n") <>
      files(project, Measurement.attempt_reads(attempt.inputs, ""))
  end

  # The contents of every file at or under `paths` of the workspace.
  defp files(project, paths) do
    paths
    |> Enum.map(&Path.join(project.workspace, &1))
    |> Enum.flat_map(&if(File.dir?(&1), do: Path.wildcard(Path.join(&1, "**/*")), else: [&1]))
    |> Enum.filter(&File.regular?/1)
    |> Enum.map_join("\n", &File.read!/1)
  end

  defp cases(project, job, set) do
    folder = Path.join(project.workspace, SkillTerms.folder(job.id, set))
    Map.new(File.ls!(folder), &{Path.rootname(&1), folder |> Path.join(&1) |> File.read!() |> Jason.decode!()})
  end

  # Each case's own text: its prompt, its answer and its wrong answer.
  defp texts(cases), do: Enum.flat_map(Map.values(cases), &[&1["prompt"], &1["answer"], &1["wrong"]])

  # Whether `text` is in `seen`, as it is or as JSON writes it.
  defp in?(seen, text) do
    escaped = text |> Jason.encode!() |> String.slice(1..-2//1)
    String.contains?(seen, text) or String.contains?(seen, escaped)
  end
end

defmodule UpliftFactory.Factory.EvalChainTest do
  # Invariant: an eval job runs end to end through the job queue, from its case
  # check to its report, against the model Ollama serves on this machine.
  # - The build packages the cases its review kept as a Verifiers environment in
  #   its documented shape, Verifiers' own check passes on every case, and its
  #   wheel is built; nothing is published.
  # - The baseline loads that package by its name and asks each case the agreed
  #   number of times, records the settings and the repeats, and says whether the
  #   model met the pass bar; the report is written, naming the rejected cases,
  #   and the job is reported.
  # - A rerun measures the same package again with Verifiers' run command, as a
  #   step of its own, beside the baseline, and leaves the job reported.
  # - Every file a step left is kept as an artifact with its sha256 and size, and
  #   none names a folder of this machine.
  # - The report command gives the report's, the package's and the wheel's full
  #   paths.
  #
  # Runs the real, pinned check, Verifiers and Hatchling against local Ollama, so
  # only when asked for: with the wheels in this machine's uv cache (`uv sync
  # --frozen` in `runners/eval_build` and `runners/measure`), Ollama running and
  # `nemotron-3-nano:4b` pulled, `mix test --include ollama`.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.ReportCommand
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Factory.Attempt.Run, as: AttemptRun
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Owner
  alias UpliftFactory.StepJobs

  @moduletag :ollama
  @moduletag timeout: :timer.minutes(90)

  @sample Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @repeats 2
  @pass_bar 0.9
  @actor %System{}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(90)
      )

    project = Factory.open_project!("eval-chain-test-#{Ecto.UUID.generate()}", :eval, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project, job: Factory.open_eval!(project.id, @sample, actor: @actor)}
  end

  test "an eval job runs from its case check to its report", %{project: project, job: job} do
    check = run(job, :case_check)
    assert check.summary["usable"]

    terms = %{statement: "The reply is the label.", pass_bar: @pass_bar, repeats: @repeats, agreed_by: "Ada"}
    rejected = ["dark-mode", "office-hours"]

    job.id
    |> Factory.get_job!(actor: @actor)
    |> Factory.agree_eval!(terms, actor: @actor)
    |> Factory.review_cases!(%{reviewed_by: "Grace", rejected: rejected}, actor: @actor)

    build = run(job, :eval_build)
    cases = length(File.ls!(Path.join(@sample, "cases"))) - length(rejected)
    module = String.replace(project.name, "-", "_") <> "_eval"

    assert %{
             "package" => package,
             "module" => ^module,
             "cases" => ^cases,
             "validation" => %{"cases" => ^cases, "valid" => ^cases, "gold" => ^cases, "noop" => ^cases}
           } = build.summary

    assert package == project.name <> "-eval"
    folder = Path.join(project.workspace, Step.Run.folder(build))
    environment = Path.join(folder, build.summary["environment"])

    for file <- ["pyproject.toml", "README.md", "src/#{module}/__init__.py", "src/#{module}/taskset.py"],
        do: assert(File.regular?(Path.join(environment, file)), file)

    kept = environment |> Path.join("src/#{module}/cases") |> File.ls!()
    assert length(kept) == cases
    assert build.summary["rejected"] == rejected
    refute Enum.any?(rejected, &("#{&1}.json" in kept))
    assert File.regular?(Path.join(folder, build.summary["wheel"]))

    baseline = run(job, :eval_baseline)
    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    assert %{"tasks" => %{"cases" => ^cases}, "arms" => %{"model" => %{"cases" => score}}} =
             baseline.summary

    assert score["attempts"] == cases * @repeats
    assert score["score"] == score["solved"] / score["attempts"]
    assert baseline.summary["pass_bar_met"] == score["score"] >= @pass_bar
    assert baseline.summary["settings"]["repeats"] == @repeats
    assert Enum.all?(baseline.summary["results"], &(&1["model"] in 0..@repeats))
    assert baseline.summary["results"] |> Enum.map(& &1["model"]) |> Enum.sum() == score["solved"]

    report = Enum.find(baseline.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"
    markdown = File.read!(Path.join(project.workspace, report.path))
    assert Enum.all?(rejected, &(markdown =~ &1))

    job.id |> Factory.get_job!(actor: @actor) |> Factory.rerun_eval!("nemotron-3-nano:4b", actor: @actor)
    rerun = run(job, :eval_rerun)
    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    assert %{
             "arms" => %{"baseline" => %{"cases" => ^score}, "rerun" => %{"cases" => again}},
             "comparisons" => [%{"arms" => ["baseline", "rerun"], "p_value" => p}],
             "baseline" => %{"model" => "nemotron-3-nano:4b"}
           } = rerun.summary

    assert again["attempts"] == cases * @repeats
    assert p >= 0.0 and p <= 1.0

    # Verifiers' run command kept each attempt's messages in the attempt's own folder.
    for attempt <- Ash.load!(rerun, :attempts, actor: @actor).attempts do
      assert File.regular?(Path.join([project.workspace, AttemptRun.folder(attempt), "runs/rerun/traces.jsonl"]))
    end

    for step <- [check, build, baseline, rerun], artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    assert ReportCommand.paths(job.id, ["Report", "Environment", "Wheel"]) == %{
             "Report" => Path.join(project.workspace, report.path),
             "Environment" => environment,
             "Wheel" => Path.join(folder, build.summary["wheel"])
           }
  end

  # Runs the job's step of `kind` as its background jobs would, and gives it back
  # with its artifacts. A measuring step has no exit status of its own: each
  # attempt's tool has one.
  defp run(job, kind) do
    job |> step(kind) |> StepJobs.run!()
    finished = step(job, kind)
    assert %{finished_at: %DateTime{}} = finished
    assert finished.exit_status == if(kind in Kind.measuring(), do: nil, else: 0)
    finished
  end

  defp step(job, kind) do
    job.id
    |> Factory.get_job!(load: [steps: :artifacts], actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.find(&(&1.kind == kind))
  end
end

defmodule Mix.Tasks.UpliftFactory.Report do
  @shortdoc "Prints where a job's report is, and its headline numbers"

  @moduledoc """
  Prints, for the reported job `<job>`, its project's title and customer,
  where its report is in the project's workspace, what success was agreed to
  mean, the headline numbers and whether the pass bar was met. For a Skill
  job, also how its cases were split and revised, which Skill its selection
  chose and where it is, the selected Skill and the original at the final
  cases, whether the difference is more than asking again alone produces, the
  cases it regressed on, the verdict, where the customer's package is with its
  size and sha256 once it is built (`mix uplift_factory.package`), and that
  changing the Skill or improving it again is a new job with fresh final
  cases; for an eval job, where the environment package and its wheel are.
  For an environment job, what it must cover, the sound bar,
  how many tasks are sound and how many attempts at them passed in the
  baseline, or that no baseline ran. For a model job waiting for a person to
  approve training, what was agreed, the split, the baseline on the held-out
  cases, where the training environment and plan are, and whether prime-rl's
  own loader accepts the plan; for a reported model job, what was agreed, the
  candidate on the held-out cases before and after training, the difference,
  the verdict on the training bar, whether the replacement bar was met, how and
  where it trained, and where the report and the adapter are, with each
  adapter file's size and sha256. For every job,
  how many attempts its measurements made, how many of them were retries, and
  what the job cost, from its attempts' and steps' own records. It only reads
  the job's records; it runs nothing.

      mix uplift_factory.report <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    EnvironmentBaseline,
    EvalBaseline,
    FinalTest,
    Job,
    Measurement,
    ModelBaseline,
    ModelFinalTest,
    Soundness
  }

  alias UpliftFactory.Factory.Step.Run

  @usage "Usage: mix uplift_factory.report <job>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> report(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  # Reading records needs only the database, not the site or its job queue.
  defp report(job_id) do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)

    Ecto.Migrator.with_repo(UpliftFactory.Repo, fn _repo ->
      job =
        job_id
        |> Factory.get_job(
          load: [:project, :attempts_count, :retries, :cost_cents, steps: :artifacts],
          actor: %System{}
        )
        |> or_stop()

      (header(job.project) ++ lines(job))
      |> Enum.join("\n")
      |> Mix.shell().info()
    end)
  end

  defp header(project),
    do: [line("Project", "#{project.name} (#{project.kind})") | Command.owner_lines(project)]

  defp lines(%Job{state: :reported, project: %{kind: :skill}} = job) do
    case UpliftFactory.Factory.Package.final_step(job) do
      %{kind: :baseline, summary: %{"qualification" => receipt}} = baseline ->
        [
          line("Job", "#{job.id}, reported"),
          line("Original", "#{receipt["solved"]} of #{receipt["attempts"]} working attempts"),
          line("Verdict", "Starting Skill reached the 90% stopping point"),
          line("Report", Path.join(job.project.workspace, report_path(baseline)))
        ] ++ package(job, baseline) ++ spend(job)

      final ->
        final_skill_lines(job, final)
    end
  end

  defp lines(%Job{state: :reported, project: %{kind: :eval} = project, success: success} = job) do
    baseline = step(job, :eval_baseline)
    build = step(job, :eval_build)
    %{summary: summary} = baseline
    folder = Path.join(project.workspace, Run.folder(build))

    [
      line("Job", "#{job.id}, reported"),
      line("A pass", success.statement),
      line("Repeats", "each case asked #{success.repeats} times"),
      line("Passed", EvalBaseline.passed(summary)),
      line(
        "Pass bar",
        "#{Measurement.percent(summary["pass_bar"])}, #{met(summary["pass_bar_met"])}"
      ),
      line("Report", Path.join(project.workspace, report_path(baseline))),
      line("Environment", Path.join(folder, build.summary["environment"])),
      line("Wheel", Path.join(folder, build.summary["wheel"]))
    ] ++ package(job, baseline) ++ spend(job)
  end

  defp lines(
         %Job{state: :reported, project: %{kind: :environment} = project, coverage: coverage} =
           job
       ) do
    soundness = latest(job, :soundness)
    baseline = latest(job, :environment_baseline)

    [
      line("Job", "#{job.id}, reported"),
      line("Coverage", coverage.statement),
      line(
        "Sound bar",
        "a known-good solution scores at least #{coverage.sound_bar}, doing nothing less"
      ),
      line("Sound", Soundness.sound(soundness.summary)),
      line("Repeats", "each sound task attempted #{coverage.repeats} times in its baseline"),
      line("Baseline", attempted(baseline)),
      line("Report", Path.join(project.workspace, report_path(baseline || soundness)))
    ] ++ package(job, baseline || soundness) ++ spend(job)
  end

  defp lines(
         %Job{
           state: :awaiting_training_approval,
           project: %{kind: :model} = project,
           model_success: success
         } = job
       ) do
    %{summary: baseline} = step(job, :model_baseline)
    package = step(job, :training_package)
    plan = step(job, :training_plan)

    [
      line("Job", "#{job.id}, awaiting training approval"),
      line("Success", success.statement),
      line(
        "Candidate",
        "#{success.candidate_model}, from the weights #{success.candidate_weights}"
      ),
      line(
        "Training bar",
        Measurement.percent(success.training_bar) <> " more, not yet measured"
      ),
      line("Replace bar", Measurement.percent(success.replacement_bar) <> ", not yet measured"),
      line(
        "Split",
        "#{length(success.training_cases)} training cases, #{length(success.held_out_cases)} held out"
      ),
      line("Before", ModelBaseline.measured(baseline, "candidate") <> " at the held-out cases"),
      line(
        "Reference",
        "#{success.reference_model}, #{ModelBaseline.measured(baseline, "reference")}"
      ),
      line("Training", "none has run; it waits for a person's approval"),
      line("Report", Path.join(project.workspace, report_path(plan))),
      line(
        "Environment",
        Path.join([project.workspace, Run.folder(package), package.summary["environment"]])
      ),
      line(
        "Settings",
        Path.join([project.workspace, Run.folder(plan), plan.summary["plan"]["settings"]])
      ),
      line("Loader", loader(plan.summary["settings"]))
    ] ++ spend(job)
  end

  defp lines(
         %Job{state: :reported, project: %{kind: :model} = project, model_success: success} =
           job
       ) do
    %{summary: summary} = final = step(job, :model_final_test)

    %{summary: training} =
      trained = Enum.find(job.steps, &(&1.kind in [:training, :training_gpu]))

    adapter = Path.join(Run.folder(trained), training["adapter"]["folder"])

    training_note =
      case training do
        %{"backend" => "colab", "colab" => %{"gpu" => gpu, "compute_units_used" => cu}} ->
          "prime-rl #{training["prime_rl"]["release"]} (#{training["mode"]}) on Colab #{gpu} (#{if cu, do: "#{cu} CU", else: "unmeasured CU"})"

        _local ->
          "a local toy run, not a GPU run with prime-rl"
      end

    [
      line("Job", "#{job.id}, reported"),
      line("Success", success.statement),
      line(
        "Candidate",
        "#{success.candidate_model}, from the weights #{success.candidate_weights}"
      ),
      line(
        "Split",
        "#{length(success.training_cases)} training cases, #{length(success.held_out_cases)} held out"
      ),
      line("Before", ModelFinalTest.before(summary) <> " at the held-out cases"),
      line("After", ModelFinalTest.solved(summary) <> " at the held-out cases"),
      line("Difference", summary |> ModelFinalTest.comparison() |> Measurement.difference()),
      line("Training bar", Measurement.percent(success.training_bar) <> " more"),
      line("Verdict", FinalTest.verdict_words(summary["verdict"])),
      line(
        "Replace bar",
        "#{Measurement.percent(success.replacement_bar)}, #{met(summary["replacement_met"])}"
      ),
      line(
        "Training",
        "#{training["steps"]} steps on #{training["machine"]["chip"]}, #{training["seconds"]["total"]} s; #{training_note}"
      ),
      line("Report", Path.join(project.workspace, report_path(final))),
      line("Adapter", Path.join(project.workspace, adapter))
    ] ++
      for(
        artifact <- trained.artifacts,
        Path.dirname(artifact.path) == adapter,
        do:
          line(
            "File",
            "#{Path.basename(artifact.path)}, #{artifact.size_bytes} bytes, sha256 #{artifact.sha256}"
          )
      ) ++ package(job, final) ++ spend(job)
  end

  defp lines(
         %Job{state: :reported, project: %{kind: :forecasting} = project, forecast_terms: terms} =
           job
       ) do
    final = step(job, :forecast_eval)
    sc = final.summary["scoring"]
    sig = final.summary["signal_contract"]

    [
      line("Job", "#{job.id}, reported"),
      line("Success", terms.statement),
      line("Baseline", terms.baseline_model),
      line("Candidate", "#{terms.candidate_model} (#{sig["license"]})"),
      line(
        "CRPS",
        "#{sc["baseline_score"]} -> #{sc["candidate_score"]} (delta #{sc["delta"]}, #{Measurement.percent(sc["relative_improvement"])} reduction)"
      ),
      line("Significance", "DM-HLN = #{sc["dm_stat"]}, #{Measurement.p(sc)}"),
      line("Verdict", FinalTest.verdict_words(final.summary["verdict"])),
      line(
        "Signal",
        "#{sig["schema"]} (#{sig["as_of_semantics"]}, split #{sig["split_sha256"]})"
      ),
      line("Report", Path.join(project.workspace, report_path(final)))
    ] ++ package(job, final) ++ spend(job)
  end

  defp lines(
         %Job{
           state: :reported,
           project: %{kind: :model_climb} = project,
           model_climb_terms: terms
         } = job
       ) do
    final = Enum.find(job.steps, &(&1.kind in [:model_climb_local, :model_climb_gpu]))
    ev = final.summary["evaluation"]
    art = final.summary["artifact"]
    proof = final.summary["proof"]

    [
      line("Job", "#{job.id}, reported"),
      line("Success", terms.statement),
      line("Track", "#{terms.track} (#{final.summary["study"]["model_config_id"]})"),
      line("Artifact", "#{art["name"]} (#{art["schema_version"]} / #{art["format"]})"),
      line(
        "Score",
        "#{ev["baseline_score"]} -> #{ev["candidate_score"]} (delta #{ev["delta"]}, p=#{ev["p_value"]})"
      ),
      line("Verdict", FinalTest.verdict_words(ev["verdict"])),
      line("Proof", "#{proof["report_digest"]} (#{proof["schema_version"]})"),
      line("Report", Path.join(project.workspace, report_path(final)))
    ] ++ package(job, final) ++ spend(job)
  end

  defp lines(%Job{id: id, state: state}),
    do:
      Mix.raise(
        "Job #{id} is #{state}: only a reported job, or a model job waiting for training approval, has a report."
      )

  defp final_skill_lines(
         %Job{project: project, success: success, skill_terms: terms} = job,
         final
       ) do
    %{summary: summary} = final
    selected = summary["selected"]

    [
      line("Job", "#{job.id}, reported"),
      line("Success", success.statement),
      line("Repeats", "each case asked #{success.repeats} times in every measurement"),
      line(
        "Split",
        "#{length(terms.working)} working, #{length(terms.selection)} selection, #{length(terms.final)} final cases, sha256 #{terms.split_sha256}"
      ),
      line("Revisions", Integer.to_string(length(job.case_revisions))),
      line("Original", FinalTest.solved(summary, "original") <> " at the final cases")
    ] ++
      selected(summary, selected) ++
      [
        line("Verdict", FinalTest.verdict_words(summary["verdict"])),
        line(
          "Pass bar",
          "#{Measurement.percent(summary["pass_bar"])}, #{met(summary["pass_bar_met"])}"
        ),
        line("Report", Path.join(project.workspace, report_path(final))),
        line(
          "Skill",
          Path.join([project.workspace, step(job, :selection).summary["skill"], "SKILL.md"])
        )
      ] ++
      package(job, final) ++
      [line("Next", FinalTest.next())] ++ spend(job)
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp selected(_summary, "original"),
    do: [line("Selected", "the original, so it alone was measured")]

  defp selected(summary, selected) do
    [
      line("Selected", "#{FinalTest.label(selected)}: #{FinalTest.solved(summary, selected)}"),
      line("Difference", summary |> FinalTest.comparison(selected) |> Measurement.difference()),
      line("Regressions", regressions(summary["regressions"]))
    ]
  end

  # The customer's package, kept on the final test's step once it is built.
  defp package(job, final) do
    case Enum.find(final.artifacts, &(&1.kind == :package)) do
      nil ->
        [line("Package", "not built yet: mix uplift_factory.package #{job.id}")]

      package ->
        [
          line("Package", Path.join(job.project.workspace, package.path)),
          line("Archive", "#{package.size_bytes} bytes, sha256 #{package.sha256}")
        ]
    end
  end

  defp regressions([]), do: "none"
  defp regressions(cases), do: Enum.join(cases, ", ")

  defp spend(job) do
    [
      line("Attempts", Command.attempts(job.attempts_count, job.retries)),
      line("Cost", Command.cents(job.cost_cents))
    ]
  end

  # An environment job may have checked more than one supply of tasks.
  defp latest(job, kind) do
    job.steps
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime, fn -> nil end)
  end

  defp attempted(nil), do: "none: too few tasks are sound"

  defp attempted(%{summary: summary}),
    do: "#{EnvironmentBaseline.passed(summary)} passed, with #{EnvironmentBaseline.mode(summary)}"

  defp report_path(step), do: Enum.find(step.artifacts, &(&1.kind == :report)).path

  defp loader(%{"valid" => true}), do: "prime-rl's own loader accepts the settings"
  defp loader(%{"valid" => false}), do: "prime-rl's own loader refuses the settings"

  defp met(true), do: "met"
  defp met(false), do: "not met"
end

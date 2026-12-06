defmodule Mix.Tasks.UpliftFactory.Review do
  @shortdoc "Records an eval job's case review, then runs it to its report"

  @moduledoc """
  Records the case review of the eval job `<job>`, which waits for it once its
  success is agreed: who reviewed the cases (`--reviewed-by`), what they noted,
  if anything (`--notes`), and each case they rejected (`--reject <id>`, the
  case file's name without `.json`, as often as needed). A rejected case is left
  out of the build and listed in the report; at least ten cases must be left.

  Then it runs the job to its report through the factory's job queue on this
  machine, on the small open model Ollama serves here:

  1. the build: the cases left packaged as a Verifiers environment, checked by
     Verifiers and built into a wheel, not published;
  2. the baseline: each case asked the agreed number of times, and the job's
     report.

  It prints each step's results as the step finishes, then whether the pass bar
  was met and where the report is. Nothing leaves the machine and nothing costs
  money.

      mix uplift_factory.review <job> --reviewed-by "<who reviewed>" [--notes "<notes>"] [--reject <case id> ...]

  Once recorded, the review does not change: a changed review is a new job.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EvalBaseline, Job, Step}
  alias UpliftFactory.Factory.Step.Run

  @usage ~s(Usage: mix uplift_factory.review <job> --reviewed-by "<who reviewed>" [--notes "<notes>"] [--reject <case id> ...])
  @switches [reviewed_by: :string, notes: :string, reject: :keep]

  # The longest time without news: the build's three tries of at most ten
  # minutes, with Oban's backoff between them. A measurement is heard from as
  # each attempt finishes.
  @wait :timer.hours(4)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> review(job_id, options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp review(job_id, options) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    drain_notifications()
    Command.listen()

    terms = %{
      reviewed_by: options[:reviewed_by],
      notes: options[:notes],
      rejected: Keyword.get_values(options, :reject)
    }

    %Job{review: review} = job |> Factory.review_cases(terms, actor: actor) |> or_stop()

    print(
      [
        line("Project", "#{job.project.name} (#{job.project.kind})"),
        line("Job", job.id),
        line(
          "Reviewed",
          "#{review.reviewed_by}, #{Calendar.strftime(review.reviewed_at, "%Y-%m-%d %H:%M UTC")}"
        ),
        line("Rejected", rejected(review.rejected))
      ] ++ if(review.notes, do: [line("Notes", review.notes)], else: [])
    )

    follow(job.id, actor)
  end

  # Prints each step's results as its job moves on, until the job stops.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state == :eval_baseline, do: follow(job_id, actor)
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:eval_baseline, job) do
    %{summary: summary} = step = step(job, :eval_build)

    [
      ran("Build", step),
      line("Package", "#{summary["package"]} #{summary["version"]}, #{summary["cases"]} cases"),
      line(
        "Validation",
        "#{summary["validation"]["valid"]} of #{summary["cases"]} cases: known-good answer passes, empty attempt fails"
      ),
      line("Environment", Path.join(Run.folder(step), summary["environment"])),
      line("Wheel", Path.join(Run.folder(step), summary["wheel"]))
    ]
  end

  defp moved(:reported, job) do
    %{summary: summary} = step = step(job, :eval_baseline)

    [
      ran("Baseline", step),
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line("Passed", EvalBaseline.passed(summary)),
      line("Pass bar", if(summary["pass_bar_met"], do: "met", else: "not met")),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, reported")
    ]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp rejected([]), do: "none"
  defp rejected(ids), do: "#{length(ids)}: #{Enum.join(ids, ", ")}"

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp drain_notifications do
    receive do
      {:notification, :factory_jobs, _payload} -> drain_notifications()
    after
      0 -> :ok
    end
  end
end

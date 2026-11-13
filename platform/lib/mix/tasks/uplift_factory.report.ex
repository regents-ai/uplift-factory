defmodule Mix.Tasks.UpliftFactory.Report do
  @shortdoc "Prints where a reported job's report is, and its headline numbers"

  @moduledoc """
  Prints, for the reported job `<job>`, where its report is in the project's
  workspace, what success was agreed to mean, the headline numbers and whether
  the pass bar was met. For a Skill job, also where the candidate Skill is and
  whether the difference between the original and the candidate is more than
  asking again alone produces; for an eval job, where the environment package
  and its wheel are. It only reads the job's records; it runs nothing.

      mix uplift_factory.report <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EvalBaseline, Improvement, Job, Measurement}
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
      job_id
      |> Factory.get_job(load: [:project, steps: :artifacts], actor: %System{})
      |> or_stop()
      |> lines()
      |> Enum.join("\n")
      |> Mix.shell().info()
    end)
  end

  defp lines(%Job{state: :reported, project: %{kind: :skill} = project, success: success} = job) do
    final = step(job, :final_test)
    improvement = step(job, :improvement)
    %{summary: summary} = final
    comparison = Measurement.comparison(summary, "unseen", "original", "candidate")

    [
      line("Project", "#{project.name} (#{project.kind})"),
      line("Job", "#{job.id}, reported"),
      line("Success", success.statement),
      line("Repeats", "each task asked #{success.repeats} times in every measurement"),
      line(
        "Original",
        Measurement.solved(summary, "original", "unseen") <> " at the unseen tasks"
      ),
      line(
        "Candidate",
        Measurement.solved(summary, "candidate", "unseen") <> " at the unseen tasks"
      ),
      line("Difference", Measurement.difference(comparison)),
      line(
        "Pass bar",
        "#{Measurement.percent(summary["pass_bar"])}, #{met(summary["pass_bar_met"])}"
      ),
      line("Report", Path.join(project.workspace, report_path(final))),
      line(
        "Skill",
        Path.join([
          project.workspace,
          Run.folder(improvement),
          Improvement.candidate(),
          "SKILL.md"
        ])
      )
    ]
  end

  defp lines(%Job{state: :reported, project: %{kind: :eval} = project, success: success} = job) do
    baseline = step(job, :eval_baseline)
    build = step(job, :eval_build)
    %{summary: summary} = baseline
    folder = Path.join(project.workspace, Run.folder(build))

    [
      line("Project", "#{project.name} (#{project.kind})"),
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
    ]
  end

  defp lines(%Job{id: id, state: state}),
    do: Mix.raise("Job #{id} is #{state}: only a reported job has a report.")

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp report_path(step), do: Enum.find(step.artifacts, &(&1.kind == :report)).path

  defp met(true), do: "met"
  defp met(false), do: "not met"
end

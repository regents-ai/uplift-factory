defmodule Mix.Tasks.UpliftFactory.EvalCheck do
  @shortdoc "Checks an eval's cases as the first step of a factory job"

  @moduledoc """
  Opens the eval project `<project>`, or finds it when it is already there,
  takes the eval folder in as a new job, and checks through the factory's job
  queue on this machine whether its cases can become a suite. Then it prints
  what the check found and where the report is. Nothing leaves the machine and
  nothing costs money.

      mix uplift_factory.eval_check <project> <eval folder> --title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]

  A project name is lowercase letters and numbers, with single dashes between
  them. Every run names the project's title, what the customer calls the work,
  and its customer: the company, the person to contact and their email, and,
  when there is one, their account (a UUID). A project that is already there
  keeps the title and customer it was opened with; both are printed. The
  folder holds `description.md`, what the customer's agent does, and `cases/`,
  one `<id>.json` file per case with a `prompt` and its known-good `answer`.
  When the check finds nothing, the job waits for a person to agree what a
  pass is (`mix uplift_factory.agree`).
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job
  alias UpliftFactory.Factory.Step.Run

  # Three attempts, with Oban's backoff between them, fit well inside this.
  @wait :timer.minutes(30)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: Command.owner_switches()) do
      {options, [name, folder], []} ->
        check(name, folder, options)

      _otherwise ->
        Mix.raise(
          "Usage: mix uplift_factory.eval_check <project> <eval folder> " <> Command.owner_usage()
        )
    end
  end

  defp check(name, folder, options) do
    Command.start!()

    actor = %System{}

    project =
      name |> Factory.open_project(:eval, Command.owner(options), actor: actor) |> or_stop()

    Command.listen()

    %Job{id: job_id} =
      project.id |> Factory.open_eval(Path.expand(folder), actor: actor) |> or_stop()

    Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(lines(job), "\n"))
  end

  defp lines(%Job{project: project, steps: [step]} = job) do
    [line("Project", "#{project.name} (#{project.kind})")] ++
      Command.owner_lines(project) ++
      [
        line("Workspace", project.workspace),
        line("Job", "#{job.id}, #{job.state}"),
        line("Check", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))
      ] ++ outcome(job, step)
  end

  defp outcome(%Job{state: :awaiting_success} = job, %{summary: summary} = step) do
    [
      line("Cases", "#{summary["cases"]}, at least #{summary["min_cases"]} needed"),
      line("Usable", if(summary["usable"], do: "yes", else: "no")),
      line("Findings", Integer.to_string(length(summary["findings"])))
    ] ++
      Enum.map(summary["findings"], &finding/1) ++
      [line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path), next(job, summary)]
  end

  defp outcome(%Job{state: :failed}, step) do
    [
      line("Error", step.summary["error"]),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp outcome(job, _step), do: Command.stopped(job)

  defp finding(%{"check" => check, "cases" => [], "message" => message}),
    do: "  #{String.pad_trailing(check, 12)}#{message}"

  defp finding(%{"check" => check, "cases" => cases, "message" => message}),
    do: "  #{String.pad_trailing(check, 12)}#{message}: #{Enum.join(cases, ", ")}"

  defp next(job, %{"usable" => true}),
    do: line("Next", "A person agrees what a pass is: mix uplift_factory.agree #{job.id}")

  defp next(_job, %{"usable" => false}),
    do: line("Next", "Fix the cases and take the folder in again as a new job.")
end

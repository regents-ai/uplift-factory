defmodule Mix.Tasks.UpliftFactory.SkillCheck do
  @shortdoc "Checks a Skill as the first step of a factory job"

  @moduledoc """
  Opens the Skill project `<project>`, or finds it when it is already there,
  takes the Skill folder in as a new job, and runs its quality check through the
  factory's job queue on this machine. Then it prints what the check found and
  where the report is. Nothing leaves the machine and nothing costs money.

      mix uplift_factory.skill_check <project> <skill folder> --title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]

  A project name is lowercase letters and numbers, with single dashes between
  them. Every run names the project's title, what the customer calls the work,
  and its customer: the company, the person to contact and their email, and,
  when there is one, their account (a UUID). A project that is already there
  keeps the title and customer it was opened with; both are printed. The
  folder holds SKILL.md. The job then waits for a person to agree what success
  means for the Skill (`mix uplift_factory.agree`).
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
          "Usage: mix uplift_factory.skill_check <project> <skill folder> " <>
            Command.owner_usage()
        )
    end
  end

  defp check(name, folder, options) do
    Command.start!()

    actor = %System{}

    project =
      name |> Factory.open_project(:skill, Command.owner(options), actor: actor) |> or_stop()

    Command.listen()

    %Job{id: job_id} =
      project.id |> Factory.open_skill(Path.expand(folder), actor: actor) |> or_stop()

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
      line(
        "Score",
        "#{summary["score"]}, grade #{summary["grade"]}, " <> passed(summary["passed"])
      )
    ] ++
      harness_line(summary["harness_check"]) ++
      pii_line(summary["pii_scan"]) ++
      [
        line("Findings", Integer.to_string(length(summary["findings"])))
      ] ++
      Enum.map(
        summary["findings"],
        &"  #{String.pad_trailing(&1["severity"], 8)}#{&1["message"]}"
      ) ++
      [
        line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
        line("Next", "A person agrees what success means: mix uplift_factory.agree #{job.id}")
      ]
  end

  defp outcome(%Job{state: :failed}, step) do
    [
      line("Error", step.summary["error"]),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp outcome(job, _step), do: Command.stopped(job)

  defp harness_line(%{
         "total" => total,
         "loads" => loads,
         "degraded" => degraded,
         "dropped" => dropped
       }) do
    [line("Harnesses", "#{loads}/#{total} load (#{degraded} degraded, #{dropped} dropped)")]
  end

  defp harness_line(_other), do: []

  defp pii_line(%{"overall_passed" => passed?, "overall_status" => status}) do
    [line("PII scan", "#{passed(passed?)} (#{status || "offline"})")]
  end

  defp pii_line(_other), do: []

  defp passed(true), do: "passed"
  defp passed(false), do: "not passed"
end

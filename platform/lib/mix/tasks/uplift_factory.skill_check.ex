defmodule Mix.Tasks.UpliftFactory.SkillCheck do
  @shortdoc "Checks a Skill as the first step of a factory job"

  @moduledoc """
  Opens the Skill project `<project>`, or finds it when it is already there,
  takes the Skill folder in as a new job, and runs its quality check through the
  factory's job queue on this machine. Then it prints what the check found and
  where the report is. Nothing leaves the machine and nothing costs money.

      mix uplift_factory.skill_check <project> <skill folder>

  A project name is lowercase letters and numbers, with single dashes between
  them. The folder holds SKILL.md. The job then waits for a person to agree
  what success means for the Skill (`mix uplift_factory.agree`).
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
  def run([name, folder]) do
    Command.start!()

    actor = %System{}
    project = name |> Factory.open_project(:skill, actor: actor) |> or_stop()
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, Job.topic(project.id))

    %Job{id: job_id} =
      project.id |> Factory.open_skill(Path.expand(folder), actor: actor) |> or_stop()

    Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(lines(job), "\n"))
  end

  def run(_args), do: Mix.raise("Usage: mix uplift_factory.skill_check <project> <skill folder>")

  defp lines(%Job{project: project, steps: [step]} = job) do
    [
      line("Project", "#{project.name} (#{project.kind})"),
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
      ),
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

  defp outcome(%Job{state: :cancelled}, _step),
    do: [line("Stopped", "Someone cancelled the job.")]

  defp passed(true), do: "passed"
  defp passed(false), do: "not passed"
end

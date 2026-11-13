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
  what success means for the Skill.
  """

  use Mix.Task

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job
  alias UpliftFactory.Factory.Step.Run

  # Three attempts, with Oban's backoff between them, fit well inside this.
  @wait :timer.minutes(30)

  @impl Mix.Task
  def run([name, folder]) do
    # Only warnings and errors from the running site, so its lines stay readable.
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)
    Mix.Task.run("app.start")

    actor = %System{}
    project = name |> Factory.open_project(:skill, actor: actor) |> or_stop()
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, Job.topic(project.id))

    %Job{id: job_id} =
      project.id |> Factory.open_job(Path.expand(folder), actor: actor) |> or_stop()

    receive do
      %{payload: %Job{id: ^job_id}} -> :ok
    after
      @wait -> Mix.raise("Job #{job_id} has not finished after 30 minutes.")
    end

    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(lines(job), "\n"))
  end

  def run(_args), do: Mix.raise("Usage: mix uplift_factory.skill_check <project> <skill folder>")

  defp or_stop({:ok, record}), do: record

  # Each refusal's first line says what was wrong; where it came from and the
  # rest are for developers.
  defp or_stop({:error, error}) do
    error.errors
    |> Enum.map_join("\n", fn refusal ->
      %{refusal | bread_crumbs: []} |> Exception.message() |> String.split("\n", parts: 2) |> hd()
    end)
    |> Mix.raise()
  end

  defp lines(%Job{project: project, steps: [step]} = job) do
    [
      line("Project", "#{project.name} (#{project.kind})"),
      line("Workspace", project.workspace),
      line("Job", "#{job.id}, #{job.state}"),
      line("Check", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))
    ] ++ outcome(job.state, step)
  end

  defp outcome(:awaiting_success, %{summary: summary} = step) do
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
        line("Next", "A person agrees what success means for this Skill.")
      ]
  end

  defp outcome(:failed, step) do
    [
      line("Error", step.summary["error"]),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp outcome(:cancelled, _step), do: [line("Stopped", "Someone cancelled the job.")]

  defp line(label, value), do: String.pad_trailing(label, 11) <> value

  defp exit_status(nil), do: ""
  defp exit_status(status), do: ", exit status #{status}"

  defp passed(true), do: "passed"
  defp passed(false), do: "not passed"
end

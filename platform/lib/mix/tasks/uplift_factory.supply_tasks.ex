defmodule Mix.Tasks.UpliftFactory.SupplyTasks do
  @shortdoc "Supplies an environment job's tasks in Harbor's format and checks them"

  @moduledoc """
  Takes the tasks folder in for the environment job `<job>`, which waits for
  its tasks once its coverage is agreed, and checks every task through the
  factory's job queue on this machine with Harbor's own task loader. Then it
  prints what the check found and where the report is. Nothing leaves the
  machine and nothing costs money.

      mix uplift_factory.supply_tasks <job> <tasks folder>

  The folder holds one folder per task in Harbor's task format (Harbor 0.24.0,
  task schema 1.4): `instruction.md`, `task.toml` with every network mode
  `"no-network"`, `environment/` with the task's `Dockerfile`, `tests/test.sh`,
  which writes the task's reward to `/logs/verifier/reward.txt`, and
  `solution/solve.sh`, a known-good solution. There must be at least as many
  usable tasks as were agreed.

  Tasks with findings leave the job waiting for its tasks: fix them and supply
  the folder again. Usable tasks leave it waiting for its soundness check,
  which does not run yet.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job

  # Three attempts, with Oban's backoff between them, fit well inside this.
  @wait :timer.minutes(30)

  @impl Mix.Task
  def run([job_id, folder]) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, Job.topic(job.project_id))

    job |> Factory.supply_tasks(Path.expand(folder), actor: actor) |> or_stop()
    Command.wait!(job.id, @wait)

    job = Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: actor)

    step =
      job.steps
      |> Enum.filter(&(&1.kind == :task_check))
      |> Enum.max_by(& &1.inserted_at, DateTime)

    Mix.shell().info(
      Enum.join(
        [
          line("Project", "#{job.project.name} (#{job.project.kind})"),
          line("Job", "#{job.id}, #{job.state}"),
          line("Check", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))
        ] ++ outcome(job, step),
        "\n"
      )
    )
  end

  def run(_args), do: Mix.raise("Usage: mix uplift_factory.supply_tasks <job> <tasks folder>")

  defp outcome(%Job{state: state} = job, %{summary: summary} = step)
       when state in [:awaiting_tasks, :awaiting_soundness] do
    [
      line("Tasks", "#{summary["tasks"]} supplied, #{summary["wanted"]} agreed"),
      line("Usable", Enum.join(summary["usable_tasks"], ", ")),
      line("Findings", Integer.to_string(length(summary["findings"])))
    ] ++
      Enum.flat_map(summary["findings"], &finding/1) ++
      [
        line("Copied to", job.tasks),
        line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
        next(job)
      ]
  end

  defp outcome(job, _step), do: Command.stopped(job)

  defp finding(%{"check" => check, "tasks" => tasks, "message" => message, "details" => details}) do
    named = if tasks == [], do: "", else: ": #{Enum.join(tasks, ", ")}"

    ["  #{String.pad_trailing(check, 12)}#{message}#{named}"] ++
      Enum.map(details, fn {task, detail} -> "    #{task}: #{detail}" end)
  end

  defp next(%Job{state: :awaiting_tasks}),
    do: line("Next", "Fix the tasks and supply the folder again.")

  defp next(%Job{state: :awaiting_soundness}),
    do:
      line(
        "Next",
        "The soundness check, which does not run yet: no way to run a Harbor task here keeps the factory's network rule."
      )
end

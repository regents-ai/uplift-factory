defmodule Mix.Tasks.UpliftFactory.Resume do
  @shortdoc "Resumes a paused factory job and runs it on"

  @moduledoc """
  Resumes the paused job `<job>`: its steps and attempts still to run are
  queued again, and nothing that finished runs or costs again, nor does a
  costly step that began asking its improver and was stopped: it fails its
  job, keeping what it spent (`UpliftFactory.Factory.Step.Run`). Then it runs the
  job through the factory's job queue on this machine, printing the job's state
  as each step finishes, until the job is paused again, fails, is cancelled,
  waits for a person or is reported (`mix uplift_factory.report`).

      mix uplift_factory.resume <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage "Usage: mix uplift_factory.resume <job>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> resume(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp resume(job_id) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    Command.listen()
    job = job |> Factory.resume_job(actor: actor) |> or_stop() |> Ash.load!(:steps, actor: actor)
    print([line("Job", "#{job.id}, #{job.state}, resumed")])
    if running?(job), do: follow(job.id, actor)
  end

  # Follows the job while one of its steps is still to finish, which may be
  # any step, as long as any may run.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, Command.longest_wait())
    job = Factory.get_job!(job_id, load: :steps, actor: actor)
    print([line("Job", "#{job.id}, #{job.state}")])

    cond do
      state in [:paused, :failed, :cancelled] -> print(Command.stopped(job))
      running?(job) -> follow(job_id, actor)
      true -> :ok
    end
  end

  defp running?(job), do: Enum.any?(job.steps, &is_nil(&1.finished_at))

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))
end

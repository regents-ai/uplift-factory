defmodule Mix.Tasks.UpliftFactory.Pause do
  @shortdoc "Pauses a factory job: nothing new starts, what is running finishes"

  @moduledoc """
  Pauses the job `<job>`, under way or rerunning: its steps and attempts still
  waiting do not start, and the step or attempt running finishes as it would.
  The command following the job then stops once that has finished. Resuming
  (`mix uplift_factory.resume`) runs the job on from there.

      mix uplift_factory.pause <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage "Usage: mix uplift_factory.pause <job>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> pause(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp pause(job_id) do
    Command.control!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    job = job |> Factory.pause_job(actor: actor) |> or_stop()

    Mix.shell().info(
      Enum.join(
        [
          line("Job", "#{job.id}, #{job.state}, paused"),
          line("Running", "What is running finishes; nothing new starts."),
          line("Next", "mix uplift_factory.resume #{job.id}")
        ],
        "\n"
      )
    )
  end
end

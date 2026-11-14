defmodule Mix.Tasks.UpliftFactory.Cancel do
  @shortdoc "Cancels a factory job for good, stopping what is running"

  @moduledoc """
  Cancels the job `<job>`, under way, for good: its attempts still queued or
  running are cancelled, the tool running for it is stopped with every process
  it started, on whichever machine runs it, and nothing of it runs again. What
  its finished steps and attempts recorded stays.

      mix uplift_factory.cancel <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage "Usage: mix uplift_factory.cancel <job>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> cancel(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp cancel(job_id) do
    Command.control!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    job = job |> Factory.cancel_job(actor: actor) |> or_stop()

    Mix.shell().info(line("Job", "#{job.id}, #{job.state}"))
  end
end

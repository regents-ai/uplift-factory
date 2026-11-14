defmodule Mix.Tasks.UpliftFactory.Retry do
  @shortdoc "Tries again an attempt that ended in an error"

  @moduledoc """
  Tries the attempt `<attempt>` again, as a new attempt at the same case, arm
  and repeat, in the same step: the step's totals then count the new attempt
  instead. Only the latest attempt there can be retried, only when it ended in
  an error, and only while its step has not finished. An attempt that ends in
  an error pauses its job, so the retry runs once the job is resumed
  (`mix uplift_factory.resume`); `mix uplift_factory.attempts` lists the
  attempts with their ids.

      mix uplift_factory.retry <attempt>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage "Usage: mix uplift_factory.retry <attempt>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [attempt_id], []} -> retry(attempt_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp retry(attempt_id) do
    Command.control!()

    actor = %System{}
    retry = attempt_id |> Factory.retry_attempt(actor: actor) |> or_stop()
    job = Factory.get_job!(retry.job_id, actor: actor)

    next =
      if job.paused_at,
        do: "The job is paused: mix uplift_factory.resume #{job.id}",
        else: "It runs when the job's queue reaches it."

    Mix.shell().info(
      Enum.join(
        [
          line("Retry", retry.id),
          line("Of", attempt_id),
          line(
            "Case",
            "#{retry.case_set} #{retry.case_id}, #{retry.arm}, repeat #{retry.repeat}"
          ),
          line("Next", next)
        ],
        "\n"
      )
    )
  end
end

defmodule Mix.Tasks.UpliftFactory.Attempts do
  @shortdoc "Lists a factory job's attempts with their state, outcome and cost"

  @moduledoc """
  Lists every attempt the job `<job>` has made, step by step: the step, the case
  set and case, the arm, the repeat, its state and outcome, its score, what it
  cost, the attempt it retries if it is a retry, and its id, which
  `mix uplift_factory.retry` takes. Then how many attempts there are, how many
  are retries, and what the job has cost. It only reads the job's records; it
  runs nothing.

      mix uplift_factory.attempts <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [attempts: 2, cents: 1, line: 2, or_stop: 1]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.TextTable

  @usage "Usage: mix uplift_factory.attempts <job>"
  @headers ["Step", "Set", "Case", "Arm", "Repeat", "State", "Outcome", "Score", "Cost"] ++
             ["Retry of", "Attempt"]

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> list(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  # Reading records needs only the database, not the site or its job queue.
  defp list(job_id) do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)

    Ecto.Migrator.with_repo(UpliftFactory.Repo, fn _repo ->
      job =
        job_id
        |> Factory.get_job(
          load: [:attempts_count, :retries, :cost_cents, attempts: :step],
          actor: %System{}
        )
        |> or_stop()

      rows =
        job.attempts
        |> Enum.sort_by(
          &{DateTime.to_unix(&1.step.inserted_at, :microsecond), &1.case_set, &1.case_id, &1.arm,
           &1.repeat, DateTime.to_unix(&1.inserted_at, :microsecond)}
        )
        |> Enum.map(&row/1)

      Mix.shell().info(
        Enum.join(
          [
            TextTable.render(@headers, rows),
            "",
            line("Attempts", attempts(job.attempts_count, job.retries)),
            line("Cost", cents(job.cost_cents))
          ],
          "\n"
        )
      )
    end)
  end

  defp row(attempt) do
    [
      attempt.step.kind,
      attempt.case_set,
      attempt.case_id,
      attempt.arm,
      attempt.repeat,
      attempt.state,
      attempt.outcome,
      attempt.score,
      cents(attempt.cost_cents),
      attempt.retry_of_id,
      attempt.id
    ]
  end
end

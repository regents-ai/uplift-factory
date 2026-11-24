defmodule UpliftFactory.Factory.Job.Background do
  @moduledoc """
  A job's background jobs in Oban: its steps' runs and completions and its
  attempts' starts and runs, each found by the job id it carries (`job_id`).
  """

  import Ecto.Query, only: [from: 2]

  alias UpliftFactory.Factory.Attempt
  alias UpliftFactory.Factory.Step

  @workers [
    Step.Workers.Run,
    Step.Workers.RunGpu,
    Step.Workers.Complete,
    Attempt.Workers.Start,
    Attempt.Workers.Run
  ]

  @doc "Every background job of the job `job_id`."
  @spec all(String.t()) :: Ecto.Query.t()
  def all(job_id) do
    workers = Enum.map(@workers, &Oban.Worker.to_string/1)

    from(j in Oban.Job,
      where: j.worker in ^workers and fragment("?->>'job_id' = ?", j.args, ^job_id)
    )
  end

  @doc "The background jobs of the job `job_id` still waiting to run: none of them running."
  @spec waiting(String.t()) :: Ecto.Query.t()
  def waiting(job_id),
    do: from(j in all(job_id), where: j.state in ["available", "scheduled", "retryable"])
end

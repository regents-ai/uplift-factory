defmodule Mix.UpliftFactory.Command do
  @moduledoc """
  What the factory's operator commands share: starting the site's job queue on
  this machine, waiting for a job to finish its step, stopping with a refusal's
  plain reason, and printing a labelled line.
  """

  alias UpliftFactory.Factory.Job
  alias UpliftFactory.Factory.Step.Run

  @doc """
  Starts the site with only its warnings and errors shown, so the command's lines
  stay readable. Its job queue runs the step the command waits for.
  """
  @spec start!() :: :ok
  def start! do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)
    Mix.Task.run("app.start")
    :ok
  end

  @doc """
  Waits up to `wait` milliseconds for the job `job_id` to finish its step, fail
  or be cancelled, and gives the job as it was then. The caller subscribes to
  the job's project topic (`UpliftFactory.Factory.Job.topic/1`) before starting
  the step.
  """
  @spec wait!(String.t(), pos_integer()) :: Job.t()
  def wait!(job_id, wait) do
    receive do
      %{payload: %Job{id: ^job_id} = job} -> job
    after
      wait -> Mix.raise("Job #{job_id} has not finished after #{div(wait, 60_000)} minutes.")
    end
  end

  @doc "The record, or stop with each refusal's first line, which says what was wrong."
  @spec or_stop({:ok, record} | {:error, Exception.t()}) :: record when record: struct()
  def or_stop({:ok, record}), do: record

  # Where a refusal came from and the rest of its message are for developers.
  def or_stop({:error, error}) do
    error.errors
    |> Enum.map_join("\n", fn refusal ->
      %{refusal | bread_crumbs: []} |> Exception.message() |> String.split("\n", parts: 2) |> hd()
    end)
    |> Mix.raise()
  end

  @doc "One labelled line of a command's output."
  @spec line(String.t(), String.t()) :: String.t()
  def line(label, value), do: String.pad_trailing(label, 14) <> value

  @doc """
  Why a failed or cancelled job stopped: the step that failed, its error and
  where its output is, or that someone cancelled it. `job` has its steps.
  """
  @spec stopped(Job.t()) :: [String.t()]
  def stopped(%Job{state: :failed, steps: steps}) do
    step = Enum.find(steps, &(&1.summary["error"] != nil))

    [
      line("Failed", "#{step.kind}: #{step.summary["error"]}"),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  def stopped(%Job{state: :cancelled}), do: [line("Stopped", "Someone cancelled the job.")]

  @doc "A step's exit status, as it follows the tool's name."
  @spec exit_status(integer() | nil) :: String.t()
  def exit_status(nil), do: ""
  def exit_status(status), do: ", exit status #{status}"
end

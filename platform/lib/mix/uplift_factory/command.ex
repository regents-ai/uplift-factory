defmodule Mix.UpliftFactory.Command do
  @moduledoc """
  What the factory's operator commands share: starting the site with its job
  queue on this machine, or without it for a command that only records,
  following a job until it moves on, stopping with a refusal's plain reason,
  the options every intake command names a new project's owner with, and
  printing a labelled line.
  """

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, Job, Project}
  alias UpliftFactory.Factory.Step.{Kind, Run}

  @doc """
  Starts the site with only its warnings and errors shown, so the command's lines
  stay readable. Its job queue runs the job the command follows. When the job
  pauses, the queue stops only once the tool it is running has finished, however
  long a factory background job may run (`wait!/2`).
  """
  @spec start!() :: :ok
  def start!, do: start!(shutdown_grace_period: Kind.longest_run())

  @doc """
  Starts the site without its job queue or Oban's plugins, for a command that
  only records: one given while another command runs the job.
  """
  @spec control!() :: :ok
  def control!, do: start!(queues: false, plugins: false)

  defp start!(oban) do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)
    settings = Application.fetch_env!(:uplift_factory, Oban)
    Application.put_env(:uplift_factory, Oban, Keyword.merge(settings, oban))
    Mix.Task.run("app.start")
    :ok
  end

  @doc """
  Listens for the factory's job notices (`UpliftFactory.Factory.Job.Notices`),
  before the command starts the work it waits for.
  """
  @spec listen() :: :ok
  def listen, do: Oban.Notifier.listen([:factory_jobs])

  @doc """
  Waits for the job `job_id` to move on from a step, fail, be cancelled or be
  paused, here or by a command on another machine, and gives its state then, or
  `:paused`. Once the job is paused, the job queue here stops as soon as the
  tool it runs has finished, so nothing is left half run. It stops the command
  when nothing is heard of the job for `wait` milliseconds; each of its
  attempts that finishes is news.
  """
  @spec wait!(String.t(), pos_integer()) :: atom()
  def wait!(job_id, wait) do
    receive do
      {:notification, :factory_jobs, %{"job" => ^job_id, "event" => "pause"}} ->
        :ok = Supervisor.terminate_child(UpliftFactory.Supervisor, Oban)
        :paused

      {:notification, :factory_jobs, %{"job" => ^job_id, "state" => state}} ->
        String.to_existing_atom(state)

      {:notification, :factory_jobs, %{"job" => ^job_id, "attempt" => _attempt}} ->
        wait!(job_id, wait)
    after
      wait ->
        Mix.raise("Nothing has been heard of job #{job_id} for #{div(wait, 60_000)} minutes.")
    end
  end

  @doc """
  The longest a job whose steps may run as long as any may go without news
  (`wait!/2`): three tries of a step as long as a factory background job may
  run (`UpliftFactory.Factory.Step.Kind.longest_run/0`), with Oban's backoff
  between them; a step that costs money runs once.
  """
  @spec longest_wait() :: pos_integer()
  def longest_wait, do: 3 * Kind.longest_run()

  @doc ~S|How many attempts a job has made and how many were retries: "61, 1 retry".|
  @spec attempts(non_neg_integer(), non_neg_integer()) :: String.t()
  def attempts(count, retries), do: "#{count}, #{retries(retries)}"

  defp retries(0), do: "no retries"
  defp retries(1), do: "1 retry"
  defp retries(count), do: "#{count} retries"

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

  @owner [
    title: :string,
    company: :string,
    contact_name: :string,
    contact_email: :string,
    account: :string
  ]

  @doc """
  The options an intake command names its project's owner with, for
  `OptionParser`: the title, the customer's company, contact name and email,
  and, when there is one, their account (a UUID). Every run needs all but the
  account; a project that is already there keeps the ones it was opened with.
  """
  @spec owner_switches() :: keyword()
  def owner_switches, do: @owner

  @doc "How the owner options are written, for an intake command's usage."
  @spec owner_usage() :: String.t()
  def owner_usage,
    do:
      ~s{--title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]}

  @doc "A project's title and customer, from an intake command's options."
  @spec owner(keyword()) :: map()
  def owner(options),
    do: %{
      title: options[:title],
      customer: %{
        company: options[:company],
        contact_name: options[:contact_name],
        contact_email: options[:contact_email],
        account_id: options[:account]
      }
    }

  @doc "A project's title and customer, as the commands print them."
  @spec owner_lines(Project.t()) :: [String.t()]
  def owner_lines(%Project{title: title, customer: customer}),
    do: [line("Title", title), line("Customer", customer(customer))]

  defp customer(%{account_id: nil} = customer),
    do: "#{customer.company}; #{customer.contact_name}, #{customer.contact_email}"

  defp customer(customer),
    do:
      "#{customer.company}; #{customer.contact_name}, #{customer.contact_email}; account #{customer.account_id}"

  @doc """
  Why a job stopped: the step that failed, its error and where its output is;
  that someone cancelled it; or that it is paused, with each attempt that ended
  in an error and how to retry it, and how to resume the job. `job` has its
  steps.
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

  def stopped(%Job{id: job_id, paused_at: %DateTime{}}) do
    errored =
      Attempt
      |> Ash.Query.filter(job_id == ^job_id and outcome == :error and latest)
      |> Ash.Query.sort([:case_set, :case_id, :arm, :repeat])
      |> Ash.read!(actor: %System{})

    [line("Paused", "Nothing new starts until the job is resumed.")] ++
      Enum.flat_map(errored, fn attempt ->
        [
          line(
            "Error",
            "#{attempt.case_set} #{attempt.case_id}, #{attempt.arm}, repeat #{attempt.repeat}: #{attempt.error_message}"
          ),
          line("Retry", "mix uplift_factory.retry #{attempt.id}")
        ]
      end) ++ [line("Next", "mix uplift_factory.resume #{job_id}")]
  end

  @doc ~S|A cost in cents, to a hundredth of a cent: "0 cents", "12.35 cents".|
  @spec cents(Decimal.t()) :: String.t()
  def cents(cents),
    do: "#{cents |> Decimal.round(2) |> Decimal.normalize() |> Decimal.to_string(:normal)} cents"

  @doc "A step's exit status, as it follows the tool's name."
  @spec exit_status(integer() | nil) :: String.t()
  def exit_status(nil), do: ""
  def exit_status(status), do: ", exit status #{status}"
end

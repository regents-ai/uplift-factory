defmodule UpliftFactory.Factory.Step.Fail do
  @moduledoc """
  Records why a step's last try failed, as `summary.error`, finishes the step,
  and fails its job in the same transaction. A failed rerun leaves its job
  `reported`, as it was before.

  The reason is short and plain: the first line of each error the try gave,
  which for a step that wrote no report is the tool's last line
  (`UpliftFactory.Factory.Step.Kind.last_line/2`) and otherwise the error's own
  message. Where the error came from and its stack trace stay in the server's
  log.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job

  @impl true
  def change(changeset, _opts, _context) do
    error = Ash.Changeset.get_argument(changeset, :error)

    changeset
    |> Ash.Changeset.force_change_attributes(%{
      finished_at: DateTime.utc_now(),
      summary: %{"error" => reason(error)}
    })
    |> Ash.Changeset.after_action(fn _changeset, step ->
      %{job: job} = Ash.load!(step, :job, actor: %System{})
      fail_job(job)
      {:ok, step}
    end)
  end

  @doc """
  The first line of each error a background job's last try gave, which AshOban
  gives as Ash made it: a class holding the errors, or one error on its own.
  """
  @spec reason(term()) :: String.t()
  def reason(error) do
    %{errors: errors} = Ash.Error.to_error_class(error)

    Enum.map_join(errors, "\n", fn error ->
      %{error | bread_crumbs: []} |> Exception.message() |> String.split("\n", parts: 2) |> hd()
    end)
  end

  @doc "Fails `job` once one of its steps has failed; a rerun's job is `reported` again."
  @spec fail_job(Job.t()) :: Job.t()
  def fail_job(%Job{state: :rerun} = job), do: Factory.fail_rerun!(job, actor: %System{})
  def fail_job(job), do: Factory.fail_job!(job, actor: %System{})
end

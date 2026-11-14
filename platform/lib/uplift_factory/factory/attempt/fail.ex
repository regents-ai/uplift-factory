defmodule UpliftFactory.Factory.Attempt.Fail do
  @moduledoc """
  Finishes an attempt whose last try failed with an `error` outcome: where it
  stopped (`start`, before its tool ran, as when the spend cap does not cover
  it, or `run`) and why, the first line of each error
  (`UpliftFactory.Factory.Step.Fail.reason/1`). Then it pauses the attempt's
  job, in the same transaction, so nothing more of it runs until the operator
  retries the attempt or resumes the job as it is.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Fail

  @impl true
  def change(%{data: attempt} = changeset, _opts, _context) do
    error = Ash.Changeset.get_argument(changeset, :error)

    changeset
    |> Ash.Changeset.force_change_attributes(%{
      outcome: :error,
      error_kind: error_kind(attempt.state),
      error_message: Fail.reason(error),
      finished_at: DateTime.utc_now()
    })
    |> Ash.Changeset.after_action(fn _changeset, attempt ->
      %{job: job} = Ash.load!(attempt, :job, actor: %System{})
      # Another attempt's error may have paused it already.
      if is_nil(job.paused_at), do: Factory.pause_job!(job, actor: %System{})
      {:ok, attempt}
    end)
  end

  defp error_kind(:queued), do: :start
  defp error_kind(:running), do: :run
end

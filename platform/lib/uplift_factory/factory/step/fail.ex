defmodule UpliftFactory.Factory.Step.Fail do
  @moduledoc """
  Records why a step's last attempt failed, as `summary.error`, finishes the
  step, and fails its job in the same transaction. A failed rerun leaves its job
  `reported`, as it was before.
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
      summary: %{"error" => Exception.message(error)}
    })
    |> Ash.Changeset.after_action(fn _changeset, step ->
      %{job: job} = Ash.load!(step, :job, actor: %System{})
      fail(job)
      {:ok, step}
    end)
  end

  defp fail(%Job{state: :rerun} = job), do: Factory.fail_rerun!(job, actor: %System{})
  defp fail(job), do: Factory.fail_job!(job, actor: %System{})
end

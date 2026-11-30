defmodule UpliftFactory.Factory.Job.AgreeForecast do
  @moduledoc """
  Validates both forecasting models against the commercial license allowlist
  (`UpliftFactory.Factory.Forecasting`) and records `forecast_terms` on the job.
  """

  use Ash.Resource.Change

  require Ash.Expr

  alias UpliftFactory.Factory.Forecasting

  @impl true
  def change(changeset, _opts, _context) do
    baseline = Ash.Changeset.get_argument(changeset, :baseline_model)
    candidate = Ash.Changeset.get_argument(changeset, :candidate_model)

    with {:ok, _base} <- check_arg(baseline, :baseline_model),
         {:ok, _cand} <- check_arg(candidate, :candidate_model) do
      changeset
      |> Ash.Changeset.force_change_attribute(:forecast_terms, %{
        statement: Ash.Changeset.get_argument(changeset, :statement),
        baseline_model: baseline,
        candidate_model: candidate,
        horizon: Ash.Changeset.get_argument(changeset, :horizon),
        season_length: Ash.Changeset.get_argument(changeset, :season_length),
        n_origins: Ash.Changeset.get_argument(changeset, :n_origins),
        step_size: Ash.Changeset.get_argument(changeset, :step_size),
        cutoff_ratio: Ash.Changeset.get_argument(changeset, :cutoff_ratio),
        improvement_bar: Ash.Changeset.get_argument(changeset, :improvement_bar),
        level: Ash.Changeset.get_argument(changeset, :level),
        agreed_by: Ash.Changeset.get_argument(changeset, :agreed_by),
        agreed_at: DateTime.utc_now()
      })
      |> Ash.Changeset.filter(Ash.Expr.expr(state == :awaiting_success))
    else
      {:error, field, reason} ->
        Ash.Changeset.add_error(changeset, field: field, message: reason)
    end
  end

  defp check_arg(model, field) do
    case Forecasting.check_model(model) do
      {:ok, info} -> {:ok, info}
      {:error, reason} -> {:error, field, reason}
    end
  end
end

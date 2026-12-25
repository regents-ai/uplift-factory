defmodule UpliftFactory.Epistemic.ReviewerGauntletWorker do
  @moduledoc """
  Nightly Oban worker auditing active Epistemic campaigns' blind-reviewer
  calibrations and logging cost-aware reviewer routing recommendations.

  Strictly side-effect-safe: inspects `reviewer_calibrations` across active
  campaigns, flags newly retired over-objectors, and emits a `:reviewer_calibrated`
  routing audit event without mutating live search artifacts.
  """

  use Oban.Worker,
    queue: :default,
    max_attempts: 2,
    unique: [period: 3600, states: [:available, :scheduled, :executing]]

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Epistemic
  alias UpliftFactory.Epistemic.{ReviewerCalibration, ReviewerGauntlet}

  @impl Oban.Worker
  def perform(%Oban.Job{}) do
    actor = %SystemActor{}

    case Epistemic.list_campaigns(actor: actor) do
      {:ok, campaigns} ->
        campaigns
        |> Enum.filter(&(&1.status == :active and map_size(&1.reviewer_calibrations || %{}) > 0))
        |> Enum.each(&audit_campaign_reviewers(&1, actor))

        :ok

      {:error, reason} ->
        {:error, reason}
    end
  end

  defp audit_campaign_reviewers(camp, actor) do
    cals = camp.reviewer_calibrations || %{}
    recommended = ReviewerGauntlet.select_best_reviewers(cals, count: 2)

    retired =
      cals
      |> Enum.filter(fn {rid, _} -> ReviewerCalibration.retired?(cals, rid) end)
      |> Enum.map(&elem(&1, 0))
      |> Enum.sort()

    _ =
      Epistemic.append_event(
        %{
          campaign_id: camp.id,
          event_type: :reviewer_calibrated,
          actor_role: "nightly_reviewer_gauntlet",
          wave: camp.current_wave,
          payload: %{
            "schema_version" => "reviewer_gauntlet_v1",
            "recommended_routing" => recommended,
            "retired_reviewers" => retired
          }
        },
        actor: actor
      )

    :ok
  end
end

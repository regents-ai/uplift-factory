defmodule UpliftFactory.Epistemic.SaturationMonitor do
  @moduledoc """
  Wave epistemic information-gain tracker and clean handover packet builder.

  Implements B.6 principle #5 ("Stop when the loop saturates"):
  computes per-wave Information Gain (`IG(w) = verified_promotions +
  newly_falsified_families + cleared_sideways_leads`) and triggers a clean
  handover when consecutive zero-IG waves reach `saturation_waves_limit`, when
  budget is exhausted, or when remaining uncertainty requires an external
  ground-truth authority (human expert or official target-hardware judge).
  """

  @doc "Evaluates information gain for `wave` and determines whether the loop has saturated."
  @spec evaluate_wave(map(), [map()], keyword()) :: map()
  def evaluate_wave(campaign, claims, opts \\ []) do
    wave = Keyword.get(opts, :wave, Map.get(campaign, :current_wave, 0))
    external_oracle = Keyword.get(opts, :external_oracle_required, false)
    residual = Keyword.get(opts, :residual_uncertainty, "")
    validating_rivals = Keyword.get(opts, :validating_rivals, nil)

    counts = wave_ig_counts(campaign, claims, wave)
    ig = counts.verified + counts.falsified + counts.sideways
    next_zero_streak = if ig == 0, do: Map.get(campaign, :zero_ig_waves, 0) + 1, else: 0
    reason = saturation_reason(campaign, next_zero_streak, external_oracle)
    saturated = not is_nil(reason)
    ship_first_ready = counts.verified > 0 and validating_rivals == 0

    handover =
      if saturated do
        build_handover(campaign, claims, residual_uncertainty: non_empty_or(residual, reason))
      else
        nil
      end

    %{
      wave: wave,
      information_gain: ig,
      new_verified_gains: counts.verified,
      new_falsified_families: counts.falsified,
      new_cleared_sideways: counts.sideways,
      next_zero_ig_waves: next_zero_streak,
      ship_first_ready: ship_first_ready,
      recommended_action: if(ship_first_ready, do: "freeze_and_submit_wave1", else: nil),
      saturated: saturated,
      saturation_reason: reason,
      handover_packet: handover
    }
  end

  @doc "Builds an auditable handover packet summarizing survivors, dead ends, and sideways leads."
  @spec build_handover(map(), [map()], keyword()) :: map()
  def build_handover(campaign, claims, opts \\ []) do
    residual =
      Keyword.get(opts, :residual_uncertainty) ||
        "External target-hardware or human ground-truth adjudication required."

    survivors = extract_survivors(claims)
    sideways = extract_sideways(claims)

    %{
      "campaign_slug" => Map.get(campaign, :slug),
      "track" => to_string(Map.get(campaign, :track)),
      "cu_spent" => Map.get(campaign, :cu_spent, 0.0),
      "cu_budget" => Map.get(campaign, :cu_budget, 0.0),
      "waves_completed" => Map.get(campaign, :current_wave, 0),
      "nothing_survived" => survivors == [],
      "surviving_verified_artifacts" => survivors,
      "dead_end_ledger" => Map.get(campaign, :dead_ends) || [],
      "sideways_leads" => sideways,
      "retired_splits" => Map.get(campaign, :retired_splits) || [],
      "basin_exits_taken" => Map.get(campaign, :basin_exits) || [],
      "residual_uncertainty" => residual
    }
  end

  defp wave_ig_counts(campaign, claims, wave) do
    verified =
      Enum.count(claims, fn c ->
        Map.get(c, :wave) == wave and Map.get(c, :state) == :verified_promoted
      end)

    falsified =
      (Map.get(campaign, :dead_ends) || [])
      |> Enum.map(&stringify_keys/1)
      |> Enum.filter(&(Map.get(&1, "wave") == wave))
      |> Enum.map(&Map.get(&1, "mechanism_family"))
      |> Enum.reject(&is_nil/1)
      |> Enum.uniq()
      |> length()

    sideways =
      Enum.count(claims, fn c ->
        Map.get(c, :wave) == wave and Map.get(c, :kind) == :sideways_dual and
          Map.get(c, :state) in [:sideways_cleared, :verified_promoted]
      end)

    %{verified: verified, falsified: falsified, sideways: sideways}
  end

  defp saturation_reason(campaign, next_zero_streak, external_oracle) do
    limit = max(1, Map.get(campaign, :saturation_waves_limit, 2))
    cu_budget = Map.get(campaign, :cu_budget, 0.0)
    cu_spent = Map.get(campaign, :cu_spent, 0.0)
    budget_hit = cu_budget > 0.0 and cu_spent >= cu_budget

    cond do
      budget_hit -> "budget_exhausted"
      external_oracle -> "external_oracle_required"
      next_zero_streak >= limit -> "zero_ig_streak"
      true -> nil
    end
  end

  defp extract_survivors(claims) do
    claims
    |> Enum.filter(&(Map.get(&1, :state) == :verified_promoted))
    |> Enum.map(fn c ->
      %{
        "claim_id" => Map.get(c, :id),
        "mechanism_family" => Map.get(c, :mechanism_family),
        "claim_statement" => Map.get(c, :claim_statement),
        "artifact_path" => Map.get(c, :artifact_path),
        "artifact_sha256" => Map.get(c, :artifact_sha256),
        "reproduction" => Map.get(c, :reproduction)
      }
    end)
  end

  defp extract_sideways(claims) do
    claims
    |> Enum.filter(&(Map.get(&1, :kind) == :sideways_dual))
    |> Enum.map(fn c ->
      %{
        "claim_id" => Map.get(c, :id),
        "state" => to_string(Map.get(c, :state)),
        "claim_statement" => Map.get(c, :claim_statement),
        "sideways_origin" => Map.get(c, :sideways_origin)
      }
    end)
  end

  defp non_empty_or("", fallback), do: fallback
  defp non_empty_or(nil, fallback), do: fallback
  defp non_empty_or(value, _fallback), do: value

  defp stringify_keys(map) when is_map(map) do
    Map.new(map, fn {k, v} -> {to_string(k), v} end)
  end
end

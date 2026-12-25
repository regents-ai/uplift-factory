defmodule UpliftFactory.Epistemic.ReviewerGauntlet do
  @moduledoc """
  Cost-aware Blind-Reviewer Calibration Gauntlet & Dynamic Router
  (`reviewer_gauntlet_v1`) for `UpliftFactory.Epistemic`.

  Evaluates candidate blind reviewers on planted-defect vs. clean-repair pairs
  via `ReviewerCalibration`, computes `(TPR * (1 - FPR)) / max(cost_usd, 0.01)`,
  auto-retires noisy over-objectors, and routes live blind failure-mode reviews
  to the highest-utility non-retired reviewers per dollar.
  """

  alias UpliftFactory.Epistemic.ReviewerCalibration

  @default_min_tpr 0.70
  @default_max_fpr 0.25

  @doc "Computes cost-aware reviewer utility: `(TPR * (1 - FPR)) / max(avg_cost_usd, 0.01)`."
  @spec compute_utility(number(), number(), number()) :: float()
  def compute_utility(tpr, fpr, avg_cost_usd) do
    quality = max(0.0, to_float(tpr)) * max(0.0, 1.0 - to_float(fpr))
    Float.round(quality / max(0.01, to_float(avg_cost_usd)), 4)
  end

  @doc """
  Selects up to `count` highest-utility non-retired blind reviewers from a
  campaign's `reviewer_calibrations` map.
  """
  @spec select_best_reviewers(map(), keyword()) :: [map()]
  def select_best_reviewers(calibrations, opts \\ []) when is_map(calibrations) do
    count = Keyword.get(opts, :count, 2)
    min_tpr = Keyword.get(opts, :min_tpr, @default_min_tpr)
    max_fpr = Keyword.get(opts, :max_fpr, @default_max_fpr)
    cost_map = Keyword.get(opts, :cost_map_usd, %{})
    exclude = MapSet.new(Keyword.get(opts, :exclude_ids, []))

    calibrations
    |> Enum.flat_map(fn {rid, raw_stats} ->
      score_candidate(to_string(rid), raw_stats, exclude, min_tpr, max_fpr, cost_map)
    end)
    |> Enum.sort_by(
      fn r ->
        {r["utility_score"], r["true_positive_rate"] * (1.0 - r["false_positive_rate"]),
         -r["false_positive_rate"], r["reviewer_id"]}
      end,
      :desc
    )
    |> Enum.take(max(0, count))
  end

  @doc "Runs a batch of two-session gauntlet trials through `ReviewerCalibration` and returns routing summary."
  @spec run_trials(map(), [map()], keyword()) :: {:ok, map(), map()} | {:error, String.t()}
  def run_trials(initial_calibrations, trials, opts \\ [])
      when is_map(initial_calibrations) and is_list(trials) do
    result =
      Enum.reduce_while(trials, {:ok, initial_calibrations, []}, fn trial, {:ok, acc, log} ->
        case ReviewerCalibration.record_trial(acc, trial, opts) do
          {:ok, next_acc, scored} -> {:cont, {:ok, next_acc, log ++ [scored]}}
          {:error, reason} -> {:halt, {:error, reason}}
        end
      end)

    case result do
      {:error, reason} ->
        {:error, reason}

      {:ok, final_calibrations, scored_log} ->
        retired =
          final_calibrations
          |> Enum.filter(fn {rid, _} -> ReviewerCalibration.retired?(final_calibrations, rid) end)
          |> Enum.map(&elem(&1, 0))
          |> Enum.sort()

        recommended = select_best_reviewers(final_calibrations, opts)

        summary = %{
          "schema_version" => "reviewer_gauntlet_v1",
          "trials_executed" => length(scored_log),
          "retired_reviewers" => retired,
          "recommended_routing" => recommended,
          "recorded_at" =>
            DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()
        }

        {:ok, final_calibrations, summary}
    end
  end

  defp score_candidate(rid, raw_stats, exclude, min_tpr, max_fpr, cost_map) do
    if MapSet.member?(exclude, rid) or not is_map(raw_stats) or
         ReviewerCalibration.retired?(%{rid => raw_stats}, rid) do
      []
    else
      stats = stringify_keys(raw_stats)
      tpr = to_float(Map.get(stats, "true_positive_rate", 0.0))
      fpr = to_float(Map.get(stats, "false_positive_rate", 1.0))

      if tpr >= min_tpr and fpr <= max_fpr do
        avg_cost = to_float(Map.get(cost_map, rid, Map.get(stats, "avg_cost_usd", 0.05)))
        utility = compute_utility(tpr, fpr, avg_cost)

        [
          %{
            "reviewer_id" => rid,
            "status" => to_string(Map.get(stats, "status", "active")),
            "true_positive_rate" => tpr,
            "false_positive_rate" => fpr,
            "avg_cost_usd" => Float.round(avg_cost, 4),
            "utility_score" => utility,
            "trials" => Map.get(stats, "trials", 0)
          }
        ]
      else
        []
      end
    end
  end

  defp stringify_keys(map), do: Map.new(map, fn {k, v} -> {to_string(k), v} end)
  defp to_float(v) when is_float(v), do: v
  defp to_float(v) when is_integer(v), do: v * 1.0
  defp to_float(_), do: 0.0
end

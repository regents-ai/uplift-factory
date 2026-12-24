defmodule UpliftFactory.Epistemic.DecisionRecord do
  @moduledoc """
  Pre-experiment Decision Record validator for `UpliftFactory.Epistemic`.

  Before pivoting or retiring a search family, persists:

      %{
        "mechanism_family" => "...",
        "action" => "pivot" | "retire_family" | "continue",
        "best_plausible_gain" => 0.08,
        "limiting_assumption_kind" => "explicit_bound" | "single_machine_measurement" | "search_budget",
        "reopen_trigger" => "..."
      }

  Hard epistemic rule: ONLY an `"explicit_bound"` limiting assumption justifies
  ruling out an entire search family (`action: "retire_family"` or
  `rules_out_family: true`). Single-machine measurements or search-budget limits
  may trigger a scoped `"pivot"` with a concrete `reopen_trigger`, never whole-family
  retirement.
  """

  @valid_assumption_kinds ~w(explicit_bound single_machine_measurement search_budget)
  @valid_actions ~w(pivot retire_family continue)

  @doc "Validates and normalizes a pre-experiment Decision Record."
  @spec validate(map()) :: {:ok, map()} | {:error, String.t()}
  def validate(raw) when is_map(raw) do
    r = stringify_keys(raw)
    parsed = parse_fields(r)

    with :ok <- validate_required_fields(parsed),
         :ok <- validate_family_retirement(parsed) do
      {:ok, build_record(r, parsed)}
    end
  end

  def validate(_other), do: {:error, "decision_record must be a map"}

  defp parse_fields(r) do
    action = r |> Map.get("action", "pivot") |> to_string() |> String.trim()

    %{
      family: r |> Map.get("mechanism_family", "") |> to_string() |> String.trim(),
      action: action,
      kind: r |> Map.get("limiting_assumption_kind", "") |> to_string() |> String.trim(),
      trigger: r |> Map.get("reopen_trigger", "") |> to_string() |> String.trim(),
      gain: Map.get(r, "best_plausible_gain"),
      rules_out: Map.get(r, "rules_out_family", action == "retire_family") == true
    }
  end

  defp validate_required_fields(%{family: ""}),
    do: {:error, "decision_record.mechanism_family is required"}

  defp validate_required_fields(%{action: action}) when action not in @valid_actions,
    do: {:error, "decision_record.action must be one of #{inspect(@valid_actions)}"}

  defp validate_required_fields(%{gain: gain}) when not is_number(gain),
    do: {:error, "decision_record.best_plausible_gain must be numeric"}

  defp validate_required_fields(%{kind: kind}) when kind not in @valid_assumption_kinds,
    do:
      {:error,
       "decision_record.limiting_assumption_kind must be one of #{inspect(@valid_assumption_kinds)}"}

  defp validate_required_fields(%{trigger: ""}),
    do: {:error, "decision_record.reopen_trigger is required"}

  defp validate_required_fields(_parsed), do: :ok

  defp validate_family_retirement(%{
         action: action,
         rules_out: rules_out,
         kind: kind,
         family: fam
       })
       when (action == "retire_family" or rules_out) and kind != "explicit_bound" do
    {:error,
     "only limiting_assumption_kind=\"explicit_bound\" justifies ruling out search family #{inspect(fam)}; got #{inspect(kind)} — use action=\"pivot\" with a reopen_trigger instead"}
  end

  defp validate_family_retirement(_parsed), do: :ok

  defp build_record(r, parsed) do
    %{
      "decision_id" => Map.get(r, "decision_id") || Ash.UUID.generate(),
      "mechanism_family" => parsed.family,
      "action" => parsed.action,
      "best_plausible_gain" => parsed.gain * 1.0,
      "limiting_assumption_kind" => parsed.kind,
      "limiting_assumption_detail" =>
        r |> Map.get("limiting_assumption_detail", "") |> to_string() |> String.trim(),
      "reopen_trigger" => parsed.trigger,
      "rules_out_family" => parsed.rules_out,
      "recorded_at" =>
        Map.get(r, "recorded_at") ||
          DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()
    }
  end

  defp stringify_keys(map), do: Map.new(map, fn {k, v} -> {to_string(k), v} end)
end

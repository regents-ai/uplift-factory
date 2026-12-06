defmodule UpliftFactory.Factory.Forecasting do
  @moduledoc """
  Shared contracts and fail-closed commercial license allowlist for the
  Forecasting line (`:forecasting`).

  Only forecasting models with verified Apache-2.0, MIT, or BSD-3-Clause
  commercial licenses are accepted. Non-commercial research weights (such as
  TimesFM 3.x and Moirai) and unregistered identifiers are refused.

  Matches `runners/forecasting/license_gate.py` and the `uplift-package/2` +
  `chainagent-signal/1` signal contract.
  """

  @allowed_licenses ~w(Apache-2.0 MIT BSD-3-Clause)

  @registry %{
    "classical/seasonal-naive" => %{
      "license" => "BSD-3-Clause",
      "family" => "classical",
      "weights_sha256" => "deterministic:classical/seasonal-naive/v1"
    },
    "classical/ets-damped" => %{
      "license" => "BSD-3-Clause",
      "family" => "classical",
      "weights_sha256" => "deterministic:classical/ets-damped/v1"
    },
    "classical/ar-ridge" => %{
      "license" => "BSD-3-Clause",
      "family" => "classical",
      "weights_sha256" => "deterministic:classical/ar-ridge/v1"
    },
    "classical/ets-damped-recent" => %{
      "license" => "BSD-3-Clause",
      "family" => "classical",
      "weights_sha256" => "deterministic:classical/ets-damped-recent/v1"
    },
    "classical/ar-ridge-strong" => %{
      "license" => "BSD-3-Clause",
      "family" => "classical",
      "weights_sha256" => "deterministic:classical/ar-ridge-strong/v1"
    },
    "amazon/chronos-bolt-tiny" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-bolt-mini" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-bolt-small" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-bolt-base" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-2" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-3-tiny" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-3-mini" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-3-small" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-3-base" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "amazon/chronos-3-large" => %{"license" => "Apache-2.0", "family" => "foundation"},
    "ibm-granite/granite-timeseries-ttm-r1" => %{
      "license" => "Apache-2.0",
      "family" => "foundation"
    },
    "ibm-granite/granite-timeseries-ttm-r2" => %{
      "license" => "Apache-2.0",
      "family" => "foundation"
    },
    "nixtla/statsforecast-autoets" => %{"license" => "Apache-2.0", "family" => "classical"},
    "nixtla/statsforecast-autoarima" => %{"license" => "Apache-2.0", "family" => "classical"},
    "nixtla/statsforecast-autotheta" => %{"license" => "Apache-2.0", "family" => "classical"}
  }

  @denied_prefixes [
    {"google/timesfm-3",
     "non-commercial research weights (TimesFM 3.x is excluded from commercial redistribution)"},
    {"salesforce/moirai",
     "non-commercial / restricted weights (Moirai weights are excluded from commercial allowlist)"},
    {"time-series-foundation-models/lag-llama", "unverified commercial weight provenance"}
  ]

  @doc "The SPDX commercial licenses permitted for forecasting weights."
  @spec allowed_licenses() :: [String.t()]
  def allowed_licenses, do: @allowed_licenses

  @doc "Checks `model_id` against the fail-closed commercial license allowlist."
  @spec check_model(String.t()) :: {:ok, map()} | {:error, String.t()}
  def check_model(model_id) when is_binary(model_id) do
    cleaned = String.trim(model_id)
    lower = String.downcase(cleaned)

    cond do
      cleaned == "" ->
        {:error, "Model identifier must be a non-empty string"}

      denied =
          Enum.find(@denied_prefixes, fn {prefix, _reason} ->
            String.starts_with?(lower, prefix)
          end) ->
        {_prefix, reason} = denied
        {:error, "Refused forecasting model #{inspect(cleaned)}: #{reason}"}

      entry = Map.get(@registry, cleaned) ->
        if entry["license"] in @allowed_licenses do
          {:ok, Map.merge(entry, %{"allowed" => true, "model" => cleaned})}
        else
          {:error,
           "Refused forecasting model #{inspect(cleaned)}: license #{inspect(entry["license"])} is not allowed"}
        end

      true ->
        {:error,
         "Refused unregistered forecasting model #{inspect(cleaned)}: only verified Apache-2.0 / MIT / BSD-3-Clause models are permitted"}
    end
  end

  def check_model(_other), do: {:error, "Model identifier must be a non-empty string"}

  @doc "Returns true when `model_id` passes the commercial license allowlist."
  @spec allowed_model?(String.t()) :: boolean()
  def allowed_model?(model_id), do: match?({:ok, _entry}, check_model(model_id))

  @doc """
  Validates a `chainagent-signal/1` signal contract map from a forecasting
  evaluation summary.
  """
  @spec valid_signal_contract?(map()) :: boolean()
  def valid_signal_contract?(
        %{
          "schema" => "chainagent-signal/1",
          "as_of_semantics" => "strict_causal",
          "metric" => "crps",
          "model" => model,
          "baseline_model" => baseline,
          "license" => license
        } = contract
      ) do
    license in @allowed_licenses and
      allowed_model?(model) and
      allowed_model?(baseline) and
      valid_signal_fields?(contract, model)
  end

  def valid_signal_contract?(_other), do: false

  defp valid_signal_fields?(
         %{
           "weights_sha256" => sha,
           "freq" => freq,
           "horizon" => horizon,
           "quantiles" => [_ | _],
           "cutoff_ts" => cutoff_ts,
           "split_sha256" => split_sha
         },
         model
       ) do
    valid_weights_sha?(sha, model) and
      non_empty_binary?(freq) and
      is_integer(horizon) and horizon > 0 and
      non_empty_binary?(cutoff_ts) and
      is_binary(split_sha) and byte_size(split_sha) == 64
  end

  defp valid_signal_fields?(_other, _model), do: false

  defp valid_weights_sha?(sha, model) when is_binary(sha) and is_binary(model) do
    cond do
      String.starts_with?(sha, "sha256:") ->
        byte_size(sha) > byte_size("sha256:")

      String.starts_with?(model, "classical/") ->
        non_empty_binary?(sha) and not String.starts_with?(sha, "unverified:")

      true ->
        false
    end
  end

  defp valid_weights_sha?(_sha, _model), do: false

  defp non_empty_binary?(val), do: is_binary(val) and val != ""
end

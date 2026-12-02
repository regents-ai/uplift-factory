defmodule UpliftFactory.Factory.ManagedOrder do
  @moduledoc "The fixed five paid offers and the scope of their recorded founder start."
  @offers %{
    "skills-pilot-v2" => {"skill", 14_900, 1_000},
    "skills-pilot-v3" => {"skill", 14_900, 1_000},
    "evals-pilot-v3" => {"eval", 39_900, 3_000},
    "environments-pilot-v3" => {"environment", 89_900, 7_500},
    "forecasting-pilot-v3" => {"forecasting", 179_000, 5_000}
  }

  def pilot?(%{"offer" => offer}), do: Map.has_key?(@offers, offer) or offer == "models-pilot-v3"
  def pilot?(_order), do: false

  def runbook(
        %{
          "offer" => offer,
          "kind" => kind,
          "quote_cents" => quote,
          "cogs_cap_cents" => cap,
          "manual_started_at" => timestamp,
          "success" => success,
          "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => cap}
        } = order
      )
      when is_binary(timestamp) and is_binary(success) and success != "" and is_integer(cap) and
             cap > 0 do
    with {^kind, ^quote, max_cap} when cap <= max_cap <- terms(offer, order["model_tier"]),
         {:ok, at, 0} <- DateTime.from_iso8601(timestamp) do
      rb = %{
        mode: :auto,
        auto_deliver: false,
        max_gpu_cents: cap,
        manual_started_at: at,
        managed_offer: offer,
        order_success: success,
        model_tier: order["model_tier"]
      }

      {:ok,
       if(kind == "skill",
         do: Map.merge(rb, %{skills_pilot_success: success, skills_pilot_offer: offer}),
         else: rb
       )}
    else
      _ -> {:error, :invalid_manual_start_or_price}
    end
  end

  def runbook(_order), do: {:error, :missing_founder_start_or_invalid_cap}

  defp terms("models-pilot-v3", "standard"), do: {"model", 149_000, 6_000}
  defp terms("models-pilot-v3", "moe"), do: {"model", 299_000, 25_000}
  defp terms(offer, nil), do: Map.get(@offers, offer)
  defp terms(_offer, _tier), do: nil
end

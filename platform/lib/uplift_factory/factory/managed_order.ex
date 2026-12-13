defmodule UpliftFactory.Factory.ManagedOrder do
  @moduledoc "The paid offers and the scope of their recorded founder start."
  @skills_card_offer "skills-pilot-card-v1"
  @skills_x402_offer "skills-pilot-x402-v1"
  @offers %{
    "skills-pilot-v2" => {"skill", 14_900, 1_000},
    "skills-pilot-v3" => {"skill", 14_900, 1_000},
    "skills-pilot-x402-v1" => {"skill", 14_900, 1_000},
    "evals-pilot-v3" => {"eval", 39_900, 3_000},
    "environments-pilot-v3" => {"environment", 89_900, 7_500},
    "forecasting-pilot-v3" => {"forecasting", 179_000, 5_000}
  }

  defguard is_colab_skill_offer(offer)
           when offer in ["skills-pilot-v3", @skills_card_offer, @skills_x402_offer]

  defguard is_managed_skill_offer(offer)
           when offer == "skills-pilot-v2" or is_colab_skill_offer(offer)

  def pilot?(%{"offer" => offer}),
    do: Map.has_key?(@offers, offer) or offer in ["models-pilot-v3", @skills_card_offer]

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
    with {^kind, ^quote, max_cap} when cap <= max_cap <- terms(offer, order["model_tier"], quote),
         {:ok, at, 0} <- DateTime.from_iso8601(timestamp) do
      rb = %{
        mode: :auto,
        auto_deliver: false,
        max_gpu_cents: cap,
        manual_started_at: at,
        managed_offer: offer,
        order_success: success,
        model_tier: order["model_tier"],
        preferred_model: order["preferred_model"],
        eval_hf_model: order["eval_hf_model"],
        recommended_gpu: order["recommended_gpu"],
        collateral_urls: normalize_urls(order["collateral_urls"]),
        input_fileverse_url: order["input_fileverse_url"]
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

  defp terms("models-pilot-v3", "standard", _quote), do: {"model", 149_000, 6_000}
  defp terms("models-pilot-v3", "moe", _quote), do: {"model", 299_000, 25_000}

  defp terms(@skills_card_offer, nil, quote) when is_integer(quote) and quote > 0,
    do: {"skill", quote, min(1_000, quote)}

  # Call-less x402 / Arc / Tempo MPP promo & standard Skill Uplift orders:
  # accept dynamic promo pricing (e.g. $1.00 = 100 cents up to $149.00 = 14_900 cents)
  # while keeping the Colab COGS cap bounded at 2_000 cents ($20) for early-customer
  # quality + empirical spend-vs-uplift plateau calibration.
  defp terms(@skills_x402_offer, nil, quote) when is_integer(quote) and quote in 1..14_900,
    do: {"skill", quote, 2_000}

  defp terms(offer, nil, _quote), do: Map.get(@offers, offer)
  defp terms(_offer, _tier, _quote), do: nil

  defp normalize_urls(urls) when is_list(urls),
    do: Enum.filter(urls, &(is_binary(&1) and String.starts_with?(&1, "https://")))

  defp normalize_urls(_), do: []
end

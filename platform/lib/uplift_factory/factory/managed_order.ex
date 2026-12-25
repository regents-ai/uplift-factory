defmodule UpliftFactory.Factory.ManagedOrder do
  @moduledoc "The paid offers and the scope of their recorded founder start."
  @skills_card_offer "skills-pilot-card-v1"
  @skills_x402_offer "skills-pilot-x402-v1"
  @skills_adoption_gate_offer "skills-adoption-gate-v1"
  @skill_diet_offer "skill-diet-v1"
  @environments_uplift_offer "environments-uplift-v1"
  @agent_bench_offer "personal-agent-bench-v1"
  @trace_autofa_offer "trace-autofa-v1"
  @codebase_rl_offer "codebase-rl-v1"
  @cloak_model_pack_offer "cloak-model-pack-v1"
  @offers %{
    "skills-pilot-v2" => {"skill", 14_900, 1_000},
    "skills-pilot-v3" => {"skill", 14_900, 1_000},
    "skills-pilot-x402-v1" => {"skill", 14_900, 2_000},
    "skills-adoption-gate-v1" => {"skill", 500, 1_000},
    "skill-diet-v1" => {"skill", 300, 1_500},
    "evals-pilot-v3" => {"eval", 39_900, 3_000},
    "personal-agent-bench-v1" => {"eval", 50, 500},
    "trace-autofa-v1" => {"eval", 100, 2_000},
    "environments-pilot-v3" => {"environment", 89_900, 7_500},
    "environments-uplift-v1" => {"environment", 89_900, 7_500},
    "codebase-rl-v1" => {"model", 9_900, 10_000},
    "cloak-model-pack-v1" => {"model", 9_900, 10_000},
    "forecasting-pilot-v3" => {"forecasting", 179_000, 5_000}
  }

  defguard is_colab_skill_offer(offer)
           when offer in [
                  "skills-pilot-v3",
                  @skills_card_offer,
                  @skills_x402_offer,
                  @skills_adoption_gate_offer,
                  @skill_diet_offer
                ]

  defguard is_managed_skill_offer(offer)
           when offer == "skills-pilot-v2" or is_colab_skill_offer(offer)

  @doc "True when `offer` is the self-serve Paired-Contrast Skill Adoption Gate offer."
  @spec adoption_gate_offer?(term()) :: boolean()
  def adoption_gate_offer?(@skills_adoption_gate_offer), do: true
  def adoption_gate_offer?(_offer), do: false

  @doc "True when `env_mode` selects a Paired-Contrast Skill Adoption Gate tier."
  @spec adoption_gate_env_mode?(term()) :: boolean()
  def adoption_gate_env_mode?(mode)
      when mode in ["adoption_gate", "adoption_gate_extended", "adoption_gate_deep"],
      do: true

  def adoption_gate_env_mode?(_mode), do: false

  @doc "True when `offer` is a managed or self-serve Environment uplift offer."
  @spec environment_offer?(term()) :: boolean()
  def environment_offer?(offer)
      when offer in ["environments-pilot-v3", @environments_uplift_offer],
      do: true

  def environment_offer?(_offer), do: false

  @doc "True when `offer` is the self-serve Personal Agent Setup Judgment offer."
  @spec agent_bench_offer?(term()) :: boolean()
  def agent_bench_offer?(@agent_bench_offer), do: true
  def agent_bench_offer?(_offer), do: false

  @doc "True when `offer` is the self-serve AutoFA Trace Diagnosis offer."
  @spec trace_autofa_offer?(term()) :: boolean()
  def trace_autofa_offer?(@trace_autofa_offer), do: true
  def trace_autofa_offer?(_offer), do: false

  @doc "True when `offer` is the self-serve Tier 1 Codebase RL offer."
  @spec codebase_rl_offer?(term()) :: boolean()
  def codebase_rl_offer?(@codebase_rl_offer), do: true
  def codebase_rl_offer?(_offer), do: false

  @doc "True when `offer` is the self-serve Skill Diet & Code-Graduation offer."
  @spec skill_diet_offer?(term()) :: boolean()
  def skill_diet_offer?(@skill_diet_offer), do: true
  def skill_diet_offer?(_offer), do: false

  @doc "True when `offer` is the unified Cloak/Mobile Speed + Domain Local Model Pack offer."
  @spec cloak_model_pack_offer?(term()) :: boolean()
  def cloak_model_pack_offer?(@cloak_model_pack_offer), do: true
  def cloak_model_pack_offer?(_offer), do: false

  @doc "True when `offer` is a known managed or self-serve Techtree offer ID."
  @spec pilot_offer?(term()) :: boolean()
  def pilot_offer?(offer) when is_binary(offer),
    do: Map.has_key?(@offers, offer) or offer in ["models-pilot-v3", @skills_card_offer]

  def pilot_offer?(_offer), do: false

  def pilot?(%{"offer" => offer}), do: pilot_offer?(offer)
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
      env_mode = non_empty_string(order["env_mode"])

      rb = %{
        mode: :auto,
        auto_deliver: false,
        max_gpu_cents: cap,
        manual_started_at: at,
        managed_offer: offer,
        order_success: success,
        model_tier: order["model_tier"],
        preferred_model: order["preferred_model"],
        target_harness: non_empty_string(order["target_harness"]),
        target_effort: non_empty_string(order["target_effort"]),
        api_provider: non_empty_string(order["api_provider"]),
        api_model: non_empty_string(order["api_model"]),
        evaluation_mode: non_empty_string(order["evaluation_mode"]),
        eval_hf_model: order["eval_hf_model"],
        recommended_gpu: order["recommended_gpu"],
        env_mode: env_mode,
        synthesize_env:
          order["synthesize_env"] == true or env_mode == "synthesized_skill2env" or
            adoption_gate_env_mode?(env_mode) or adoption_gate_offer?(offer),
        case_format: non_empty_string(order["case_format"]),
        repo_url: normalize_https_url(order["repo_url"]),
        payment_rail: non_empty_string(order["payment_rail"]),
        coupled_env_snapshots: order["coupled_env_snapshots"] == true,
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

  # Card / Stripe promo & standard Skill Uplift orders: separate customer price
  # ($1.00 promo up to $149.00 standard) from the internal $20 Colab COGS ceiling.
  defp terms(@skills_card_offer, nil, quote) when is_integer(quote) and quote in 1..14_900,
    do: {"skill", quote, 2_000}

  # Call-less 3-rail (Base x402 / Tempo MPP / Circle Arc / Stripe Checkout) promo
  # & standard Skill Uplift orders: accept dynamic buyer pricing ($1.00..$149.00)
  # while keeping the internal Colab COGS ceiling bounded at 2_000 cents ($20).
  defp terms(@skills_x402_offer, nil, quote) when is_integer(quote) and quote in 1..14_900,
    do: {"skill", quote, 2_000}

  # Paired-Contrast Skill Adoption Gate (`skills-adoption-gate-v1`): $1-$5 buyer
  # pricing (100..500 cents) with bounded internal compute ceiling.
  defp terms(@skills_adoption_gate_offer, nil, quote)
       when is_integer(quote) and quote in 100..500,
       do: {"skill", quote, 1_000}

  # Skill Diet & Code-Graduation (`skill-diet-v1`): $1-$15 buyer pricing
  # (100..1,500 cents) with bounded $15 internal compute ceiling.
  defp terms(@skill_diet_offer, nil, quote)
       when is_integer(quote) and quote in 100..1_500,
       do: {"skill", quote, 1_500}

  # Unified Cloak/Mobile Speed + Domain Model Pack (`cloak-model-pack-v1`):
  # standard ($99..$1,490) or MoE ($199..$2,990) with bounded internal compute cap.
  defp terms(@cloak_model_pack_offer, tier, quote)
       when tier in [nil, "standard", "mid_level", "small_model"] and is_integer(quote) and
              quote in 100..149_000,
       do: {"model", quote, 10_000}

  defp terms(@cloak_model_pack_offer, tier, quote)
       when tier in ["moe", "frontier"] and is_integer(quote) and quote in 100..299_000,
       do: {"model", quote, 10_000}

  # Call-less 3-rail Environment Uplift orders (`environments-uplift-v1`): accept
  # dynamic buyer pricing ($0.01..$899.00, default $10 promo) with a $75 COGS cap.
  defp terms(@environments_uplift_offer, nil, quote)
       when is_integer(quote) and quote in 1..89_900,
       do: {"environment", quote, 7_500}

  # Call-less 3-rail Personal Agent Setup Judgment (`personal-agent-bench-v1`):
  # dynamic buyer pricing ($0.01..$50.00, default $0.50) with a $5 COGS cap.
  defp terms(@agent_bench_offer, nil, quote)
       when is_integer(quote) and quote in 1..5_000,
       do: {"eval", quote, 500}

  # Call-less 3-rail Automated Failure Analysis (`trace-autofa-v1`):
  # dynamic buyer pricing ($0.01..$50.00, $1.00 classify / $5.00 discover) with a $20 COGS cap.
  defp terms(@trace_autofa_offer, nil, quote)
       when is_integer(quote) and quote in 1..5_000,
       do: {"eval", quote, 2_000}

  # Call-less 3-rail Tier 1 Codebase RL (`codebase-rl-v1`):
  # standard 4B-14B ($99 promo..$1,490) or MoE 30B-35B ($299 promo..$2,990), bounded COGS cap.
  defp terms(@codebase_rl_offer, tier, quote)
       when tier in [nil, "standard"] and is_integer(quote) and quote in 1..149_000,
       do: {"model", quote, 10_000}

  defp terms(@codebase_rl_offer, "moe", quote)
       when is_integer(quote) and quote in 1..299_000,
       do: {"model", quote, 10_000}

  defp terms(offer, nil, _quote), do: Map.get(@offers, offer)
  defp terms(_offer, _tier, _quote), do: nil

  defp normalize_urls(urls) when is_list(urls),
    do: Enum.filter(urls, &(is_binary(&1) and String.starts_with?(&1, "https://")))

  defp normalize_urls(_), do: []

  defp normalize_https_url(url) when is_binary(url) do
    trimmed = String.trim(url)
    if String.starts_with?(trimmed, "https://"), do: trimmed, else: nil
  end

  defp normalize_https_url(_), do: nil

  defp non_empty_string(val) when is_binary(val) do
    trimmed = String.trim(val)
    if trimmed != "", do: trimmed, else: nil
  end

  defp non_empty_string(_), do: nil
end

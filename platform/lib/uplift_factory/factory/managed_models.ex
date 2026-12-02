defmodule UpliftFactory.Factory.ManagedModels do
  @moduledoc "The fixed training base and local evaluation terms for each founder-invoiced Models tier."

  @external_resource Path.expand("../../../../runners/model_training/managed_tiers.json", __DIR__)
  @tiers Map.new(Jason.decode!(File.read!(@external_resource)), fn {tier, data} ->
           {tier,
            %{
              candidate_model: data["candidate_model"],
              candidate_weights: data["candidate_weights"],
              revision: data["revision"],
              reference_model: "nemotron-3-nano:4b",
              gpu: Map.fetch!(%{"L4" => :L4, "H100" => :H100}, data["gpu"]),
              training_bar: 0.05,
              replacement_bar: 0.75
            }}
         end)

  def terms(tier) when tier in ["standard", "moe"] do
    Application.get_env(:uplift_factory, :managed_model_tiers, @tiers) |> Map.fetch(tier)
  end

  def terms(_), do: :error
end

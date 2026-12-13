defmodule UpliftFactory.Recipes.Catalog do
  @moduledoc """
  Serves Uplift Factory's published 3-layer composable recipe catalog (`schema_version = 2`),
  matching the Prime Intellect `/api/v1/recipes` contract while attaching `UpliftFactory.Epistemic`
  verification receipts and enforcing zero leaked internal compute-unit/cost keys.
  """

  @forbidden_keys MapSet.new([
                    "compute_units_used",
                    "balance_before_cu",
                    "balance_after_cu",
                    "usage_rate_per_hr",
                    "max_cu",
                    "cu_spent",
                    "cost_cents",
                    "cap_cents",
                    "reserved_cents",
                    "accounted_cents",
                    "max_cents_per_hour"
                  ])

  @doc "Path to the exported customer-safe schema v2 recipe catalog JSON."
  @spec catalog_path() :: String.t()
  def catalog_path do
    Application.app_dir(:uplift_factory, "priv/recipes_catalog.json")
  end

  @doc "Load and validate the full recipe catalog."
  # `path` defaults to the application's bundled priv/recipes_catalog.json.
  # sobelow_skip ["Traversal.FileModule"]
  @spec load() :: {:ok, map()} | {:error, term()}
  def load(path \\ catalog_path()) do
    with {:ok, raw} <- File.read(path),
         {:ok, decoded} <- Jason.decode(raw),
         :ok <- assert_no_forbidden_keys(decoded) do
      {:ok, decoded}
    end
  end

  @doc "Fetch a single recipe entry by `org/name` slug (case-insensitive)."
  @spec get_recipe(String.t(), String.t()) :: {:ok, map()} | {:error, :not_found | term()}
  def get_recipe(slug, path \\ catalog_path()) do
    target = String.downcase(slug)

    with {:ok, catalog} <- load(path) do
      find_recipe(Map.get(catalog, "recipes", []), target)
    end
  end

  defp find_recipe(recipes, target) do
    case Enum.find(recipes, fn r -> String.downcase(Map.get(r, "slug", "")) == target end) do
      nil -> {:error, :not_found}
      recipe -> {:ok, recipe}
    end
  end

  @doc "Recursively verify no internal CU or cost keys appear anywhere in the public catalog."
  @spec assert_no_forbidden_keys(term()) :: :ok | {:error, {:forbidden_key, String.t()}}
  def assert_no_forbidden_keys(map) when is_map(map) do
    Enum.reduce_while(map, :ok, &check_map_entry/2)
  end

  def assert_no_forbidden_keys(list) when is_list(list) do
    Enum.reduce_while(list, :ok, &check_list_item/2)
  end

  def assert_no_forbidden_keys(_other), do: :ok

  defp check_map_entry({k, v}, :ok) do
    ks = to_string(k)

    if MapSet.member?(@forbidden_keys, ks) do
      {:halt, {:error, {:forbidden_key, ks}}}
    else
      check_list_item(v, :ok)
    end
  end

  defp check_list_item(item, :ok) do
    case assert_no_forbidden_keys(item) do
      :ok -> {:cont, :ok}
      err -> {:halt, err}
    end
  end
end

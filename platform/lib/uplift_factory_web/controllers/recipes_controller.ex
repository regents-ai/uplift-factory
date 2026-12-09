defmodule UpliftFactoryWeb.RecipesController do
  @moduledoc """
  Public machine-readable recipe catalog endpoints (`GET /api/v1/recipes`, `GET /api/v1/recipes/:org/:name`).
  """

  use UpliftFactoryWeb, :controller

  alias UpliftFactory.Recipes.Catalog

  def index(conn, params) do
    case Catalog.load() do
      {:ok, catalog} ->
        filtered = filter_catalog(catalog, params)
        json(conn, filtered)

      {:error, reason} ->
        conn
        |> put_status(:service_unavailable)
        |> json(%{error: "recipe_catalog_unavailable", detail: inspect(reason)})
    end
  end

  defp filter_catalog(catalog, params) do
    recipes =
      catalog
      |> Map.get("recipes", [])
      |> maybe_filter(params["mode"], fn r, q ->
        Enum.any?(Map.get(r, "modes", []), &(String.downcase(&1) == String.downcase(q)))
      end)
      |> maybe_filter(params["status"], fn r, q ->
        String.downcase(Map.get(r, "status", "")) == String.downcase(q)
      end)
      |> maybe_filter(params["gpu"], fn r, q ->
        Enum.any?(
          Map.get(r, "gpus", []),
          &String.contains?(String.downcase(&1), String.downcase(q))
        )
      end)
      |> maybe_filter(params["domain"], fn r, q ->
        Enum.any?(Map.get(r, "domains", []), &(String.downcase(&1) == String.downcase(q)))
      end)

    Map.put(catalog, "recipes", recipes)
  end

  defp maybe_filter(list, nil, _pred), do: list
  defp maybe_filter(list, "", _pred), do: list
  defp maybe_filter(list, q, pred) when is_binary(q), do: Enum.filter(list, &pred.(&1, q))
  defp maybe_filter(list, _q, _pred), do: list

  def show(conn, %{"org" => org, "name" => name}) do
    slug = "#{org}/#{name}"

    case Catalog.get_recipe(slug) do
      {:ok, recipe} ->
        json(conn, recipe)

      {:error, :not_found} ->
        conn
        |> put_status(:not_found)
        |> json(%{error: "recipe_not_found", slug: slug})

      {:error, reason} ->
        conn
        |> put_status(:service_unavailable)
        |> json(%{error: "recipe_catalog_unavailable", detail: inspect(reason)})
    end
  end
end

defmodule Mix.Tasks.UpliftFactory.Recipes do
  @shortdoc "Export, validate, list, or inspect Uplift Factory 3-layer TOML recipes."
  @moduledoc """
  CLI bridge for Uplift Factory's composable 3-layer recipe catalog (`recipes/` -> `priv/recipes_catalog.json`).

  Usage:
      mix uplift_factory.recipes export
      mix uplift_factory.recipes validate
      mix uplift_factory.recipes list
      mix uplift_factory.recipes show qwen/qwen3.5-9b
  """

  use Mix.Task

  alias UpliftFactory.Recipes.Catalog

  @impl Mix.Task
  def run(["export"]) do
    repo_root = Path.expand("..", File.cwd!())
    composer = Path.join([repo_root, "runners", "recipes", "composer.py"])
    out_path = Path.join([File.cwd!(), "priv", "recipes_catalog.json"])

    {output, status} =
      System.cmd("python3", [composer, "export", "--out", out_path],
        cd: repo_root,
        stderr_to_stdout: true
      )

    if status != 0 do
      Mix.raise("Recipe export failed (exit #{status}): #{output}")
    end

    IO.puts(String.trim(output))
  end

  def run(["validate"]) do
    path = Path.join([File.cwd!(), "priv", "recipes_catalog.json"])

    case Catalog.load(path) do
      {:ok, cat} ->
        IO.puts(
          Jason.encode!(%{
            status: "ok",
            schema_version: cat["schema_version"],
            recipe_count: cat["recipe_count"],
            variant_count: cat["variant_count"],
            forbidden_cost_keys: 0
          })
        )

      {:error, reason} ->
        Mix.raise("Recipe catalog validation failed: #{inspect(reason)}")
    end
  end

  def run(["list"]) do
    path = Path.join([File.cwd!(), "priv", "recipes_catalog.json"])

    case Catalog.load(path) do
      {:ok, cat} ->
        summary =
          Enum.map(cat["recipes"] || [], fn r ->
            %{
              slug: r["slug"],
              status: r["status"],
              modes: r["modes"],
              gpus: r["gpus"],
              variants: length(r["variants"] || [])
            }
          end)

        IO.puts(Jason.encode!(%{recipe_count: cat["recipe_count"], recipes: summary}))

      {:error, reason} ->
        Mix.raise("Recipe list failed: #{inspect(reason)}")
    end
  end

  def run(["show", slug]) do
    path = Path.join([File.cwd!(), "priv", "recipes_catalog.json"])

    case Catalog.get_recipe(slug, path) do
      {:ok, recipe} -> IO.puts(Jason.encode!(recipe))
      {:error, reason} -> Mix.raise("Recipe show #{slug} failed: #{inspect(reason)}")
    end
  end

  def run(_) do
    Mix.raise("Usage: mix uplift_factory.recipes <export|validate|list|show <org/name>>")
  end
end

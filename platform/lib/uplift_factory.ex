defmodule UpliftFactory do
  @moduledoc "The domains and business logic behind Uplift Factory."

  @site Application.compile_env!(:uplift_factory, :site)

  @doc """
  The name this site goes by in the shared Regent libraries: the app a Points
  event or a payment comes from.
  """
  def site, do: @site
end

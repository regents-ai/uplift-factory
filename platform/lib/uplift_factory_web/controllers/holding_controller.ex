defmodule UpliftFactoryWeb.HoldingController do
  @moduledoc "Renders the page shown where a product area is not open yet."
  use UpliftFactoryWeb, :controller

  def show(conn, _params),
    do: render(conn, :show, UpliftFactoryWeb.PublicDocuments.page(:holding))
end

defmodule UpliftFactoryWeb.HoldingHTML do
  @moduledoc false
  use UpliftFactoryWeb, :html

  def show(assigns) do
    ~H"""
    <Regent.Structure.frame class="rl-root">
      <main class="rl-hero rg-inset">
        <div class="rl-hero-copy">
          <p class="rl-overline">Uplift Factory</p>
          <h1 class="rg-hero-title">Coming soon</h1>
          <p>
            This part of the site isn't open to visitors yet. Everything we have shown so far
            is on the homepage.
          </p>
          <div class="rl-hero-actions">
            <a href={~p"/"} class="rg-button"><span class="rg-button__label">Homepage</span></a>
          </div>
        </div>
      </main>
    </Regent.Structure.frame>
    """
  end
end

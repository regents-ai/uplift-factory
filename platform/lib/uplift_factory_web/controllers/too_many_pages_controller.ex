defmodule UpliftFactoryWeb.TooManyPagesController do
  @moduledoc "The page a live page past its address's limit is sent to (`UpliftFactoryWeb.Live.OpenPages`)."
  use UpliftFactoryWeb, :controller

  def show(conn, _params) do
    conn
    |> put_status(:too_many_requests)
    |> put_resp_header("cache-control", "no-store")
    |> render(:show, UpliftFactoryWeb.PublicDocuments.page(:too_many_pages))
  end
end

defmodule UpliftFactoryWeb.TooManyPagesHTML do
  @moduledoc false
  use UpliftFactoryWeb, :html

  def show(assigns) do
    ~H"""
    <Regent.Structure.frame class="rl-root">
      <main class="rl-hero rg-inset">
        <div class="rl-hero-copy">
          <p class="rl-overline">Uplift Factory</p>
          <h1 class="rg-hero-title">Limit reached</h1>
          <p>Too many pages are open from this connection. Close one and try again.</p>
          <div class="rl-hero-actions">
            <a href={~p"/"} class="rg-button"><span class="rg-button__label">Homepage</span></a>
          </div>
        </div>
      </main>
    </Regent.Structure.frame>
    """
  end
end

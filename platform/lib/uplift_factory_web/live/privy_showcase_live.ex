defmodule UpliftFactoryWeb.PrivyShowcaseLive do
  @moduledoc """
  Working example of signing in with Privy. The header's own sign-in control
  and the site's session hook do the work; this page only watches the wallet
  the browser has active and never creates a provider, session or signature.
  """
  use UpliftFactoryWeb, :live_view

  alias UpliftFactoryWeb.Components.Shell
  alias UpliftFactoryWeb.OnchainSteps
  alias Regent.Primitives, as: P

  # What each part of sign-in does, for the page's own explanation.
  @parts [
    "The sign-in button in the header, the same on every page.",
    "One small script that hears every sign-in button press and keeps the page and the site in step.",
    "The Privy connection: signing in, choosing a wallet and signing out.",
    "This page's wallet readout, which only watches and never signs anyone in.",
    "The site's own record of who is signed in. A wallet address in the browser never proves who you are."
  ]

  @impl true
  def mount(_params, _session, socket) do
    {:ok,
     socket
     |> assign(UpliftFactoryWeb.PublicDocuments.page("/showcase/privy"))
     |> assign(
       mode: UpliftFactoryWeb.Showcase.privy_mode(),
       parts: @parts,
       wallet: nil
     ), layout: false}
  end

  @impl true
  def render(assigns) do
    ~H"""
    <link rel="stylesheet" href="/showcase/style.css" />
    <main
      id="privy-reference"
      class="sc privy-reference"
      phx-hook="PrivyShowcase"
      data-privy-enabled={to_string(@mode == :configured)}
    >
      <header class="sc-header privy-reference-header">
        <a class="sc-wordmark" href="/showcase">Ash <span>Workshop</span></a>
        <span class="sc-local">
          {if @local?,
            do: "Local only · this page only reads your wallet",
            else: "This page only reads your wallet"}
        </span>
        <%!-- Same markup and event markers as the site header. No second auth handler. --%>
        <Shell.account_control
          account_control={@account_control}
          enabled={@mode == :configured}
          menu={false}
        />
        <Shell.theme_toggle id="privy-reference-theme" />
      </header>

      <div class="privy-reference-content">
        <section class="privy-reference-intro">
          <p class="sc-eyebrow">Working example</p>
          <h1>Privy sign-in</h1>
          <p>
            Sign in once, connect the wallet you want to use, and watch the selection arrive without replacing this page.
          </p>
          <p>Nothing on this page asks you to approve a transaction or sign a message.</p>
          <P.button
            type="button"
            disabled={@mode != :configured}
            data-account-target={Shell.account_target(@account_control)}
          >
            {if @account_control.kind == :signed_in,
              do: "Connect or change wallet",
              else: "Sign in with Privy"}
          </P.button>
          <p :if={@mode == :unconfigured} role="status">
            Sign-in isn't available on this copy of the site.
          </p>
        </section>

        <section class="rg-panel rg-panel--surface" aria-labelledby="privy-state-heading">
          <h2 id="privy-state-heading">Account</h2>
          <dl class="privy-reference-facts">
            <div>
              <dt>Status</dt><dd id="privy-session-state">
                {if @account_control.kind == :signed_in, do: "Signed in", else: "Signed out"}
              </dd>
            </div>
            <div>
              <dt>Account</dt><dd>{@account_control.label}</dd>
            </div>
            <div>
              <dt>Active wallet</dt><dd id="privy-selected-wallet">
                <P.address :if={@wallet} id="privy-selected-wallet-address" address={@wallet} />
                <span :if={!@wallet}>No wallet selected</span>
              </dd>
            </div>
          </dl>
          <P.button
            type="button"
            disabled={@mode != :configured}
            data-account-target={Shell.account_target(@account_control)}
          >
            Connect wallet
          </P.button>
          <p>
            Signing in and having a wallet ready to send are two separate steps. Sign out in the header clears the wallet shown here.
          </p>
        </section>

        <section
          class="rg-panel rg-panel--surface privy-reference-setup"
          aria-labelledby="privy-setup-heading"
        >
          <h2 id="privy-setup-heading">Setup</h2>
          <ol>
            <li>
              In your Privy dashboard, choose how people sign in, give every new account a wallet, and add your site's exact web address to the allowed list.
            </li>
            <li>
              Give your copy of the site its Privy app ID and verification key, named
              <code>PRIVY_APP_ID</code>
              and <code>PRIVY_VERIFICATION_KEY</code>. Keep the Privy app secret off the page people load.
            </li>
            <li>
              Create your database, then prepare sign-in with the command <code>mix uplift_factory.setup_local_auth</code>.
            </li>
            <li>
              Start the site with the commands <code>mix assets.build</code>
              and <code>mix phx.server</code>, then open this page.
            </li>
          </ol>
          <details>
            <summary>Parts</summary>
            <ul>
              <li :for={part <- @parts}>{part}</li>
            </ul>
          </details>
          <p>
            The look comes from Regent's shared design kit, and the sign-in check comes from a shared Regent library. The Privy connection shown here belongs to this site.
          </p>
          <a
            href="https://docs.privy.io/authentication/user-authentication/logout"
            target="_blank"
            rel="noopener noreferrer"
          >Privy's guide to signing out <Regent.Icons.icon name="arrow-up-right" /></a>
        </section>
      </div>
    </main>
    """
  end

  # The address is a public read target, never proof of who is signed in; the
  # session hook supplies and rechecks that on its own.
  @impl true
  def handle_event("privy_wallet_changed", params, socket),
    do: {:noreply, assign(socket, :wallet, OnchainSteps.active_wallet(params))}
end

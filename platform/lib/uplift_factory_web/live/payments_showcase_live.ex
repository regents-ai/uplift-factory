defmodule UpliftFactoryWeb.PaymentsShowcaseLive do
  @moduledoc """
  How a USDC payment looks on a Regent site: the USDC Balance, the frozen terms,
  the Pay button and the words for each answer, with sample figures and Pay
  switched off (founder, 2026-09-29). The `payments` skill says how a product
  page wires the real thing.
  """
  use UpliftFactoryWeb, :live_view

  alias UpliftFactoryWeb.Components.Shell
  alias UpliftFactoryWeb.OnchainSteps
  alias Regent.Primitives, as: P

  # A sample wallet, plainly not anyone's: the one paid.
  @pay_to "0x1111111111111111111111111111111111111111"

  @impl true
  def mount(_params, _session, socket) do
    # The words for each way a payment from the account's own wallet can end, as
    # parts for `OnchainSteps.note/1`.
    answers = [
      {"success", "Paid", ["1.00 USDC went to ", {:address, @pay_to}, "."]},
      {"info", "Going through",
       ["Your payment is still going through. Check again in a moment."]},
      {"warning", "Expired", ["This price has expired. Start again for a fresh one."]},
      {"error", "Refused", ["Those payment terms have changed since your wallet saw them."]},
      {"error", "Unavailable", ["Payments aren't available right now. Try again shortly."]}
    ]

    {:ok,
     socket
     |> assign(UpliftFactoryWeb.PublicDocuments.page("/showcase/payments"))
     |> assign(pay_to: @pay_to, answers: answers), layout: false}
  end

  @impl true
  def render(assigns) do
    ~H"""
    <link rel="stylesheet" href="/showcase/style.css" />
    <main id="payments-page" class="sc onchain-workshop payments-page">
      <header class="sc-header payments-page-header">
        <a class="sc-wordmark" href="/showcase">Ash <span>Workshop</span></a>
        <span :if={@local?} class="sc-local">Local only</span>
        <Shell.theme_toggle id="payments-page-theme" />
      </header>

      <section class="onchain-workshop-intro">
        <p class="sc-eyebrow">Example</p>
        <h1>USDC payments</h1>
        <p>
          This is how paying looks on every Regent site. You pay from your own wallet, straight to
          the person or project you're paying. Regents does not keep a balance for you.
        </p>
        <p>
          Paying is switched off on this copy of the site and the figures are samples, so nothing
          here moves money.
        </p>
      </section>

      <div class="onchain-workshop-grid">
        <section class="rg-panel rg-panel--surface" aria-labelledby="payments-balance-heading">
          <h2 id="payments-balance-heading">USDC Balance</h2>
          <p class="payments-figure">
            24.50 USDC
            <P.status>Sample</P.status>
          </p>
          <p>
            Your USDC Balance is the USDC in the wallet you signed in with, on Base. Add to it by
            sending USDC to your wallet's address or by buying it with a card.
          </p>
        </section>

        <section class="rg-panel rg-panel--surface" aria-labelledby="payments-offer-heading">
          <h2 id="payments-offer-heading">Order</h2>
          <dl class="payments-terms">
            <div>
              <dt>For</dt>
              <dd>A tip for Pixel Garden</dd>
            </div>
            <div>
              <dt>Amount</dt>
              <dd>1.00 USDC</dd>
            </div>
            <div>
              <dt>Paid to</dt>
              <dd><P.address id="payments-pay-to" address={@pay_to} /></dd>
            </div>
          </dl>
          <p>Before you pay, you see exactly this:</p>
          <blockquote>
            Send 1.00 USDC to <P.address id="payments-quote-pay-to" address={@pay_to} />
            as a tip for Pixel Garden.
          </blockquote>
          <div class="payments-press">
            <P.button type="button" disabled aria-describedby="payments-off">Pay 1.00 USDC</P.button>
            <p id="payments-off" class="rg-muted">Paying is switched off on this copy of the site.</p>
          </div>
          <p>
            Pressing Pay asks your wallet to sign once, with no network fee. The amount and the
            wallet paid can't change after you see them, and pressing again signs the same payment,
            so it's never taken twice.
          </p>
        </section>

        <section class="rg-panel rg-panel--surface" aria-labelledby="payments-answers-heading">
          <h2 id="payments-answers-heading">Statuses</h2>
          <ul class="payments-answers">
            <li :for={{{tone, word, parts}, index} <- Enum.with_index(@answers)}>
              <P.status tone={tone}>{word}</P.status>
              <span><OnchainSteps.note id={"payments-answer-#{index}"} parts={parts} /></span>
            </li>
          </ul>
        </section>
      </div>
    </main>
    """
  end
end

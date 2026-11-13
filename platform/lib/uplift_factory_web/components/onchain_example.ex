defmodule UpliftFactoryWeb.OnchainExample do
  @moduledoc """
  The reference wallet-button component: every step built on the server, every
  press sent straight to the wallet, every outcome checked against the review it
  was sent from. Copy its shape; replace its steps.

  "Record" sends a transaction that succeeds, "Fail on purpose" one the chain
  turns down, and "Sign" asks for an EIP-712 signature. None of it moves value.
  The parent passes `account` (the signed-in account, `nil` signed out), `chain`,
  its `session_lease` as `lease` and its `client_key`; the hook reports Privy's
  active wallet, which acts only when the account links it. A page that already
  says which wallet acts passes `names_sender={false}`, and the line naming the
  wallet and its balance is neither drawn nor read.
  """
  use UpliftFactoryWeb, :live_component

  alias UpliftFactory.{AccessContext, ChainClient, Limits}
  alias UpliftFactoryWeb.Live.Session
  alias UpliftFactoryWeb.OnchainSteps
  alias Regent.Primitives, as: P
  alias RegentChain.{Call, Presses, Review}

  # The identity precompile accepts any input; the bn254 addition precompile
  # refuses these points, so the transaction reverts. Neither holds value.
  @record_to "0x0000000000000000000000000000000000000004"
  @fail_to "0x0000000000000000000000000000000000000006"
  @titles %{"record" => "Record", "fail" => "Fail on purpose"}

  @impl true
  def mount(socket) do
    {:ok,
     socket
     |> Session.check_component_lease(&take_account/2)
     |> OnchainSteps.init()
     |> assign(active: nil, amount: "1", balance: nil, signer: nil, wallet: nil, signed: nil)
     |> assign(names_sender: true)}
  end

  @impl true
  def update(assigns, socket) do
    {:ok,
     socket
     |> assign(Map.take(assigns, [:id, :lease, :chain, :client_key, :names_sender]))
     |> take_account(assigns.account)}
  end

  @impl true
  def handle_event("onchain_active_wallet", params, socket) do
    active = OnchainSteps.active_wallet(params)
    socket = if active == socket.assigns.active, do: socket, else: assign(socket, press_note: nil)
    {:noreply, socket |> assign(active: active) |> sync()}
  end

  def handle_event("change", %{"amount" => amount}, socket),
    do: {:noreply, socket |> assign(amount: amount) |> sync()}

  # A press made before the review caught up with the form: the form is taken
  # as the page's own, and the reply carries the review for it.
  def handle_event("prepare_and_send", %{"form" => %{"amount" => amount}, "step" => name}, socket)
      when is_binary(amount) do
    socket = socket |> assign(amount: amount) |> sync()

    case socket.assigns.review do
      %{} = review when is_binary(name) -> {:reply, %{review: review, send: name}, socket}
      _none -> {:reply, %{}, socket}
    end
  end

  def handle_event("step_sent", params, socket),
    do: {:noreply, OnchainSteps.sent(socket, params)}

  def handle_event("step_signed", params, socket) do
    case OnchainSteps.signed(socket, params) do
      {:ok, signed, socket} -> {:noreply, assign(socket, signed: signed)}
      :error -> {:noreply, socket}
    end
  end

  # Only a reason the shared list knows gets words, and only for a signed-in
  # account: signed out, a press opens sign-in and reports nothing.
  def handle_event("step_failed", params, socket) do
    %{linked: linked, active: active, chain: chain} = socket.assigns

    with {:ok, _step, reason} <- Presses.failed(params),
         true <- is_list(linked) do
      UpliftFactoryWeb.Telemetry.wallet_failed(:onchain_example, reason)

      {:noreply,
       assign(socket, press_note: OnchainSteps.failure_note(reason, linked, active, chain.name))}
    else
      _nothing_to_say -> {:noreply, socket}
    end
  end

  def handle_event("check_again", %{"hash" => hash}, socket),
    do: {:noreply, OnchainSteps.check_again(socket, hash)}

  @impl true
  # The balance is read again once a step lands, not on every check before it.
  def handle_async({:onchain_step, hash}, result, socket) do
    socket = OnchainSteps.checked(socket, hash, result)

    case Enum.find(socket.assigns.presses.sent, &(&1.hash == hash)) do
      %{outcome: outcome} when outcome in [:confirmed, :reverted] ->
        {:noreply, read_balance(socket)}

      _reading ->
        {:noreply, socket}
    end
  end

  def handle_async(:balance, {:ok, {:ok, wei}}, socket),
    do: {:noreply, assign(socket, balance: wei)}

  def handle_async(:balance, _unread, socket), do: {:noreply, assign(socket, balance: :unread)}

  # The account as the page gave it, or as it reads now before each event and
  # each background result (`Session.check_component_lease/2`): the wallets that may act and the
  # review follow it.
  defp take_account(socket, account) do
    context = AccessContext.for_account(account)

    socket
    |> assign(
      linked: AccessContext.linked_wallets(context),
      own: AccessContext.own_wallet(context)
    )
    |> sync()
  end

  # The review follows the signer and the form. With no eligible signer there is
  # no review, and the figures stay on the account's own wallet.
  defp sync(socket) do
    %{linked: linked, active: active, chain: chain, amount: amount} = socket.assigns
    signer = OnchainSteps.signer(linked, active)

    review =
      if signer,
        do:
          Review.new(socket.assigns.id, signer, chain, steps(amount, chain), %{"amount" => amount})

    wallet = OnchainSteps.shown_wallet(linked, socket.assigns.own, active)

    socket =
      if wallet == socket.assigns.wallet,
        do: assign(socket, signer: signer),
        else: socket |> assign(signer: signer, wallet: wallet, balance: nil) |> read_balance()

    OnchainSteps.put_review(socket, review)
  end

  defp steps(amount, chain) do
    case Integer.parse(String.trim(amount)) do
      {n, ""} when n in 1..1_000_000 ->
        [
          Review.step("record", @record_to, Call.encode("record(uint256)", [n])),
          Review.step("fail", @fail_to, Call.encode("fail(uint256)", [n])),
          Review.signature("sign", note(n, chain))
        ]

      _not_a_number ->
        []
    end
  end

  defp note(n, chain) do
    %{
      "domain" => %{"name" => "Uplift Factory", "version" => "1", "chainId" => chain.chain_id},
      "types" => %{
        "EIP712Domain" => [
          %{"name" => "name", "type" => "string"},
          %{"name" => "version", "type" => "string"},
          %{"name" => "chainId", "type" => "uint256"}
        ],
        "Note" => [%{"name" => "number", "type" => "uint256"}]
      },
      "primaryType" => "Note",
      "message" => %{"number" => n}
    }
  end

  defp read_balance(%{assigns: %{wallet: nil}} = socket), do: socket
  defp read_balance(%{assigns: %{names_sender: false}} = socket), do: socket

  # Signed out the shown wallet is whatever the browser reports, so every read
  # counts against the visitor's address allowance; past it, the figure already
  # shown stays.
  defp read_balance(socket) do
    %{chain: chain, wallet: wallet, balance: balance} = socket.assigns

    case Limits.spend(:wallet_read, {:client, socket.assigns.client_key}) do
      :ok -> start_async(socket, :balance, fn -> ChainClient.balance(chain, wallet) end)
      :limited -> assign(socket, balance: balance || :unread)
    end
  end

  @impl true
  def render(assigns) do
    ~H"""
    <section id={@id} class="onchain-example" phx-hook="OnchainSteps">
      <%!-- The id lets the page send the form again after a rejoin, so the server's
           number is the one on screen. --%>
      <form
        id={"#{@id}-form"}
        class="onchain-example-form"
        phx-change="change"
        phx-submit="change"
        phx-target={@myself}
      >
        <label for={"#{@id}-amount"}>Number</label>
        <input
          id={"#{@id}-amount"}
          name="amount"
          value={@amount}
          inputmode="numeric"
          autocomplete="off"
          data-onchain-input="amount"
        />
      </form>

      <%!-- Lines above the buttons stay in the page and are only hidden, so one
           appearing never replaces the button a person has just pressed. --%>
      <p class="onchain-example-review" aria-live="polite" hidden={!@review}>
        {@review && review_line(@review)}
      </p>
      <p
        :if={@names_sender}
        id={"#{@id}-from"}
        class="onchain-example-from"
        hidden={!@wallet}
        phx-hook="MotionCount"
        data-variant={UpliftFactoryWeb.Motion.standard("count")}
      >
        <%= if @wallet do %>
          {if @signer, do: "Sending from", else: "Wallet"}
          <P.address id={"#{@id}-wallet"} address={@wallet} /> on {@chain.name} ·
          <.balance wei={@balance} />
        <% end %>
      </p>

      <div class="onchain-example-actions">
        <%!-- Signed out, each button is a sign-in control: its press opens Privy's sign-in. --%>
        <P.button data-onchain-step="record" data-account-target={sign_in(@linked)}>
          <span data-press-label>Record</span>
        </P.button>
        <P.button
          variant="secondary"
          data-onchain-step="fail"
          data-account-target={sign_in(@linked)}
        >
          <span data-press-label>Fail on purpose</span>
        </P.button>
        <P.button
          variant="secondary"
          data-onchain-step="sign"
          data-account-target={sign_in(@linked)}
        >
          <span data-press-label>Sign</span>
        </P.button>
      </div>

      <%!-- Room for three lines is kept, so a note never moves what follows. --%>
      <div class="onchain-example-press-notes">
        <p :if={@press_note} class="onchain-example-note" role="status">
          <OnchainSteps.note id={"#{@id}-press-note"} parts={@press_note} />
        </p>
        <p class="onchain-example-note" role="status" data-onchain-lost hidden>
          This page lost its connection, so nothing was sent. Press again once it's back.
        </p>
        <p class="onchain-example-note" role="status" data-onchain-unreported hidden>
          Your wallet answered, but this page had lost its connection. Check your wallet activity.
        </p>
      </div>

      <p :if={@signed} class="onchain-example-signed" role="status">
        Signed by <P.address id={"#{@id}-signer"} address={@signed.review.signer} />
        for the number {@signed.review.inputs["amount"]}.
      </p>

      <ol :if={@presses.sent != []} class="onchain-example-sent" aria-live="polite">
        <li
          :for={
            {entry, shown} <- Enum.map(@presses.sent, &{&1, OnchainSteps.describe(&1, @chain.name)})
          }
          data-state={shown.state}
        >
          <strong>{title(entry)}</strong>
          <span>{shown.words}</span>
          <P.address
            id={"#{@id}-sent-#{entry.hash}"}
            address={entry.hash}
            kind="tx"
            chain="test"
            variant="compact"
          />
          <P.button
            :if={shown.state == :stalled}
            variant="quiet"
            phx-click="check_again"
            phx-value-hash={entry.hash}
            phx-target={@myself}
          >
            Check again
          </P.button>
        </li>
      </ol>
    </section>
    """
  end

  defp sign_in(nil), do: "sign-in"
  defp sign_in(_linked), do: nil

  # What the buttons send, read from the review itself, so a press sends what the page shows.
  defp review_line(%{steps: []}), do: "Enter a whole number from 1 to 1,000,000 to record."

  defp review_line(%{inputs: %{"amount" => amount}}),
    do: "Record and Sign use the number #{amount}."

  defp title(%{name: name, review: %{inputs: %{"amount" => amount}}}),
    do: "#{Map.get(@titles, name, "Transaction")} #{amount}"

  defp title(_unknown), do: "Transaction"

  attr :wei, :any, required: true

  defp balance(%{wei: nil} = assigns), do: ~H"reading balance"
  defp balance(%{wei: :unread} = assigns), do: ~H"balance unavailable right now"

  defp balance(assigns) do
    ~H"""
    <P.figure value={RegentFormat.token_amount(@wei, 18)} /> ETH
    """
  end
end

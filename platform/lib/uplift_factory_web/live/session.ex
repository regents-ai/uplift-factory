defmodule UpliftFactoryWeb.Live.Session do
  @moduledoc false

  import Phoenix.Component, only: [assign: 2, assign_new: 3]
  import Phoenix.LiveView, only: [attach_hook: 4, connected?: 1, get_connect_info: 2, redirect: 2]

  alias UpliftFactory.AccessContext
  alias UpliftFactory.Accounts.{EnsIdentity, HumanAccount, SessionAuthority}
  alias UpliftFactoryWeb.ClientAddress

  @public_root "/"

  @doc """
  What the render knew, signed into the static LiveView token. The token is
  integrity-only and readable by anyone holding the markup, so it carries the
  lineage-stable topic, a digest that names the browser session without being
  able to authenticate as it, rather than the lineage. The route travels with it
  because a connected mount cannot otherwise learn it before `handle_params`,
  which is too late to refuse the mount. The client key travels too, because a
  connected socket cannot see the address header the rendering request carried;
  it is what the page's posts and searches count against
  (`UpliftFactoryWeb.ClientAddress.client_key/1`). LiveView merges these keys over
  the handshake session, so they can never stand in for the authority the socket
  connected with.
  """
  def render_context(conn) do
    conn.assigns.current_lineage
    |> rendered_topic()
    |> Map.merge(%{
      "render_route" => local_route(conn.request_path, conn.query_string),
      "client_key" => ClientAddress.client_key(conn),
      "visit" => conn.assigns.visit,
      "arrival" => conn.assigns[:arrival],
      "gpc" => conn.assigns.gpc
    })
  end

  @doc """
  One full request for the page, for a connected page whose signed token lacks
  what `render_context/1` puts in it: the request renders it again with a whole
  token. The session is matched, never fetched with a raising call, so it can
  never become the text of an exception and reach the log.
  """
  def render_again(socket, session),
    do: redirect(socket, to: Map.get(session, "render_route", @public_root))

  def on_mount(:load_human, _params, %{"client_key" => client_key} = session, socket) do
    socket =
      assign(socket,
        client_key: client_key,
        session_lease: nil,
        signed_out_reason: :signed_out
      )

    if connected?(socket) do
      handshake = get_connect_info(socket, :session)

      socket
      |> assign(sign_in_wallets: sign_in_wallets(handshake))
      |> connected(session, handshake)
    else
      # The first render belongs to the request whose plug has just read the
      # claim (`PrivySessionController.enforce_authority/1`), so it takes that
      # answer from the request rather than reading again.
      socket = assign_new(socket, :current_human_account, fn -> nil end)

      {:cont,
       socket
       |> assign(sign_in_wallets: sign_in_wallets(session))
       |> assign_principal(socket.assigns.current_human_account)}
    end
  end

  def on_mount(:load_human, _params, session, socket),
    do: {:halt, render_again(socket, session)}

  # Which wallets the sign-in named the Regents wallet and the person's own
  # (`UpliftFactory.Accounts.VerifiedSession.wallet_labels/1`), read from the same
  # cookie as the claim; the account itself only ever comes from the claim's row.
  defp sign_in_wallets(%{"wallets" => %{} = wallets}), do: wallets
  defp sign_in_wallets(_session), do: %{}

  # The cookie the socket connected with is the only authority, and a mount that
  # cannot honour it is refused here, not left to a later hook. An exactly
  # current claim drives the socket when the page was rendered for its lineage;
  # otherwise one full request for the same route realigns them. Anything else
  # lands on the public root, which is outside the product shell and so cannot
  # raise the same rejection again.
  defp connected(socket, %{"render_topic" => rendered} = static, handshake),
    do: admit(socket, rendered, static["render_route"], SessionAuthority.claim(handshake))

  defp connected(socket, static, handshake) do
    if SessionAuthority.claim_shaped?(handshake),
      do: admit(socket, nil, static["render_route"], SessionAuthority.claim(handshake)),
      else: {:cont, assign_principal(socket, nil)}
  end

  defp admit(socket, _rendered, _route, nil), do: {:halt, redirect(socket, to: @public_root)}

  defp admit(socket, rendered, route, %{lineage: lineage} = claim) do
    with {^lineage, account, lapses_at} <- SessionAuthority.resolve(claim),
         ^rendered <- SessionAuthority.topic(lineage) do
      {:cont, hold(socket, lineage, account, lapses_at)}
    else
      {nil, nil, nil} -> {:halt, redirect(socket, to: @public_root)}
      _other_session -> {:halt, redirect(socket, to: route)}
    end
  end

  defp hold(socket, _lineage, nil, _lapses_at), do: assign_principal(socket, nil)

  # The lease holds no generation, because a same-account refresh advances it
  # beneath a live socket. On every navigation and every event, which is when a
  # person acts, lineage, account binding, revocation, sign-in age and the
  # account's own provider evidence are re-read, and the principal is rebuilt
  # from that read rather than from the struct the mount captured. A lapsed
  # lease withdraws the principal, so nothing downstream can still present it as
  # authority, and a page that stays open says the sign-in ended
  # (`signed_out_reason: :expired`) rather than that no one signed in. A
  # finished ENS lookup reads the account again, so the header shows the name
  # and picture it found, and so does a sign-in that changed or withdrew the
  # account's wallets, so its other open pages follow at once.
  #
  # Every other message and every background result can arrive after the
  # sign-in has outlived its lifetime with no navigation or event between, so
  # each is held against `lapses_at`, the instant the mount read that sign-in
  # ending. Before it they cost no read: a sign-out closes the socket through
  # the lineage's `disconnect`, which is why every machine of the site must
  # receive it. From it on, each is re-read as an event is, and
  # a lapsed lease drops it and the page renders signed out. Components receive
  # the lease as `session_lease` and check it the same way on their own events
  # and results (`check_component_lease/2`); one that finds it lapsed asks the
  # page to withdraw the principal here.
  defp hold(socket, lineage, account, lapses_at) do
    lease = %{lineage: lineage, account_id: account.id, lapses_at: lapses_at}
    ens_topic = EnsIdentity.topic(account.id)
    account_topic = HumanAccount.topic(account.id)
    Enum.each([ens_topic, account_topic], &Phoenix.PubSub.subscribe(UpliftFactory.PubSub, &1))

    socket
    |> assign_principal(account)
    |> assign(session_lease: lease)
    |> recheck_navigation(lease)
    |> attach_hook(:session_authority_event, :handle_event, fn _event, _params, socket ->
      recheck(socket, lease, & &1)
    end)
    |> attach_hook(:session_authority_info, :handle_info, fn
      %{topic: ^ens_topic}, socket ->
        account_changed(socket, lease)

      %{topic: ^account_topic}, socket ->
        account_changed(socket, lease)

      {__MODULE__, :component_lease_lapsed}, socket ->
        account_changed(socket, lease)

      _message, socket ->
        recheck_once_lapsed(socket, lease)
    end)
    |> attach_hook(:session_authority_async, :handle_async, fn _name, _result, socket ->
      recheck_once_lapsed(socket, lease)
    end)
  end

  # LiveView calls `handle_params` straight after the connected mount, for the
  # address the page opened on. The mount has just read the lease, so that call
  # takes the mount's answer; every navigation after it reads the lease again.
  defp recheck_navigation(socket, lease) do
    socket
    |> assign(initial_params?: true)
    |> attach_hook(:session_authority_params, :handle_params, fn
      _params, _uri, %{assigns: %{initial_params?: true}} = socket ->
        {:cont, assign(socket, initial_params?: false)}

      _params, _uri, socket ->
        recheck(socket, lease, &redirect(&1, to: @public_root))
    end)
  end

  @doc """
  A LiveComponent's events and background results never reach the page's own
  hooks, so every component that acts calls this from `mount/1`, and its page
  passes it the page's `session_lease` as `lease`. Each event first re-reads
  that lease, as the page does for its own, and so does each result that
  arrives from the instant the lease lapses; a result before it costs no read.
  A lease that reads current hands `take_account`, the component's own function
  (the one its `update/2` uses too), the account as it reads now, and the
  component rebuilds from it the wallets and actor it acts with, so no event
  acts on a wallet list or actor captured earlier. A lapsed lease refuses the
  event with an empty reply, so a wallet step it was asked for is not sent, or
  drops the result unseen, and tells the page, which withdraws the principal
  and renders signed out. A page with no signed-in session, or one whose
  component acts for a stand-in account, passes a nil lease and the component
  acts on what the page gave it.
  """
  def check_component_lease(socket, take_account) do
    socket
    |> attach_hook(:session_authority_event, :handle_event, fn _event, _params, socket ->
      case component_account(socket) do
        :signed_out -> {:cont, socket}
        :lapsed -> {:halt, %{}, socket}
        account -> {:cont, take_account.(socket, account)}
      end
    end)
    |> attach_hook(:session_authority_async, :handle_async, fn
      _name, _result, %{assigns: %{lease: %{} = lease}} = socket ->
        if running?(lease), do: {:cont, socket}, else: component_result(socket, take_account)

      _name, _result, %{assigns: %{lease: nil}} = socket ->
        {:cont, socket}
    end)
  end

  defp component_result(socket, take_account) do
    case component_account(socket) do
      :lapsed -> {:halt, socket}
      account -> {:cont, take_account.(socket, account)}
    end
  end

  defp component_account(%{assigns: %{lease: nil}}), do: :signed_out

  defp component_account(%{assigns: %{lease: lease}}) do
    case SessionAuthority.leased_account(lease.lineage, lease.account_id) do
      nil ->
        send(self(), {__MODULE__, :component_lease_lapsed})
        :lapsed

      account ->
        account
    end
  end

  defp account_changed(socket, lease) do
    {_cont_or_halt, socket} = recheck(socket, lease, & &1)
    {:halt, socket}
  end

  defp running?(%{lapses_at: lapses_at}), do: DateTime.before?(DateTime.utc_now(), lapses_at)

  defp recheck_once_lapsed(socket, lease),
    do: if(running?(lease), do: {:cont, socket}, else: recheck(socket, lease, & &1))

  defp recheck(socket, lease, lapsed) do
    case SessionAuthority.leased_account(lease.lineage, lease.account_id) do
      nil ->
        {:halt,
         socket |> assign_principal(nil) |> assign(signed_out_reason: :expired) |> lapsed.()}

      account ->
        {:cont, assign_principal(socket, account)}
    end
  end

  defp rendered_topic(nil), do: %{}
  defp rendered_topic(lineage), do: %{"render_topic" => SessionAuthority.topic(lineage)}

  defp local_route(path, ""), do: path
  defp local_route(path, query), do: path <> "?" <> query

  defp assign_principal(socket, account) do
    context = AccessContext.for_account(account)

    assign(socket,
      access_context: context,
      account_control: AccessContext.account_control(context)
    )
  end
end

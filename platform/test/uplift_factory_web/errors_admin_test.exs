defmodule UpliftFactoryWeb.ErrorsAdminTest do
  # The team's pages, /admin/errors and /admin/messages, are for the site's admins
  # only, through the shared owners check (RegentPrivy.Owners) reading the session
  # rows (UpliftFactoryWeb.ErrorsAdmin): signed out, or signed in as anyone else, the
  # page is not found; an admin opens both, the errors page under its own nonce;
  # and a sign-in that ends while a page is open is sent away on its next press.
  use ExUnit.Case, async: false

  import Phoenix.ConnTest

  alias UpliftFactory.Accounts
  alias UpliftFactory.Accounts.SessionAuthority
  alias UpliftFactory.Actors.System
  alias UpliftFactoryWeb.{ContentSecurityPolicy, ErrorsAdmin}
  alias Phoenix.LiveView.{Lifecycle, Socket}

  @endpoint UpliftFactoryWeb.Endpoint
  @pages ["/admin/errors", "/admin/messages"]

  setup do
    owner = Ecto.Adapters.SQL.Sandbox.start_owner!(UpliftFactory.Repo, shared: true)
    on_exit(fn -> Ecto.Adapters.SQL.Sandbox.stop_owner(owner) end)
    :ok
  end

  test "signed out, or signed in as anyone but an admin, finds no page" do
    {person, _claim, _account} = signed_in()
    put_admins(["did:privy:someone-else"])

    for path <- @pages do
      assert build_conn() |> get(path) |> html_response(404)
      assert person |> get(path) |> html_response(404)
    end
  end

  test "anyone but an admin gets exactly what a missing page gives the same request" do
    {person, _claim, _account} = signed_in()
    put_admins(["did:privy:someone-else"])
    # A signed-in browser sends its session as the cookie it was given.
    browser = person |> get("/auth/session") |> recycle()

    for conn <- [build_conn(), browser],
        accept <- ["text/html", "application/json", "image/png"],
        path <- @pages do
      conn = Plug.Conn.put_req_header(conn, "accept", accept)
      assert answer(conn, path) == answer(conn, "/admin/missing")
    end
  end

  test "an admin opens both pages, the errors page under its own nonce" do
    {conn, _claim, account} = signed_in()
    put_admins([account.privy_user_id])

    errors = get(conn, "/admin/errors")
    assert html_response(errors, 200)

    assert Plug.Conn.get_resp_header(errors, "content-security-policy") ==
             [ContentSecurityPolicy.errors(errors.assigns.csp_nonce)]

    assert conn |> get("/admin/messages") |> html_response(200)
  end

  # The page's hooks as the router names them for /admin/messages, on the session
  # the page was opened with; /admin/errors has the first alone.
  test "an admin's open page acts as the admin until the sign-in ends, then is sent away on the next press" do
    {conn, claim, account} = signed_in()
    put_admins([account.privy_user_id])
    session = Plug.Conn.get_session(conn)
    socket = %Socket{router: UpliftFactoryWeb.Router, private: %{lifecycle: %Lifecycle{}}}

    {:cont, socket} = RegentPrivy.Owners.on_mount(ErrorsAdmin, %{}, session, socket)
    {:cont, socket} = ErrorsAdmin.on_mount(:admin, %{}, session, socket)
    assert socket.assigns.admin == %RegentAgents.Person{privy_user_id: account.privy_user_id, role: :admin}
    assert {:cont, _socket} = press(socket)

    SessionAuthority.revoke(claim)

    assert {:halt, %Socket{redirected: {:redirect, %{to: "/"}}}} = press(socket)
  end

  # Status, headers and body, with the values made fresh for every request set aside.
  defp answer(conn, path) do
    sent = get(conn, path)

    headers =
      for {name, value} <- sent.resp_headers do
        {name, if(name in ["x-request-id", "set-cookie", "ratelimit"], do: :fresh, else: value)}
      end

    {sent.status, Enum.sort(headers), sent.resp_body}
  end

  defp press(socket) do
    [%{function: hook}] = socket.private.lifecycle.handle_event
    hook.("press", %{}, socket)
  end

  defp signed_in do
    did = "did:privy:errors-admin-" <> Ecto.UUID.generate()
    wallet = "0x" <> Base.encode16(:crypto.strong_rand_bytes(20), case: :lower)
    account = Accounts.register_verified!(did, wallet, [wallet], actor: %System{})
    {:bootstrap, claim} = SessionAuthority.renew(nil)
    {:ok, :bind, claim} = SessionAuthority.sign_in(claim, account.id)
    {Plug.Test.init_test_session(build_conn(), SessionAuthority.session(claim)), claim, account}
  end

  # The team page's read asks RegentAgents' own admin list too.
  defp put_admins(admins) do
    for app <- [:uplift_factory, :regent_agents] do
      old = Application.fetch_env(app, :admins)
      Application.put_env(app, :admins, admins)

      on_exit(fn ->
        case old do
          {:ok, value} -> Application.put_env(app, :admins, value)
          :error -> Application.delete_env(app, :admins)
        end
      end)
    end
  end
end

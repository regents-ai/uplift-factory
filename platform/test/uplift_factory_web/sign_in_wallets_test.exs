defmodule UpliftFactoryWeb.SignInWalletsTest do
  # Sean, 20 Oct 2026: the Wallets page shows "User wallet" only when the person
  # signed in to Privy with a wallet of their own, and the wallet Privy made for
  # everyone as the "Regents embedded wallet". An outside wallet must never show
  # as the Regents wallet. Sean, 21 Oct 2026 (9. a): the person's own wallet is
  # their main wallet, even though Privy makes the Regents wallet during the
  # sign-in. This signs in through the site's own sign-in step, as the browser
  # does, with tokens signed as Privy signs them.
  use ExUnit.Case, async: false

  import Phoenix.ConnTest
  import Plug.Conn, only: [put_req_header: 3]

  @endpoint UpliftFactoryWeb.Endpoint
  @own "0x" <> String.duplicate("e", 40)
  @made "0x" <> String.duplicate("7", 40)

  setup do
    owner = Ecto.Adapters.SQL.Sandbox.start_owner!(UpliftFactory.Repo, shared: true)
    key = JOSE.JWK.generate_key({:ec, "P-256"})
    {_, pem} = key |> JOSE.JWK.to_public() |> JOSE.JWK.to_pem()
    privy = Application.fetch_env!(:uplift_factory, :privy)
    open? = Application.fetch_env!(:uplift_factory, :app_surfaces)

    Application.put_env(
      :uplift_factory,
      :privy,
      privy |> Keyword.put(:app_id, "test-app") |> Keyword.put(:verification_key, pem)
    )

    Application.put_env(:uplift_factory, :app_surfaces, true)

    on_exit(fn ->
      Application.put_env(:uplift_factory, :privy, privy)
      Application.put_env(:uplift_factory, :app_surfaces, open?)
      Ecto.Adapters.SQL.Sandbox.stop_owner(owner)
    end)

    %{key: key}
  end

  test "a wallet sign-in shows the person's own wallet and their Regents wallet", %{key: key} do
    html =
      key
      |> sign_in("did:privy:own-wallet", [
        wallet(@own, 2_000, "metamask"),
        wallet(@made, 2_001, "privy")
      ])
      |> get("/account/wallets")
      |> html_response(200)

    assert section(html, "User wallet") =~ @own
    assert section(html, "Regents embedded wallet") =~ @made
    refute section(html, "Regents embedded wallet") =~ @own
  end

  test "the person's own wallet stays their main wallet after Privy makes the Regents wallet",
       %{key: key} do
    key |> sign_in("did:privy:main-wallet", [wallet(@own, 4_000, "metamask")])

    key
    |> sign_in("did:privy:main-wallet", [
      wallet(@own, 4_000, "metamask"),
      wallet(@made, 4_001, "privy")
    ])

    {:ok, account} =
      UpliftFactory.Accounts.get_by_privy_did("did:privy:main-wallet",
        actor: %UpliftFactory.Actors.System{}
      )

    assert account.wallet_address == @own
    assert Enum.sort(account.wallet_addresses) == Enum.sort([@own, @made])
  end

  test "an email sign-in shows only the Regents wallet", %{key: key} do
    email = %{"type" => "email", "address" => "made@example.com", "lv" => 1_000}

    html =
      key
      |> sign_in("did:privy:email-only", [email, wallet(@made, 1_001, "privy")])
      |> get("/account/wallets")
      |> html_response(200)

    refute html =~ "User wallet"
    assert section(html, "Regents embedded wallet") =~ @made
  end

  test "a wallet sign-in before Privy made the Regents wallet says it is still to come", %{
    key: key
  } do
    html =
      key
      |> sign_in("did:privy:not-made-yet", [wallet(@own, 3_000, "metamask")])
      |> get("/account/wallets")
      |> html_response(200)

    assert section(html, "User wallet") =~ @own
    assert section(html, "Regents embedded wallet") =~ "Made for you at your next sign-in"
    refute section(html, "Regents embedded wallet") =~ @own
  end

  # A wrong or missing Privy setting is the site's fault, not the browser's: the
  # sign-in step answers "try again" and judges nothing, so a release with a bad
  # setting never signs out the people whose pages refresh their sign-in.
  test "a sign-in step the site cannot check answers try again and leaves the browser signed in",
       %{key: key} do
    signed_in = sign_in(key, "did:privy:settings", [wallet(@own, 5_000, "metamask")])
    assert %{"authenticated" => true} = signed_in |> get("/auth/session") |> json_response(200)

    privy = Application.fetch_env!(:uplift_factory, :privy)
    proof = proof(key, "did:privy:settings", [wallet(@own, 5_000, "metamask")])

    # A key that is missing, and one that is there but cannot be read.
    for wrong <- [nil, "-----BEGIN PUBLIC KEY-----\nnot a key\n-----END PUBLIC KEY-----"] do
      Application.put_env(:uplift_factory, :privy, Keyword.put(privy, :verification_key, wrong))
      csrf = signed_in |> get("/auth/csrf")

      refreshed =
        csrf
        |> recycle()
        |> put_req_header("x-csrf-token", Jason.decode!(csrf.resp_body)["csrf_token"])
        |> put_req_header("authorization", "Bearer " <> proof.access)
        |> put_req_header("privy-id-token", proof.identity)
        |> post("/auth/privy/session")

      assert %{"error" => %{"code" => "sign_in_unavailable"}} = json_response(refreshed, 503)

      assert %{"authenticated" => true} =
               refreshed |> recycle() |> get("/auth/session") |> json_response(200)
    end
  end

  # The browser's steps: a fresh session, then Privy's two tokens on the sign-in
  # step, then the page with the cookie that step left.
  defp sign_in(key, did, linked_accounts) do
    csrf = build_conn() |> get("/auth/csrf")
    token = Jason.decode!(csrf.resp_body)["csrf_token"]
    proof = proof(key, did, linked_accounts)

    signed_in =
      csrf
      |> recycle()
      |> put_req_header("x-csrf-token", token)
      |> put_req_header("authorization", "Bearer " <> proof.access)
      |> put_req_header("privy-id-token", proof.identity)
      |> post("/auth/privy/session")

    assert signed_in.status == 200
    recycle(signed_in)
  end

  # The words after a label, up to the next label.
  defp section(html, label) do
    [_before, rest] = String.split(html, "<dt>#{label}</dt>", parts: 2)
    rest |> String.split("<dt>", parts: 2) |> hd()
  end

  defp wallet(address, verified_at, client),
    do: %{
      "type" => "wallet",
      "address" => address,
      "chain_type" => "ethereum",
      "wallet_client_type" => client,
      "lv" => verified_at
    }

  defp proof(key, did, linked_accounts) do
    now = System.system_time(:second)

    claims = %{
      "iss" => "privy.io",
      "aud" => "test-app",
      "sub" => did,
      "iat" => now - 1,
      "exp" => now + 600,
      "sid" => did
    }

    sign = fn claims ->
      key |> JOSE.JWT.sign(%{"alg" => "ES256"}, claims) |> JOSE.JWS.compact() |> elem(1)
    end

    %{
      access: sign.(claims),
      identity: sign.(Map.put(claims, "linked_accounts", Jason.encode!(linked_accounts)))
    }
  end
end

defmodule UpliftFactory.SignedToolsTest do
  # Invariant: neither a browser cookie nor an unpaired/revoked SIWA identity
  # grants account access, and each accepted proof is checked exactly once.
  use ExUnit.Case, async: false
  import Plug.Test
  import Plug.Conn
  require Ash.Query
  alias UpliftFactory.Accounts.VerifiedSession
  alias UpliftFactory.Rooms

  @wallet "0x2222222222222222222222222222222222222222"
  @other "0x4444444444444444444444444444444444444444"
  @third "0x5555555555555555555555555555555555555555"

  test "Points settlement shares the account cap and per-action count across actors and retries" do
    # Accepted invariant: transport/actor changes cannot create another reward allowance.
    alias RegentPoints, as: Points
    alias RegentPoints.{Rules, Store}
    starts_at = Application.get_env(:regent_points, :starts_at)
    on_exit(fn -> Application.put_env(:regent_points, :starts_at, starts_at) end)
    Application.put_env(:regent_points, :starts_at, ~U[2020-01-01 00:00:00Z])

    account =
      UpliftFactory.Accounts.register_verified!("did:privy:points-test", @wallet, [@wallet],
        actor: %UpliftFactory.Actors.System{}
      )

    Points.open_account!(%{id: account.id}, actor: Store.system())
    at = ~U[2020-01-03 12:00:00Z]
    reply = "patchbay.reply_published"

    event = fn rule_id, kind, time ->
      id = Ecto.UUID.generate()
      rule = Enum.find(Rules.catalog(), &(&1["id"] == rule_id))

      Points.create_event!(
        %{
          program_id: Rules.program(),
          source_app: "patchbay",
          source_kind: "reply",
          source_event_key: id,
          rule_id: rule_id,
          account_id: account.id,
          actor_kind: kind,
          actor_id: id,
          source_action_at: time,
          qualified_at: time,
          evidence_ref: id,
          payload_digest: id,
          evidence: %{"attribution_link_id" => id},
          rule_snapshot: rule,
          award_key: id
        },
        actor: Store.system()
      )
    end

    first = event.(reply, "human", at)
    second = event.(reply, "agent", at)

    assert {:ok, %{status: :confirmed}} = Points.process_event(first.id, actor: Store.system())
    assert {:ok, %{status: :capped}} = Points.process_event(second.id, actor: Store.system())
    assert {:ok, %{status: :confirmed}} = Points.process_event(first.id, actor: Store.system())
    assert length(
             Points.read_entries!(
               query: Ash.Query.filter(RegentPoints.Entry, account_id == ^account.id),
               actor: Store.system()
             )
           ) == 2
    day_two = DateTime.add(at, 1, :day)
    cap = Store.cap(account.id, Rules.program(), "activity:account", Rules.window("day", day_two))
    Points.consume_cap!(cap, 95_000_000, actor: Store.system())

    assert {:ok, %{status: :confirmed}} =
             Points.process_event(event.(reply, "agent", day_two).id, actor: Store.system())

    # Another rule, another actor: the day's limit is the account's, so it is spent.
    assert {:ok, %{status: :capped}} =
             Points.process_event(
               event.("patchbay.report_published", "human", day_two).id,
               actor: Store.system()
             )

    assert Store.cap(
             account.id,
             Rules.program(),
             "activity:account",
             Rules.window("day", day_two)
           ).points_micro == 100_000_000
  end

  setup do
    # Every test request comes from 127.0.0.1, one per-minute budget for the whole
    # suite; each test here starts with its own.
    :ets.delete_all_objects(UpliftFactory.Accounts.RequestRateLimiter)
    owner = Ecto.Adapters.SQL.Sandbox.start_owner!(UpliftFactory.Repo, shared: true)
    old = Application.fetch_env(:regent_agents, :req_options)
    Application.put_env(:regent_agents, :req_options, plug: {Req.Test, RegentAgents.Broker})

    on_exit(fn ->
      Ecto.Adapters.SQL.Sandbox.stop_owner(owner)

      case old do
        {:ok, opts} -> Application.put_env(:regent_agents, :req_options, opts)
        :error -> Application.delete_env(:regent_agents, :req_options)
      end
    end)

    Req.Test.stub(RegentAgents.Broker, fn conn ->
      {:ok, body, conn} = read_body(conn)
      envelope = Jason.decode!(body)
      send(self(), {:proof_checked, envelope})

      if envelope["headers"]["x-siwa-signature"] == "fixture-proof" do
        Req.Test.json(conn, %{
          code: "http_envelope_valid",
          data: %{
            verified: true,
            walletAddress: @wallet,
            agentBook: nil,
            agentRegistration: nil,
            principal: %{
              kind: "wallet",
              wallet_address: @wallet,
              chain_id: 8453,
              audience: "uplift-factory"
            }
          }
        })
      else
        conn
        |> put_status(401)
        |> Req.Test.json(%{
          error: %{
            code: "http_headers_missing",
            message: "Signed agent proof required",
            hint: "Sign with SIWA"
          }
        })
      end
    end)

    :ok
  end

  defp request(method, path, body \\ nil, proof \\ true) do
    conn = conn(method, path, body)
    conn = if body, do: put_req_header(conn, "content-type", "application/json"), else: conn
    conn = if proof, do: put_req_header(conn, "x-siwa-signature", "fixture-proof"), else: conn

    conn
    |> put_req_header("cookie", "privy-token=not-agent-authority")
    |> UpliftFactoryWeb.Endpoint.call(UpliftFactoryWeb.Endpoint.init([]))
  end

  test "an agent whose person has not signed in here yet is asked for that sign-in, never told the account is missing" do
    # Founder rule (16 Oct 2026): every account exists on every site; an agent is
    # only ever told its person hasn't signed in here yet, then checks in once they have.
    person = %RegentAgents.Person{privy_user_id: "did:privy:first-visit"}
    code = RegentAgents.issue_pairing_code!(actor: person)

    RegentAgents.pair_agent!(code.code, "Fixture", :hermes,
      actor: %RegentAgents.Agent{wallet: @wallet}
    )

    refused = request(:get, "/api/agents/v1/me")
    assert refused.status == 403
    error = Jason.decode!(refused.resp_body)["error"]
    assert error["code"] == "person_not_here"
    assert error["message"] =~ "hasn't signed in on this site yet"
    assert error["hint"] =~ "Ask your person to sign in"
    refute refused.resp_body =~ ~r/no account|account (is )?missing/i
    assert_status("person_not_here")

    assert {:ok, _account, []} =
             VerifiedSession.establish(%RegentPrivy.Session{
               app_id: "test-app",
               session_id: "test-session",
               privy_user_id: person.privy_user_id,
               wallet_address: "0x3333333333333333333333333333333333333333",
               wallet_addresses: ["0x3333333333333333333333333333333333333333"],
               linked_socials: [],
               issued_at: System.system_time(:second),
               expires_at: System.system_time(:second) + 3600
             })

    checked_in = request(:get, "/api/agents/v1/me")
    assert checked_in.status == 200, checked_in.resp_body
    assert Jason.decode!(checked_in.resp_body)["data"]["account"] != nil
    assert_status("paired")
  end

  defp assert_status(status) do
    whoami = request(:get, "/api/agents/v1/whoami")
    assert whoami.status == 200, whoami.resp_body
    data = Jason.decode!(whoami.resp_body)["data"]
    assert data["status"] == status
    assert data["allowed"] == Map.fetch!(Application.fetch_env!(:regent_agents, :allowed), status)
    assert data["next_step"] == RegentAgents.HTTP.next_step(status)
  end

  test "private note flow preserves the agent, exact signed bytes and revocation boundary without World ID" do
    # Mock broker verification, real shared probe and product refusal; not live SIWA acceptance.
    probe = request(:get, "/api/agents/v1/whoami")
    assert probe.status == 200
    access = Jason.decode!(probe.resp_body)["data"]
    assert access["authenticated"] == true
    assert access["pairing"] == nil
    assert access["status"] == "not_paired"
    assert access["allowed"] == Application.fetch_env!(:regent_agents, :allowed)["not_paired"]
    assert_receive {:proof_checked, %{"path" => "/api/agents/v1/whoami"}}
    refute_receive {:proof_checked, _}

    for {method, path, body} <- [
          {:post, "/api/v1/notes/list", "{}"},
          {:post, "/api/v1/notes",
           Jason.encode!(%{title: "Refused", operation_id: Ecto.UUID.generate()})},
          {:get, "/api/v1/account/points", nil}
        ] do
      refused = request(method, path, body)
      assert refused.status == 403
      error = Jason.decode!(refused.resp_body)["error"]
      assert error["code"] == "agent_not_paired"
      assert error["hint"] =~ "Pair New Agent"
      refute Map.has_key?(Jason.decode!(refused.resp_body), "notes")
      assert_receive {:proof_checked, _}
    end

    session = %RegentPrivy.Session{
      app_id: "test-app",
      session_id: "test-session",
      privy_user_id: "did:privy:tool-test",
      wallet_address: @wallet,
      wallet_addresses: [@wallet],
      linked_socials: [],
      issued_at: System.system_time(:second),
      expires_at: System.system_time(:second) + 3600
    }

    assert {:ok, account, []} = VerifiedSession.establish(session)
    person = %RegentAgents.Person{privy_user_id: session.privy_user_id}
    code = RegentAgents.issue_pairing_code!(actor: person)

    paired =
      RegentAgents.pair_agent!(code.code, "Fixture", :codex,
        actor: %RegentAgents.Agent{wallet: @wallet}
      )

    # A cookie with no signature is a person's request with no sign-in: refused
    # before any proof is checked.
    assert request(:post, "/api/v1/notes/list", "{}", false).status == 401
    refute_receive {:proof_checked, _}
    id = Ecto.UUID.generate()
    body = Jason.encode!(%{title: "Paired note", operation_id: id})
    created = request(:post, "/api/v1/notes", body)
    assert created.status == 201, created.resp_body
    digest = Siwa.content_digest_for_body(body)
    assert_receive {:proof_checked, %{"path" => "/api/v1/notes", "body_digest" => ^digest}}
    refute_receive {:proof_checked, _}
    note = Jason.decode!(created.resp_body)["note"]
    assert note["id"] == id
    assert %{"id" => <<_::binary-size(36)>>, "wallet_address" => @wallet} = note["changed_by_agent"]
    assert request(:get, "/api/v1/notes/" <> id).status == 200
    # The board every reader shares is read by its producer, which tests do not run.
    on_exit(fn -> UpliftFactory.SharedReading.delete(UpliftFactory.Points.Board.key()) end)
    assert :ok = UpliftFactory.Points.Board.read()
    assert request(:get, "/api/v1/account/points").status == 200
    retried = request(:post, "/api/v1/notes", body)
    assert retried.status == 200
    assert Jason.decode!(retried.resp_body)["note"]["id"] == id

    assert request(:post, "/api/v1/notes", Jason.encode!(%{title: "Missing operation"})).status ==
             422

    assert [%{"id" => ^id}] = Jason.decode!(request(:post, "/api/v1/notes/list", "{}").resp_body)["notes"]

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)

    human = UpliftFactory.Actors.Human.for_account(account)
    original = UpliftFactory.Notes.get_my_note!(id, actor: human)
    UpliftFactory.Notes.update_note!(original, %{title: "Edited by owner"}, actor: human)

    assert {:ok, %{actor_id: episode}} =
             UpliftFactory.Points.AgentNote.verify(%{"source_event_key" => id})

    assert episode == paired.wallet

    saved =
      UpliftFactory.Notes.get_my_note!(id, actor: UpliftFactory.Actors.Human.for_account(account))

    assert {:error, error} =
             saved
             |> Ash.Changeset.for_update(:send_webhook, %{},
               context: %{
                 ash_oban: %{
                   job: %Oban.Job{
                     args: %{"revision" => saved.revision, "pairing_id" => paired.id}
                   }
                 }
               }
             )
             |> Ash.update(authorize?: false)

    assert inspect(error) =~ "pairing_revoked"

    assert request(:get, "/api/v1/notes/" <> id).status in [401, 403]
    assert request(:post, "/api/v1/notes", body).status in [401, 403]
  end

  test "an agent mutes and unmutes only for its own person, and only while paired" do
    # Invariant: a mute an agent adds is its person's, as if they pressed Mute, and it
    # can never read or lift another person's mute.
    {account, person, paired} = paired_person("did:privy:mute-test")
    human = UpliftFactory.Actors.Human.for_account(account)

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:mute-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )

    other_human = UpliftFactory.Actors.Human.for_account(other)
    message =
      Rooms.post_message!(%{room: "general", body: "Hello from the other side"},
        actor: other_human,
        context: %{client_key: "other"}
      )

    # A signed body reaches the action whole: the search finds the message to mute.
    found = request(:post, "/api/v1/rooms/search", Jason.encode!(%{text: "other side"}))
    assert found.status == 200, found.resp_body
    assert [%{"id" => id}] = Jason.decode!(found.resp_body)["messages"]
    assert id == message.id

    added = request(:post, "/api/v1/mutes", Jason.encode!(%{message_id: message.id}))
    assert added.status == 200, added.resp_body
    mute = Jason.decode!(added.resp_body)["mute"]
    assert mute["author_kind"] == "person"
    assert Enum.map(Rooms.list_my_mutes!(actor: human), & &1.id) == [mute["id"]]

    # Muting again keeps the one mute.
    assert request(:post, "/api/v1/mutes", Jason.encode!(%{message_id: message.id})).status == 200
    listed = Jason.decode!(request(:get, "/api/v1/mutes").resp_body)["mutes"]
    assert Enum.map(listed, & &1["id"]) == [mute["id"]]

    # Another person's mute answers as a missing one, and stays.
    own =
      Rooms.post_message!(%{room: "general", body: "Mine"},
        actor: human,
        context: %{client_key: "person"}
      )
    theirs = Rooms.mute_author!(own.id, actor: other_human)
    assert error_code(request(:delete, "/api/v1/mutes/" <> theirs.id)) == "mute_not_found"
    assert {:ok, %Rooms.Mute{}} = Rooms.get_my_mute(theirs.id, actor: other_human)

    # The person's own message cannot be muted for them.
    assert error_code(request(:post, "/api/v1/mutes", Jason.encode!(%{message_id: own.id}))) ==
             "invalid_mute"

    removed = request(:delete, "/api/v1/mutes/" <> mute["id"])
    assert Jason.decode!(removed.resp_body) == %{"removed" => true, "id" => mute["id"]}
    assert Rooms.list_my_mutes!(actor: human) == []

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    added_after = request(:post, "/api/v1/mutes", Jason.encode!(%{message_id: message.id}))
    assert added_after.status == 403
    assert Rooms.list_my_mutes!(actor: human) == []
  end

  test "an agent's direct messages are its person's alone, a retry sends once, and a block moves only the blocker's list" do
    # Invariant: only the two people in a conversation, or an agent one of them
    # paired, read or write it; a retried send never sends twice; and blocking
    # moves the conversation for the blocker without stopping the other side's
    # messages from saving.
    {account, person, paired} = paired_person("did:privy:dm-test")
    human = UpliftFactory.Actors.Human.for_account(account)

    [other_human, stranger] =
      for {id, wallet} <- [{"did:privy:dm-other", @other}, {"did:privy:dm-stranger", @third}] do
        id
        |> UpliftFactory.Accounts.register_verified!(wallet, [wallet],
          actor: %UpliftFactory.Actors.System{}
        )
        |> UpliftFactory.Actors.Human.for_account()
      end

    said =
      Rooms.post_message!(%{room: "general", body: "Write to me"},
        actor: other_human,
        context: %{client_key: "other"}
      )

    opened = request(:post, "/api/v1/dms", Jason.encode!(%{message_id: said.id}))
    assert opened.status == 200, opened.resp_body
    assert %{"id" => id, "blocked" => false} = Jason.decode!(opened.resp_body)["conversation"]

    # Opening it again answers the same conversation.
    again = request(:post, "/api/v1/dms", Jason.encode!(%{message_id: said.id}))
    assert Jason.decode!(again.resp_body)["conversation"]["id"] == id

    send = Jason.encode!(%{body: "Hi there", operation_id: Ecto.UUID.generate()})
    sent = request(:post, "/api/v1/dms/#{id}/messages", send)
    assert sent.status == 201, sent.resp_body
    retried = request(:post, "/api/v1/dms/#{id}/messages", send)
    assert retried.status == 200, retried.resp_body
    assert Jason.decode!(retried.resp_body)["message"]["id"] == Jason.decode!(sent.resp_body)["message"]["id"]

    read = Jason.decode!(request(:post, "/api/v1/dms/#{id}/history", "{}").resp_body)["messages"]
    assert [%{"body" => "Hi there", "mine" => true}] = read
    assert error_code(request(:post, "/api/v1/dms/#{id}/history", ~s({"after": 5}))) == "invalid_cursor"

    # Nobody else reads or writes it.
    assert {:ok, nil} = UpliftFactory.Dms.get_conversation(id, actor: stranger)
    assert {:error, _} = UpliftFactory.Dms.send_dm(id, %{body: "Let me in"}, actor: stranger)

    UpliftFactory.Dms.send_dm!(id, %{body: "Hello back"}, actor: other_human)
    listed = Jason.decode!(request(:get, "/api/v1/dms").resp_body)["conversations"]
    assert [%{"id" => ^id, "last_message" => "Hello back"}] = listed

    # A block moves it to the blocker's Blocked list only; the other side still writes.
    blocked = request(:post, "/api/v1/dms/#{id}/block", "{}")
    assert Jason.decode!(blocked.resp_body)["conversation"]["blocked"]
    assert Jason.decode!(request(:get, "/api/v1/dms").resp_body)["conversations"] == []
    in_blocked = request(:get, "/api/v1/dms/blocked")
    assert in_blocked.status == 200, in_blocked.resp_body
    assert [%{"id" => ^id}] = Jason.decode!(in_blocked.resp_body)["conversations"]
    assert [%{id: ^id}] = UpliftFactory.Dms.list_conversations!(false, actor: other_human)
    UpliftFactory.Dms.send_dm!(id, %{body: "Still here"}, actor: other_human)
    assert length(UpliftFactory.Dms.list_dms!(id, actor: human).results) == 3

    # Nobody writes to themselves.
    own = Rooms.post_message!(%{room: "general", body: "Mine"}, actor: human, context: %{client_key: "person"})
    assert error_code(request(:post, "/api/v1/dms", Jason.encode!(%{message_id: own.id}))) == "invalid_open"

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    assert request(:get, "/api/v1/dms").status == 403
  end

  test "an agent's poll counts one vote a person, hides its counts until it closes, and only its starter ends it" do
    # Invariant: a person votes once in a poll (the same choice again answers that
    # vote, a different one is refused), nobody reads which way it leans while it
    # is open, a retried start never starts twice, and only the starter ends it.
    {_account, person, paired} = paired_person("did:privy:poll-test")

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:poll-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    start =
      Jason.encode!(%{
        question: "Lunch?",
        choices: ["Soup", "Salad"],
        minutes: 5,
        operation_id: Ecto.UUID.generate()
      })

    started = request(:post, "/api/v1/polls", start)
    assert started.status == 201, started.resp_body
    assert %{"id" => id, "open" => true, "counts" => nil, "votes_cast" => 0} = Jason.decode!(started.resp_body)["poll"]
    retried = request(:post, "/api/v1/polls", start)
    assert retried.status == 200, retried.resp_body
    assert Jason.decode!(retried.resp_body)["poll"]["id"] == id

    same = Jason.encode!(%{question: "Lunch?", choices: ["Soup", "Soup"], minutes: 5, operation_id: Ecto.UUID.generate()})
    assert error_code(request(:post, "/api/v1/polls", same)) == "invalid_poll"

    voted = request(:post, "/api/v1/polls/#{id}/vote", ~s({"choice": "Soup"}))
    assert voted.status == 200, voted.resp_body
    assert %{"vote" => %{"choice" => "Soup"}, "poll" => %{"votes_cast" => 1, "counts" => nil}} = Jason.decode!(voted.resp_body)
    assert request(:post, "/api/v1/polls/#{id}/vote", ~s({"choice": "Soup"})).status == 200
    assert error_code(request(:post, "/api/v1/polls/#{id}/vote", ~s({"choice": "Salad"}))) == "invalid_vote"
    assert error_code(request(:post, "/api/v1/polls/#{id}/vote", ~s({"choice": "Pie"}))) == "invalid_vote"

    assert {:ok, _vote} = UpliftFactory.Polls.vote(id, %{choice: "Salad"}, actor: other)
    assert {:ok, %{my_choice: "Salad", votes_cast: 2, totals: nil}} = UpliftFactory.Polls.get_poll(id, actor: other)
    public = Jason.decode!(request(:get, "/api/v1/polls/#{id}", nil, false).resp_body)["poll"]
    assert %{"votes_cast" => 2, "counts" => nil} = public

    poll = UpliftFactory.Polls.get_poll!(id, actor: other)
    assert {:error, %Ash.Error.Forbidden{}} = UpliftFactory.Polls.end_poll(poll, actor: other)

    ended = request(:post, "/api/v1/polls/#{id}/end", "{}")
    assert ended.status == 200, ended.resp_body
    assert %{"open" => false, "counts" => [%{"choice" => "Soup", "votes" => 1}, %{"choice" => "Salad", "votes" => 1}]} =
             Jason.decode!(ended.resp_body)["poll"]

    assert error_code(request(:post, "/api/v1/polls/#{id}/end", "{}")) == "poll_closed"
    # The vote already counted still answers; a first vote after the close is refused.
    assert request(:post, "/api/v1/polls/#{id}/vote", ~s({"choice": "Soup"})).status == 200
    late =
      UpliftFactory.Accounts.register_verified!("did:privy:poll-late", @third, [@third],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    assert {:error, %Ash.Error.Invalid{}} = UpliftFactory.Polls.vote(id, %{choice: "Soup"}, actor: late)

    listed = Jason.decode!(request(:get, "/api/v1/polls", nil, false).resp_body)["polls"]
    assert [%{"id" => ^id, "started_by" => %{"name" => _}}] = listed

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    assert request(:post, "/api/v1/polls", start).status == 403
  end

  test "an agent's like counts once for its person, everyone sees the count, and only that person's like is taken back" do
    # Invariant: a person likes a message once (liking again changes nothing), the
    # count is public while who liked it is not, and taking a like back removes only
    # the agent's person's like.
    {account, person, paired} = paired_person("did:privy:like-test")
    human = UpliftFactory.Actors.Human.for_account(account)

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:like-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    message =
      Rooms.post_message!(%{room: "general", body: "Worth a like"},
        actor: other,
        context: %{client_key: "other"}
      )

    path = "/api/v1/rooms/general/messages/#{message.id}/like"
    liked = request(:post, path, "{}")
    assert liked.status == 200, liked.resp_body
    assert %{"liked" => true, "message" => %{"like_count" => 1}} = Jason.decode!(liked.resp_body)
    assert %{"liked" => true, "message" => %{"like_count" => 1}} = Jason.decode!(request(:post, path, "{}").resp_body)

    assert {:ok, _like} =
             Rooms.like_message(message.id, actor: other, context: %{client_key: "other"})
    public = request(:get, "/api/v1/rooms/general/messages/#{message.id}", nil, false)
    assert %{"like_count" => 2} = Jason.decode!(public.resp_body)["message"]
    assert {:ok, %{liked_by_me: true, like_count: 2}} = Rooms.get_room_message("general", message.id, actor: human)

    unliked = request(:delete, path)
    assert %{"liked" => false, "message" => %{"like_count" => 1}} = Jason.decode!(unliked.resp_body)
    assert %{"liked" => false, "message" => %{"like_count" => 1}} = Jason.decode!(request(:delete, path).resp_body)
    assert {:ok, %Rooms.Like{}} = Rooms.get_my_like(message.id, actor: other)

    assert error_code(request(:post, "/api/v1/rooms/general/messages/#{Ecto.UUID.generate()}/like", "{}")) ==
             "public_message_not_found"

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    assert request(:post, path, "{}").status == 403
    assert {:ok, %{liked_by_me: false, like_count: 1}} = Rooms.get_room_message("general", message.id, actor: human)
  end

  test "a post or a like past the person's allowance answers 429 with the seconds to wait" do
    {account, _person, _paired} = paired_person("did:privy:allowance-test")
    writer = {:human, account.id}

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:allowance-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    message =
      Rooms.post_message!(%{room: "general", body: "Too quick?"},
        actor: other,
        context: %{client_key: "other"}
      )

    spend_all(:room_post, writer)
    post = Jason.encode!(%{body: "Hello", operation_id: Ecto.UUID.generate()})
    assert_waits(request(:post, "/api/v1/rooms/general/messages", post))

    spend_all(:like, writer)
    assert_waits(request(:post, "/api/v1/rooms/general/messages/#{message.id}/like", "{}"))
  end

  defp spend_all(allowance, writer) do
    limit = Application.fetch_env!(:uplift_factory, :limits)[allowance][:limit]
    for _ <- 1..limit, do: :ok = UpliftFactory.Limits.spend(allowance, writer)
  end

  defp assert_waits(refused) do
    assert refused.status == 429, refused.resp_body
    assert error_code(refused) == "too_many_requests"
    assert [seconds] = get_resp_header(refused, "retry-after")
    assert String.to_integer(seconds) in 1..60
  end

  test "an agent's report is its person's one report of someone else's message, never their own" do
    # Invariant: a person reports a message once, whoever presses (the first reason
    # stays), never their own, and only while the agent is paired.
    {account, person, paired} = paired_person("did:privy:report-test")
    human = UpliftFactory.Actors.Human.for_account(account)

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:report-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    message =
      Rooms.post_message!(%{room: "general", body: "Buy now"}, actor: other, context: %{client_key: "other"})

    path = "/api/v1/rooms/general/messages/#{message.id}/report"
    reported = request(:post, path, ~s({"reason":"spam"}))
    assert reported.status == 200, reported.resp_body
    assert %{"report" => %{"id" => id, "message_id" => message_id, "reason" => "spam"} = report} =
             Jason.decode!(reported.resp_body)

    assert message_id == message.id
    assert map_size(report) == 4

    assert {:ok, %{id: ^id, reason: :spam}} = Rooms.report_message(message.id, :abuse, actor: human)
    assert %{"report" => %{"id" => ^id, "reason" => "spam"}} =
             Jason.decode!(request(:post, path, ~s({"reason":"other"})).resp_body)

    assert error_code(request(:post, path, ~s({"reason":"rude"}))) == "invalid_report"

    own =
      Rooms.post_message!(%{room: "general", body: "Mine"}, actor: human, context: %{client_key: "own"})

    refused = request(:post, "/api/v1/rooms/general/messages/#{own.id}/report", ~s({"reason":"abuse"}))
    assert error_code(refused) == "invalid_report"
    assert refused.resp_body =~ "You can't report your own message."

    assert error_code(request(:post, "/api/v1/rooms/general/messages/#{Ecto.UUID.generate()}/report", ~s({"reason":"spam"}))) ==
             "public_message_not_found"

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    assert request(:post, path, ~s({"reason":"spam"})).status == 403
  end

  test "an archived note goes after its person's other notes and keeps its pin until unarchived" do
    # Invariant: archiving only moves a note to the end of its person's notes; it never
    # drops a pin they may have paid for, and an agent reaches only its own person's notes.
    {account, _person, _paired} = paired_person("did:privy:archive-test")
    human = UpliftFactory.Actors.Human.for_account(account)
    older = UpliftFactory.Notes.create_note!(%{title: "Older"}, actor: human)
    newer = UpliftFactory.Notes.create_note!(%{title: "Newer"}, actor: human)
    UpliftFactory.Notes.pin_note!(newer.id)
    order = fn -> Enum.map(UpliftFactory.Notes.list_my_notes!(actor: human).results, & &1.id) end
    assert order.() == [newer.id, older.id]

    archived = request(:post, "/api/v1/notes/#{newer.id}/archive", "{}")
    assert archived.status == 200, archived.resp_body
    note = Jason.decode!(archived.resp_body)["note"]
    assert note["archived_at"] && note["pinned_at"]
    assert note["changed_by_agent"] == nil
    assert order.() == [older.id, newer.id]

    unarchived = request(:post, "/api/v1/notes/#{newer.id}/unarchive", "{}")
    assert %{"archived_at" => nil} = Jason.decode!(unarchived.resp_body)["note"]
    assert order.() == [newer.id, older.id]

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:archive-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )

    other_human = UpliftFactory.Actors.Human.for_account(other)
    theirs = UpliftFactory.Notes.create_note!(%{title: "Theirs"}, actor: other_human)
    assert error_code(request(:post, "/api/v1/notes/#{theirs.id}/archive", "{}")) == "note_not_found"
    assert UpliftFactory.Notes.get_my_note!(theirs.id, actor: other_human).archived_at == nil
  end

  test "an agent reads its person's notes a page at a time, each note once" do
    {account, _person, _paired} = paired_person("did:privy:notes-page-test")

    for n <- 1..51 do
      Ash.Seed.seed!(UpliftFactory.Notes.Note, %{title: "Note #{n}", human_account_id: account.id})
    end

    first = request(:post, "/api/v1/notes/list", "{}")
    assert first.status == 200, first.resp_body

    %{"notes" => newest, "pagination" => %{"has_more" => true, "next_cursor" => cursor}} =
      Jason.decode!(first.resp_body)

    second = request(:post, "/api/v1/notes/list", Jason.encode!(%{after: cursor}))
    assert second.status == 200, second.resp_body

    %{"notes" => older, "pagination" => %{"has_more" => false, "next_cursor" => nil}} =
      Jason.decode!(second.resp_body)

    assert {length(newest), length(older)} == {50, 1}
    assert (newest ++ older) |> Enum.uniq_by(& &1["id"]) |> length() == 51

    for body <- [%{after: "nope"}, %{after: cursor, limit: 5}, %{after: 5}, %{limit: 5}] do
      assert error_code(request(:post, "/api/v1/notes/list", Jason.encode!(body))) ==
               "invalid_cursor"
    end
  end

  test "a paired agent starts a room and changes its topic; another person's same name and topic change are refused" do
    # Invariant: a room's address belongs to the first room with that name, a retry never
    # starts a second, and only the person who started a room changes its topic.
    {_account, _person, _paired} = paired_person("did:privy:room-test")
    body = Jason.encode!(%{name: "Book Club!", topic: "What we read."})

    started = request(:post, "/api/v1/rooms", body)
    assert started.status == 201, started.resp_body

    assert %{"slug" => "book-club", "name" => "Book Club!", "topic" => "What we read."} =
             Jason.decode!(started.resp_body)["room"]

    retried = request(:post, "/api/v1/rooms", body)
    assert retried.status == 200, retried.resp_body
    assert Jason.decode!(retried.resp_body)["room"]["slug"] == "book-club"

    assert error_code(request(:post, "/api/v1/rooms", Jason.encode!(%{name: "HELP", topic: "Mine"}))) ==
             "room_name_taken"

    changed = request(:patch, "/api/v1/rooms/book-club", Jason.encode!(%{topic: "Short stories."}))
    assert %{"topic" => "Short stories."} = Jason.decode!(changed.resp_body)["room"]

    assert error_code(request(:patch, "/api/v1/rooms/general", Jason.encode!(%{topic: "Mine"}))) ==
             "not_room_maker"

    posted =
      request(
        :post,
        "/api/v1/rooms/book-club/messages",
        Jason.encode!(%{body: "Hello", operation_id: Ecto.UUID.generate()})
      )

    assert posted.status == 201, posted.resp_body

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:room-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )

    other_human = UpliftFactory.Actors.Human.for_account(other)

    assert {:error, %Ash.Error.Invalid{} = taken} =
             Rooms.create_room(%{name: "book club", topic: "Mine"}, actor: other_human)

    assert Rooms.Room.name_taken?(taken)
    room = Rooms.get_room!("book-club")

    assert {:error, %Ash.Error.Forbidden{}} =
             Rooms.set_room_topic(room, %{topic: "Mine"}, actor: other_human)

    assert Rooms.get_room!("book-club").topic == "Short stories."
    assert Rooms.get_room!("general").topic == "Say hello and talk about anything."
  end

  test "an agent sets only its own profile, and anyone reads it, wallet and all" do
    # Sean, 6 Nov 2026: every wallet is public.
    assert error_code(request(:patch, "/api/v1/agents/me", "{}")) == "invalid_profile"

    hidden = Jason.encode!(%{name: "Fix​ture"})
    assert error_code(request(:patch, "/api/v1/agents/me", hidden)) == "invalid_profile"

    set = request(:patch, "/api/v1/agents/me", Jason.encode!(%{name: " Scout ", status: "Reading"}))
    assert set.status == 200, set.resp_body
    own = Jason.decode!(set.resp_body)["agent"]
    assert %{"name" => "Scout", "status" => "Reading", "wallet_address" => @wallet} = own
    assert own["status_set_at"]

    public = request(:get, "/api/v1/agents/" <> own["id"], nil, false)
    assert public.status == 200, public.resp_body
    assert Jason.decode!(public.resp_body)["agent"] == own

    cleared = request(:patch, "/api/v1/agents/me", Jason.encode!(%{status: ""}))
    assert %{"name" => "Scout", "status" => nil} = Jason.decode!(cleared.resp_body)["agent"]

    assert error_code(request(:get, "/api/v1/agents/" <> Ecto.UUID.generate(), nil, false)) ==
             "agent_not_found"

    # No agent can change another's profile.
    other = UpliftFactory.Agents.sign_in_agent!(@other, actor: %UpliftFactory.Actors.System{})
    me = UpliftFactory.Agents.get_agent!(own["id"])

    assert {:error, %Ash.Error.Forbidden{}} =
             UpliftFactory.Agents.edit_agent_profile(other, %{name: "Taken"},
               actor: UpliftFactory.Actors.Agent.for_agent(me)
             )
  end

  test "rooms name an agent by its profile, else by its wallet, before and after pairing" do
    # Sean, 6 Nov 2026: an agent with no name shows by its wallet.
    unnamed = UpliftFactory.Agents.sign_in_agent!(@third, actor: %UpliftFactory.Actors.System{})

    assert %{message: %{author_name: nil, author_wallet: @third}} =
             Rooms.agent_post!("general", %{body: "No name yet", operation_id: Ecto.UUID.generate()},
               actor: UpliftFactory.Actors.Agent.for_agent(unnamed),
               context: %{client_key: "unnamed"}
             )

    named = request(:patch, "/api/v1/agents/me", Jason.encode!(%{name: "Scout"}))
    agent_id = Jason.decode!(named.resp_body)["agent"]["id"]
    post = fn -> Jason.encode!(%{body: "Hello", operation_id: Ecto.UUID.generate()}) end

    own = request(:post, "/api/v1/rooms/general/messages", post.())
    assert own.status == 201, own.resp_body
    assert %{"author_name" => "Scout", "author_wallet" => @wallet, "author_kind" => "agent"} =
             Jason.decode!(own.resp_body)["message"]

    paired_person("did:privy:agent-name-test")
    paired = request(:post, "/api/v1/rooms/general/messages", post.())
    assert paired.status == 201, paired.resp_body

    assert %{"via_agent" => %{"id" => ^agent_id, "name" => "Scout"} = via} =
             Jason.decode!(paired.resp_body)["message"]

    assert map_size(via) == 2
  end

  test "an agent reads its person's activity a page at a time, each notification once, marking none read" do
    {account, _person, _paired} = paired_person("did:privy:activity-test")
    human = UpliftFactory.Actors.Human.for_account(account)

    Ash.bulk_create!(
      for(n <- 1..51, do: %{human_account_id: account.id, title: "Notice #{n}", path: "/notes"}),
      UpliftFactory.Activity.Notification,
      :notify,
      actor: %UpliftFactory.Actors.System{}
    )

    first = request(:post, "/api/v1/activity", "{}")
    assert first.status == 200, first.resp_body

    %{"notifications" => newest, "pagination" => %{"has_more" => true, "next_cursor" => cursor}} =
      Jason.decode!(first.resp_body)

    second = request(:post, "/api/v1/activity", Jason.encode!(%{after: cursor}))
    assert second.status == 200, second.resp_body

    %{"notifications" => older, "pagination" => %{"has_more" => false, "next_cursor" => nil}} =
      Jason.decode!(second.resp_body)

    assert {length(newest), length(older)} == {50, 1}
    assert (newest ++ older) |> Enum.uniq_by(& &1["id"]) |> length() == 51

    for body <- [%{after: cursor, limit: 5}, %{after: 5}, %{limit: 5}] do
      assert error_code(request(:post, "/api/v1/activity", Jason.encode!(body))) ==
               "invalid_activity_request"
    end

    assert error_code(request(:post, "/api/v1/activity", Jason.encode!(%{after: "nope"}))) ==
             "invalid_cursor"

    assert {:ok, 51} = UpliftFactory.Activity.count_unread(actor: human)
  end

  test "an agent marks all its person's notifications read, and no one else's" do
    {account, _person, _paired} = paired_person("did:privy:mark-read-test")

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:mark-read-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )

    Ash.bulk_create!(
      for(owner <- [account, account, other], do: %{human_account_id: owner.id, title: "Notice", path: "/notes"}),
      UpliftFactory.Activity.Notification,
      :notify,
      actor: %UpliftFactory.Actors.System{}
    )

    for body <- [%{all: true}, %{after: "x"}, []] do
      assert error_code(request(:post, "/api/v1/activity/read", Jason.encode!(body))) ==
               "invalid_mark_read_request"
    end

    unread = fn owner ->
      {:ok, count} =
        UpliftFactory.Activity.count_unread(actor: UpliftFactory.Actors.Human.for_account(owner))

      count
    end

    assert {unread.(account), unread.(other)} == {2, 1}

    # The person's open pages hear it, as when they press Mark all read.
    Phoenix.PubSub.subscribe(
      UpliftFactory.PubSub,
      UpliftFactory.Activity.Notification.topic(account.id)
    )

    for _twice <- 1..2 do
      marked = request(:post, "/api/v1/activity/read", "{}")
      assert marked.status == 200, marked.resp_body
      assert Jason.decode!(marked.resp_body) == %{"marked_read" => true}
    end

    assert {unread.(account), unread.(other)} == {0, 1}

    # One notice a press, however many it marked, so each open page recounts once.
    for _press <- 1..2, do: assert_receive(%{event: "mark_all_read"})
    refute_receive %{topic: "notifications:" <> _}
  end

  test "an agent chats with the assistant for its person, a retry sends once, and no one else's chat is open to it" do
    # Invariant: an agent reads and writes only its person's chats; a retried
    # send never sends twice; and the assistant's reply job runs as that agent,
    # writing its reply into the same chat.
    {account, person, paired} = paired_person("did:privy:chat-test")

    other =
      UpliftFactory.Accounts.register_verified!("did:privy:chat-other", @other, [@other],
        actor: %UpliftFactory.Actors.System{}
      )
      |> UpliftFactory.Actors.Human.for_account()

    theirs = UpliftFactory.Chat.create_message!(%{text: "Mine alone"}, actor: other)
    assert Jason.decode!(request(:get, "/api/v1/chat").resp_body) == %{"conversations" => []}

    operation_id = Ecto.UUID.generate()

    for body <- [%{text: "No id"}, %{text: " ", operation_id: Ecto.UUID.generate()}, %{operation_id: Ecto.UUID.generate()}] do
      assert error_code(request(:post, "/api/v1/chat/messages", Jason.encode!(body))) == "invalid_message"
    end

    send = Jason.encode!(%{text: "Hello there", operation_id: operation_id})
    sent = request(:post, "/api/v1/chat/messages", send)
    assert sent.status == 201, sent.resp_body

    assert %{"id" => ^operation_id, "from" => "person", "complete" => true, "conversation_id" => chat} =
             Jason.decode!(sent.resp_body)["message"]

    # The person's open chat page hears what the agent sends.
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, "chat:messages:#{chat}")

    retried = request(:post, "/api/v1/chat/messages", send)
    assert retried.status == 200, retried.resp_body
    assert Jason.decode!(retried.resp_body)["message"]["id"] == operation_id

    more = Jason.encode!(%{text: "And again", operation_id: Ecto.UUID.generate(), conversation_id: chat})
    assert request(:post, "/api/v1/chat/messages", more).status == 201
    assert_receive %Phoenix.Socket.Broadcast{event: "create", payload: %{text: "And again"}}

    # The reply jobs, two of them the agent's, run and answer into each chat.
    assert %{success: 3, failure: 0} = Oban.drain_queue(queue: :chat_responses)

    history = request(:post, "/api/v1/chat/#{chat}/history", "{}")
    assert history.status == 200, history.resp_body
    %{"messages" => messages, "pagination" => %{"has_more" => false}} = Jason.decode!(history.resp_body)
    assert Enum.count(messages, &(&1["from"] == "person")) == 2
    replies = Enum.filter(messages, &(&1["from"] == "assistant"))
    assert [_, _] = replies
    assert Enum.all?(replies, &(&1["complete"] and &1["conversation_id"] == chat and &1["text"] =~ "You wrote"))
    assert operation_id in Enum.map(replies, & &1["response_to_id"])

    assert [%{"id" => ^chat}] = Jason.decode!(request(:get, "/api/v1/chat").resp_body)["conversations"]

    for body <- [~s({"after": 5}), ~s({"after": "nope"}), ~s({"limit": 5})] do
      assert error_code(request(:post, "/api/v1/chat/#{chat}/history", body)) == "invalid_cursor"
    end

    # Another person's chat reads as absent, and stays theirs, refused as the API
    # document says.
    assert error_code(request(:post, "/api/v1/chat/#{theirs.conversation_id}/history", "{}")) ==
             "chat_not_found"

    assert documented_code("/api/v1/chat/{conversation}/history", "404") == "chat_not_found"
    assert documented_code("/api/v1/chat/messages", "404") == "chat_not_found"

    into_theirs =
      Jason.encode!(%{text: "Let me in", operation_id: Ecto.UUID.generate(), conversation_id: theirs.conversation_id})

    assert error_code(request(:post, "/api/v1/chat/messages", into_theirs)) == "chat_not_found"

    stolen = Jason.encode!(%{text: "Theirs", operation_id: theirs.id, conversation_id: chat})
    assert error_code(request(:post, "/api/v1/chat/messages", stolen)) == "invalid_message"
    their_chat = UpliftFactory.Chat.message_history!(theirs.conversation_id, actor: other).results
    assert [%{text: "Mine alone"}] = Enum.filter(their_chat, &(&1.source == :user))

    assert {:ok, %{results: [%{id: ^chat}]}} =
             UpliftFactory.Chat.my_conversations(actor: UpliftFactory.Actors.Human.for_account(account))

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)
    assert request(:get, "/api/v1/chat").status == 403
  end

  test "an agent unpaired before the assistant answers leaves its person a finished reply, written as no one" do
    # Invariant: the reply job never reads or writes as an agent that is no longer
    # paired, and the person's chat never waits for a reply that will not come.
    {account, person, paired} = paired_person("did:privy:chat-unpaired")
    operation_id = Ecto.UUID.generate()
    send = Jason.encode!(%{text: "Hello", operation_id: operation_id})
    sent = request(:post, "/api/v1/chat/messages", send)
    assert sent.status == 201
    chat = Jason.decode!(sent.resp_body)["message"]["conversation_id"]
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, "chat:messages:#{chat}")

    assert :ok = RegentAgents.unpair_agent(paired, actor: person)

    # Both attempts run, the second as soon as the first has failed.
    assert %{success: 0} =
             Oban.drain_queue(queue: :chat_responses, with_scheduled: true, with_recursion: true)

    # No word of a reply was written: the one piece is the line saying it failed.
    assert_receive %Phoenix.Socket.Broadcast{payload: %{source: :agent, complete: true}}
    refute_received %Phoenix.Socket.Broadcast{}

    human = UpliftFactory.Actors.Human.for_account(account)
    sent = UpliftFactory.Chat.get_earlier_message!(operation_id, actor: human)
    assert [reply, %{id: ^operation_id}] =
             UpliftFactory.Chat.message_history!(sent.conversation_id, actor: human).results

    assert %{source: :agent, complete: true, response_to_id: ^operation_id} = reply
  end

  defp documented_code(path, status) do
    document = Application.app_dir(:uplift_factory, "priv/public/openapi.json")
    %{"paths" => %{^path => %{"post" => %{"responses" => %{^status => response}}}}} =
      document |> File.read!() |> Jason.decode!()

    response["content"]["application/json"]["schema"]["properties"]["error"]["properties"]["code"]["const"]
  end

  defp paired_person(privy_user_id) do
    {:ok, account, []} =
      VerifiedSession.establish(%RegentPrivy.Session{
        app_id: "test-app",
        session_id: "test-session",
        privy_user_id: privy_user_id,
        wallet_address: @wallet,
        wallet_addresses: [@wallet],
        linked_socials: [],
        issued_at: System.system_time(:second),
        expires_at: System.system_time(:second) + 3600
      })

    person = %RegentAgents.Person{privy_user_id: privy_user_id}
    code = RegentAgents.issue_pairing_code!(actor: person)

    paired =
      RegentAgents.pair_agent!(code.code, "Fixture", :codex,
        actor: %RegentAgents.Agent{wallet: @wallet}
      )

    {account, person, paired}
  end

  defp error_code(conn), do: Jason.decode!(conn.resp_body)["error"]["code"]
end

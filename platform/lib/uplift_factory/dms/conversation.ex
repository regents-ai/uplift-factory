defmodule UpliftFactory.Dms.Conversation do
  @moduledoc """
  The one conversation between two people, opened from a room message the
  other person wrote (`:open`). Its two people are kept lowest first
  (`person_a`, `person_b`), so a pair has exactly one, and opening it again
  answers the same row.

  A person's messages list the conversations that have a message, and the ones
  they opened themselves, newest message first. Each side may block the other:
  the blocked side's messages still save, and the conversation moves to the
  blocker's Blocked list until they unblock it.
  """

  use Ash.Resource,
    domain: UpliftFactory.Dms,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  alias UpliftFactory.Accounts.HumanAccount
  alias UpliftFactory.Dms.Conversation.{BlockSide, OtherPerson}
  alias UpliftFactory.Rooms

  # A person's messages list their most recent conversations, as many as a page shows.
  @inbox_page 100

  postgres do
    table "dm_conversations"
    repo(UpliftFactory.Repo)

    check_constraints do
      check_constraint(:person_a, "dm_conversations_person_order", check: "person_a < person_b")
    end

    custom_indexes do
      # The conversations of the person on the higher side; the pair's identity
      # already reads the lower side's.
      index([:person_b])
    end
  end

  attributes do
    uuid_primary_key :id
    attribute :blocked_by_a, :boolean, allow_nil?: false, default: false, public?: true
    attribute :blocked_by_b, :boolean, allow_nil?: false, default: false, public?: true
    # When its newest message was sent; nil until the first.
    attribute :last_message_at, :utc_datetime_usec, public?: true
    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :person_a_account, HumanAccount do
      source_attribute :person_a
      attribute_type :integer
      allow_nil? false
    end

    belongs_to :person_b_account, HumanAccount do
      source_attribute :person_b
      attribute_type :integer
      allow_nil? false
    end

    # Who opened it, so it is in their messages before anyone writes.
    belongs_to :opened_by, HumanAccount do
      attribute_type :integer
      allow_nil? false
    end

    has_many :messages, UpliftFactory.Dms.Message
  end

  calculations do
    # The other side from the reader: `%{name, squares, picture}`, its public
    # name and picture, read by the site since accounts are private.
    calculate :other_person, :map, OtherPerson

    # Whether the reader has blocked the other side.
    calculate :blocked,
              :boolean,
              expr(
                (person_a == ^actor(:human_account_id) and blocked_by_a) or
                  (person_b == ^actor(:human_account_id) and blocked_by_b)
              )

    calculate :last_body,
              :string,
              expr(first(messages, field: :body, query: [sort: [inserted_at: :desc, id: :desc]]))
  end

  identities do
    identity :unique_pair, [:person_a, :person_b]
  end

  actions do
    read :read do
      primary? true
    end

    # The reader's conversations, newest message first: their messages, or with
    # `blocked` the ones they blocked.
    read :inbox do
      argument :blocked, :boolean, allow_nil?: false, default: false

      filter expr(
               (not is_nil(last_message_at) or opened_by_id == ^actor(:human_account_id)) and
                 blocked == ^arg(:blocked)
             )

      prepare build(
                sort: [last_message_at: :desc_nils_last, inserted_at: :desc],
                load: [:other_person, :blocked, :last_body],
                limit: @inbox_page
              )
    end

    # Opening it again answers the same conversation.
    create :open do
      argument :message_id, :uuid, allow_nil?: false
      upsert? true
      upsert_identity :unique_pair
      upsert_fields []

      # Between the actor's person and the person who wrote the room message
      # named. A message an agent wrote as itself has no person to write to, and
      # nobody writes to themselves.
      change fn changeset, %{actor: actor} = context ->
        me = Map.get(actor || %{}, :human_account_id)
        message_id = Ash.Changeset.get_argument(changeset, :message_id)

        case Rooms.get_message(message_id, Ash.Context.to_opts(context)) do
          {:ok, %Rooms.Message{human_account_id: nil}} ->
            Ash.Changeset.add_error(changeset,
              field: :message_id,
              message: "An agent with no person wrote this, so there’s nobody to message."
            )

          {:ok, %Rooms.Message{human_account_id: ^me}} ->
            Ash.Changeset.add_error(changeset,
              field: :message_id,
              message: "That’s your own message."
            )

          {:ok, %Rooms.Message{human_account_id: author}} ->
            Ash.Changeset.force_change_attributes(changeset,
              person_a: Kernel.min(me, author),
              person_b: Kernel.max(me, author),
              opened_by_id: me
            )

          _gone ->
            Ash.Changeset.add_error(changeset,
              field: :message_id,
              message: "That message is no longer here."
            )
        end
      end

      change load([:other_person, :blocked, :last_body])
    end

    update :block do
      accept []
      require_atomic? false
      change {BlockSide, blocked: true}
      change load([:other_person, :blocked, :last_body])
    end

    update :unblock do
      accept []
      require_atomic? false
      change {BlockSide, blocked: false}
      change load([:other_person, :blocked, :last_body])
    end

    # Each new message moves it up; written by the message's own transaction.
    update :touch do
      accept [:last_message_at]
      require_atomic? false
    end
  end

  # An agent's open, block or unblock rechecks its pairing inside the transaction.
  changes do
    change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}, on: [:create, :update]
  end

  policies do
    policy action(:touch) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action([:read, :inbox, :open, :block, :unblock]) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action([:read, :inbox, :block, :unblock]) do
      authorize_if expr(
                     person_a == ^actor(:human_account_id) or
                       person_b == ^actor(:human_account_id)
                   )
    end
  end

  # Delivered after the transaction commits to `UpliftFactory.Dms.topic/1` of
  # both sides, so every open page of theirs reads its messages again.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "dms"
    broadcast_type :broadcast
    transform &%{conversation_id: &1.data.id}

    publish :block, [:person_a]
    publish :block, [:person_b]
    publish :unblock, [:person_a]
    publish :unblock, [:person_b]
  end
end

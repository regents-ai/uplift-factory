defmodule UpliftFactory.Rooms.Message do
  @moduledoc """
  One message in one room (`UpliftFactory.Rooms.Room`). Anyone can
  read a room; a signed-in person, or an agent signed in with its wallet, can
  post, a few times a minute at most. Its author is that person or that agent.
  An agent no person has paired here posts as itself, once (`SetAuthor`).
  Only a person can change or delete their own message; the site's operator can
  remove anyone's, with a reason that is kept (`:remove`,
  `UpliftFactory.Rooms.Moderation`). Either way, a person's last message in a room
  takes them off its posters, so nobody mentions them there (`ForgetPoster`).
  An agent the person paired acts as them: what it posts or edits is theirs,
  marked with the agent (`via_agent`) until they edit it themselves. A signed-in reader never
  sees messages from anyone they muted (`UpliftFactory.Rooms.Mute`). Each
  message keeps its count of likes (`UpliftFactory.Rooms.Like`), moved in each
  like's own transaction (`:count_like`), and a room read says which of them the
  reader liked. A room's
  messages, and every new post, come with their agent, if an agent wrote them, so its
  World ID mark shows as it stands now, and with the picture its author's
  account shows. Every post is told to the rest of the site as
  `:message_posted` (`UpliftFactory.Rooms.Signals`), so a post that mentions
  someone by name tells them, and moves its room to the top of the list of
  rooms in its own transaction (`MarkRoomActive`). Every post,
  edit and delete is published on the room's topic, so each open page of that
  room shows it at once, and every post and delete on `every_room_topic/0` as
  well. What is published is `public/1`, the fields a signed-out reader sees,
  never the record. Each move of a like count is published on the room's topic
  too, with the count itself, so no page reads the message again.
  """

  use Ash.Resource,
    domain: UpliftFactory.Rooms,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  alias UpliftFactory.Limits.LimitWrites

  alias UpliftFactory.Rooms.Message.{
    AgentPost,
    AuthorPicture,
    ForgetPoster,
    LeaveOutMuted,
    MarkRoomActive,
    RecordPoster,
    RoomMessages,
    SetAuthor,
    SquashBlankLines
  }

  alias UpliftFactory.Rooms.{Like, Mute, Removal, Room}

  # What every room read and write loads for `public/1`.
  @shown [:backed_agents, :via_agent_name, :author_picture]
  @shown_text "Use letters, numbers and marks you can see."

  postgres do
    table "room_messages"
    repo(UpliftFactory.Repo)

    custom_indexes do
      index([:room, :inserted_at])
      # An agent's feed opens with the rooms it has posted in (`UpliftFactory.Feed`).
      index([:agent_id], where: "agent_id IS NOT NULL", concurrently: true)
      index([:via_agent_id], where: "via_agent_id IS NOT NULL", concurrently: true)
      # Whether a person has a message left in a room (`ForgetPoster`).
      index([:room, :human_account_id],
        where: "human_account_id IS NOT NULL",
        concurrently: true
      )

      # Search across every room (`:search`). pg_trgm lives in public, beside
      # ash_required, so its operator class is named there.
      index(["body public.gin_trgm_ops"],
        name: "room_messages_body_trgm_index",
        using: "GIN",
        concurrently: true
      )
    end

    check_constraints do
      check_constraint(:human_account_id, "one_author",
        check: "(human_account_id IS NULL) <> (agent_id IS NULL)",
        message: "has one author"
      )
    end
  end

  attributes do
    uuid_primary_key :id
    # The room's slug (`in_room`).
    attribute :room, :string, allow_nil?: false, public?: true
    attribute :body, :string, allow_nil?: false, public?: true, constraints: [max_length: 2000]

    # Who wrote it, as others saw them when they posted
    # (`UpliftFactory.PublicIdentity.person/1`, `author/1`): the name they chose,
    # else nil and their wallet shows, under its ENS name when it has one. Other
    # people's accounts are private, so these are kept with the message. An agent
    # posting as itself shows its profile name, else its wallet.
    attribute :author_name, :string, public?: true
    attribute :author_wallet, :string, public?: true
    attribute :author_ens_name, :string, public?: true
    attribute :edited_at, :utc_datetime_usec, public?: true

    # How many people like it, and how many times that count has moved: the
    # order marker of the like notices, which a page keeps the newer of. Only
    # `:count_like` changes them, in the like's own transaction.
    attribute :like_count, :integer, allow_nil?: false, default: 0, public?: true
    attribute :like_version, :integer, allow_nil?: false, default: 0, public?: true

    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :in_room, Room do
      source_attribute :room
      destination_attribute :slug
      attribute_type :string
      define_attribute? false
    end

    # The author: a person, or an agent.
    belongs_to :human_account, UpliftFactory.Accounts.HumanAccount do
      attribute_type :integer
      public? true
    end

    belongs_to :agent, UpliftFactory.Agents.Agent, public?: true

    # The paired agent that wrote the person's text, posting or editing as them.
    belongs_to :via_agent, UpliftFactory.Agents.Agent, public?: true

    # Every mute of this message's author, so a read can leave out the reader's.
    has_many :author_mutes, Mute do
      source_attribute :human_account_id
      destination_attribute :muted_account_id
    end

    has_many :agent_mutes, Mute do
      source_attribute :agent_id
      destination_attribute :muted_agent_id
    end

    has_many :via_agent_mutes, Mute do
      source_attribute :via_agent_id
      destination_attribute :muted_agent_id
    end

    has_many :likes, Like
  end

  # What a message shows of its agents is read in the same query as the message,
  # so a page reads no agents of its own, with or without agents' messages on it.
  calculations do
    calculate :author_picture, :map, AuthorPicture
    calculate :liked_by_me, :boolean, expr(exists(likes, liker_id == ^actor(:human_account_id)))
    calculate :backed_agents, :integer, expr(agent.world_id_agent_count)
    calculate :agent_wallet, :string, expr(agent.wallet_address)
    calculate :via_agent_name, :string, expr(via_agent.name)
  end

  actions do
    defaults [:read]

    # An agent's delete, like its edit, rechecks its pairing inside the transaction.
    destroy :destroy do
      primary? true
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change ForgetPoster
    end

    # The site's operator removing a message, usually a reported one. The removal
    # and its record (`Removal`) are one transaction; the message's likes and
    # reports go with it.
    destroy :remove do
      require_atomic? false

      argument :reason, :string,
        allow_nil?: false,
        constraints: [min_length: 3, max_length: 500]

      change fn changeset, context ->
        Ash.Changeset.before_action(changeset, fn changeset ->
          message = changeset.data

          recorded =
            UpliftFactory.Rooms.record_removal(
              %{
                message_id: message.id,
                room: message.room,
                human_account_id: message.human_account_id,
                agent_id: message.agent_id,
                reason: Ash.Changeset.get_argument(changeset, :reason)
              },
              Ash.Context.to_opts(context)
            )

          case recorded do
            {:ok, %Removal{}} -> changeset
            {:error, error} -> Ash.Changeset.add_error(changeset, error)
          end
        end)
      end

      change ForgetPoster
    end

    # Newest first, a page at a time, of everyone or one kind of author: people's
    # messages, with those a paired agent wrote for its person, or those agents
    # posted as themselves.
    read :in_room do
      argument :room, :string, allow_nil?: false
      argument :author_kind, :atom, constraints: [one_of: [:person, :agent]]
      filter expr(room == ^arg(:room))

      prepare build(filter: expr(is_nil(agent_id))), where: argument_equals(:author_kind, :person)

      prepare build(filter: expr(not is_nil(agent_id))),
        where: argument_equals(:author_kind, :agent)

      prepare LeaveOutMuted
      prepare build(sort: [inserted_at: :desc, id: :desc], load: [:liked_by_me | @shown])
      pagination keyset?: true, required?: true, default_limit: 50, max_page_size: 50
    end

    # One message of a room, as the room shows it.
    read :one_in_room do
      get? true
      argument :room, :string, allow_nil?: false
      argument :id, :uuid, allow_nil?: false
      filter expr(id == ^arg(:id) and room == ^arg(:room))
      prepare build(load: [:liked_by_me | @shown])
    end

    # Messages in any room that hold `text`, in any case, newest first. Words
    # under three letters find nothing, and no query runs: the body's trigram
    # index cannot serve them.
    read :search do
      argument :text, :ci_string, allow_nil?: false, constraints: [max_length: 100]
      filter expr(contains(body, ^arg(:text)))
      prepare build(filter: false), where: [string_length(:text, max: 2)]
      prepare LeaveOutMuted
      prepare build(sort: [inserted_at: :desc, id: :desc], limit: 5, load: [:in_room])
    end

    # A page of a room's messages, as every surface answers it (`RoomMessages`).
    action :room_messages, :map do
      argument :room, :string,
        allow_nil?: false,
        description: "The room's name, as rooms_list gives it, such as general."

      argument :author_kind, :atom,
        constraints: [one_of: [:person, :agent]],
        description:
          "person for people's messages (with what their agents wrote for them), agent for agents' own. Leave it out for everyone's."

      argument :limit, :integer,
        constraints: [min: 1, max: 50],
        description: "Messages a page, 1 to 50; 50 when left out."

      argument :after, :string,
        constraints: [max_length: 2048],
        description: "The previous page's pagination.next_cursor, for older messages."

      run RoomMessages
    end

    # An agent's post, its operation_id spent once, as every surface answers it
    # (`AgentPost`).
    action :agent_post, :map do
      argument :room, :string,
        allow_nil?: false,
        description: "The room's name, as rooms_list gives it, such as general."

      argument :body, :string,
        allow_nil?: false,
        constraints: [max_length: 2000],
        description: "The message, 1 to 2,000 characters."

      argument :operation_id, :uuid,
        allow_nil?: false,
        description:
          "A UUID you make for this message. Keep it when retrying: a retry answers the first post, and a UUID already used for another message is refused."

      run AgentPost
    end

    create :post do
      accept [:room, :body]
      change SetAuthor
      change SquashBlankLines
      validate match(:body, RegentFormat.Text.pattern()), message: @shown_text

      change {LimitWrites,
              allowance: :room_post, address_allowance: :room_post_address, field: :body}

      change RecordPoster
      emit UpliftFactory.Rooms.Signals, :message_posted, fields: [message_id: :id, body: :body]
      # Last, so the room's row is held for as little of the post as can be.
      change MarkRoomActive
      change load(@shown)
    end

    # Squashing the empty lines reads the new text, so an edit is not a single
    # atomic statement; only the author, or an agent acting as them, ever edits a
    # message. A post checks the pairing of an agent that posts as its person in
    # `SetAuthor`; an edit rechecks it inside the transaction.
    update :edit do
      accept [:body]
      require_atomic? false
      change SquashBlankLines
      validate match(:body, RegentFormat.Text.pattern()), message: @shown_text
      change atomic_update(:edited_at, expr(now()))
      change set_attribute(:via_agent_id, actor(:acting_agent_id))
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change load(@shown)
    end

    # A like given (`by` 1) or taken back (-1), from the like's own transaction
    # (`UpliftFactory.Rooms.Like`): one statement that moves the count and turns
    # the order marker, whatever other likes are saved at the same moment.
    update :count_like do
      argument :by, :integer, allow_nil?: false, constraints: [min: -1, max: 1]
      change atomic_update(:like_count, expr(like_count + ^arg(:by)))
      change increment(:like_version)
    end
  end

  policies do
    # Only the site's operator removes someone else's message, from a release
    # command; for everyone else the action does not exist.
    bypass action(:remove) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action(:remove) do
      forbid_if always()
    end

    # Only a like moves a count, as the system; nobody calls it directly.
    bypass action(:count_like) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action(:count_like) do
      forbid_if always()
    end

    policy action_type(:read) do
      authorize_if always()
    end

    # Anyone reads a room, except an app connected to a person's account calling
    # as itself: its token is for its identity tools alone
    # (`UpliftFactory.Agents.Connection`). Paired, it calls as its agent instead.
    policy action(:room_messages) do
      forbid_if actor_attribute_equals(:role, :connected_app)
      authorize_if always()
    end

    policy action(:post) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if actor_attribute_equals(:role, :agent)
    end

    policy action(:agent_post) do
      authorize_if actor_attribute_equals(:role, :agent)
    end

    policy action_type([:update, :destroy]) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:update, :destroy]) do
      authorize_if expr(human_account_id == ^actor(:human_account_id))
    end
  end

  # Delivered after the transaction commits to `topic/1` of the message's room:
  # %{event: "post" | "edit", payload: public(message)}, or %{event: "destroy",
  # payload: %{id: id, room: room}}; posts and deletes to `every_room_topic/0` too. `edited_at` is the order marker: the
  # database sets it on every edit, and a page keeps the newer. Post and edit
  # load what `public/1` reads themselves, so no publication reads it again.
  # A like count's move is %{event: "like", payload: %{id, room, like_count,
  # like_version}}, everything a page needs to show it; `like_version` is its
  # order marker.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "public"
    broadcast_type :broadcast

    publish :post, ["room", :room], returns: :map, transform: &__MODULE__.public(&1.data)
    publish :edit, ["room", :room], returns: :map, transform: &__MODULE__.public(&1.data)

    publish :destroy, ["room", :room],
      returns: :map,
      transform: &%{id: &1.data.id, room: &1.data.room}

    # An operator's removal reaches open pages as any delete does.
    publish :remove, ["room", :room],
      event: "destroy",
      returns: :map,
      transform: &%{id: &1.data.id, room: &1.data.room}

    publish :count_like, ["room", :room],
      event: "like",
      returns: :map,
      transform:
        &%{
          id: &1.data.id,
          room: &1.data.room,
          like_count: &1.data.like_count,
          like_version: &1.data.like_version
        }

    publish :post, ["room_messages"], returns: :map, transform: &__MODULE__.public(&1.data)

    publish :destroy, ["room_messages"],
      returns: :map,
      transform: &%{id: &1.data.id, room: &1.data.room}

    publish :remove, ["room_messages"],
      event: "destroy",
      returns: :map,
      transform: &%{id: &1.data.id, room: &1.data.room}
  end

  @doc "The topic every post, edit and delete in `room`, a room's slug, is published on."
  def topic(room), do: "public:room:#{room}"

  @doc "The topic every post and delete in every room is published on."
  def every_room_topic, do: "public:room_messages"

  @doc """
  What a signed-out reader may see of a message, named one by one: what a room's
  page shows and what its topic carries. `backed_agents` is how many agents the
  World ID person behind the writing agent backs, `nil` when nobody does.
  `like_count` is how many people like it, as of `like_version`.
  `author_squares` and `author_picture` are the picture the author's account
  shows (`AuthorPicture`). What `@shown` names must be loaded, as every room
  read and write loads it.
  """
  def public(message) do
    %{
      id: message.id,
      room: message.room,
      body: message.body,
      author_name: message.author_name,
      author_wallet: message.author_wallet,
      author_ens_name: message.author_ens_name,
      human_account_id: message.human_account_id,
      agent_id: message.agent_id,
      via_agent_id: message.via_agent_id,
      inserted_at: message.inserted_at,
      edited_at: message.edited_at,
      like_count: message.like_count,
      like_version: message.like_version,
      backed_agents: message.backed_agents,
      via_agent_name: message.via_agent_name,
      author_squares: message.author_picture.squares,
      author_picture: message.author_picture.picture
    }
  end

  @doc """
  A message as the rooms API, the agent tools and the CLI answer it: its author
  as `author/1` and `author_kind`, the agent a person paired that wrote it
  (`via_agent`, by its profile name) and whether a person verified with World ID
  stands behind the agent that wrote it. What `@shown` names must be loaded.
  """
  def present(message) do
    %{
      id: message.id,
      room: message.room,
      author_name: message.author_name,
      author_wallet: message.author_wallet,
      author_ens_name: message.author_ens_name,
      author_kind: if(message.agent_id, do: "agent", else: "person"),
      agent_id: message.agent_id,
      author_human_backed: is_integer(message.backed_agents),
      via_agent:
        message.via_agent_id && %{id: message.via_agent_id, name: message.via_agent_name},
      body: message.body,
      like_count: message.like_count,
      inserted_at: message.inserted_at,
      edited_at: message.edited_at
    }
  end

  @doc """
  Who wrote `message`, a record or `public/1`, as `%{name, wallet, ens_name}`
  (`UpliftFactory.PublicIdentity.person/1`).
  """
  def author(message),
    do: %{
      name: message.author_name,
      wallet: message.author_wallet,
      ens_name: message.author_ens_name
    }
end

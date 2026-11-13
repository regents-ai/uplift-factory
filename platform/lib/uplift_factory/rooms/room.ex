defmodule UpliftFactory.Rooms.Room do
  @moduledoc """
  A room anyone can read. The site's own rooms, General and Help, are rows the
  migration that made this table wrote, and nobody started them. A signed-in
  person, or an agent they paired acting for them, starts another with a name
  and a topic, a few a day at most (`:room` in `UpliftFactory.Limits`). Its slug,
  the name in its address, comes from its name and never changes, so no two
  rooms share an address. Only the person who started a room changes its topic.

  The list of rooms comes 50 a page, the most recently active first: each room
  keeps when it was last active (`last_active_at`), when it was started and
  then at every post, moved in the post's own transaction (`:mark_active`).

  Every new room, every topic change and every post's move of a room is
  published on `topic/0`, so each open room page keeps its list and the topic
  as they stand without a read. What is published is `public/1`, never the
  record.
  """

  use Ash.Resource,
    domain: UpliftFactory.Rooms,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  @shown_text "Use letters, numbers and marks you can see."
  @name_taken "A room with this name is already here."

  postgres do
    table "rooms"
    repo(UpliftFactory.Repo)

    # A second room whose name gives the same slug is refused by the primary
    # key, and the refusal is shown under the name.
    unique_index_names([{[:name], "rooms_pkey", @name_taken}])

    custom_indexes do
      # The list's order, newest first (`:list`).
      index([:last_active_at, :slug], concurrently: true)

      # Search by name (`:search`). pg_trgm lives in public, beside
      # ash_required, so its operator class is named there.
      index(["name public.gin_trgm_ops"],
        name: "rooms_name_trgm_index",
        using: "GIN",
        concurrently: true
      )
    end
  end

  attributes do
    attribute :slug, :string, primary_key?: true, allow_nil?: false, public?: true
    attribute :name, :string, allow_nil?: false, public?: true, constraints: [max_length: 40]
    attribute :topic, :string, allow_nil?: false, public?: true, constraints: [max_length: 200]
    create_timestamp :inserted_at, public?: true

    # When the room was started, then when its latest message was posted
    # (`:mark_active`).
    attribute :last_active_at, :utc_datetime_usec,
      allow_nil?: false,
      default: &DateTime.utc_now/0,
      public?: true
  end

  relationships do
    # Who started the room; nobody for the site's own rooms.
    belongs_to :created_by, UpliftFactory.Accounts.HumanAccount do
      attribute_type :integer
    end
  end

  actions do
    defaults [:read]

    # The most recently active first, a page at a time.
    read :list do
      prepare build(sort: [last_active_at: :desc, slug: :desc])
      pagination keyset?: true, required?: true, default_limit: 50, max_page_size: 50
    end

    # The room the actor's person started with this slug, so a retry answers it.
    read :started_by_actor do
      get? true
      argument :slug, :string, allow_nil?: false
      filter expr(slug == ^arg(:slug) and created_by_id == ^actor(:human_account_id))
    end

    # Rooms whose name holds `text`, in any case. Words under three letters
    # find nothing, and no query runs: the name's trigram index cannot serve them.
    read :search do
      argument :text, :ci_string, allow_nil?: false, constraints: [max_length: 100]
      filter expr(contains(name, ^arg(:text)))
      prepare build(filter: false), where: [string_length(:text, max: 2)]
      prepare build(sort: [inserted_at: :asc], limit: 5)
    end

    create :create do
      primary? true
      accept [:name, :topic]
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      validate match(:name, RegentFormat.Name.pattern()), message: @shown_text
      validate match(:topic, RegentFormat.Name.pattern()), message: @shown_text

      # A name with no letter from A to Z and no digit has no slug, and is refused.
      change fn changeset, _context ->
        case Ash.Changeset.get_attribute(changeset, :name) do
          nil ->
            changeset

          name ->
            case slug(name) do
              "" ->
                Ash.Changeset.add_error(changeset,
                  field: :name,
                  message: "Use at least one letter from A to Z or a number."
                )

              slug ->
                Ash.Changeset.force_change_attribute(changeset, :slug, slug)
            end
        end
      end

      change set_attribute(:created_by_id, actor(:human_account_id))

      change {UpliftFactory.Limits.LimitWrites,
              allowance: :room,
              field: :name,
              message: "You've started as many rooms as you can today. Start another tomorrow."}
    end

    update :set_topic do
      accept [:topic]
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      validate match(:topic, RegentFormat.Name.pattern()), message: @shown_text
    end

    # A post at `at`, from the post's own transaction
    # (`UpliftFactory.Rooms.Message.MarkRoomActive`): one statement that keeps the
    # later of the two times, whichever of two posts at the same moment commits
    # first.
    update :mark_active do
      accept []
      argument :at, :utc_datetime_usec, allow_nil?: false

      change atomic_update(
               :last_active_at,
               expr(if last_active_at > ^arg(:at), do: last_active_at, else: ^arg(:at))
             )
    end
  end

  policies do
    # Only a post moves a room, as the system; nobody calls it directly.
    bypass action(:mark_active) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action(:mark_active) do
      forbid_if always()
    end

    policy action_type(:read) do
      authorize_if always()
    end

    policy action_type([:create, :update]) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action(:set_topic) do
      authorize_if expr(created_by_id == ^actor(:human_account_id))
    end
  end

  # Delivered after the transaction commits to `topic/0`: %{event: "create" |
  # "set_topic" | "active", payload: public(room)}. "active" is a post moving
  # the room to the top of the list, and carries all the list draws of it.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "public"
    broadcast_type :broadcast

    publish :create, ["rooms"], returns: :map, transform: &__MODULE__.public(&1.data)
    publish :set_topic, ["rooms"], returns: :map, transform: &__MODULE__.public(&1.data)

    publish :mark_active, ["rooms"],
      event: "active",
      returns: :map,
      transform: &__MODULE__.public(&1.data)
  end

  @doc "The topic every new room, topic change and post's move of a room is published on."
  def topic, do: "public:rooms"

  @doc "What anyone may see of a room: its address, its name and its topic."
  def public(room), do: %{slug: room.slug, name: room.name, topic: room.topic}

  @doc "Whether a refused start was refused because another room has its address."
  def name_taken?(%Ash.Error.Invalid{errors: errors}),
    do: Enum.any?(errors, &match?(%{field: :name, message: @name_taken}, &1))

  @doc ~S"""
  The slug a room named `name` gets: letters from A to Z and digits, each run of
  anything else one hyphen, at most 40 characters.

      iex> UpliftFactory.Rooms.Room.slug("  Café Pictures!! ")
      "cafe-pictures"
  """
  def slug(name) do
    name
    |> String.normalize(:nfkd)
    |> String.replace(~r/\p{Mn}/u, "")
    |> String.downcase()
    |> String.replace(~r/[^a-z0-9]+/, "-")
    |> String.trim("-")
    |> String.slice(0, 40)
    |> String.trim_trailing("-")
  end
end

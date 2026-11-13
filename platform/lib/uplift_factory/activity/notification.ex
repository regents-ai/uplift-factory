defmodule UpliftFactory.Activity.Notification do
  @moduledoc """
  One thing a signed-in person should know about, such as someone mentioning
  them in a room. It is written in the same transaction as the thing it reports,
  on that thing's signal (`NotifyMentions` on the rooms' `:message_posted`),
  only its person can read it or
  mark it read, and each new one, and each Mark all read, is published once on
  their own topic, so the bell on every page they have open counts it at once.
  """

  use Ash.Resource,
    domain: UpliftFactory.Activity,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  alias UpliftFactory.Activity.Notification.NotifyMentions

  postgres do
    table "notifications"
    repo(UpliftFactory.Repo)

    custom_indexes do
      index([:human_account_id, :inserted_at])
      # The bell counts a person's unread notifications on every page, so this
      # index holds only those.
      index([:human_account_id],
        name: "notifications_unread_index",
        where: "read_at IS NULL",
        concurrently: true
      )
    end
  end

  attributes do
    uuid_primary_key :id
    attribute :title, :string, allow_nil?: false, public?: true, constraints: [max_length: 200]
    attribute :body, :string, public?: true, constraints: [max_length: 200]
    # Where the notification leads on this site, such as "/rooms/general".
    attribute :path, :string, allow_nil?: false, public?: true
    attribute :read_at, :utc_datetime_usec, public?: true
    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :human_account, UpliftFactory.Accounts.HumanAccount do
      allow_nil? false
      attribute_type :integer
    end
  end

  signals_in do
    from UpliftFactory.Rooms.Signals do
      on :message_posted, :notify_mentions
    end
  end

  actions do
    defaults [:read]

    action :notify_mentions do
      argument :signal, UpliftFactory.Rooms.Signals.MessagePosted, allow_nil?: false
      run fn input, _context -> NotifyMentions.notify(input.arguments.signal) end
    end

    # Newest first, a page at a time.
    read :mine do
      prepare build(sort: [inserted_at: :desc, id: :desc])
      pagination keyset?: true, required?: true, default_limit: 50, max_page_size: 50
    end

    read :unread do
      filter expr(is_nil(read_at))
    end

    create :notify do
      accept [:human_account_id, :title, :body, :path]
    end

    # Run over every unread one at once (`UpliftFactory.Activity.mark_all_read/1`),
    # which tells their pages once.
    update :mark_read do
      change atomic_update(:read_at, expr(now()))
    end
  end

  policies do
    # Runs only as the listener of the rooms' signal, as whoever posted, after the
    # post itself was allowed; it writes each notification as the system.
    policy action(:notify_mentions) do
      authorize_if signal_in(UpliftFactory.Rooms.Signals, :message_posted)
    end

    policy action(:notify) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action_type([:read, :update]) do
      authorize_if expr(human_account_id == ^actor(:human_account_id))
    end
  end

  # Delivered after the transaction commits, as %{event: "notify", payload:
  # notification}, to `topic/1` of the notification's person.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "notifications"
    broadcast_type :broadcast
    transform & &1.data

    publish :notify, [:human_account_id]
  end

  @doc "The topic every notification for `human_account_id`, and every Mark all read, is published on."
  def topic(human_account_id), do: "notifications:#{human_account_id}"

  @doc "Tells `human_account_id`'s open pages, once, that all their notifications were read."
  def all_read(human_account_id) do
    topic = topic(human_account_id)

    Phoenix.PubSub.broadcast(UpliftFactory.PubSub, topic, %Phoenix.Socket.Broadcast{
      topic: topic,
      event: "mark_all_read",
      payload: %{}
    })
  end
end

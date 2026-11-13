defmodule UpliftFactory.Chat.Conversation do
  @moduledoc """
  One person's conversation with the chat assistant, as `mix ash_ai.gen.chat`
  generates it, owned by the signed-in account, which an agent it paired may
  also start and read. After the assistant's first reply, a job names the
  conversation from its opening messages.
  """

  use Ash.Resource,
    otp_app: :uplift_factory,
    domain: UpliftFactory.Chat,
    extensions: [AshOban],
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  attributes do
    uuid_v7_primary_key :id

    attribute :title, :string do
      public? true
    end

    timestamps()
  end

  relationships do
    has_many :messages, UpliftFactory.Chat.Message do
      public? true
    end

    belongs_to :human_account, UpliftFactory.Accounts.HumanAccount do
      allow_nil? false
      attribute_type :integer
    end
  end

  actions do
    defaults [:read, :destroy]

    create :create do
      accept [:title]
      change set_attribute(:human_account_id, actor(:human_account_id))
    end

    update :generate_name do
      accept []
      transaction? false
      require_atomic? false
      change UpliftFactory.Chat.Conversation.Changes.GenerateName
    end

    # Newest first, a page at a time.
    read :my_conversations do
      pagination keyset?: true, default_limit: 50, max_page_size: 100
      filter expr(human_account_id == ^actor(:human_account_id))
      prepare build(sort: [inserted_at: :desc])
    end
  end

  postgres do
    table "chat_conversations"
    repo(UpliftFactory.Repo)

    # A page of a person's chats reads only that page's rows; every read of a
    # person's chats uses this index.
    custom_indexes do
      index([:human_account_id, :inserted_at], concurrently: true)
    end
  end

  calculations do
    # Named once the assistant has answered the opening message.
    calculate :needs_title, :boolean do
      calculation expr(is_nil(title) and count(messages) > 1)
    end
  end

  policies do
    bypass AshAi.Checks.ActorIsAshAi do
      authorize_if always()
    end

    policy always() do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:read, :update, :destroy]) do
      authorize_if expr(human_account_id == ^actor(:human_account_id))
    end
  end

  pub_sub do
    module UpliftFactoryWeb.Endpoint
    prefix "chat"

    publish_all :create, ["conversations", :human_account_id] do
      transform & &1.data
    end

    publish_all :update, ["conversations", :human_account_id] do
      transform & &1.data
    end
  end

  oban do
    triggers do
      # Queued by the assistant's reply (`Message.Changes.Respond`), so no
      # schedule searches for conversations to name.
      trigger :name_conversation do
        actor_persister UpliftFactory.Actors.Persister
        action :generate_name
        # A job that gives up logs one safe line (RegentHttp.UnexpectedFailure), not raw text.
        log_errors? false
        log_final_error? false
        queue :conversations
        lock_for_update? false
        scheduler_cron false
        worker_module_name UpliftFactory.Chat.Conversation.Workers.NameConversation
        where expr(needs_title)
      end
    end
  end
end

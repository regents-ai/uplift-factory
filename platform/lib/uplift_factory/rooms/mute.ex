defmodule UpliftFactory.Rooms.Mute do
  @moduledoc """
  One signed-in person muting another person or an agent: the muted author's
  messages, and a muted person's place in "Here now", stay out of every room the
  muter reads. Only the muter, or an agent they paired, can see, add or lift a
  mute. An author is muted from one of their messages, so no
  page ever handles another account's id. Each change is published on the
  muter's own topic, so all their open pages update at once.
  """

  use Ash.Resource,
    domain: UpliftFactory.Rooms,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub]

  alias UpliftFactory.Accounts.HumanAccount
  alias UpliftFactory.Rooms
  alias UpliftFactory.Rooms.Message

  postgres do
    table "room_mutes"
    repo(UpliftFactory.Repo)

    check_constraints do
      check_constraint(:muted_account_id, "one_muted_author",
        check: "(muted_account_id IS NULL) <> (muted_agent_id IS NULL)",
        message: "mutes one author"
      )
    end
  end

  attributes do
    uuid_primary_key :id

    # How others saw the muted author when they were last muted, for the muter's
    # list (`muted/1`).
    attribute :muted_name, :string, public?: true
    attribute :muted_wallet, :string, public?: true
    attribute :muted_ens_name, :string, public?: true
    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :muter_account, HumanAccount do
      allow_nil? false
      attribute_type :integer
    end

    # The muted author: a person, or an agent.
    belongs_to :muted_account, HumanAccount do
      attribute_type :integer
    end

    belongs_to :muted_agent, UpliftFactory.Agents.Agent
  end

  identities do
    # One mute per muter and author; the author column left empty counts as equal.
    identity :one_per_pair, [:muter_account_id, :muted_account_id, :muted_agent_id],
      nils_distinct?: false
  end

  actions do
    defaults [:read, :destroy]

    read :mine do
      prepare build(sort: [inserted_at: :desc])
    end

    # Muting an author already muted keeps the one mute and refreshes their name.
    create :mute do
      argument :message_id, :uuid, allow_nil?: false
      upsert? true
      upsert_identity :one_per_pair
      upsert_fields [:muted_name, :muted_wallet, :muted_ens_name]
      change set_attribute(:muter_account_id, actor(:human_account_id))

      # The author of the message named, a person or an agent, never the muter themselves.
      change fn changeset, context ->
        muter = Ash.Changeset.get_attribute(changeset, :muter_account_id)
        message_id = Ash.Changeset.get_argument(changeset, :message_id)

        case Rooms.get_message(message_id, Ash.Context.to_opts(context)) do
          {:ok, %Message{human_account_id: ^muter}} ->
            Ash.Changeset.add_error(changeset,
              field: :message_id,
              message: "You can't mute yourself."
            )

          {:ok, %Message{} = message} ->
            Ash.Changeset.force_change_attributes(changeset,
              muted_account_id: message.human_account_id,
              muted_agent_id: message.agent_id,
              muted_name: message.author_name,
              muted_wallet: message.author_wallet,
              muted_ens_name: message.author_ens_name
            )

          _gone ->
            Ash.Changeset.add_error(changeset,
              field: :message_id,
              message: "That message is no longer here."
            )
        end
      end
    end
  end

  # An agent's mute or unmute rechecks its pairing inside the transaction.
  changes do
    change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}, on: [:create, :destroy]
  end

  policies do
    policy always() do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:read, :destroy]) do
      authorize_if expr(muter_account_id == ^actor(:human_account_id))
    end
  end

  # Delivered after the transaction commits, as %{event: "mute" | "destroy",
  # payload: mute}, to `topic/1` of the muter.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "mutes"
    broadcast_type :broadcast
    transform & &1.data

    publish :mute, [:muter_account_id]
    publish :destroy, [:muter_account_id]
  end

  @doc "The topic every mute and unmute by `human_account_id` is published on."
  def topic(human_account_id), do: "mutes:#{human_account_id}"

  @doc """
  The muted author, as `%{name, wallet, ens_name}`
  (`UpliftFactory.PublicIdentity.person/1`).
  """
  def muted(mute),
    do: %{name: mute.muted_name, wallet: mute.muted_wallet, ens_name: mute.muted_ens_name}
end

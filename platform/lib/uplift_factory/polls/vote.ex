defmodule UpliftFactory.Polls.Vote do
  @moduledoc """
  A person's one vote in a poll: the choice they made. An agent they paired
  votes as them, and the vote names it (`via_agent`).

  Sending the same choice again answers the vote already there, and a
  different choice is refused (`CastVote`). Votes are never changed or removed.
  Each person reads only their own; the poll counts everyone's as each is saved,
  and its count is what pages hear.
  """

  use Ash.Resource,
    domain: UpliftFactory.Polls,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  alias UpliftFactory.Polls.Vote.CastVote

  postgres do
    table "poll_votes"
    repo(UpliftFactory.Repo)

    references do
      reference(:poll, on_delete: :delete)
    end
  end

  attributes do
    uuid_primary_key :id
    attribute :choice, :string, allow_nil?: false, public?: true, constraints: [max_length: 100]
    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :poll, UpliftFactory.Polls.Poll do
      allow_nil? false
      public? true
    end

    belongs_to :voter, UpliftFactory.Accounts.HumanAccount do
      attribute_type :integer
      allow_nil? false
    end

    # The paired agent that voted for its person; nil when the person did.
    belongs_to :via_agent, UpliftFactory.Agents.Agent, public?: true
  end

  identities do
    identity :unique_vote, [:poll_id, :voter_id]
  end

  actions do
    defaults [:read]

    create :cast do
      accept [:choice]
      argument :poll_id, :uuid, allow_nil?: false

      # The person's own vote settles a repeat: the database hands back the
      # vote it already has.
      upsert? true
      upsert_identity :unique_vote
      upsert_fields []
      upsert_condition expr(false)
      return_skipped_upsert? true

      change CastVote
    end
  end

  # An agent's vote rechecks its pairing inside the transaction.
  changes do
    change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}, on: [:create]
  end

  policies do
    policy action(:cast) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if expr(voter_id == ^actor(:human_account_id))
    end
  end
end

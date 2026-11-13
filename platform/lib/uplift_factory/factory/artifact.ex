defmodule UpliftFactory.Factory.Artifact do
  @moduledoc """
  A file a step left in its project's workspace: what it is (`:report`, the
  tool's `:output`, or another `:file`), its path relative to the workspace, its
  sha256 and its size. The file stays on disk; the database keeps only this.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  postgres do
    table "factory_artifacts"
    repo(UpliftFactory.Repo)

    references do
      reference(:step, index?: true)
    end
  end

  attributes do
    uuid_primary_key :id

    attribute :kind, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: [:report, :output, :file]]

    attribute :path, :string, allow_nil?: false, public?: true
    attribute :sha256, :string, allow_nil?: false, public?: true
    attribute :size_bytes, :integer, allow_nil?: false, public?: true, constraints: [min: 0]
    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :step, UpliftFactory.Factory.Step, allow_nil?: false, public?: true
  end

  actions do
    defaults [:read]

    create :record do
      accept [:step_id, :kind, :path, :sha256, :size_bytes]
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    # Only a step's own run records what it wrote.
    policy action(:record) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

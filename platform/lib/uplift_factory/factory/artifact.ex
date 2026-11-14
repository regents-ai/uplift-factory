defmodule UpliftFactory.Factory.Artifact do
  @moduledoc """
  A file a step left in its project's workspace: what it is (`:report`, the
  tool's `:output`, or another `:file`), its path relative to the workspace, its
  sha256 and its size. The file stays on disk; the database keeps only this.

  A reported Skills job's package for its customer (`:package`,
  `UpliftFactory.Factory.Package`) is one too, on its final test's step: the
  archive's path, sha256 and size, with who the package was built for
  (`customer`, `UpliftFactory.Factory.Customer`) as the project named them
  then. A job has one package.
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
      constraints: [one_of: [:report, :output, :file, :package]]

    attribute :path, :string, allow_nil?: false, public?: true
    attribute :sha256, :string, allow_nil?: false, public?: true
    attribute :size_bytes, :integer, allow_nil?: false, public?: true, constraints: [min: 0]
    # Set on a package alone.
    attribute :customer, UpliftFactory.Factory.Customer, public?: true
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

    # Builds the reported Skills job `job_id`'s package and records it.
    create :package do
      argument :job_id, :uuid, allow_nil?: false
      change UpliftFactory.Factory.Artifact.BuildPackage
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    # Only a step's own run records what it wrote, and only the machine builds a package.
    policy action([:record, :package]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

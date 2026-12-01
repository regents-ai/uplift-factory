defmodule UpliftFactory.Factory.Project do
  @moduledoc """
  One customer's work of one kind: a Skill, an eval, an environment or a model.
  Its name is also the name of its workspace (`UpliftFactory.Factory.Workspace`).
  Its `title` is what the customer calls the work, in plain text, and the only
  part of the project a package carries; `customer` is who it is for
  (`UpliftFactory.Factory.Customer`). Both are given when the project is
  opened and kept as they are when it is opened again.

  `spend_cap_cents` is the most the project's steps and attempts may cost
  together; it starts at nothing, so a step or attempt that costs money cannot
  start until someone raises it (`UpliftFactory.Factory.Step.Reserve`,
  `UpliftFactory.Factory.Attempt.Reserve`). An operator sets it (`:set_spend_cap`,
  `mix uplift_factory.spend_cap`), never below what the project has committed
  (`UpliftFactory.Factory.Project.CoversCommitted`). `spent_cents` is what its steps
  have cost and `held_cents` the allowances of its steps that are still to
  finish; `attempts_spent_cents` is what its attempts have cost and
  `attempts_held_cents` the most its running attempts can cost.
  `committed_cents` is all four together, which the cap must cover.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  alias UpliftFactory.Factory.Workspace

  postgres do
    table "factory_projects"
    repo(UpliftFactory.Repo)
  end

  attributes do
    uuid_primary_key :id

    attribute :name, :string, allow_nil?: false, public?: true, constraints: [max_length: 63]
    attribute :title, :string, allow_nil?: false, public?: true
    attribute :customer, UpliftFactory.Factory.Customer, allow_nil?: false, public?: true

    attribute :kind, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: [:skill, :eval, :environment, :model, :forecasting, :model_climb]]

    attribute :spend_cap_cents, :integer,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    attribute :workspace, :string, allow_nil?: false, public?: true
    timestamps(public?: true)
  end

  identities do
    identity :unique_name, [:name]
  end

  relationships do
    has_many :jobs, UpliftFactory.Factory.Job, public?: true
  end

  aggregates do
    sum :spent_cents, [:jobs, :steps], :cost_cents do
      public? true
      default 0
    end

    # A step of a failed job, or an unstarted step of a cancelled job, will not
    # run, so it holds nothing. A cancelled job's step that had already started
    # keeps holding its allowance until reconciled, since its tool may have
    # spent money before stopping.
    sum :held_cents, [:jobs, :steps], :allowance_cents do
      public? true
      default 0

      filter expr(
               is_nil(finished_at) and job.state != :failed and
                 not (job.state == :cancelled and is_nil(started_at))
             )
    end

    sum :attempts_spent_cents, [:jobs, :attempts], :cost_cents do
      public? true
      default 0
    end

    sum :attempts_held_cents, [:jobs, :attempts], :reserved_cents do
      public? true
      default 0
      filter expr(state == :running)
    end
  end

  calculations do
    calculate :committed_cents,
              :decimal,
              expr(spent_cents + held_cents + attempts_spent_cents + attempts_held_cents),
              public?: true
  end

  actions do
    defaults [:read]

    # Opening a project that is already there gives it back as it is.
    create :open do
      accept [:name, :kind, :title, :customer, :spend_cap_cents]

      # The name is also its workspace folder's.
      validate match(:name, ~r/\A[a-z0-9]+(?:-[a-z0-9]+)*\z/),
        message: "Use lowercase letters and numbers, with single dashes between them"

      upsert? true
      upsert_identity :unique_name
      upsert_fields []

      change before_action(fn changeset, _context ->
               name = Ash.Changeset.get_attribute(changeset, :name)

               Ash.Changeset.force_change_attribute(
                 changeset,
                 :workspace,
                 Workspace.for_project(name)
               )
             end)
    end

    # A limit, not a payment: setting it spends nothing.
    update :set_spend_cap do
      accept [:spend_cap_cents]
      require_atomic? false
      validate UpliftFactory.Factory.Project.CoversCommitted, before_action?: true
    end
  end

  policies do
    policy always() do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end
  end
end

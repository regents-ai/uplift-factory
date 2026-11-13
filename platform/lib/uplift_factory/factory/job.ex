defmodule UpliftFactory.Factory.Job do
  @moduledoc """
  One pass of a project's material through the chain. Its `state` says where it
  is: `intake`, then `awaiting_success`; a job still under way can end as
  `failed` or `cancelled`.

  Opening a job copies the material into the project's workspace and queues its
  intake step in the same transaction. For a Skill, that step is the quality
  check (`UpliftFactory.Factory.SkillCheck`); once it has run, the job waits in
  `awaiting_success` for a person to agree what success means. The chain's
  later states (the README's Chain) are added with the steps that reach them.

  Each job that finishes its intake, fails or is cancelled is published on its
  project's topic (`topic/1`), so the command that opened it can wait for it.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub],
    extensions: [AshStateMachine]

  alias UpliftFactory.Factory.Job.{CancelSteps, OpenIntake, SkillIntake}

  @under_way [:intake, :awaiting_success]

  postgres do
    table "factory_jobs"
    repo(UpliftFactory.Repo)

    references do
      reference(:project, index?: true)
    end
  end

  state_machine do
    initial_states [:intake]
    default_initial_state :intake

    transitions do
      transition :finish_intake, from: :intake, to: :awaiting_success
      transition :fail, from: @under_way, to: :failed
      transition :cancel, from: @under_way, to: :cancelled
    end
  end

  attributes do
    uuid_primary_key :id
    timestamps(public?: true)
  end

  relationships do
    belongs_to :project, UpliftFactory.Factory.Project, allow_nil?: false, public?: true
    has_many :steps, UpliftFactory.Factory.Step, public?: true
  end

  actions do
    defaults [:read]

    # `material` is the folder to take in: for a Skill, the folder holding SKILL.md.
    create :open do
      accept [:project_id]
      argument :material, :string, allow_nil?: false
      validate SkillIntake, only_when_valid?: true
      change OpenIntake
    end

    update :finish_intake do
      change transition_state(:awaiting_success)
    end

    update :fail do
      change transition_state(:failed)
    end

    update :cancel do
      change transition_state(:cancelled)
      change CancelSteps
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action([:open, :cancel]) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    # Only a step's own job moves a job on or fails it.
    policy action([:finish_intake, :fail]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end

  # Delivered after the transaction commits, as %{topic: topic, event:
  # "finish_intake" | "fail" | "cancel", payload: job}, to `topic/1` of the job's
  # project.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "factory_jobs"
    broadcast_type :broadcast
    transform & &1.data

    publish :finish_intake, [:project_id]
    publish :fail, [:project_id]
    publish :cancel, [:project_id]
  end

  @doc "The topic each of `project_id`'s jobs is published on as it stops."
  def topic(project_id), do: "factory_jobs:#{project_id}"
end

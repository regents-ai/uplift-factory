defmodule UpliftFactory.Factory.Job do
  @moduledoc """
  One pass of a project's material through the chain. Its `state` says where it
  is: `intake`, `awaiting_success`, `baseline`, then `awaiting_improvement`; a
  job still under way can end as `failed` or `cancelled`.

  Opening a job copies the material into the project's workspace and queues its
  intake step in the same transaction. For a Skill, that step is the quality
  check (`UpliftFactory.Factory.SkillCheck`); once it has run, the job waits in
  `awaiting_success` for a person to agree what success means.

  Agreeing (`:agree`) records the agreement on the job (`success`,
  `UpliftFactory.Factory.Success`), takes the agreed tasks into the workspace
  and queues the baseline step (`UpliftFactory.Factory.Baseline`) in the same
  transaction. Once the baseline is measured, the job waits in
  `awaiting_improvement` for the improvement step. The chain's later states
  (the README's Chain) are added with the steps that reach them.

  Each job that finishes a step, fails or is cancelled is published on its
  project's topic (`topic/1`), so the command that started the step can wait
  for it.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub],
    extensions: [AshStateMachine]

  alias UpliftFactory.Factory.Job.{AgreeSuccess, CancelSteps, OpenIntake, SkillIntake, TaskFiles}

  @under_way [:intake, :awaiting_success, :baseline, :awaiting_improvement]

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
      transition :agree, from: :awaiting_success, to: :baseline
      transition :finish_baseline, from: :baseline, to: :awaiting_improvement
      transition :fail, from: @under_way, to: :failed
      transition :cancel, from: @under_way, to: :cancelled
    end
  end

  attributes do
    uuid_primary_key :id
    # Unset until a person agrees what success means; then it never changes.
    attribute :success, UpliftFactory.Factory.Success, public?: true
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

    # `tasks` is the folder of task files the Skill is measured on; `pass_bar` the
    # share of them it must solve; `agreed_by` who agreed.
    update :agree do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :tasks, :string, allow_nil?: false
      argument :pass_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]
      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      change transition_state(:baseline), only_when_valid?: true
      validate TaskFiles, only_when_valid?: true
      change AgreeSuccess, only_when_valid?: true
    end

    update :finish_baseline do
      change transition_state(:awaiting_improvement)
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

    policy action([:open, :agree, :cancel]) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    # Only a step's own job moves a job on or fails it.
    policy action([:finish_intake, :finish_baseline, :fail]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end

  # Delivered after the transaction commits, as %{topic: topic, event:
  # "finish_intake" | "finish_baseline" | "fail" | "cancel", payload: job}, to
  # `topic/1` of the job's project.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "factory_jobs"
    broadcast_type :broadcast
    transform & &1.data

    publish :finish_intake, [:project_id]
    publish :finish_baseline, [:project_id]
    publish :fail, [:project_id]
    publish :cancel, [:project_id]
  end

  @doc "The topic each of `project_id`'s jobs is published on as it moves on or stops."
  def topic(project_id), do: "factory_jobs:#{project_id}"
end

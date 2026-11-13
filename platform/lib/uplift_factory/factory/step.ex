defmodule UpliftFactory.Factory.Step do
  @moduledoc """
  One run of one pinned tool for a job: which kind of step it is
  (`UpliftFactory.Factory.Step.Kind`), the tool and version, its inputs (paths
  relative to the workspace), when it started and finished, the tool's exit
  status, a summary of what it found, and what it cost.

  Queuing a step queues its background job in the same transaction (`:run`, in
  the `factory` queue). Oban keeps one job per step while it is unfinished,
  retries a failed attempt with backoff, and after the last attempt records the
  failure on the step and fails its job (`:fail`). A step whose job was
  cancelled or failed meanwhile does not run.

  A step that costs money starts only within its project's spend cap
  (`UpliftFactory.Factory.Step.WithinSpendCap`) and must say what it expects to
  cost. No step costs money yet.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    extensions: [AshOban]

  alias UpliftFactory.Factory.Step.{Fail, Run, WithinSpendCap}

  postgres do
    table "factory_steps"
    repo(UpliftFactory.Repo)

    references do
      reference(:job, index?: true)
    end
  end

  attributes do
    uuid_primary_key :id

    attribute :kind, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [
        one_of: [
          :skill_check,
          :baseline,
          :improvement,
          :final_test,
          :case_check,
          :eval_build,
          :eval_baseline,
          :eval_rerun,
          :source_check,
          :task_check,
          :soundness,
          :environment_baseline,
          :model_intake,
          :qualify,
          :model_baseline,
          :training_package,
          :training_plan
        ]
      ]

    attribute :tool, :string, allow_nil?: false, public?: true
    attribute :tool_version, :string, allow_nil?: false, public?: true
    attribute :inputs, :map, allow_nil?: false, public?: true
    attribute :costs_money, :boolean, allow_nil?: false, default: false, public?: true

    attribute :estimate_cents, :integer,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    attribute :started_at, :utc_datetime_usec, public?: true
    attribute :finished_at, :utc_datetime_usec, public?: true
    attribute :exit_status, :integer, public?: true
    attribute :summary, :map, public?: true

    attribute :cost_cents, :integer,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :job, UpliftFactory.Factory.Job, allow_nil?: false, public?: true
    has_many :artifacts, UpliftFactory.Factory.Artifact, public?: true
  end

  actions do
    defaults [:read]

    create :queue do
      accept [:job_id, :kind, :tool, :tool_version, :inputs, :costs_money, :estimate_cents]

      validate compare(:estimate_cents, greater_than: 0),
        where: [attribute_equals(:costs_money, true)],
        message: "A step that costs money needs an estimate"

      validate WithinSpendCap, where: [attribute_equals(:costs_money, true)], before_action?: true
      change run_oban_trigger(:run)
    end

    update :run do
      require_atomic? false
      change Run
    end

    # The last attempt's error, which AshOban gives as `error`.
    update :fail do
      require_atomic? false
      argument :error, :term, allow_nil?: false
      change Fail
    end
  end

  oban do
    triggers do
      trigger :run do
        action :run
        where expr(is_nil(finished_at) and job.state not in [:cancelled, :failed])
        # Lets a cancelled job find its steps' jobs (`UpliftFactory.Factory.Job.CancelSteps`).
        extra_args &%{job_id: &1.job_id}
        queue :factory
        max_attempts 3
        on_error :fail
        on_error_fails_job? true
        lock_for_update? false
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Step.Workers.Run
      end
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action([:queue, :run, :fail]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

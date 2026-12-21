defmodule UpliftFactory.Factory.Step do
  @moduledoc """
  One run of one pinned tool for a job: which kind of step it is
  (`UpliftFactory.Factory.Step.Kind`), the tool and version, its inputs (paths
  relative to the workspace), when it started and finished, the tool's exit
  status, a summary of what it found, and what it cost.

  Queuing a step queues its background job in the same transaction (`:run`, in
  the `factory` queue). Oban keeps one job per step while it is unfinished,
  retries a failed try with backoff, and after the last try records the
  failure on the step and fails its job (`:fail`). A step that costs money
  spends its allowance once: a run of its tool that ends without its report,
  or a try that finds an earlier run's record of its spending, fails it at
  once, keeping what the record says was spent
  (`UpliftFactory.Factory.Step.Run`). A step whose job was paused,
  cancelled or failed meanwhile does not run; a paused job's step runs once the
  job is resumed.

  `:run` starts a step the way its kind needs
  (`UpliftFactory.Factory.Step.Start`). A measuring step
  (`UpliftFactory.Factory.Measuring`) runs no tool once: `:run` plans it
  (`UpliftFactory.Factory.Step.Plan`), keeping the `plan` and queuing one
  `UpliftFactory.Factory.Attempt` for each case, arm and repeat.
  Each attempt that finishes queues the step's completion (`:complete`, ahead
  of every attempt in the queue), which runs once none of its attempts is
  queued or running and its job is not paused, and sums the attempts into the
  step's report (`UpliftFactory.Factory.Step.Complete`). Its exit status stays
  unset: each attempt's tool has its own.

  A step that costs money must say what it expects to cost
  (`estimate_cents`), and is queued with an allowance (`allowance_cents`):
  what its project's spend cap still has free, never more than its estimate
  (`UpliftFactory.Factory.Step.Reserve`). Its tool spends within it, and the
  step holds it until it finishes, when its cost takes its place. A Skill's
  rewrite and improvement cost their improver's tokens at its price
  (`UpliftFactory.Factory.Improver`), nothing when it is priced at nothing; no
  other step costs money. All three are in cents, to the fraction.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    extensions: [AshOban]

  alias UpliftFactory.Factory.Step.{Complete, Fail, Reserve, Start}

  @gpu_kinds [
    :eval_prime_rl,
    :training_gpu,
    :model_climb_gpu,
    :codebase_rl,
    :skill_colab,
    :managed_search
  ]
  @all_kinds [
    :skill_check,
    :scoring_check,
    :baseline,
    :rewrite,
    :improvement,
    :skill_colab,
    :managed_search,
    :selection,
    :final_test,
    :skill_rerun,
    :case_check,
    :eval_build,
    :eval_baseline,
    :eval_rerun,
    :eval_prime_rl,
    :agent_bench,
    :trace_autofa,
    :source_check,
    :task_check,
    :task_generation,
    :soundness,
    :environment_baseline,
    :model_intake,
    :qualify,
    :model_baseline,
    :training_package,
    :training_plan,
    :training,
    :training_gpu,
    :model_final_test,
    :codebase_rl,
    :forecast_intake,
    :forecast_eval,
    :model_climb_intake,
    :model_climb_local,
    :model_climb_gpu
  ]
  @local_kinds @all_kinds -- @gpu_kinds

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
      constraints: [one_of: @all_kinds]

    attribute :tool, :string, allow_nil?: false, public?: true
    attribute :tool_version, :string, allow_nil?: false, public?: true
    attribute :inputs, :map, allow_nil?: false, public?: true
    attribute :costs_money, :boolean, allow_nil?: false, default: false, public?: true

    attribute :estimate_cents, :decimal,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    attribute :allowance_cents, :decimal,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    attribute :started_at, :utc_datetime_usec, public?: true
    attribute :finished_at, :utc_datetime_usec, public?: true
    attribute :exit_status, :integer, public?: true
    attribute :summary, :map, public?: true
    # A measuring step's plan: its case sets and their cases, its arms, the
    # repeats and the settings (`UpliftFactory.Factory.Measurement.plan/3`).
    attribute :plan, :map, public?: true

    attribute :cost_cents, :decimal,
      allow_nil?: false,
      default: 0,
      public?: true,
      constraints: [min: 0]

    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :job, UpliftFactory.Factory.Job, allow_nil?: false, public?: true
    has_many :artifacts, UpliftFactory.Factory.Artifact, public?: true
    has_many :attempts, UpliftFactory.Factory.Attempt, public?: true
  end

  actions do
    defaults [:read]

    create :queue do
      accept [:job_id, :kind, :tool, :tool_version, :inputs, :costs_money, :estimate_cents]

      validate compare(:estimate_cents, greater_than: 0),
        where: [attribute_equals(:costs_money, true)],
        message: "A step that costs money needs an estimate"

      change Reserve, where: [attribute_equals(:costs_money, true)]
      change run_oban_trigger(:run), where: [attribute_in(:kind, @local_kinds)]

      change run_oban_trigger(:run_gpu),
        where: [
          attribute_in(:kind, @gpu_kinds -- [:skill_colab, :managed_search]),
          attribute_does_not_equal(:tool, "managed-colab-model")
        ]

      change run_oban_trigger(:run_skill_colab),
        where: [attribute_equals(:tool, "managed-colab-model")]

      change run_oban_trigger(:run_skill_colab),
        where: [attribute_in(:kind, [:skill_colab, :managed_search])]
    end

    update :run do
      require_atomic? false
      change Start
    end

    update :complete do
      require_atomic? false
      change Complete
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

        where expr(
                is_nil(started_at) and is_nil(finished_at) and is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed] and kind not in ^@gpu_kinds
              )

        # Lets a paused or cancelled job find its steps' jobs (`UpliftFactory.Factory.Job.Pause`).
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

      trigger :run_gpu do
        action :run

        where expr(
                is_nil(started_at) and is_nil(finished_at) and is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed] and kind in ^@gpu_kinds and
                  kind not in [:skill_colab, :managed_search] and tool != "managed-colab-model"
              )

        extra_args &%{job_id: &1.job_id}
        queue :factory_gpu
        max_attempts 1
        on_error :fail
        on_error_fails_job? true
        lock_for_update? false
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Step.Workers.RunGpu
      end

      trigger :run_skill_colab do
        action :run

        where expr(
                (kind in [:skill_colab, :managed_search] or tool == "managed-colab-model") and
                  is_nil(finished_at) and
                  is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed]
              )

        extra_args &%{job_id: &1.job_id}
        queue :factory_gpu
        max_attempts 3
        on_error :fail
        on_error_fails_job? true
        lock_for_update? false
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Step.Workers.RunSkillColab
      end

      trigger :complete do
        action :complete

        where expr(
                not is_nil(plan) and is_nil(finished_at) and
                  not exists(attempts, state in [:queued, :running]) and is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed]
              )

        extra_args &%{job_id: &1.job_id}
        queue :factory
        # Ahead of every attempt, so a step completes as soon as it can.
        worker_priority 0
        # One waiting completion a step: the attempt that finishes while another
        # completion runs, and finds it too early, queues the one that applies.
        worker_opts unique: [period: :infinity, states: [:available, :scheduled, :retryable]]
        max_attempts 3
        on_error :fail
        on_error_fails_job? true
        lock_for_update? true
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Step.Workers.Complete
      end
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action([:queue, :run, :complete, :fail]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

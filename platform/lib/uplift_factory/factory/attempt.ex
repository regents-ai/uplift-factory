defmodule UpliftFactory.Factory.Attempt do
  @moduledoc """
  One try of one case by one arm of a measuring step
  (`UpliftFactory.Factory.Measuring`): which case set and case, which repeat,
  the arm (the candidate tried: its model and, for a Skill, the sha256 of the
  SKILL.md sent first), what went in (`inputs`) and how it was asked
  (`config`: the tool and its version, the model, the sampling, the limits and
  the model's price), each with its sha256, and how it went.

  Its `state` is `queued`, `running`, `finished` or `cancelled`. How a finished
  attempt went is apart from it, in `outcome`: `passed` or `failed` with its
  `score` (the case's reward), or `error`, with where it stopped
  (`error_kind`: `start`, before the tool ran, or `run`) and why. It keeps the
  reply and the answer, the model's weights, the tokens the model reported and
  what they cost over every try that reached the model, a try that then failed
  among them (`UpliftFactory.Factory.Attempt.Spend`), what it held while it ran,
  and when it started and finished. A finished or cancelled attempt never
  changes again: no action leaves either state, and only a running one spends.

  Each attempt is two background jobs in the `factory` queue, both unique to the
  attempt. `:start` holds the most the attempt can cost within its project's
  spend cap (`UpliftFactory.Factory.Attempt.Reserve`), marks it `running` and
  queues `:run` in the same transaction; `:run` runs the tool on the one case
  while the cap covers another try (`UpliftFactory.Factory.Attempt.Run`),
  records the result and its cost, and asks the step to complete. Each job runs only while the attempt is still in
  the state it starts from, its step is unfinished and its job is neither
  paused, cancelled nor failed, so a resumed or rescued job never runs or pays
  for a finished attempt again. Oban retries a job that raises; after its last
  try, the attempt is finished with an `error` and its job is paused
  (`UpliftFactory.Factory.Attempt.Fail`), so the operator can retry it.

  A retry (`:retry`) is a new attempt at the same case, arm and repeat, made
  only from the latest attempt there, and only when that one ended in an error,
  with `retry_of` set to it; the step's totals count the latest attempt alone
  (`latest`).
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    extensions: [AshStateMachine, AshOban],
    notifiers: [UpliftFactory.Factory.Job.Notices]

  alias UpliftFactory.Factory.Attempt.{Fail, Reserve, Retry, Run, Spend}

  postgres do
    table "factory_attempts"
    repo(UpliftFactory.Repo)

    identity_wheres_to_sql(one_try: "retry_of_id IS NULL")

    references do
      reference(:step, index?: true)
      reference(:job, index?: true)
      # Its unique index (`one_retry`) finds an attempt's retry.
      reference(:retry_of)
    end
  end

  state_machine do
    initial_states [:queued, :finished]
    default_initial_state :queued

    transitions do
      transition :start, from: :queued, to: :running
      transition :run, from: :running, to: :finished
      transition :fail, from: [:queued, :running], to: :finished
      transition :cancel, from: [:queued, :running], to: :cancelled
    end
  end

  attributes do
    uuid_primary_key :id

    attribute :case_set, :string, allow_nil?: false, public?: true
    attribute :case_id, :string, allow_nil?: false, public?: true
    attribute :repeat, :integer, allow_nil?: false, public?: true, constraints: [min: 1]
    attribute :arm, :string, allow_nil?: false, public?: true
    attribute :model, :string, allow_nil?: false, public?: true
    # The SKILL.md sent first, when the arm sends one.
    attribute :skill_sha256, :string, public?: true
    attribute :inputs, :map, allow_nil?: false, public?: true
    attribute :inputs_sha256, :string, allow_nil?: false, public?: true
    attribute :config, :map, allow_nil?: false, public?: true
    attribute :config_sha256, :string, allow_nil?: false, public?: true

    attribute :outcome, :atom, public?: true, constraints: [one_of: [:passed, :failed, :error]]
    attribute :score, :float, public?: true
    attribute :error_kind, :atom, public?: true, constraints: [one_of: [:start, :run]]
    attribute :error_message, :string, public?: true
    attribute :answer, :string, public?: true
    attribute :reply, :string, public?: true
    attribute :weights, :string, public?: true
    attribute :prompt_tokens, :integer, public?: true, constraints: [min: 0]
    attribute :completion_tokens, :integer, public?: true, constraints: [min: 0]

    # The most the attempt could cost, held against the spend cap while it runs.
    attribute :reserved_cents, :decimal, allow_nil?: false, default: 0, public?: true
    attribute :cost_cents, :decimal, allow_nil?: false, default: 0, public?: true

    attribute :started_at, :utc_datetime_usec, public?: true
    attribute :finished_at, :utc_datetime_usec, public?: true
    create_timestamp :inserted_at, public?: true
  end

  identities do
    # One first attempt at each case, arm and repeat of a step.
    identity :one_try, [:step_id, :case_set, :case_id, :arm, :repeat],
      where: expr(is_nil(retry_of_id))

    # One retry of each attempt.
    identity :one_retry, [:retry_of_id]
  end

  relationships do
    belongs_to :step, UpliftFactory.Factory.Step, allow_nil?: false, public?: true
    belongs_to :job, UpliftFactory.Factory.Job, allow_nil?: false, public?: true
    belongs_to :retry_of, __MODULE__, public?: true
    has_many :retries, __MODULE__, destination_attribute: :retry_of_id, public?: true
  end

  calculations do
    # The attempt the step's totals count at its case, arm and repeat.
    calculate :latest, :boolean, expr(not exists(retries, true)), public?: true
  end

  actions do
    defaults [:read]

    create :plan do
      accept [
        :step_id,
        :job_id,
        :case_set,
        :case_id,
        :repeat,
        :arm,
        :model,
        :skill_sha256,
        :inputs,
        :inputs_sha256,
        :config,
        :config_sha256
      ]

      change run_oban_trigger(:start)
    end

    # Records a pre-measured attempt from an isolated batch TargetEval step
    # (Colab Transformers or Frontier API) directly in `:finished` state.
    create :record_batch do
      accept [
        :step_id,
        :job_id,
        :case_set,
        :case_id,
        :repeat,
        :arm,
        :model,
        :skill_sha256,
        :inputs,
        :inputs_sha256,
        :config,
        :config_sha256,
        :outcome,
        :score,
        :answer,
        :reply,
        :weights,
        :prompt_tokens,
        :completion_tokens,
        :started_at,
        :finished_at
      ]

      change set_attribute(:state, :finished)
    end

    # `attempt_id` is the attempt to try again: the latest at its case, arm and
    # repeat, ended in an error, in a step still to finish.
    create :retry do
      argument :attempt_id, :uuid, allow_nil?: false
      change Retry
      change run_oban_trigger(:start)
    end

    update :start do
      require_atomic? false
      change transition_state(:running, recheck?: true)
      change set_attribute(:started_at, &DateTime.utc_now/0)
      change Reserve
      change run_oban_trigger(:run)
    end

    update :run do
      require_atomic? false
      change transition_state(:finished, recheck?: true)
      change Run
    end

    # What a try that failed after the model answered spent.
    update :spend do
      require_atomic? false
      argument :prompt_tokens, :integer, allow_nil?: false, constraints: [min: 0]
      argument :completion_tokens, :integer, allow_nil?: false, constraints: [min: 0]
      validate attribute_equals(:state, :running)
      change Spend
    end

    # The last try's error, which AshOban gives as `error`.
    update :fail do
      require_atomic? false
      argument :error, :term, allow_nil?: false
      change transition_state(:finished, recheck?: true)
      change Fail
    end

    update :cancel do
      change transition_state(:cancelled)
      change set_attribute(:finished_at, &DateTime.utc_now/0)
    end
  end

  oban do
    triggers do
      trigger :start do
        action :start

        where expr(
                state == :queued and is_nil(step.finished_at) and is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed]
              )

        # The job's id, by which pausing or cancelling a job finds its attempts' jobs.
        extra_args &%{job_id: &1.job_id}
        queue :factory
        # After the steps' completions and the started attempts' runs.
        worker_priority 2
        max_attempts 3
        on_error :fail
        on_error_fails_job? true
        lock_for_update? true
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Attempt.Workers.Start
      end

      trigger :run do
        action :run

        where expr(
                state == :running and is_nil(step.finished_at) and is_nil(job.paused_at) and
                  job.state not in [:cancelled, :failed]
              )

        extra_args &%{job_id: &1.job_id}
        queue :factory
        worker_priority 1
        max_attempts 3
        on_error :fail
        on_error_fails_job? true
        lock_for_update? true
        scheduler_cron false
        default_actor %UpliftFactory.Actors.System{}
        worker_module_name UpliftFactory.Factory.Attempt.Workers.Run
      end
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action(:retry) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action([:plan, :record_batch, :start, :run, :spend, :fail, :cancel]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

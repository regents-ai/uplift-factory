defmodule UpliftFactory.Factory.Job do
  @moduledoc """
  One pass of a project's material through its line's chain. Its `state` says
  where it is. Every job starts in `intake` and waits in `awaiting_success`;
  then a Skill job has its cases' scoring checked in `scoring_check`, waiting
  in `awaiting_cases` while a case fails it, and goes through `baseline`,
  `rewrite`, `improvement`, `selection` and `final_test`, and an eval job
  waits in `awaiting_review` and goes through `build` and `eval_baseline`,
  each to `reported`. A reported eval or Skill job can be measured again
  (`:rerun`, `:rerun_skill`): it is in `rerun` while its rerun step
  (`UpliftFactory.Factory.EvalRerun`, `UpliftFactory.Factory.SkillRerun`)
  runs, and `reported` again once it has run or failed. An environment job waits in `awaiting_tasks` for an operator
  to supply Harbor tasks or generate them from CSV cases, has them checked in `task_check`, then goes through
  `soundness` and `environment_baseline` to `reported`; with too few sound
  tasks it is `reported` from `soundness`, and tasks its soundness check
  refuses leave it waiting for tasks again. A model job is qualified in
  `qualify` after its intake, waits in `awaiting_success`, then goes through
  `model_baseline`, `training_package` and `training_plan`, waits in
  `awaiting_training_approval` for a person to approve training, then goes
  through `training` and `model_final_test` to `reported`. A job still under
  way can end as `failed` or `cancelled`.

  A job under way, or rerunning, can be paused (`:pause`, `paused_at`): its
  queued steps and attempts wait, and the one running finishes
  (`UpliftFactory.Factory.Job.Pause`). Resuming (`:resume`) queues them again
  (`UpliftFactory.Factory.Job.Resume`). An attempt that ends in an error pauses
  its job, so the operator can retry it (`UpliftFactory.Factory.Attempt`).
  Cancelling stops the job's work for good: its queued and running attempts
  are cancelled, and every background job of it, a running tool and its
  processes with it (`UpliftFactory.Factory.Job.Cancel`). Its `cost_cents` is
  what its steps and attempts have cost, and `retries` how many of its attempts
  are retries.

  Opening a job (`:open_skill`, `:open_eval`) copies the material into the
  project's workspace and queues its intake step in the same transaction: for a
  Skill, the quality check (`UpliftFactory.Factory.SkillCheck`); for an eval,
  the check of its cases (`UpliftFactory.Factory.CaseCheck`); for an
  environment (`:open_environment`), the check of the Skill or repository
  folder it is made from (`UpliftFactory.Factory.SourceCheck`). A model job
  takes in an eval folder (`:open_model`) or a reported eval job's cases
  (`:open_model_from_eval`, which records that job as `eval_job` and leaves
  out the cases its review rejected); its intake is the Evals line's check
  (`UpliftFactory.Factory.ModelIntake`), then its qualification
  (`UpliftFactory.Factory.Qualify`). Once it has run, the job waits for a
  person to agree what success means.

  Agreeing records the agreement on the job (`success`,
  `UpliftFactory.Factory.Success`) and queues the line's next step in the same
  transaction. A Skill's agreement (`:agree_skill`) also splits its cases once
  into working, selection and final cases, records the split, the rules
  its selection and final test follow and the improver that revises the Skill
  (`skill_terms`,
  `UpliftFactory.Factory.SkillTerms`), takes each set into the workspace, and
  queues the check of its cases' scoring (`UpliftFactory.Factory.ScoringCheck`).
  A case the check fails holds the job in `awaiting_cases` until an operator
  fixes or drops it (`:revise_cases`, recorded in `case_revisions`,
  `UpliftFactory.Factory.CaseRevision`), which queues the check again. An eval's (`:agree_eval`), only on cases
  its intake found usable, leaves the job waiting for a person to review the
  cases; the review (`:review_cases`, `UpliftFactory.Factory.Review`) records
  who reviewed them, their notes and the cases they rejected, and queues the
  build (`UpliftFactory.Factory.EvalBuild`), which leaves the rejected cases
  out. An environment's (`:agree_environment`), only on material its intake
  found usable, records what it must cover (`coverage`,
  `UpliftFactory.Factory.Coverage`) and leaves the job waiting for its tasks:
  no task maker runs free and offline here, so an operator supplies tasks in
  Harbor's format (`:supply_tasks`), which are copied in (`tasks`) and checked
  (`UpliftFactory.Factory.TaskCheck`); tasks with findings leave it waiting for
  tasks again. A model job's agreement (`:agree_model`), only on cases its
  qualification found fit, records both questions with their bars, the models
  and the split of its cases into training and held-out cases
  (`model_success`, `UpliftFactory.Factory.ModelSuccess`), and queues its
  baseline (`UpliftFactory.Factory.ModelBaseline`). Approving its training
  (`:approve_training`), once its plan is written, records the learning rate
  and who approved (`training_approval`,
  `UpliftFactory.Factory.TrainingApproval`) and queues its training
  (`UpliftFactory.Factory.Training`). From there the job moves
  itself on: each step, once it has run, moves the job to the next state and
  queues that state's step in the same transaction. For a Skill, once its
  scoring check passes: the baseline (`UpliftFactory.Factory.Baseline`), the
  plain rewrite (`UpliftFactory.Factory.Rewrite`), SkillOpt's improvement
  (`UpliftFactory.Factory.Improvement`), the selection among the original and
  the two revisions (`UpliftFactory.Factory.Selection`), then the one final
  test (`UpliftFactory.Factory.FinalTest`); for an eval, its baseline
  (`UpliftFactory.Factory.EvalBaseline`); for an environment, the soundness
  check of its usable tasks (`UpliftFactory.Factory.Soundness`), then, with
  enough sound tasks, their baseline
  (`UpliftFactory.Factory.EnvironmentBaseline`); for a model, its training
  environment (`UpliftFactory.Factory.TrainingPackage`), then its training
  plan and report (`UpliftFactory.Factory.TrainingPlan`), which leaves it
  waiting for approval, and once approved, its training, then the trained
  model's measurement and the job's report
  (`UpliftFactory.Factory.ModelFinalTest`). The last step's report leaves the
  job `reported`. A step costs money when its model is priced:
  an attempt at its model's price, a Skill's rewrite and improvement at their
  improver's (`UpliftFactory.Factory.Improver`). A step that costs money is
  queued only within its project's spend cap.

  Each job that finishes a step, fails, is cancelled or is paused, and each of
  its attempts that finishes, is told to every machine listening
  (`UpliftFactory.Factory.Job.Notices`), so the command following it can wait
  for it.
  """

  use Ash.Resource,
    domain: UpliftFactory.Factory,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [UpliftFactory.Factory.Job.Notices],
    extensions: [AshStateMachine]

  alias UpliftFactory.Factory.ManagedOrder

  require ManagedOrder

  alias UpliftFactory.Factory.Job.{
    AgreeCoverage,
    AgreeForecast,
    AgreeModel,
    AgreeModelClimb,
    AgreeSuccess,
    ApproveTraining,
    Cancel,
    CaseFiles,
    EvalSource,
    Line,
    Material,
    ModelTerms,
    OpenIntake,
    Pause,
    QueueStep,
    RecordReview,
    Resume,
    ReviewedCases,
    ReviseCases,
    RevisedCases,
    TakeEvalCases,
    TakeSkillCases,
    TakeTasks,
    TaskFolder,
    UsableCases,
    UsableSeries,
    UsableSource,
    UsableStudy
  }

  @under_way [
    :managed_search,
    :intake,
    :awaiting_success,
    :scoring_check,
    :awaiting_cases,
    :baseline,
    :rewrite,
    :improvement,
    :selection,
    :final_test,
    :awaiting_review,
    :build,
    :eval_baseline,
    :awaiting_tasks,
    :task_generation,
    :task_check,
    :soundness,
    :environment_baseline,
    :qualify,
    :model_baseline,
    :training_package,
    :training_plan,
    :awaiting_training_approval,
    :training,
    :model_final_test,
    :forecast_eval,
    :model_climb_run
  ]

  # A rerun or prime-rl eval is not under way, since it leaves its job reported, but can be paused.
  @pausable [:rerun, :eval_prime_rl | @under_way]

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
      transition :agree_skill, from: :awaiting_success, to: :scoring_check
      transition :finish_scoring_check, from: :scoring_check, to: :baseline
      transition :refuse_cases, from: :scoring_check, to: :awaiting_cases
      transition :revise_cases, from: :awaiting_cases, to: :scoring_check
      transition :report_skill_baseline, from: :baseline, to: :reported
      transition :start_managed_search, from: :awaiting_success, to: :managed_search
      transition :finish_managed_search, from: :managed_search, to: :awaiting_success
      transition :start_skill_colab, from: :baseline, to: :improvement
      transition :finish_baseline, from: :baseline, to: :rewrite
      transition :finish_rewrite, from: :rewrite, to: :improvement
      transition :finish_improvement, from: :improvement, to: :selection
      transition :finish_selection, from: :selection, to: :final_test
      transition :finish_final_test, from: :final_test, to: :reported
      transition :rerun_skill, from: :reported, to: :rerun
      transition :agree_eval, from: :awaiting_success, to: :awaiting_review
      transition :review_cases, from: :awaiting_review, to: :build
      transition :finish_build, from: :build, to: :eval_baseline
      transition :finish_eval_baseline, from: :eval_baseline, to: :reported
      transition :finish_agent_bench, from: :intake, to: :reported
      transition :finish_trace_autofa, from: :intake, to: :reported
      transition :finish_codebase_rl, from: :intake, to: :reported
      transition :rerun, from: :reported, to: :rerun
      transition :finish_rerun, from: :rerun, to: :reported
      transition :fail_rerun, from: :rerun, to: :reported
      transition :run_prime_rl_eval, from: :reported, to: :eval_prime_rl
      transition :finish_prime_rl_eval, from: :eval_prime_rl, to: :reported
      transition :fail_prime_rl_eval, from: :eval_prime_rl, to: :reported
      transition :agree_environment, from: :awaiting_success, to: :awaiting_tasks
      transition :supply_tasks, from: :awaiting_tasks, to: :task_check
      transition :generate_tasks, from: :awaiting_tasks, to: :task_generation
      transition :check_generated_tasks, from: :task_generation, to: :task_check
      transition :accept_tasks, from: :task_check, to: :soundness

      transition :refuse_tasks,
        from: [:task_generation, :task_check, :soundness],
        to: :awaiting_tasks

      transition :finish_soundness, from: :soundness, to: :environment_baseline
      transition :stop_soundness, from: :soundness, to: :reported
      transition :finish_environment_baseline, from: :environment_baseline, to: :reported
      transition :finish_model_intake, from: :intake, to: :qualify
      transition :finish_qualify, from: :qualify, to: :awaiting_success
      transition :agree_model, from: :awaiting_success, to: :model_baseline
      transition :finish_model_baseline, from: :model_baseline, to: :training_package
      transition :finish_training_package, from: :training_package, to: :training_plan

      transition :finish_training_plan,
        from: :training_plan,
        to: :awaiting_training_approval

      transition :approve_training, from: :awaiting_training_approval, to: :training
      transition :finish_training, from: :training, to: :model_final_test
      transition :finish_model_final_test, from: :model_final_test, to: :reported
      transition :agree_forecasting, from: :awaiting_success, to: :forecast_eval
      transition :finish_forecast_eval, from: :forecast_eval, to: :reported
      transition :agree_model_climb, from: :awaiting_success, to: :model_climb_run
      transition :finish_model_climb, from: :model_climb_run, to: :reported

      transition :fail, from: @under_way, to: :failed
      transition :cancel, from: @under_way, to: :cancelled
    end
  end

  attributes do
    uuid_primary_key :id
    # Unset until a person agrees what success means; then it never changes.
    attribute :success, UpliftFactory.Factory.Success, public?: true

    # A Skill job's split of its cases and its selection and verdict rules, agreed with its success.
    attribute :skill_terms, UpliftFactory.Factory.SkillTerms, public?: true

    # Each revision of a Skill job's cases while its scoring check held it, in order.
    attribute :case_revisions, {:array, UpliftFactory.Factory.CaseRevision},
      allow_nil?: false,
      default: [],
      public?: true

    # An eval job's case review, recorded after its agreement.
    attribute :review, UpliftFactory.Factory.Review, public?: true
    # What an environment job must deliver, agreed after its intake.
    attribute :coverage, UpliftFactory.Factory.Coverage, public?: true
    # The tasks last supplied to an environment job, relative to its workspace.
    attribute :tasks, :string, public?: true
    # What a model job must show and the split of its cases, agreed after its qualification.
    attribute :model_success, UpliftFactory.Factory.ModelSuccess, public?: true
    # A person's approval of a model job's training, given once its plan is written.
    attribute :training_approval, UpliftFactory.Factory.TrainingApproval, public?: true
    # A forecasting job's agreed walk-forward evaluation terms, models and horizon.
    attribute :forecast_terms, UpliftFactory.Factory.ForecastTerms, public?: true
    # A Model-Climb job's agreed track, backend, budget hard-brake, and bars.
    attribute :model_climb_terms, UpliftFactory.Factory.ModelClimbTerms, public?: true
    # External Techtree order id when opened through `OrderBridge` (exact-once unique).
    attribute :external_order_id, :string, public?: true
    # Set once `OrderBridge` delivers this job's verified customer package.
    attribute :delivered_at, :utc_datetime_usec, public?: true
    # Set when an automated runbook hits a hazard or invariant breach requiring operator review.
    attribute :escalation_reason, :string, public?: true
    # Declarative automation policy (`:supervised` by default, or `:auto` within caps).
    attribute :runbook, UpliftFactory.Factory.Runbook, public?: true
    # Set while the job is paused.
    attribute :paused_at, :utc_datetime_usec, public?: true
    timestamps(public?: true)
  end

  identities do
    identity :unique_external_order_id, [:external_order_id]
  end

  relationships do
    belongs_to :project, UpliftFactory.Factory.Project, allow_nil?: false, public?: true
    # The reported eval job a model job took its cases from, if it took them from one.
    belongs_to :eval_job, __MODULE__, public?: true
    has_many :steps, UpliftFactory.Factory.Step, public?: true
    has_many :attempts, UpliftFactory.Factory.Attempt, public?: true
  end

  aggregates do
    count :attempts_count, :attempts, public?: true

    count :retries, :attempts do
      public? true
      filter expr(not is_nil(retry_of_id))
    end

    sum :attempts_cost_cents, :attempts, :cost_cents do
      public? true
      default 0
    end

    sum :steps_cost_cents, :steps, :cost_cents do
      public? true
      default 0
    end
  end

  calculations do
    calculate :cost_cents, :decimal, expr(steps_cost_cents + attempts_cost_cents), public?: true
  end

  actions do
    defaults [:read]

    # `material` is the folder to take in: the folder holding SKILL.md.
    create :open_skill do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :skill}, only_when_valid?: true
      change {OpenIntake, material: "skill"}
      change {QueueStep, kind: :skill_check}
    end

    # `material` is the folder to take in: the folder holding description.md and cases/.
    create :open_eval do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :eval}, only_when_valid?: true
      change {OpenIntake, material: "eval"}
      change {QueueStep, kind: :case_check}
    end

    # `material` is a personal agent setup folder for `personal-agent-bench-v1`.
    create :open_agent_bench do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :agent_bench}, only_when_valid?: true
      change {OpenIntake, material: "agent_bench"}
      change {QueueStep, kind: :agent_bench}
    end

    # `material` is a trace run folder (Harbor, NeMo Gym, nemo-relay/1, Verifiers) for `trace-autofa-v1`.
    create :open_trace_autofa do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :trace_autofa}, only_when_valid?: true
      change {OpenIntake, material: "trace_autofa"}
      change {QueueStep, kind: :trace_autofa}
    end

    # `material` is a Codebase RL request folder (`codebase-rl/request.json`) for `codebase-rl-v1`.
    create :open_codebase_rl do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :codebase_rl}, only_when_valid?: true
      change {OpenIntake, material: "codebase_rl"}
      change {QueueStep, kind: :codebase_rl}
    end

    # `material` is the folder to take in: a Skill folder (holding SKILL.md) or a
    # repository folder.
    create :open_environment do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :environment}, only_when_valid?: true
      change {OpenIntake, material: "source"}
      change {QueueStep, kind: :source_check}
    end

    # `material` is the folder to take in: an eval folder, holding description.md and cases/.
    create :open_model do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :model}, only_when_valid?: true
      change {OpenIntake, material: "eval"}
      change {QueueStep, kind: :model_intake}
    end

    # `eval_job_id` is the reported eval job whose cases to take in.
    create :open_model_from_eval do
      accept [:project_id, :eval_job_id, :external_order_id, :runbook]
      require_attributes [:eval_job_id]
      validate EvalSource, only_when_valid?: true
      change TakeEvalCases
      change {QueueStep, kind: :model_intake}
    end

    # `material` is the folder to take in: holding `description.md` and `series.csv`.
    create :open_forecasting do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :forecasting}, only_when_valid?: true
      change {OpenIntake, material: "forecasting"}
      change {QueueStep, kind: :forecast_intake}
    end

    # `material` is the Model-Climb study folder holding `description.md` and `study.json`.
    create :open_model_climb do
      accept [:project_id, :external_order_id, :runbook]
      argument :material, :string, allow_nil?: false
      validate {Material, kind: :model_climb}, only_when_valid?: true
      change {OpenIntake, material: "model_climb"}
      change {QueueStep, kind: :model_climb_intake}
    end

    update :finish_intake do
      change transition_state(:awaiting_success)
    end

    # `cases` is the folder of case files to split; `selection` and `final` the
    # shares of them held back for the selection and the final test; `pass_bar`
    # the share of the final test's attempts the selected Skill must solve;
    # `repeats` how many times each case is asked in every measurement;
    # `improver` the name of the model that revises the Skill
    # (`UpliftFactory.Factory.Improver`); `agreed_by` who agreed.
    update :agree_skill do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :cases, :string, allow_nil?: false
      argument :improver, :string, allow_nil?: false, default: "local"

      argument :selection, :float,
        allow_nil?: false,
        constraints: [greater_than: 0.0, less_than: 1.0]

      argument :final, :float, allow_nil?: false, constraints: [greater_than: 0.0, less_than: 1.0]
      argument :pass_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]
      argument :repeats, :integer, allow_nil?: false, default: 3, constraints: [min: 1]
      argument :rounds, :integer, allow_nil?: false, default: 1, constraints: [min: 1]
      argument :edit_budget, :integer, allow_nil?: false, default: 4, constraints: [min: 1]

      argument :scorer, :atom,
        allow_nil?: false,
        default: :exact,
        constraints: [one_of: [:exact, :brier, :crps]]

      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :skill}, only_when_valid?: true
      validate CaseFiles, only_when_valid?: true
      change transition_state(:scoring_check), only_when_valid?: true
      change AgreeSuccess, only_when_valid?: true
      change TakeSkillCases, only_when_valid?: true
      change {QueueStep, kind: :scoring_check}, only_when_valid?: true
    end

    update :finish_scoring_check do
      require_atomic? false
      change transition_state(:baseline)
      change {QueueStep, kind: :baseline}
    end

    update :refuse_cases do
      change transition_state(:awaiting_cases)
    end

    # `fixes` gives, by case id, a case's new `answer`, `wrong` answer or both;
    # `dropped` the ids of the cases to take out of their sets; `reason` why they
    # are dropped; `revised_by` who revised them.
    update :revise_cases do
      require_atomic? false
      argument :fixes, :map, allow_nil?: false, default: %{}
      argument :dropped, {:array, :string}, allow_nil?: false, default: []
      argument :reason, :string
      argument :revised_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_cases),
        message: "This job is not waiting for its cases to be revised"

      validate {Line, kind: :skill}, only_when_valid?: true
      validate RevisedCases, only_when_valid?: true
      change transition_state(:scoring_check), only_when_valid?: true
      change {QueueStep, kind: :scoring_check}, only_when_valid?: true
      change ReviseCases, only_when_valid?: true
    end

    update :report_skill_baseline do
      change transition_state(:reported)
    end

    update :start_managed_search do
      require_atomic? false
      change transition_state(:managed_search)
      change {QueueStep, kind: :managed_search}
    end

    update :finish_managed_search do
      change transition_state(:awaiting_success)
    end

    update :start_skill_colab do
      require_atomic? false
      change transition_state(:improvement)
      change {QueueStep, kind: :skill_colab}
    end

    update :finish_baseline do
      require_atomic? false
      change transition_state(:rewrite)
      change {QueueStep, kind: :rewrite}
    end

    update :finish_rewrite do
      require_atomic? false
      change transition_state(:improvement)
      change {QueueStep, kind: :improvement}
    end

    update :finish_improvement do
      require_atomic? false
      change transition_state(:selection)
      change {QueueStep, kind: :selection}
    end

    update :finish_selection do
      require_atomic? false
      change transition_state(:final_test)
      change {QueueStep, kind: :final_test}
    end

    update :finish_final_test do
      change transition_state(:reported)
    end

    # `statement` says what a pass is; `pass_bar` the share of the baseline's
    # attempts at the cases that must pass; `repeats` how many times each case is
    # asked; `agreed_by` who agreed.
    update :agree_eval do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :pass_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]
      argument :repeats, :integer, allow_nil?: false, default: 3, constraints: [min: 1]

      argument :scorer, :atom,
        allow_nil?: false,
        default: :exact,
        constraints: [one_of: [:exact, :local_judge, :brier, :crps]]

      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :eval}, only_when_valid?: true
      validate UsableCases, only_when_valid?: true
      change transition_state(:awaiting_review), only_when_valid?: true
      change AgreeSuccess, only_when_valid?: true
    end

    # `reviewed_by` is who reviewed the cases; `notes` what they noted, if
    # anything; `rejected` the ids of the cases to leave out of the build.
    update :review_cases do
      require_atomic? false
      argument :reviewed_by, :string, allow_nil?: false
      argument :notes, :string
      argument :rejected, {:array, :string}, allow_nil?: false, default: []

      validate attribute_equals(:state, :awaiting_review),
        message: "This job is not waiting for its case review"

      validate {Line, kind: :eval}, only_when_valid?: true
      validate ReviewedCases, only_when_valid?: true
      change transition_state(:build), only_when_valid?: true
      change RecordReview, only_when_valid?: true
      change {QueueStep, kind: :eval_build}, only_when_valid?: true
    end

    update :finish_build do
      require_atomic? false
      change transition_state(:eval_baseline)
      change {QueueStep, kind: :eval_baseline}
    end

    update :finish_eval_baseline do
      change transition_state(:reported)
    end

    update :finish_agent_bench do
      change transition_state(:reported)
    end

    update :finish_trace_autofa do
      change transition_state(:reported)
    end

    update :finish_codebase_rl do
      change transition_state(:reported)
    end

    # `model` is the model Ollama serves on this machine to measure the
    # environment with.
    update :rerun do
      require_atomic? false
      argument :model, :string, allow_nil?: false

      validate {Line, kind: :eval}
      change transition_state(:rerun), only_when_valid?: true
      change {QueueStep, kind: :eval_rerun, arguments: [:model]}, only_when_valid?: true
    end

    # `model` is the model Ollama serves on this machine to measure the selected
    # Skill with.
    update :rerun_skill do
      require_atomic? false
      argument :model, :string, allow_nil?: false

      validate {Line, kind: :skill}

      validate fn
        %{data: %{runbook: %{skills_pilot_offer: offer}} = job}, context
        when ManagedOrder.is_managed_skill_offer(offer) ->
          %{steps: steps} = Ash.load!(job, :steps, actor: context.actor)

          if Enum.any?(steps, &(&1.kind == :selection)),
            do: :ok,
            else:
              {:error,
               message:
                 "Repeat the starting Skill diagnostic using the package's rerun/customer_test.py"}

        _changeset, _context ->
          :ok
      end

      change transition_state(:rerun), only_when_valid?: true
      change {QueueStep, kind: :skill_rerun, arguments: [:model]}, only_when_valid?: true
    end

    update :finish_rerun do
      change transition_state(:reported)
    end

    update :fail_rerun do
      change transition_state(:reported)
    end

    update :run_prime_rl_eval do
      require_atomic? false
      argument :model, :string, allow_nil?: false

      argument :backend, :atom,
        allow_nil?: false,
        default: :plan_only,
        constraints: [one_of: [:plan_only, :colab]]

      argument :gpu, :atom, constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

      validate {Line, kind: :eval}

      validate present(:gpu),
        where: [argument_equals(:backend, :colab)],
        message: "Choose a Colab GPU (auto, L4, G4, A100 or H100) for backend :colab"

      validate absent(:gpu),
        where: [argument_equals(:backend, :plan_only)],
        message: "Plan-only validation does not take a Colab GPU"

      change transition_state(:eval_prime_rl), only_when_valid?: true

      change {QueueStep, kind: :eval_prime_rl, arguments: [:model, :backend, :gpu]},
        only_when_valid?: true
    end

    update :finish_prime_rl_eval do
      change transition_state(:reported)
    end

    update :fail_prime_rl_eval do
      change transition_state(:reported)
    end

    # `statement` says what the environment must cover; `tasks` how many tasks
    # it holds; `sound_bar` the reward a task's known-good solution must reach,
    # which an empty or wrong attempt must not; `repeats` how many times each
    # task is asked in its baseline; `agreed_by` who agreed.
    update :agree_environment do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :tasks, :integer, allow_nil?: false, constraints: [min: 1]
      argument :sound_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]
      argument :repeats, :integer, allow_nil?: false, default: 3, constraints: [min: 1]

      argument :baseline_mode, :atom,
        allow_nil?: false,
        default: :one_reply,
        constraints: [one_of: [:one_reply, :multi_turn]]

      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :environment}, only_when_valid?: true
      validate UsableSource, only_when_valid?: true
      change transition_state(:awaiting_tasks), only_when_valid?: true
      change AgreeCoverage, only_when_valid?: true
    end

    # `tasks` is the folder of tasks in Harbor's format, one folder per task.
    update :supply_tasks do
      require_atomic? false
      argument :tasks, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_tasks),
        message: "This job is not waiting for its tasks"

      validate {Line, kind: :environment}, only_when_valid?: true
      validate TaskFolder, only_when_valid?: true
      change transition_state(:task_check), only_when_valid?: true
      change TakeTasks, only_when_valid?: true
      change {QueueStep, kind: :task_check}, only_when_valid?: true
    end

    update :generate_tasks do
      require_atomic? false
      argument :image, :string, allow_nil?: false, constraints: [max_length: 255]

      argument :generator, :atom,
        allow_nil?: false,
        default: :csv,
        constraints: [one_of: [:csv, :llm, :colab]]

      argument :gpu, :atom, constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

      argument :method, :atom,
        allow_nil?: false,
        default: :auto,
        constraints: [one_of: [:auto, :repo2rlenv, :skill2env]]

      validate attribute_equals(:state, :awaiting_tasks),
        message: "This job is not waiting for its tasks"

      validate absent(:gpu),
        where: [argument_in(:generator, [:csv, :llm])],
        message: "Only --generate-colab accepts a Colab GPU"

      validate {Line, kind: :environment}, only_when_valid?: true
      change transition_state(:task_generation), only_when_valid?: true

      change {QueueStep, kind: :task_generation, arguments: [:image, :generator, :gpu, :method]},
        only_when_valid?: true
    end

    update :check_generated_tasks do
      require_atomic? false
      argument :tasks, :string, allow_nil?: false

      change transition_state(:task_check)
      change set_attribute(:tasks, arg(:tasks))
      change {QueueStep, kind: :task_check}
    end

    update :accept_tasks do
      require_atomic? false
      change transition_state(:soundness)
      change {QueueStep, kind: :soundness}
    end

    update :refuse_tasks do
      change transition_state(:awaiting_tasks)
    end

    update :finish_soundness do
      require_atomic? false
      change transition_state(:environment_baseline)
      change {QueueStep, kind: :environment_baseline}
    end

    update :stop_soundness do
      change transition_state(:reported)
    end

    update :finish_environment_baseline do
      change transition_state(:reported)
    end

    update :finish_model_intake do
      require_atomic? false
      change transition_state(:qualify)
      change {QueueStep, kind: :qualify}
    end

    update :finish_qualify do
      change transition_state(:awaiting_success)
    end

    # `statement` says what the customer wants from the model; `candidate_model`
    # is the small model to train as Ollama serves it here, `candidate_weights`
    # the Hugging Face repository (`org/name`) training would start from, and
    # `reference_model` the model it would replace; `training_bar` the share of
    # the held-out attempts the trained model must solve beyond what it did
    # before, by more than chance; `replacement_bar` the share of them it must
    # solve to replace the reference; `held_out` the share of the cases held
    # back from training to measure it; `repeats` how many times each case is
    # asked in every measurement; `agreed_by` who agreed.
    update :agree_model do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :candidate_model, :string, allow_nil?: false

      argument :candidate_weights, :string,
        allow_nil?: false,
        constraints: [match: ~r{\A[\w.-]+/[\w.-]+\z}]

      argument :reference_model, :string, allow_nil?: false
      argument :training_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]
      argument :replacement_bar, :float, allow_nil?: false, constraints: [min: 0.0, max: 1.0]

      argument :held_out, :float,
        allow_nil?: false,
        constraints: [greater_than: 0.0, less_than: 1.0]

      argument :repeats, :integer, allow_nil?: false, default: 3, constraints: [min: 1]
      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :model}, only_when_valid?: true
      validate ModelTerms, only_when_valid?: true
      change transition_state(:model_baseline), only_when_valid?: true
      change AgreeModel, only_when_valid?: true
      change {QueueStep, kind: :model_baseline}, only_when_valid?: true
    end

    update :finish_model_baseline do
      require_atomic? false
      change transition_state(:training_package)
      change {QueueStep, kind: :training_package}
    end

    update :finish_training_package do
      require_atomic? false
      change transition_state(:training_plan)
      change {QueueStep, kind: :training_plan}
    end

    update :finish_training_plan do
      change transition_state(:awaiting_training_approval)
    end

    # `learning_rate` is the rate training runs at; `backend` is `:local` (Mac MPS TRL/PEFT)
    # or `:colab` (prime-rl v0.12.0 on a Colab NVIDIA GPU); `approved_by` who approved.
    update :approve_training do
      require_atomic? false
      argument :learning_rate, :float, allow_nil?: false, constraints: [greater_than: 0.0]

      argument :backend, :atom,
        allow_nil?: false,
        default: :local,
        constraints: [one_of: [:local, :colab]]

      argument :gpu, :atom, constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

      argument :mode, :atom,
        allow_nil?: false,
        default: :sft,
        constraints: [one_of: [:sft, :rl]]

      argument :optimizer, :atom,
        allow_nil?: false,
        default: :adamw,
        constraints: [one_of: [:adamw, :muon]]

      argument :approved_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_training_approval),
        message: "This job is not waiting for its training to be approved"

      validate {Line, kind: :model}, only_when_valid?: true
      change transition_state(:training), only_when_valid?: true
      change ApproveTraining, only_when_valid?: true

      change {QueueStep, kind: :training},
        where: [argument_equals(:backend, :local)],
        only_when_valid?: true

      change {QueueStep, kind: :training_gpu},
        where: [argument_equals(:backend, :colab)],
        only_when_valid?: true
    end

    update :finish_training do
      require_atomic? false
      change transition_state(:model_final_test)
      change {QueueStep, kind: :model_final_test}
    end

    update :finish_model_final_test do
      change transition_state(:reported)
    end

    update :agree_forecasting do
      require_atomic? false
      argument :statement, :string, allow_nil?: false
      argument :baseline_model, :string, allow_nil?: false, default: "classical/seasonal-naive"
      argument :candidate_model, :string, allow_nil?: false, default: "classical/ets-damped"
      argument :horizon, :integer, allow_nil?: false, default: 7, constraints: [min: 1]
      argument :season_length, :integer, allow_nil?: false, default: 7, constraints: [min: 1]
      argument :n_origins, :integer, allow_nil?: false, default: 20, constraints: [min: 2]
      argument :step_size, :integer, allow_nil?: false, default: 3, constraints: [min: 1]

      argument :cutoff_ratio, :float,
        allow_nil?: false,
        default: 0.7,
        constraints: [min: 0.2, max: 0.9]

      argument :improvement_bar, :float,
        allow_nil?: false,
        default: 0.05,
        constraints: [min: 0.0, max: 1.0]

      argument :level, :float,
        allow_nil?: false,
        default: 0.05,
        constraints: [greater_than: 0.0, less_than: 1.0]

      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :forecasting}, only_when_valid?: true
      validate UsableSeries, only_when_valid?: true
      change transition_state(:forecast_eval), only_when_valid?: true
      change AgreeForecast, only_when_valid?: true
      change {QueueStep, kind: :forecast_eval}, only_when_valid?: true
    end

    update :finish_forecast_eval do
      change transition_state(:reported)
    end

    update :agree_model_climb do
      require_atomic? false
      argument :statement, :string, allow_nil?: false

      argument :track, :atom,
        allow_nil?: false,
        default: :weights,
        constraints: [one_of: [:weights, :architecture, :inference]]

      argument :backend, :atom,
        allow_nil?: false,
        default: :local,
        constraints: [one_of: [:local, :colab]]

      argument :gpu, :atom, constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

      argument :max_cu, :float,
        allow_nil?: false,
        default: 60.0,
        constraints: [greater_than: 0.0]

      argument :rollout_max_tokens, :integer,
        allow_nil?: false,
        default: 4096,
        constraints: [min: 512]

      argument :recipe_dir, :string

      argument :improvement_bar, :float,
        allow_nil?: false,
        default: 0.0,
        constraints: [min: 0.0]

      argument :level, :float,
        allow_nil?: false,
        default: 0.05,
        constraints: [greater_than: 0.0, less_than: 1.0]

      argument :agreed_by, :string, allow_nil?: false

      validate attribute_equals(:state, :awaiting_success),
        message: "This job is not waiting for its agreement"

      validate {Line, kind: :model_climb}, only_when_valid?: true
      validate UsableStudy, only_when_valid?: true
      change transition_state(:model_climb_run), only_when_valid?: true
      change AgreeModelClimb, only_when_valid?: true

      change {QueueStep, kind: :model_climb_local},
        where: [argument_equals(:backend, :local)],
        only_when_valid?: true

      change {QueueStep, kind: :model_climb_gpu},
        where: [argument_equals(:backend, :colab)],
        only_when_valid?: true
    end

    update :finish_model_climb do
      change transition_state(:reported)
    end

    update :fail do
      change transition_state(:failed)
    end

    update :cancel do
      require_atomic? false
      validate attribute_in(:state, @under_way), message: "This job is not under way"
      change transition_state(:cancelled), only_when_valid?: true
      change Cancel
    end

    update :pause do
      require_atomic? false
      validate attribute_in(:state, @pausable), message: "This job is not under way"
      validate absent(:paused_at), message: "This job is paused already"
      change set_attribute(:paused_at, &DateTime.utc_now/0)
      change Pause
    end

    update :resume do
      require_atomic? false
      validate attribute_in(:state, @pausable), message: "This job is not under way"
      validate present(:paused_at), message: "This job is not paused"
      change set_attribute(:paused_at, nil)
      change Resume
    end

    update :mark_delivered do
      change set_attribute(:delivered_at, &DateTime.utc_now/0)
    end

    update :escalate do
      argument :reason, :string, allow_nil?: false
      change set_attribute(:escalation_reason, arg(:reason))
    end

    update :clear_escalation do
      change set_attribute(:escalation_reason, nil)
    end
  end

  policies do
    policy action_type(:read) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    policy action([
             :open_skill,
             :open_eval,
             :open_environment,
             :open_model,
             :open_model_from_eval,
             :open_forecasting,
             :open_model_climb,
             :agree_skill,
             :revise_cases,
             :agree_eval,
             :review_cases,
             :agree_environment,
             :supply_tasks,
             :generate_tasks,
             :agree_model,
             :agree_forecasting,
             :agree_model_climb,
             :approve_training,
             :rerun,
             :rerun_skill,
             :run_prime_rl_eval,
             :cancel,
             :pause,
             :resume,
             :mark_delivered,
             :escalate,
             :clear_escalation
           ]) do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end

    # Only a step's own job moves a job on or fails it.
    policy action([
             :finish_intake,
             :finish_scoring_check,
             :refuse_cases,
             :report_skill_baseline,
             :start_skill_colab,
             :start_managed_search,
             :finish_managed_search,
             :finish_baseline,
             :finish_rewrite,
             :finish_improvement,
             :finish_selection,
             :finish_final_test,
             :finish_build,
             :finish_eval_baseline,
             :finish_rerun,
             :fail_rerun,
             :finish_prime_rl_eval,
             :fail_prime_rl_eval,
             :accept_tasks,
             :check_generated_tasks,
             :refuse_tasks,
             :finish_soundness,
             :stop_soundness,
             :finish_environment_baseline,
             :finish_model_intake,
             :finish_qualify,
             :finish_model_baseline,
             :finish_training_package,
             :finish_training_plan,
             :finish_training,
             :finish_model_final_test,
             :finish_forecast_eval,
             :finish_model_climb,
             :fail
           ]) do
      authorize_if actor_attribute_equals(:role, :system)
    end
  end
end

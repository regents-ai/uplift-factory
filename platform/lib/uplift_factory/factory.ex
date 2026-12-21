defmodule UpliftFactory.Factory do
  @moduledoc """
  The factory's job engine. A project is one customer's work of one kind (a
  Skill, an eval, an environment or a model) with its own workspace on this
  machine and its own spend cap. A job takes the project's material through the
  chain one step at a time; each step runs one pinned tool as a background job
  and keeps what the tool wrote as artifacts in the workspace. A step that
  measures a model runs one attempt for each case, arm and repeat instead, each
  its own background job, and sums them into its report. A job can be paused,
  resumed and cancelled, and an attempt that ended in an error retried. A
  reported job's package for its customer (`build_package`) is its
  last artifact.

  Only the site's operators (`RegentAgents.Checks.Admin`) and the machine itself
  (`UpliftFactory.Actors.System`, which the command line and the step jobs act
  as) read or act on any of it.
  """

  use Ash.Domain

  resources do
    resource UpliftFactory.Factory.Project do
      define :open_project, action: :open, args: [:name, :kind]
      define :get_project, action: :read, get_by: [:name]
      define :list_projects, action: :read
      define :set_spend_cap, action: :set_spend_cap, args: [:spend_cap_cents]
    end

    resource UpliftFactory.Factory.Job do
      define :list_jobs, action: :read
      define :open_skill, action: :open_skill, args: [:project_id, :material]
      define :open_eval, action: :open_eval, args: [:project_id, :material]
      define :open_agent_bench, action: :open_agent_bench, args: [:project_id, :material]
      define :open_trace_autofa, action: :open_trace_autofa, args: [:project_id, :material]
      define :open_environment, action: :open_environment, args: [:project_id, :material]
      define :get_job, action: :read, get_by: [:id]
      define :get_job_by_external_order, action: :read, get_by: [:external_order_id]
      define :finish_intake, action: :finish_intake
      define :agree_skill, action: :agree_skill
      define :finish_scoring_check, action: :finish_scoring_check
      define :refuse_cases, action: :refuse_cases
      define :revise_cases, action: :revise_cases
      define :report_skill_baseline, action: :report_skill_baseline
      define :start_managed_search, action: :start_managed_search
      define :finish_managed_search, action: :finish_managed_search
      define :start_skill_colab, action: :start_skill_colab
      define :finish_baseline, action: :finish_baseline
      define :finish_rewrite, action: :finish_rewrite
      define :finish_improvement, action: :finish_improvement
      define :finish_selection, action: :finish_selection
      define :finish_final_test, action: :finish_final_test
      define :rerun_skill, action: :rerun_skill, args: [:model]
      define :agree_eval, action: :agree_eval
      define :review_cases, action: :review_cases
      define :finish_build, action: :finish_build
      define :finish_eval_baseline, action: :finish_eval_baseline
      define :finish_agent_bench, action: :finish_agent_bench
      define :finish_trace_autofa, action: :finish_trace_autofa
      define :rerun_eval, action: :rerun, args: [:model]
      define :finish_rerun, action: :finish_rerun
      define :fail_rerun, action: :fail_rerun
      define :run_prime_rl_eval, action: :run_prime_rl_eval
      define :finish_prime_rl_eval, action: :finish_prime_rl_eval
      define :fail_prime_rl_eval, action: :fail_prime_rl_eval
      define :agree_environment, action: :agree_environment
      define :supply_tasks, action: :supply_tasks, args: [:tasks]
      define :generate_tasks, action: :generate_tasks, args: [:image]
      define :check_generated_tasks, action: :check_generated_tasks, args: [:tasks]
      define :accept_tasks, action: :accept_tasks
      define :refuse_tasks, action: :refuse_tasks
      define :finish_soundness, action: :finish_soundness
      define :stop_soundness, action: :stop_soundness
      define :finish_environment_baseline, action: :finish_environment_baseline
      define :open_model, action: :open_model, args: [:project_id, :material]
      define :open_codebase_rl, action: :open_codebase_rl, args: [:project_id, :material]
      define :finish_codebase_rl, action: :finish_codebase_rl

      define :open_model_from_eval,
        action: :open_model_from_eval,
        args: [:project_id, :eval_job_id]

      define :finish_model_intake, action: :finish_model_intake
      define :finish_qualify, action: :finish_qualify
      define :agree_model, action: :agree_model
      define :finish_model_baseline, action: :finish_model_baseline
      define :finish_training_package, action: :finish_training_package
      define :finish_training_plan, action: :finish_training_plan
      define :approve_training, action: :approve_training
      define :finish_training, action: :finish_training
      define :finish_model_final_test, action: :finish_model_final_test
      define :open_forecasting, action: :open_forecasting, args: [:project_id, :material]
      define :agree_forecasting, action: :agree_forecasting
      define :finish_forecast_eval, action: :finish_forecast_eval
      define :open_model_climb, action: :open_model_climb, args: [:project_id, :material]
      define :agree_model_climb, action: :agree_model_climb
      define :finish_model_climb, action: :finish_model_climb
      define :fail_job, action: :fail
      define :cancel_job, action: :cancel
      define :pause_job, action: :pause
      define :resume_job, action: :resume
      define :mark_delivered, action: :mark_delivered
      define :escalate_job, action: :escalate, args: [:reason]
      define :clear_escalation, action: :clear_escalation
    end

    resource UpliftFactory.Factory.Step do
      define :queue_step, action: :queue
    end

    resource UpliftFactory.Factory.Attempt do
      define :get_attempt, action: :read, get_by: [:id]
      define :start_attempt, action: :start
      define :spend_attempt, action: :spend, args: [:prompt_tokens, :completion_tokens]
      define :retry_attempt, action: :retry, args: [:attempt_id]
    end

    resource UpliftFactory.Factory.Artifact do
      define :build_package, action: :package, args: [:job_id]
    end
  end
end

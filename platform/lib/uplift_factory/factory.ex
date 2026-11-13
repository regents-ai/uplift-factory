defmodule UpliftFactory.Factory do
  @moduledoc """
  The factory's job engine. A project is one customer's work of one kind (a
  Skill, an eval, an environment or a model) with its own workspace on this
  machine and its own spend cap. A job takes the project's material through the
  chain one step at a time; each step runs one pinned tool as a background job
  and keeps what the tool wrote as artifacts in the workspace.

  Only the site's operators (`RegentAgents.Checks.Admin`) and the machine itself
  (`UpliftFactory.Actors.System`, which the command line and the step jobs act
  as) read or act on any of it.
  """

  use Ash.Domain

  resources do
    resource UpliftFactory.Factory.Project do
      define :open_project, action: :open, args: [:name, :kind]
      define :get_project, action: :read, get_by: [:name]
    end

    resource UpliftFactory.Factory.Job do
      define :open_job, action: :open, args: [:project_id, :material]
      define :get_job, action: :read, get_by: [:id]
      define :finish_intake, action: :finish_intake
      define :agree, action: :agree
      define :finish_baseline, action: :finish_baseline
      define :finish_improvement, action: :finish_improvement
      define :finish_final_test, action: :finish_final_test
      define :fail_job, action: :fail
      define :cancel_job, action: :cancel
    end

    resource UpliftFactory.Factory.Step do
      define :queue_step, action: :queue
    end

    resource UpliftFactory.Factory.Artifact do
      define :record_artifact, action: :record
    end
  end
end

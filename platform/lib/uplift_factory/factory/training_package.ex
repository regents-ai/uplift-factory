defmodule UpliftFactory.Factory.TrainingPackage do
  @moduledoc """
  A model job's training environment: its training cases alone packaged as a
  Prime Intellect Verifiers environment, `<project>-train`, by the Evals line's
  build (`UpliftFactory.Factory.EvalBuild`, `runners/eval_build/build.py`), run
  the same way: the package, Verifiers' own model-free check on every case and
  its wheel, without publishing it. The held-out cases are never given to it.

  Once it has run, the job moves on to its training plan
  (`UpliftFactory.Factory.TrainingPlan`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EvalBuild, Workspace}

  @impl true
  defdelegate tool, to: EvalBuild

  # The training cases, relative to the workspace, the package's name and the
  # agreed statement, which the package's README states. No case is rejected
  # here: the split took the cases the intake found usable.
  @impl true
  def inputs(job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})

    %{
      "material" => Workspace.intake(job.id, "training"),
      "rejected" => [],
      "package" => project.name <> "-train",
      "statement" => job.model_success.statement
    }
  end

  @impl true
  defdelegate args(inputs, workspace, dir), to: EvalBuild

  @impl true
  defdelegate reads(inputs), to: EvalBuild

  @impl true
  defdelegate report(dir, job, output), to: EvalBuild

  @impl true
  def finish(job), do: Factory.finish_training_package!(job, actor: %System{})
end

defmodule UpliftFactory.PlannedBaseline do
  @moduledoc """
  A Skill job agreed on the sample tasks, with its baseline planned as the
  step's run plans it (`UpliftFactory.Factory.Step.Plan`), but with Ollama's
  answer given: the model served by `weights/0`. Its attempts are made through
  their own action, each queuing its start. Running the real tools is the
  end-to-end tests' work (`chain_test.exs`).
  """

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Baseline, Measurement}
  alias UpliftFactory.Factory.Step.Run

  @skill Path.expand("../../../samples/skills/release-slug", __DIR__)
  @tasks Path.expand("../../../samples/tasks/release-slug", __DIR__)
  @weights "sha256:" <> String.duplicate("0", 64)
  @actor %System{}

  @doc "The weights the planned model is served by."
  @spec weights() :: String.t()
  def weights, do: @weights

  @doc """
  A new job of `project` at its baseline, each task asked once in each arm:
  the job, its baseline step with its plan, and the step's attempts, ordered by
  case set, case and arm.
  """
  @spec plan!(UpliftFactory.Factory.Project.t()) :: {struct(), struct(), [Attempt.t()]}
  def plan!(project) do
    job =
      project.id
      |> Factory.open_skill!(@skill, actor: @actor)
      |> Factory.finish_intake!(actor: @actor)
      |> Factory.agree_skill!(
        %{
          statement: "Each title gets its release slug.",
          learning_tasks: Path.join(@tasks, "learning"),
          unseen_tasks: Path.join(@tasks, "unseen"),
          pass_bar: 0.8,
          repeats: 1,
          agreed_by: "Ada"
        },
        actor: @actor
      )

    step = job |> Ash.load!(:steps, actor: @actor) |> Map.fetch!(:steps) |> Enum.find(&(&1.kind == :baseline))
    File.mkdir_p!(Path.join(project.workspace, Run.folder(step)))
    design = Baseline.design(step.inputs)
    served = %{step.inputs["model"] => @weights}
    {:ok, plan, attempts} = Measurement.plan(design, served, project.workspace)
    step = Ash.Seed.update!(step, %{started_at: DateTime.utc_now(), plan: plan})

    attempts
    |> Enum.map(&Map.merge(&1, %{step_id: step.id, job_id: job.id}))
    |> Ash.bulk_create!(Attempt, :plan, actor: @actor, return_errors?: true, stop_on_error?: true)

    {job, step, attempts(step)}
  end

  @doc "The step's attempts, ordered by case set, case, arm and when each was made."
  @spec attempts(struct()) :: [Attempt.t()]
  def attempts(step) do
    step
    |> Ash.load!(:attempts, actor: @actor)
    |> Map.fetch!(:attempts)
    |> Enum.sort_by(&{&1.case_set, &1.case_id, &1.arm, DateTime.to_unix(&1.inserted_at, :microsecond)})
  end
end

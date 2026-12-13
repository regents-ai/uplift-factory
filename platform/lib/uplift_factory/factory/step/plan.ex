defmodule UpliftFactory.Factory.Step.Plan do
  @moduledoc """
  Starts a measuring step (`UpliftFactory.Factory.Measuring`): plans its
  measurement and queues every attempt.

  The plan is made before the step's transaction opens, in a fresh folder for
  the step, `jobs/<job>/steps/<step>/`: the measuring tool asks Ollama which of
  the arms' models it serves (`UpliftFactory.Factory.Measurement.served/3`),
  what it printed is kept in `output.log`, and each case set's cases are listed
  (`UpliftFactory.Factory.Measurement.plan/3`).
  Then, in one transaction, the step keeps its plan and start, and one
  `UpliftFactory.Factory.Attempt` for each case, measured arm and repeat is
  made with its background job. A plan that cannot start (Ollama is not
  running, or does not serve a model the measurement needs) fails the try, and
  the step's background job tries again.
  """

  use Ash.Resource.Change

  alias Ash.Error.Unknown.UnknownError
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, Measurement, ModelBaseline, TargetEval}
  alias UpliftFactory.Factory.Step.{Kind, Run}

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&plan/1)
    |> Ash.Changeset.after_action(&queue/2)
  end

  # The step's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp plan(%{data: step} = changeset) do
    %{job: %{project: %{workspace: workspace}}} =
      Ash.load!(step, [job: :project], actor: %System{})

    dir = Path.join(workspace, Run.folder(step))
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    started_at = DateTime.utc_now()
    design = Kind.measurer(step.kind).design(step.inputs)

    if is_map(design["target_eval"]) do
      plan_target_eval(changeset, step, design, workspace, dir, started_at)
    else
      plan_measurement(changeset, step, design, workspace, dir, started_at)
    end
  end

  defp plan_target_eval(changeset, step, design, workspace, dir, started_at) do
    with {:ok, batch} <-
           TargetEval.run_batch(design, workspace, dir,
             job_id: step.job_id,
             step_id: step.id,
             step_kind: step.kind
           ),
         {:ok, plan, finished_attempts} <-
           TargetEval.build_plan_and_attempts(design, batch, workspace) do
      changeset
      |> Ash.Changeset.force_change_attributes(%{started_at: started_at, plan: plan})
      |> Ash.Changeset.put_context(:batch_attempts, finished_attempts)
    else
      {:error, reason} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: reason))
    end
  end

  defp plan_measurement(changeset, step, design, workspace, dir, started_at) do
    with {:ok, source} <- prepare(step, dir),
         {:ok, served} <- Measurement.served(design, workspace, dir),
         :ok <- check_source(step, source, served),
         {:ok, plan, attempts} <- Measurement.plan(design, served, workspace) do
      plan = if source, do: Map.put(plan, "model_source", source), else: plan

      changeset
      |> Ash.Changeset.force_change_attributes(%{started_at: started_at, plan: plan})
      |> Ash.Changeset.put_context(:attempts, attempts)
    else
      {:error, reason} ->
        Ash.Changeset.add_error(changeset, UnknownError.exception(error: reason))
    end
  end

  defp prepare(%{kind: :model_baseline, inputs: inputs}, dir),
    do: ModelBaseline.prepare(inputs, dir)

  defp prepare(_step, _dir), do: {:ok, nil}

  defp check_source(%{kind: :model_baseline}, source, served),
    do: ModelBaseline.check_source(source, served)

  defp check_source(_step, _source, _served), do: :ok

  defp queue(%{context: %{batch_attempts: attempts}}, step) do
    attempts
    |> Enum.map(&Map.merge(&1, %{step_id: step.id, job_id: step.job_id}))
    |> Ash.bulk_create!(Attempt, :record_batch,
      actor: %System{},
      return_errors?: true,
      stop_on_error?: true
    )

    AshOban.run_trigger(step, :complete)
    {:ok, step}
  end

  defp queue(%{context: %{attempts: attempts}}, step) do
    attempts
    |> Enum.map(&Map.merge(&1, %{step_id: step.id, job_id: step.job_id}))
    |> Ash.bulk_create!(Attempt, :plan,
      actor: %System{},
      return_errors?: true,
      stop_on_error?: true
    )

    {:ok, step}
  end
end

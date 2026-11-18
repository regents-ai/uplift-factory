defmodule UpliftFactory.Factory.Step.Complete do
  @moduledoc """
  Completes a measuring step once every one of its attempts has finished or
  been cancelled: its report, totals and chance test come from the latest
  attempt at each case, arm and repeat (`UpliftFactory.Factory.Attempt`,
  `latest`), never from a tool's own sums.

  It runs in the step's transaction with the step's row locked, which a retry
  also takes (`UpliftFactory.Factory.Attempt.Retry`); an attempt still queued
  or running then means the completion no longer applies, and its background
  job stops. When a latest attempt ended in an error the measurement cannot
  stand: the step finishes with that error and its job fails, as a step whose
  tool failed does. So does a model whose weights changed between attempts.

  Otherwise the step's kind writes its report from the attempts into the
  step's folder and gives its summary (`c:UpliftFactory.Factory.Measuring.report/3`),
  every file in the folder, each attempt's among them, gets an
  `UpliftFactory.Factory.Artifact` record, and the job moves on. If the kind
  refuses the measurement, the step keeps its reason and the job fails.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias AshOban.Errors.TriggerNoLongerApplies
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{Attempt, Measurement, Workspace}
  alias UpliftFactory.Factory.Step.{Fail, Kind, Run}

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_action(&complete/1)
    |> Ash.Changeset.after_action(&finish/2)
  end

  defp complete(%{data: step} = changeset) do
    step_id = step.id

    attempts =
      Attempt
      |> Ash.Query.filter(step_id == ^step_id and latest)
      |> Ash.read!(actor: %System{})

    errored = Enum.filter(attempts, &(&1.outcome == :error))

    cond do
      Enum.any?(attempts, &(&1.state in [:queued, :running])) ->
        Ash.Changeset.add_error(changeset, TriggerNoLongerApplies.exception([]))

      errored != [] ->
        stop(changeset, errored(errored, attempts))

      true ->
        case Measurement.weights(attempts) do
          {:ok, weights} ->
            report(changeset, %Measurement{plan: step.plan, attempts: attempts, weights: weights})

          {:error, reason} ->
            stop(changeset, reason)
        end
    end
  end

  # The step's folder is built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp report(%{data: step} = changeset, measurement) do
    %{job: %{project: %{workspace: workspace}} = job} =
      Ash.load!(step, [job: [:project, :steps]], actor: %System{})

    kind = Kind.measurer(step.kind)
    dir = Path.join(workspace, Run.folder(step))

    case kind.report(dir, job, measurement) do
      {:ok, summary, report} ->
        changeset
        |> Ash.Changeset.force_change_attributes(%{
          finished_at: DateTime.utc_now(),
          summary: summary
        })
        |> Ash.Changeset.put_context(:complete, %{
          job: job,
          kind: kind,
          artifacts: Run.artifacts(step, Workspace.files(dir), report, dir)
        })

      {:error, reason} ->
        stop(changeset, reason)
    end
  end

  defp stop(changeset, reason) do
    changeset
    |> Ash.Changeset.force_change_attributes(%{
      finished_at: DateTime.utc_now(),
      summary: %{"error" => reason}
    })
    |> Ash.Changeset.put_context(:complete, :stopped)
  end

  defp errored([first | _rest] = errored, attempts) do
    "#{length(errored)} of #{length(attempts)} attempts ended in an error; " <>
      "#{first.case_set} #{first.case_id}, #{first.arm}, repeat #{first.repeat}: #{first.error_message}"
  end

  defp finish(%{context: %{complete: :stopped}}, step) do
    %{job: job} = Ash.load!(step, :job, actor: %System{})
    Fail.fail_job(job)
    {:ok, step}
  end

  defp finish(%{context: %{complete: %{job: job, kind: kind, artifacts: artifacts}}}, step) do
    Run.record!(artifacts)
    kind.finish(job)
    {:ok, step}
  end
end

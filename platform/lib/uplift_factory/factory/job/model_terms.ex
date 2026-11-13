defmodule UpliftFactory.Factory.Job.ModelTerms do
  @moduledoc """
  A model job's success is agreed only on cases its qualification found fit
  (`UpliftFactory.Factory.Qualify`), only with a split that leaves enough
  cases on both sides by the qualification's own thresholds, and only with a
  reference model other than the candidate. Cases that are not fit are fixed
  and taken in as a new job.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Job.AgreeModel
  alias UpliftFactory.Factory.Qualify

  @impl true
  def validate(%{data: job} = changeset, _opts, _context) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    with :ok <- models(changeset) do
      case Enum.find(steps, &(&1.kind == :qualify)) do
        %{summary: %{"fit" => true, "facts" => %{"cases" => cases}}} ->
          split(cases, Ash.Changeset.get_argument(changeset, :held_out))

        _not_fit ->
          {:error,
           message: "The qualification found these cases not fit; fix them and take them in again"}
      end
    end
  end

  defp models(changeset) do
    if Ash.Changeset.get_argument(changeset, :candidate_model) ==
         Ash.Changeset.get_argument(changeset, :reference_model),
       do:
         {:error,
          field: :reference_model,
          message: "The reference model must be another model than the candidate"},
       else: :ok
  end

  defp split(cases, share) do
    held_out = AgreeModel.held_out_count(cases, share)
    training = cases - held_out

    %{"min_training_cases" => min_training, "min_held_out_cases" => min_held_out} =
      Qualify.thresholds()

    if training >= min_training and held_out >= min_held_out,
      do: :ok,
      else:
        {:error,
         field: :held_out,
         message:
           "Holding out #{held_out} of #{cases} cases leaves #{training} for training; " <>
             "training needs at least #{min_training} and the held-out measurement at least #{min_held_out}"}
  end
end

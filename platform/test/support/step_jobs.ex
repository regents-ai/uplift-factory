defmodule UpliftFactory.StepJobs do
  @moduledoc """
  Runs a factory step inside a test as its background jobs would, one after
  another in the test's own process: a tool's step its one run; a measuring
  step (`UpliftFactory.Factory.Measuring`) its plan, then each attempt's start
  and run, then its completion.
  """

  import ExUnit.Assertions, only: [assert: 1]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Attempt
  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Factory.Step.Kind

  @doc "Runs `step` to its end."
  @spec run!(Step.t()) :: :ok
  def run!(%Step{} = step) do
    perform(Step.Workers.Run, step)

    if step.kind in Kind.measuring() do
      for attempt <- Ash.load!(step, :attempts, actor: %System{}).attempts do
        assert {:ok, %Attempt{}} = perform(Attempt.Workers.Start, attempt)
        assert {:ok, %Attempt{}} = perform(Attempt.Workers.Run, attempt)
      end

      assert {:ok, %Step{}} = perform(Step.Workers.Complete, step)
    end

    :ok
  end

  defp perform(worker, %{id: id, job_id: job_id}) do
    Oban.Testing.perform_job(worker, %{"primary_key" => %{"id" => id}, "job_id" => job_id},
      repo: UpliftFactory.Repo,
      prefix: "uplift_factory_app"
    )
  end
end

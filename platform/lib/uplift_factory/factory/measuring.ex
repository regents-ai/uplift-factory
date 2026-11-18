defmodule UpliftFactory.Factory.Measuring do
  @moduledoc """
  A step kind that measures a model (`UpliftFactory.Factory.Step.Kind.measuring/0`).
  Its step does not run one tool once: it plans the measurement
  (`UpliftFactory.Factory.Step.Plan`), one `UpliftFactory.Factory.Attempt` for
  each case, arm and repeat, each its own background job; once every attempt
  has finished, the step sums them into its report
  (`UpliftFactory.Factory.Step.Complete`) and its job moves on.
  `UpliftFactory.Factory.Measurement` holds what every measurement shares.
  """

  alias UpliftFactory.Factory.{Job, Measurement}
  alias UpliftFactory.Runner.Tool

  @doc "The pinned tool the step's attempts run, `UpliftFactory.Factory.Measurement.tool/0`."
  @callback tool() :: Tool.t()

  @doc """
  The step's inputs, taken from its job when the step is queued: paths relative
  to the workspace, and the settings the measurement runs with.
  """
  @callback inputs(Job.t()) :: map()

  @doc "What the step measures, from its `inputs`."
  @callback design(inputs :: map()) :: Measurement.design()

  @doc """
  Writes the measurement's report into `dir`, the step's folder, from its
  attempts, and gives the step's summary and the report's file name. `job` is
  the step's job, with its project and steps. Gives an error instead if the
  measurement cannot stand.
  """
  @callback report(dir :: Path.t(), job :: Job.t(), Measurement.t()) ::
              {:ok, map(), String.t()} | {:error, String.t()}

  @doc "Moves the step's job on, once the step has its report."
  @callback finish(Job.t()) :: Job.t()
end

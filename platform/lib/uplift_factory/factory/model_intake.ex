defmodule UpliftFactory.Factory.ModelIntake do
  @moduledoc """
  A model job's intake step: the Evals line's check of the cases it took in
  (`UpliftFactory.Factory.CaseCheck`, `runners/eval_build/check.py`), run the
  same way on the same material, whether it came from an eval folder or from a
  reported eval job. Once it has run, the job moves on to its qualification
  (`UpliftFactory.Factory.Qualify`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.CaseCheck

  @impl true
  defdelegate tool, to: CaseCheck

  @impl true
  defdelegate inputs(job), to: CaseCheck

  @impl true
  defdelegate args(inputs, workspace, dir), to: CaseCheck

  @impl true
  defdelegate reads(inputs), to: CaseCheck

  @impl true
  defdelegate report(dir, job, output), to: CaseCheck

  @impl true
  def finish(job), do: Factory.finish_model_intake!(job, actor: %System{})
end

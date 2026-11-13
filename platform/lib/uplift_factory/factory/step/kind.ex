defmodule UpliftFactory.Factory.Step.Kind do
  @moduledoc """
  What a step of each kind does: the pinned tool it runs and with what
  arguments, how it reads what the tool wrote, and how its job moves on once it
  has. Each kind the step's `kind` attribute allows is one module (`module/1`);
  `UpliftFactory.Factory.Step.Run` runs any of them the same way.

  - `:skill_check`, `UpliftFactory.Factory.SkillCheck`: a Skill's intake.
  - `:baseline`, `UpliftFactory.Factory.Baseline`: the agreed tasks, without and
    with the Skill.
  """

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Baseline, Job, SkillCheck}
  alias UpliftFactory.Runner.Tool

  @kinds %{skill_check: SkillCheck, baseline: Baseline}

  @doc "The pinned tool the step runs."
  @callback tool() :: Tool.t()

  @doc "The tool's arguments for the step's `inputs`, reading from `workspace` and writing into `dir`."
  @callback args(inputs :: map(), workspace :: Path.t(), dir :: Path.t()) :: [String.t()]

  @doc """
  Reads the report the tool wrote into `dir` and gives the step's summary and the
  report's file name, or, when there is none, why the step failed, from the tool's
  `output` where it says.
  """
  @callback report(dir :: Path.t(), workspace :: Path.t(), output :: String.t()) ::
              {:ok, map(), String.t()} | {:error, String.t()}

  @doc "Moves the step's job on, once the step has run."
  @callback finish(Job.t()) :: Job.t()

  @doc "The module of the kind named `kind`."
  @spec module(atom()) :: module()
  def module(kind), do: Map.fetch!(@kinds, kind)

  @doc "Queues a step of `kind` with `inputs` for the job `job_id`, as the machine."
  @spec queue!(atom(), String.t(), map()) :: UpliftFactory.Factory.Step.t()
  def queue!(kind, job_id, inputs) do
    tool = module(kind).tool()

    Factory.queue_step!(
      %{
        job_id: job_id,
        kind: kind,
        tool: tool.name,
        tool_version: tool.version,
        costs_money: tool.costs_money,
        inputs: inputs
      },
      actor: %System{}
    )
  end
end

defmodule UpliftFactory.Factory.Step.Kind do
  @moduledoc """
  What a step of each kind does: what it takes from its job, the pinned tool it
  runs and with what arguments, how it reads what the tool wrote, and how its
  job moves on once it has. Each kind the step's `kind` attribute allows is one
  module (`module/1`); `UpliftFactory.Factory.Step.Run` runs any of them that
  runs its tool once (`runner/1`) the same way. The kinds that measure a model
  (`measuring/0`, `measurer/1`) are `UpliftFactory.Factory.Measuring` instead:
  their steps plan one attempt for each case, arm and repeat, and sum the
  attempts once they have finished.

  - `:skill_check`, `UpliftFactory.Factory.SkillCheck`: a Skill's intake.
  - `:scoring_check`, `UpliftFactory.Factory.ScoringCheck`: each of a Skill
    job's cases scored with its known-good and its wrong answer, no model.
  - `:baseline`, `UpliftFactory.Factory.Baseline`: the working cases, without
    and with the Skill.
  - `:rewrite`, `UpliftFactory.Factory.Rewrite`: one plain rewrite of the
    Skill, with its working-case failures in view.
  - `:improvement`, `UpliftFactory.Factory.Improvement`: SkillOpt's revision,
    learnt from the working cases alone.
  - `:selection`, `UpliftFactory.Factory.Selection`: the original and the two
    revisions on the selection cases, and the one the agreed rule selects.
  - `:final_test`, `UpliftFactory.Factory.FinalTest`: the selected Skill and
    the original on the final cases, once, and the job's report.
  - `:skill_rerun`, `UpliftFactory.Factory.SkillRerun`: a reported Skill
    job's selected Skill measured again on the selection cases.
  - `:case_check`, `UpliftFactory.Factory.CaseCheck`: an eval's intake.
  - `:eval_build`, `UpliftFactory.Factory.EvalBuild`: the eval's cases
    packaged as a Verifiers environment.
  - `:eval_baseline`, `UpliftFactory.Factory.EvalBaseline`: the environment
    run against the model, and the job's report.
  - `:eval_rerun`, `UpliftFactory.Factory.EvalRerun`: a reported eval's
    environment measured again, beside its baseline.
  - `:source_check`, `UpliftFactory.Factory.SourceCheck`: an environment's
    intake.
  - `:task_check`, `UpliftFactory.Factory.TaskCheck`: the tasks supplied for an
    environment, checked in Harbor's format.
  - `:task_generation`, `UpliftFactory.Factory.TaskGeneration`: Harbor tasks
    built from an explicit list of CSV examples.
  - `:soundness`, `UpliftFactory.Factory.Soundness`: each task run with its
    known-good solution and with nothing, in Harbor's own trials.
  - `:environment_baseline`, `UpliftFactory.Factory.EnvironmentBaseline`: the
    sound tasks attempted with one reply from the model, and the job's report.
  - `:model_intake`, `UpliftFactory.Factory.ModelIntake`: a model job's intake,
    the Evals line's check of its cases.
  - `:qualify`, `UpliftFactory.Factory.Qualify`: whether the cases are fit to
    train and measure a small model on.
  - `:model_baseline`, `UpliftFactory.Factory.ModelBaseline`: the candidate and
    reference models on the held-out cases, before training.
  - `:training_package`, `UpliftFactory.Factory.TrainingPackage`: the training
    cases alone, packaged as a Verifiers environment.
  - `:training_plan`, `UpliftFactory.Factory.TrainingPlan`: the prime-rl
    settings and training data, checked but not run, and the report that
    waits for a person to approve training.
  - `:training`, `UpliftFactory.Factory.Training`: a LoRA adapter trained on
    this Mac on the plan, and the trained model served by Ollama.
  - `:model_final_test`, `UpliftFactory.Factory.ModelFinalTest`: the trained
    model on the held-out cases, beside the baseline, and the job's report.
  """

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    AgentBench,
    Baseline,
    CaseCheck,
    CodebaseRl,
    EnvironmentBaseline,
    EvalBaseline,
    EvalBuild,
    EvalPrimeRl,
    EvalRerun,
    FinalTest,
    ForecastEval,
    ForecastIntake,
    Improvement,
    Job,
    ModelBaseline,
    ModelClimbGpu,
    ModelClimbIntake,
    ModelClimbLocal,
    ModelFinalTest,
    ModelIntake,
    Qualify,
    Rewrite,
    ScoringCheck,
    Selection,
    SkillCheck,
    SkillRerun,
    Soundness,
    SourceCheck,
    SpendJournal,
    TaskCheck,
    TaskGeneration,
    TraceAutoFA,
    Training,
    TrainingGpu,
    TrainingPackage,
    TrainingPlan
  }

  alias UpliftFactory.Runner.{Tool, Uv}

  # The kinds whose step runs its tool once, and the kinds that measure a model.
  @runs %{
    skill_check: SkillCheck,
    scoring_check: ScoringCheck,
    rewrite: Rewrite,
    improvement: Improvement,
    skill_colab: UpliftFactory.Factory.SkillColab,
    managed_search: UpliftFactory.Factory.ManagedSearch,
    case_check: CaseCheck,
    eval_build: EvalBuild,
    eval_prime_rl: EvalPrimeRl,
    agent_bench: AgentBench,
    trace_autofa: TraceAutoFA,
    source_check: SourceCheck,
    task_check: TaskCheck,
    task_generation: TaskGeneration,
    soundness: Soundness,
    model_intake: ModelIntake,
    qualify: Qualify,
    training_package: TrainingPackage,
    training_plan: TrainingPlan,
    training: Training,
    training_gpu: TrainingGpu,
    codebase_rl: CodebaseRl,
    forecast_intake: ForecastIntake,
    forecast_eval: ForecastEval,
    model_climb_intake: ModelClimbIntake,
    model_climb_local: ModelClimbLocal,
    model_climb_gpu: ModelClimbGpu
  }

  @measures %{
    baseline: Baseline,
    selection: Selection,
    final_test: FinalTest,
    skill_rerun: SkillRerun,
    eval_baseline: EvalBaseline,
    eval_rerun: EvalRerun,
    environment_baseline: EnvironmentBaseline,
    model_baseline: ModelBaseline,
    model_final_test: ModelFinalTest
  }

  @doc "The pinned tool the step runs."
  @callback tool() :: Tool.t()

  @doc """
  The step's inputs, taken from its job when the step is queued: paths relative
  to the workspace, and the settings the tool runs with.
  """
  @callback inputs(Job.t()) :: map()

  @doc "The tool's arguments for the step's `inputs`, reading from `workspace` and writing into `dir`."
  @callback args(inputs :: map(), workspace :: Path.t(), dir :: Path.t()) :: [String.t()]

  @doc """
  What the tool may read inside the workspaces, from the step's `inputs`: paths
  relative to the workspace. Besides them it reads and writes its own folder,
  and nothing else there (`UpliftFactory.Runner`).
  """
  @callback reads(inputs :: map()) :: [Path.t()]

  @doc """
  Reads the report the tool wrote into `dir` and gives the step's summary and the
  report's file name, or, when there is none, why the step failed, from the tool's
  `output` where it says. `job` is the step's job, with its project and steps.
  """
  @callback report(dir :: Path.t(), job :: Job.t(), output :: String.t()) ::
              {:ok, map(), String.t()} | {:error, String.t()}

  @doc "Moves the step's job on, once the step has run."
  @callback finish(Job.t()) :: Job.t()

  @doc "The module of the kind named `kind`, of either sort."
  @spec module(atom()) :: module()
  def module(kind), do: Map.fetch!(kinds(), kind)

  @doc "The module of the kind named `kind`, whose step runs its tool once."
  @spec runner(atom()) :: module()
  def runner(kind), do: Map.fetch!(@runs, kind)

  @doc "The module of the kind named `kind`, which measures a model (`UpliftFactory.Factory.Measuring`)."
  @spec measurer(atom()) :: module()
  def measurer(kind), do: Map.fetch!(@measures, kind)

  @doc "The kinds whose steps measure a model through attempts (`UpliftFactory.Factory.Measuring`)."
  @spec measuring() :: [atom()]
  def measuring, do: Map.keys(@measures)

  @doc """
  The longest a factory background job runs, in milliseconds: the longest any
  kind's tool may run, the time a tool stopped at its limit has before it is
  killed (`UpliftFactory.Runner.Uv.stop_within/0`), and a minute for the job's
  own work around its tool.
  """
  @spec longest_run() :: pos_integer()
  def longest_run do
    longest = kinds() |> Map.values() |> Enum.map(& &1.tool().time_limit) |> Enum.max()
    longest + Uv.stop_within() + :timer.minutes(1)
  end

  @doc "Why a run of `tool` stopped: it ran past its time limit."
  @spec timed_out(Tool.t()) :: String.t()
  def timed_out(tool),
    do: "#{tool.name} ran past its time limit of #{div(tool.time_limit, 1000)} seconds"

  @doc "The last line `tool` printed, which says why it wrote no report: what is missing, or the error it raised."
  @spec last_line(String.t(), Tool.t()) :: String.t()
  def last_line(output, tool) do
    output
    |> String.split("\n", trim: true)
    |> List.last("#{tool.name} wrote no report and printed nothing")
  end

  @doc """
  Queues a step of `kind` with `inputs` for the job `job_id`, as the machine:
  one with an estimate above nothing costs money
  (`UpliftFactory.Factory.SpendJournal.estimate/2`).
  """
  @spec queue!(atom(), String.t(), map()) :: UpliftFactory.Factory.Step.t()
  def queue!(kind, job_id, inputs) do
    mod = module(kind)
    tool = if function_exported?(mod, :tool, 1), do: mod.tool(inputs), else: mod.tool()
    estimate = SpendJournal.estimate(kind, inputs)

    Factory.queue_step!(
      %{
        job_id: job_id,
        kind: kind,
        tool: tool.name,
        tool_version: tool.version,
        costs_money: Decimal.gt?(estimate, 0),
        estimate_cents: estimate,
        inputs: inputs
      },
      actor: %System{}
    )
  end

  # Merged when called: read in the module's body, the two maps would make this
  # module depend at compile time on every kind's module.
  defp kinds, do: Map.merge(@runs, @measures)
end

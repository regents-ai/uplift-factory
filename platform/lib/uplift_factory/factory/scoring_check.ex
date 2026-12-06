defmodule UpliftFactory.Factory.ScoringCheck do
  @moduledoc """
  A Skill job's check of its cases' scoring, before any baseline counts
  (`runners/measure/score_check.py`): every case of its working, selection
  and final sets scored, with no model, by the scorer every Skill measurement
  uses. A case's known-good answer must score as passing, and both an empty
  reply and its plausible wrong answer as failing; a case with no wrong answer
  cannot be checked. It runs in the measuring environment, with no network,
  and needs no model and no key.

  Cases that fail are a finished step, not a failed one: the step's summary
  names each case with its set and what is wrong with it, and the job waits
  for an operator to fix or drop them (`:revise_cases`), which queues the
  check again. Once every case passes, the job goes on to its baseline
  (`UpliftFactory.Factory.Baseline`). The report, `scoring.json`, keeps every
  case's result.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{ManagedOrder, SkillTerms}
  alias UpliftFactory.Factory.Step.Kind

  require ManagedOrder
  alias UpliftFactory.Runner.{Tool, Uv}

  # The measuring environment, whose scorer every Skill measurement uses.
  @tool %Tool{
    name: "verifiers",
    version: "0.5.0",
    command: "python",
    environment: "measure",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @sets ~w(working selection final)
  @report "scoring.json"

  @impl true
  def tool, do: @tool

  # Each set's folder of cases, relative to the workspace, plus the agreed scorer.
  @impl true
  def inputs(job) do
    @sets
    |> Map.new(&{&1, SkillTerms.folder(job.id, String.to_existing_atom(&1))})
    |> Map.put("scorer", Atom.to_string(job.success.scorer || :exact))
  end

  @impl true
  def args(inputs, workspace, _dir) do
    scorer =
      if inputs["scorer"] in ["brier", "crps"],
        do: ["--scorer", inputs["scorer"]],
        else: []

    [@tool |> Uv.environment() |> Path.join("score_check.py")] ++
      Enum.flat_map(@sets, &["--set", &1, Path.join(workspace, inputs[&1])]) ++
      scorer ++
      ["--report", @report]
  end

  @impl true
  def reads(inputs), do: Enum.map(@sets, &inputs[&1])

  # The report names cases by their ids, never by their paths.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        %{"scorer" => scorer, "sets" => sets, "cases" => cases} = Jason.decode!(json)
        failing = Enum.filter(cases, &(&1["problems"] != []))
        {:ok, %{"scorer" => scorer, "sets" => sets, "failing" => failing}, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  # The step has just recorded its summary in this transaction.
  @impl true
  def finish(job) do
    case failing(job) do
      [] ->
        Factory.finish_scoring_check!(job, actor: %System{})

      _failing when ManagedOrder.is_managed_skill_offer(job.runbook.skills_pilot_offer) ->
        Factory.fail_job!(job, actor: %System{})

      _failing ->
        Factory.refuse_cases!(job, actor: %System{})
    end
  end

  @doc "The cases the job's latest scoring check failed, each with its set and problems."
  @spec failing(Factory.Job.t()) :: [map()]
  def failing(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    steps
    |> Enum.filter(&(&1.kind == :scoring_check))
    |> Enum.max_by(& &1.inserted_at, DateTime)
    |> then(& &1.summary["failing"])
  end
end

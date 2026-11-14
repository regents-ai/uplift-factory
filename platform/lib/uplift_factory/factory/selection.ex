defmodule UpliftFactory.Factory.Selection do
  @moduledoc """
  A Skill's selection step: the three candidates, each on the selection cases,
  which no earlier step measured or learnt from: the Skill as it arrived
  (`original`), the plain rewrite (`rewrite`, `UpliftFactory.Factory.Rewrite`)
  and SkillOpt's revision (`skillopt`, `UpliftFactory.Factory.Improvement`).
  Each case is asked the agreed number of times with each, one attempt at a
  time, with the settings every measurement shares, against the same model
  (`UpliftFactory.Factory.Measurement`). It needs no key and costs nothing.

  It chooses by the rule agreed with the job's success, before anything ran
  (`UpliftFactory.Factory.SkillTerms`): the candidate that solves the most
  attempts is selected, a tie going to the original, then the rewrite, then
  SkillOpt's revision. When neither revision solves more than the original,
  the original is selected and the job goes on. The step's summary keeps each
  candidate's solved attempts, the comparisons between them, how many
  attempts at each case each solved, the candidates in the rule's order, and
  the one selected with its folder; `selection.json` keeps every reply. Once
  it has run, the job moves on to its one final test
  (`UpliftFactory.Factory.FinalTest`).
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Measurement, Rewrite, SkillTerms, Workspace}
  alias UpliftFactory.Factory.Step.Run

  @report "selection.json"
  @set "selection"

  @impl true
  def tool, do: Measurement.tool()

  # The selection cases and each candidate's folder, relative to the workspace,
  # the candidates in the rule's order, the repeats, and the model and its
  # address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})

    %{
      "set" => SkillTerms.folder(job.id, :selection),
      "candidates" => job.skill_terms.candidates,
      "skills" => Map.new(job.skill_terms.candidates, &{&1, skill(&1, job.id, steps)}),
      "repeats" => job.success.repeats,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def design(inputs) do
    %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "sets" => [Measurement.tasks(@set, inputs["set"])],
      "arms" =>
        Enum.map(
          inputs["candidates"],
          &Measurement.arm(&1, inputs["model"], skill: inputs["skills"][&1])
        )
    }
  end

  # The report names no paths but the selected Skill's folder, relative to the workspace.
  @impl true
  def report(dir, job, %Measurement{plan: plan} = measurement) do
    candidates = job.skill_terms.candidates
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    selected = select(measured, candidates)

    choice = %{
      "candidates" => candidates,
      "selected" => selected,
      "skill" => Enum.find(plan["arms"], &(&1["name"] == selected))["skill"]
    }

    measured = Map.merge(measured, choice)
    Measurement.write!(dir, @report, measured)
    {:ok, measured |> Measurement.summary() |> Map.merge(choice), @report}
  end

  @impl true
  def finish(job), do: Factory.finish_selection!(job, actor: %System{})

  @doc """
  The candidate the rule selects from `measured`: the one with the most solved
  attempts at the selection cases, a tie going to the earliest in `candidates`.
  """
  @spec select(map(), [String.t()]) :: String.t()
  def select(measured, candidates) do
    Enum.reduce(candidates, fn candidate, best ->
      if count(measured, candidate) > count(measured, best), do: candidate, else: best
    end)
  end

  @doc ~S|A candidate's solved attempts at the selection cases: "12 of 30 attempts (40.0%)".|
  @spec solved(map(), String.t()) :: String.t()
  def solved(summary, candidate), do: Measurement.solved(summary, candidate, @set)

  @doc "The comparison of `candidate` against `reference` at the selection cases."
  @spec comparison(map(), String.t(), String.t()) :: map()
  def comparison(summary, reference, candidate),
    do: Measurement.comparison(summary, @set, reference, candidate)

  @doc """
  The folder of the job `job_id`'s candidate named `candidate`, relative to the
  workspace, from its steps `steps`.
  """
  @spec skill(String.t(), String.t(), [struct()]) :: Path.t()
  def skill("original", job_id, _steps), do: Workspace.intake(job_id, "skill")

  def skill("rewrite", _job_id, steps),
    do: Path.join(Run.folder(step(steps, :rewrite)), Rewrite.folder())

  def skill("skillopt", _job_id, steps),
    do: Path.join(Run.folder(step(steps, :improvement)), Improvement.candidate())

  defp step(steps, kind), do: Enum.find(steps, &(&1.kind == kind))

  defp count(measured, candidate), do: measured["arms"][candidate][@set]["solved"]
end

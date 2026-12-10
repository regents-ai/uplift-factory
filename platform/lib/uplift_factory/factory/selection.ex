defmodule UpliftFactory.Factory.Selection do
  @moduledoc """
  A Skill's selection step: the three candidates, each on the selection cases,
  which no earlier step measured or learnt from: the Skill as it arrived
  (`original`), the plain rewrite (`rewrite`, `UpliftFactory.Factory.Rewrite`)
  and SkillOpt's revision (`skillopt`, `UpliftFactory.Factory.Improvement`).
  Each case is asked the agreed number of times with each, one attempt at a
  time, with the settings every measurement shares, against the same model
  (`UpliftFactory.Factory.Measurement`). It needs no key and costs nothing.

  A revision that copied the working cases' prompts or answers is refused
  (`UpliftFactory.Factory.CopiedCases`) and not measured; with both refused,
  the original is measured alone. It chooses among the rest by the rule
  agreed with the job's success, before anything ran
  (`UpliftFactory.Factory.SkillTerms`): the candidate that solves the most
  attempts is selected, a tie going to the original, then the rewrite, then
  SkillOpt's revision. When no revision solves more than the original, the
  original is selected and the job goes on. The step's summary keeps each
  candidate's solved attempts, the comparisons between them, how many
  attempts at each case each solved, the candidates measured in the rule's
  order, those refused, and the one selected with its folder;
  `selection.json` keeps every reply. Once
  it has run, the job moves on to its one final test
  (`UpliftFactory.Factory.FinalTest`).
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    CopiedCases,
    Improvement,
    Measurement,
    Rewrite,
    SkillTerms,
    TargetProfile,
    Workspace
  }

  alias UpliftFactory.Factory.Step.Run

  @report "selection.json"
  @set "selection"

  @impl true
  def tool, do: Measurement.tool()

  # The selection cases and each candidate's folder, relative to the workspace,
  # the candidates not refused in the rule's order, the repeats, and the model
  # and its address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    candidates = Enum.reject(job.skill_terms.candidates, &refused?(&1, steps))
    target_eval = TargetProfile.certifying_target_for_job(job, ollama)

    base = %{
      "set" => SkillTerms.folder(job.id, :selection),
      "candidates" => candidates,
      "skills" => Map.new(candidates, &{&1, skill(&1, job.id, steps)}),
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "model" => (target_eval && target_eval["model"]) || ollama[:model],
      "ollama" => ollama[:address]
    }

    if is_map(target_eval), do: Map.put(base, "target_eval", target_eval), else: base
  end

  @impl true
  def design(inputs) do
    base = %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "scorer" => inputs["scorer"] || "exact",
      "sets" => [Measurement.tasks(@set, inputs["set"])],
      "arms" =>
        Enum.map(
          inputs["candidates"],
          &Measurement.arm(&1, inputs["model"], skill: inputs["skills"][&1])
        )
    }

    if is_map(inputs["target_eval"]),
      do: Map.put(base, "target_eval", inputs["target_eval"]),
      else: base
  end

  # The report names no paths but the selected Skill's folder, relative to the workspace.
  @impl true
  def report(dir, job, %Measurement{plan: plan} = measurement) do
    candidates = Enum.map(plan["arms"], & &1["name"])
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    selected = select(measured, candidates)

    choice = %{
      "candidates" => candidates,
      "refused" => job.skill_terms.candidates -- candidates,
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

  def skill("colab", _job_id, steps),
    do: Path.join(Run.folder(step(steps, :skill_colab)), Improvement.candidate())

  def skill("skillopt", _job_id, steps),
    do: Path.join(Run.folder(step(steps, :improvement)), Improvement.candidate())

  defp step(steps, kind), do: Enum.find(steps, &(&1.kind == kind))

  # A revision that copied the working cases is not a candidate.
  defp refused?("colab", steps) do
    summary = step(steps, :skill_colab).summary
    summary["changed"] == false or CopiedCases.refused?(summary)
  end

  defp refused?("original", _steps), do: false
  defp refused?("rewrite", steps), do: CopiedCases.refused?(step(steps, :rewrite).summary)

  defp refused?("skillopt", steps),
    do: CopiedCases.refused?(step(steps, :improvement).summary)

  defp count(measured, candidate) do
    if measured["scorer"] in ["brier", "crps"] do
      measured["arms"][candidate][@set]["score"]
    else
      measured["arms"][candidate][@set]["solved"]
    end
  end
end

defmodule UpliftFactory.Factory.FinalTest do
  @moduledoc """
  A Skill job's one final test: the Skill its selection chose and the Skill as
  it arrived, each on the final cases, which no earlier step measured, learnt
  from or chose with. Each case is asked the agreed number of times with each,
  one attempt at a time, with the settings every measurement shares, against
  the same model, and the two are compared (`UpliftFactory.Factory.Measurement`).
  When the selection kept the original, it alone is measured. It needs no key
  and costs nothing. A job has one final test: its state moves on only once,
  from its selection, and nothing measures the final cases after it. To change
  the Skill or improve it again is a new job, with fresh final cases.

  The verdict follows the rule agreed with the job's success
  (`UpliftFactory.Factory.SkillTerms`): improved when the selected revision
  solved more attempts than the original by more than chance (the chance
  test's p value below the agreed level), inconclusive within chance, and not
  improved when the original was kept or the revision did worse by more than
  chance. The pass bar is met when the selected Skill solves at least the
  agreed share of its attempts. The step's summary keeps both scores, the
  comparison, how many attempts at each case each solved, the cases the
  selected Skill solved fewer of than the original (`regressions`), the
  verdict, the pass bar and whether it was met; `final_test.json` keeps every
  reply, and each attempt's folder every message.

  Then it writes the job's report for the customer, `report.md`: what success
  was agreed to mean, the cases and their split, their scoring check and every
  revision, the baseline, the candidates and any refused for copying the
  working cases, the selection and its rule, the final test case by case with
  its regressions and chance test, the verdict and the pass bar, what the
  job's measurements and revisions used, the tools' and the model's versions,
  that a new job with fresh final cases is needed to change the Skill or
  improve it again, and that it is a Techtree-run evaluation, not an
  independent audit. Once it has run, the job is `reported`.
  """

  @behaviour UpliftFactory.Factory.Measuring

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    Attempt,
    CopiedCases,
    Measurement,
    Selection,
    SkillTerms,
    Workspace
  }

  @measured "final_test.json"
  @report "report.md"
  @set "final"

  @impl true
  def tool, do: Measurement.tool()

  # The final cases, the Skill the job took in and the selected Skill's name and
  # folder, relative to the workspace, the repeats, and the model and its
  # address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    %{summary: selection} = Enum.find(steps, &(&1.kind == :selection))

    %{
      "set" => SkillTerms.folder(job.id, :final),
      "original" => Workspace.intake(job.id, "skill"),
      "selected" => selection["selected"],
      "skill" => selection["skill"],
      "repeats" => job.success.repeats,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def design(inputs) do
    original = Measurement.arm("original", inputs["model"], skill: inputs["original"])

    selected =
      for name <- [inputs["selected"]],
          name != "original",
          do: Measurement.arm(name, inputs["model"], skill: inputs["skill"])

    %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "sets" => [Measurement.tasks(@set, inputs["set"])],
      "arms" => [original | selected]
    }
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, measurement) do
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    Measurement.write!(dir, @measured, measured)

    selected = step(job, :selection).summary["selected"]
    pass_bar = job.success.pass_bar
    summary = Measurement.summary(measured)

    summary =
      Map.merge(summary, %{
        "selected" => selected,
        "verdict" => verdict(summary, selected, job.skill_terms.level),
        "regressions" => regressions(summary, selected),
        "pass_bar" => pass_bar,
        "pass_bar_met" => summary["arms"][selected][@set]["score"] >= pass_bar
      })

    File.write!(Path.join(dir, @report), markdown(job, summary, spend(job)))
    {:ok, summary, @report}
  end

  @impl true
  def finish(job), do: Factory.finish_final_test!(job, actor: %System{})

  @doc """
  The verdict on the selected Skill `selected` from the final test's
  `summary`, by the agreed rule at the chance test's `level`: `"improved"`,
  `"inconclusive"` or `"not_improved"`.
  """
  @spec verdict(map(), String.t(), float()) :: String.t()
  def verdict(_summary, "original", _level), do: "not_improved"

  def verdict(summary, selected, level) do
    comparison = comparison(summary, selected)

    cond do
      comparison["p_value"] >= level -> "inconclusive"
      comparison["difference"] > 0 -> "improved"
      true -> "not_improved"
    end
  end

  @doc "The selected Skill `selected` compared with the original at the final cases."
  @spec comparison(map(), String.t()) :: map()
  def comparison(summary, selected),
    do: Measurement.comparison(summary, @set, "original", selected)

  @doc ~S|A Skill's solved attempts at the final cases: "12 of 30 attempts (40.0%)".|
  @spec solved(map(), String.t()) :: String.t()
  def solved(summary, arm), do: Measurement.solved(summary, arm, @set)

  @doc ~S|What a candidate is called in a report: "SkillOpt revision".|
  @spec label(String.t()) :: String.t()
  def label("original"), do: "Original Skill"
  def label("rewrite"), do: "Plain rewrite"
  def label("skillopt"), do: "SkillOpt revision"

  @doc "The verdict in a few words, as the reports print it."
  @spec verdict_words(String.t()) :: String.t()
  def verdict_words("improved"), do: "Improved"
  def verdict_words("inconclusive"), do: "Inconclusive"
  def verdict_words("not_improved"), do: "Not improved"

  @doc """
  What a new job needs to change the Skill or improve it again, now its final
  cases have been used.
  """
  @spec next() :: String.t()
  def next,
    do:
      "To change this Skill or improve it again, open a new job with fresh final cases: these final cases have been used."

  # The final cases the selected Skill solved fewer attempts at than the original.
  defp regressions(_summary, "original"), do: []

  defp regressions(summary, selected),
    do:
      for(
        %{"task" => id} = result <- summary["results"],
        result[selected] < result["original"],
        do: id
      )

  # Every attempt the job made, by the kind of its step: how many, the tokens the
  # model reported and the cost.
  defp spend(job) do
    job_id = job.id
    kinds = Map.new(job.steps, &{&1.id, &1.kind})

    Attempt
    |> Ash.Query.filter(job_id == ^job_id)
    |> Ash.read!(actor: %System{})
    |> Enum.group_by(&kinds[&1.step_id])
    |> Map.new(fn {kind, attempts} ->
      {kind,
       %{
         attempts: length(attempts),
         prompt_tokens: attempts |> Enum.map(&(&1.prompt_tokens || 0)) |> Enum.sum(),
         completion_tokens: attempts |> Enum.map(&(&1.completion_tokens || 0)) |> Enum.sum(),
         cents:
           attempts |> Enum.map(& &1.cost_cents) |> Enum.reduce(Decimal.new(0), &Decimal.add/2)
       }}
    end)
  end

  defp markdown(%{project: project, success: success, skill_terms: terms} = job, final, spend) do
    selected = final["selected"]
    baseline = step(job, :baseline).summary
    rewrite = step(job, :rewrite).summary
    improvement = step(job, :improvement)
    selection = step(job, :selection).summary
    checks = Enum.count(job.steps, &(&1.kind == :scoring_check))

    """
    # Skill report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    ## Agreed success

    #{success.statement}

    Pass bar: the selected Skill solves at least #{percent(success.pass_bar)} of its attempts at the final cases.
    Each case is asked #{times(success.repeats)} in every measurement.
    Agreed by #{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Cases

    The cases were split once, when success was agreed, seeded by this job's id: #{length(terms.working)} working, #{length(terms.selection)} selection and #{length(terms.final)} final cases (split sha256 `#{terms.split_sha256}`). The baseline and both revisions used the working cases alone; the selection used the selection cases; the final cases were used once, in the final test.

    - Working: #{Enum.join(terms.working, ", ")}
    - Selection: #{Enum.join(terms.selection, ", ")}
    - Final: #{Enum.join(terms.final, ", ")}

    Scoring check: before any measurement, every case's known-good answer scored as passing, and its wrong answer and an empty reply as failing, with the scorer every measurement uses. #{checked(checks)}

    #{revisions(job.case_revisions)}

    ## Baseline

    On the working cases, before any change, each case was asked #{times(success.repeats)} without the Skill and #{times(success.repeats)} with it.

    | | Working cases |
    | --- | --- |
    | Without the Skill | #{Measurement.solved(baseline, "without_skill", "working")} |
    | With the Skill | #{Measurement.solved(baseline, "with_skill", "working")} |

    With the Skill against without it: #{baseline |> Measurement.comparison("working", "without_skill", "with_skill") |> Measurement.difference()}.

    ## Candidates

    - Original Skill: the Skill as it arrived.
    - Plain rewrite: the same model, asked once with one fixed instruction to rewrite the Skill, #{failures(rewrite["failures"])}. #{changed(rewrite["changed"])}#{refusal(rewrite)}
    - SkillOpt revision: #{improved(improvement.summary)}#{refusal(improvement.summary)}

    ## Selection

    The rule, agreed with the success before anything ran: the candidate that solves the most attempts at the selection cases is selected; a tie goes to the original, then the plain rewrite, then the SkillOpt revision. A revision that holds a working case's prompt or right answer is refused and not measured.

    | | Selection cases |
    | --- | --- |
    #{Enum.map_join(terms.candidates, "\n", &"| #{label(&1)} | #{selection_solved(selection, &1)} |")}

    Selected: #{label(selected)}.#{kept(selected, selection)}

    ## Final test

    #{final_measured(selected)}

    | | Final cases |
    | --- | --- |
    #{Enum.map_join(arms(selected), "\n", &"| #{label(&1)} | #{solved(final, &1)} |")}

    Each case, attempts solved of #{success.repeats}:

    | Case | #{Enum.map_join(arms(selected), " | ", &label/1)} |
    | --- | #{Enum.map_join(arms(selected), " | ", fn _arm -> "---" end)} |
    #{Enum.map_join(final["results"], "\n", fn result -> "| #{result["task"]} | " <> Enum.map_join(arms(selected), " | ", &Integer.to_string(result[&1])) <> " |" end)}

    #{regressed(final["regressions"], selected)}

    #{chance(final, selected)}

    ## Result

    #{reading(final, selected, selection)}

    #{met(final)}

    ## Cost

    #{cost(spend, rewrite, improvement.summary)}

    ## Method

    Each comparison is a Cochran-Mantel-Haenszel test with each case its own stratum: it asks whether the difference in solved attempts is larger than asking the same cases again would produce when the two Skills are alike. A p value of #{terms.level} or more is within chance. It speaks to these cases only; other cases can differ.

    ## Versions

    - Model: #{final["model"]}, weights #{final["weights"]}, served on this machine by Ollama.
    - Every measurement: the model's own sampling (temperature #{final["settings"]["temperature"]}, top p #{final["settings"]["top_p"]}), at most #{final["settings"]["max_tokens"]} tokens per reply, the model's thinking on, each case asked #{times(success.repeats)} with each Skill.
    - Measured with Verifiers #{Measurement.tool().version}; rewritten by the same model at temperature 0; improved with SkillOpt #{improvement.tool_version}, at temperature 0.
    - Selected Skill: `#{selection["skill"]}/SKILL.md`, in this project's workspace.

    #{next()}

    This is a Techtree-run evaluation, not an independent audit.
    """
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp arms("original"), do: ["original"]
  defp arms(selected), do: ["original", selected]

  defp checked(1), do: "Every case passed the first check."
  defp checked(count), do: "It took #{count} checks; the revisions below came between them."

  defp revisions([]), do: "Revisions: none."

  defp revisions(revisions) do
    "Revisions:\n\n" <>
      Enum.map_join(revisions, "\n", fn revision ->
        "- #{Calendar.strftime(revision.revised_at, "%Y-%m-%d %H:%M UTC")}, #{revision.revised_by}: " <>
          Enum.join(
            for(
              {verb, ids} <- [{"fixed", revision.fixed}, {"dropped", revision.dropped}],
              ids != [],
              do: "#{verb} #{Enum.join(ids, ", ")}"
            ),
            "; "
          ) <> if(revision.reason, do: " (#{revision.reason})", else: "")
      end)
  end

  defp failures([]), do: "with no failures to show, as the Skill solved every working case"

  defp failures([one]),
    do: "with the 1 working case the Skill failed in the baseline in view (#{one})"

  defp failures(cases),
    do:
      "with the #{length(cases)} working cases the Skill failed in the baseline in view (#{Enum.join(cases, ", ")})"

  defp changed(true), do: "It changed the Skill."
  defp changed(false), do: "It left the Skill as it was."

  defp improved(%{"changed" => false, "rounds" => rounds}) do
    "SkillOpt ran #{rounds(rounds["budget"])} on the working cases and kept no edit, " <>
      "so its revision is the original Skill."
  end

  defp improved(%{"rounds" => rounds, "edit_budget" => budget} = summary) do
    "SkillOpt ran #{rounds(rounds["budget"])} on the working cases, with at most #{budget} edits a round, " <>
      "and kept the edits of #{rounds(rounds["kept"])}: on the working cases, asked once each at temperature 0, " <>
      "its revision solved #{percent(summary["candidate"]["score"])}, against #{percent(summary["original"]["score"])} for the original."
  end

  # A revision refused for copying the working cases says so, and what it copied.
  defp refusal(%{"copied" => []}), do: ""

  defp refusal(%{"copied" => copied}),
    do:
      " Refused as a candidate: it holds #{CopiedCases.words(copied)}, copied from the working cases, so it was not measured."

  defp selection_solved(selection, candidate) do
    if candidate in selection["refused"],
      do: "refused, not measured",
      else: Selection.solved(selection, candidate)
  end

  defp kept("original", selection),
    do: " #{capitalise(why_kept(selection))}, so the original is kept."

  defp kept(_selected, _selection), do: ""

  # Why the selection kept the original: the revisions it measured solved no
  # more attempts than the original, and the others were refused.
  defp why_kept(%{"candidates" => candidates, "refused" => refused}) do
    measured = candidates -- ["original"]

    [
      measured != [] &&
        "#{listed(measured)} solved no more attempts at the selection cases than the original",
      refused != [] && "#{listed(refused)} #{were(refused)} refused for copying the working cases"
    ]
    |> Enum.filter(& &1)
    |> Enum.join(", and ")
  end

  defp listed(candidates), do: Enum.map_join(candidates, " and ", &"the #{named(&1)}")

  # What a candidate is called inside a sentence.
  defp named("original"), do: "original Skill"
  defp named("rewrite"), do: "plain rewrite"
  defp named("skillopt"), do: "SkillOpt revision"

  defp were([_one]), do: "was"
  defp were(_names), do: "were"

  # String.capitalize/1 would lower the rest: "SkillOpt" stays as it is.
  defp capitalise(<<first::utf8, rest::binary>>), do: String.upcase(<<first::utf8>>) <> rest

  defp final_measured("original"),
    do:
      "The original Skill was selected, so it alone was measured on the final cases, which no earlier step saw."

  defp final_measured(selected),
    do:
      "The #{named(selected)} and the original Skill, each on the final cases, which no earlier step saw."

  defp regressed(_regressions, "original"), do: "Regressions: none; the original was kept."

  defp regressed([], _selected),
    do: "Regressions: none; no final case was solved less often than by the original."

  defp regressed(regressions, _selected),
    do:
      "Regressions, the final cases solved less often than by the original: #{Enum.join(regressions, ", ")}."

  defp chance(_final, "original"), do: "Chance test: none, with one Skill measured."

  defp chance(final, selected),
    do:
      "Chance test, the #{named(selected)} against the original: #{final |> comparison(selected) |> Measurement.difference()}."

  defp reading(%{"verdict" => "not_improved"}, "original", selection),
    do: "#{verdict_words("not_improved")}: #{why_kept(selection)}, so the original was kept."

  defp reading(%{"verdict" => "inconclusive"} = final, selected, _selection) do
    comparison = comparison(final, selected)

    "#{verdict_words("inconclusive")}: the #{named(selected)}'s difference from the original at the final cases " <>
      "(#{Measurement.change(comparison)}, #{Measurement.p(comparison)}) is within what asking again alone produces."
  end

  defp reading(%{"verdict" => "improved"} = final, selected, _selection) do
    comparison = comparison(final, selected)

    "#{verdict_words("improved")}: the #{named(selected)} solved #{Measurement.attempts(comparison["difference"])} more at the final cases than the original, " <>
      "more than asking again alone produces (#{Measurement.p(comparison)})."
  end

  defp reading(%{"verdict" => "not_improved"} = final, selected, _selection) do
    comparison = comparison(final, selected)

    "#{verdict_words("not_improved")}: the #{named(selected)} did worse at the final cases, #{Measurement.attempts(abs(comparison["difference"]))} fewer than the original, " <>
      "more than asking again alone produces (#{Measurement.p(comparison)}); keep the original."
  end

  defp met(%{"pass_bar_met" => met, "pass_bar" => pass_bar, "selected" => selected} = final) do
    verdict = if met, do: "meets", else: "does not meet"

    "The #{named(selected)} #{verdict} the pass bar of #{percent(pass_bar)}: " <>
      "it solved #{solved(final, selected)} at the final cases."
  end

  defp cost(spend, rewrite, improvement) do
    measured = spend |> Map.values() |> Enum.reduce(&add/2)
    final = spend[:final_test]

    """
    - Measurements: #{used(measured)}.
    - The final test alone: #{used(final)}.
    - Plain rewrite: #{rewrite["tokens"]["prompt_tokens"]} prompt and #{rewrite["tokens"]["completion_tokens"]} completion tokens, one request.
    - SkillOpt: #{improvement["tokens"]["prompt_tokens"]} prompt and #{improvement["tokens"]["completion_tokens"]} completion tokens, #{improvement["tokens"]["calls"]} requests.

    Every request went to the model on this machine.\
    """
  end

  defp add(a, b),
    do: %{
      attempts: a.attempts + b.attempts,
      prompt_tokens: a.prompt_tokens + b.prompt_tokens,
      completion_tokens: a.completion_tokens + b.completion_tokens,
      cents: Decimal.add(a.cents, b.cents)
    }

  defp used(totals) do
    "#{totals.attempts} attempts, #{totals.prompt_tokens} prompt and #{totals.completion_tokens} completion tokens, " <>
      (totals.cents |> Decimal.round(2) |> Decimal.normalize() |> Decimal.to_string(:normal)) <>
      " cents"
  end

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  defp rounds(1), do: "1 round"
  defp rounds(count), do: "#{count} rounds"

  defp percent(share), do: Measurement.percent(share)
end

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

  Then it writes the customer's before-and-after report, `report.md`, in plain
  words, with no path of this machine and no case of the working or selection
  sets by name: what was agreed and the split's sizes; what ran, from the
  scoring check through the baseline, the two revisions and the selection to
  the final test; each final case, solved by each Skill, with its regressions;
  how sure the difference is, by the chance test; the verdict by the agreed
  rule and the pass bar; its limits, among them the smallest difference these
  final cases can show (`UpliftFactory.Factory.Sizing`); and what a clearer
  answer needs. It never says what the work cost. Once it has run, the job is
  `reported`; its package for the customer (`UpliftFactory.Factory.Package`)
  carries the same report.
  """

  @behaviour UpliftFactory.Factory.Measuring

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    Attempt,
    Improver,
    ManagedOrder,
    ManagedSearch,
    Measurement,
    Selection,
    Sizing,
    SkillTerms,
    TargetProfile,
    Workspace
  }

  require ManagedOrder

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
    target_eval = TargetProfile.certifying_target_for_job(job, ollama)

    base = %{
      "set" => SkillTerms.folder(job.id, :final),
      "original" => Workspace.intake(job.id, "skill"),
      "selected" => selection["selected"],
      "skill" => selection["skill"],
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "model" => (target_eval && target_eval["model"]) || ollama[:model],
      "ollama" => ollama[:address]
    }

    if is_map(target_eval), do: Map.put(base, "target_eval", target_eval), else: base
  end

  @impl true
  def design(inputs) do
    original = Measurement.arm("original", inputs["model"], skill: inputs["original"])

    selected =
      for name <- [inputs["selected"]],
          name != "original",
          do: Measurement.arm(name, inputs["model"], skill: inputs["skill"])

    base = %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "scorer" => inputs["scorer"] || "exact",
      "sets" => [Measurement.tasks(@set, inputs["set"])],
      "arms" => [original | selected]
    }

    if is_map(inputs["target_eval"]),
      do: Map.put(base, "target_eval", inputs["target_eval"]),
      else: base
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, measurement) do
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    Measurement.write!(dir, @measured, measured)

    selection = step(job, :selection).summary
    selected = selection["selected"]
    pass_bar = job.success.pass_bar
    summary = Measurement.summary(measured)

    summary =
      Map.merge(summary, %{
        "selected" => selected,
        "verdict" => verdict(summary, selected, job.skill_terms.level),
        "internal_verdict" =>
          internal_verdict(summary, selected, selection, job.skill_terms.level),
        "regressions" => regressions(summary, selected),
        "pass_bar" => pass_bar,
        "pass_bar_met" => summary["arms"][selected][@set]["score"] >= pass_bar
      })

    File.write!(Path.join(dir, @report), markdown(job, summary))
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

  @doc """
  Diagnostic internal verdict distinguishing no-candidate runs, selection rejections,
  observed regressions, inconclusive results (including underpowered case-level splits),
  and certified uplift (`certified_uplift`).
  """
  @spec internal_verdict(map(), String.t(), map(), float()) :: String.t()
  def internal_verdict(_summary, "original", selection, _level) do
    case selection["candidates"] do
      [_, _ | _] -> "candidate_rejected"
      _ -> "no_candidate_found"
    end
  end

  def internal_verdict(summary, selected, _selection, level) do
    comp = comparison(summary, selected)
    diff = comp["difference"] || 0
    cmh_p = comp["p_value"] || 1.0
    case_p = get_in(comp, ["case_level", "p_value"])

    cond do
      diff < 0 ->
        "observed_regression"

      diff > 0 and cmh_p < level and (is_nil(case_p) or case_p < level) ->
        "certified_uplift"

      true ->
        "inconclusive"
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
  def label("colab"), do: "Colab revision"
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

  @doc """
  What the job's work up to its final test took: its attempts and how many of
  them were retries. A rerun after the report is left out, so the package
  counts only the work its report describes.
  """
  @spec spent(struct()) :: %{attempts: non_neg_integer(), retries: non_neg_integer()}
  def spent(job) do
    job_id = job.id

    attempts =
      Attempt
      |> Ash.Query.filter(job_id == ^job_id and step.kind != :skill_rerun)
      |> Ash.read!(actor: %System{})

    %{attempts: length(attempts), retries: Enum.count(attempts, &(&1.retry_of_id != nil))}
  end

  # The final cases the selected Skill solved fewer attempts at than the original.
  defp regressions(_summary, "original"), do: []

  defp regressions(summary, selected),
    do:
      for(
        %{"task" => id} = result <- summary["results"],
        result[selected] < result["original"],
        do: id
      )

  # The customer's report, in plain words: no path of this machine, and no
  # working or selection case by name.
  defp markdown(%{project: project, success: success, skill_terms: terms} = job, final) do
    selected = final["selected"]
    cases = length(final["results"])
    sizing = Sizing.sizing(cases, success.repeats, terms.level)

    """
    # #{project.title}

    Before-and-after report on your Skill, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d")}.

    ## Agreement

    What success means, as agreed by #{success.agreed_by} on #{Calendar.strftime(success.agreed_at, "%Y-%m-%d")}, before anything ran:

    > #{success.statement}

    - Your #{length(terms.working) + length(terms.selection) + length(terms.final)} cases were split once, by a fixed shuffle anyone can repeat, into #{length(terms.working)} working, #{length(terms.selection)} selection and #{length(terms.final)} final cases. Only the working cases were used to revise the Skill; the selection cases chose among the versions; the final cases were kept apart for one final test.
    - Each case was asked #{times(success.repeats)} with each version in every test, as the model's answers vary from one asking to the next.
    - The rule: the version that solves the most attempts at the selection cases is selected, a tie going to your original Skill. The selected version counts as improved only when it solves more of the final attempts than the original, by more than chance.
    - The pass bar: the selected version solves at least #{percent(success.pass_bar)} of its attempts at the final cases.

    ## What ran

    1. #{checked(job.case_revisions)}
    2. #{baseline(step(job, :baseline).summary)}
    3. #{revisions(job)}
    4. #{selection(step(job, :selection).summary)}
    5. #{final_measured(selected, cases)}

    #{eval_runtime_line(job, final)}

    ## Results

    #{results(final, success.repeats)}

    #{regressed(final["regressions"], selected)}

    ## Confidence

    #{confidence(final, selected, terms.level)}

    ## Verdict

    **#{verdict_words(final["verdict"])}.** #{reading(final, selected, step(job, :selection).summary)}#{pilot_recommendation(job, final)}

    #{met(final)}

    ## Limits

    - #{Sizing.words(sizing, cases, success.repeats)}
    - These results speak to these #{cases} final cases and this model only; other work and other models can differ.
    - The model's answers vary from one asking to the next, so asking again gives somewhat different numbers.
    - The final cases have now been used: changing the Skill or improving it again needs a new job with fresh final cases.
    - This is a Techtree-run evaluation, not an independent audit.

    ## Next steps

    #{next_steps(final["verdict"], sizing, cases, job)}
    """
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp eval_runtime_line(job, final) do
    final_step = step(job, :final_test)
    plan = (final_step && final_step.plan) || %{}
    profile = plan["target_eval_profile"] || %{}

    case plan["target_eval_engine"] do
      "frontier_api" ->
        "Every test ran directly against `#{final["model"]}` via its provider API (`#{final["weights"]}`), with the same settings throughout."

      "colab_transformers" ->
        if profile["evaluation_mode"] == "surrogate" and is_binary(profile["requested_model"]) do
          "Every test ran `#{final["model"]}` (`#{final["weights"]}`) on an isolated GPU runtime as the declared open-weight surrogate for `#{profile["requested_model"]}` (direct frontier API access was not enabled on this run), with the same settings throughout."
        else
          "Every test ran the declared open-weight target `#{final["model"]}` (`#{final["weights"]}`) on an isolated GPU runtime, with the same settings throughout."
        end

      _ ->
        "Every test ran #{final["model"]}, a small open model, on our own machine, through Prime Intellect's Verifiers #{Measurement.tool().version}, with the same settings throughout."
    end
  end

  defp checked([]),
    do:
      "Checks. Before any test, each case's right answer was checked to score as right, and its wrong answer and an empty reply as wrong. Every case passed the first time."

  defp checked(revisions) do
    fixed = revisions |> Enum.flat_map(& &1.fixed) |> Enum.uniq() |> length()
    dropped = revisions |> Enum.flat_map(& &1.dropped) |> Enum.uniq() |> length()
    reasons = for %{reason: reason} <- revisions, reason, do: reason

    "Checks. Before any test, each case's right answer was checked to score as right, and its wrong answer and an empty reply as wrong. " <>
      "Before every case passed, #{count(fixed, "case was", "cases were")} fixed and #{count(dropped, "case was", "cases were")} dropped" <>
      if(reasons == [], do: ".", else: " (#{Enum.join(reasons, "; ")}).")
  end

  defp baseline(summary),
    do:
      "Starting point. On the working cases, the model solved #{Measurement.solved(summary, "without_skill", "working")} without your Skill " <>
        "and #{Measurement.solved(summary, "with_skill", "working")} with it."

  defp revisions(
         %{runbook: %{skills_pilot_offer: offer, manual_started_at: %DateTime{}}} =
           job
       )
       when ManagedOrder.is_colab_skill_offer(offer) do
    ManagedSearch.conclusion(step(job, :skill_colab).summary)
  end

  defp revisions(job),
    do:
      "Two revisions on the working cases: #{rewritten(step(job, :rewrite).summary)} #{improved(step(job, :improvement))}"

  defp rewritten(summary) do
    "A plain rewrite: #{Improver.named(summary["improver"])}, asked once to rewrite the Skill, with #{count(length(summary["failures"]), "working case", "working cases")} the tested model got wrong in view. " <>
      if(summary["changed"], do: "It changed the Skill.", else: "It left the Skill as it was.") <>
      refusal(summary)
  end

  defp improved(%{summary: %{"rounds" => %{"finished" => 0}} = summary} = step),
    do:
      "Microsoft's SkillOpt #{step.tool_version}, its changes proposed by #{Improver.named(summary["improver"])}: it stopped before it finished its first round of changes, so it could make no revision and its version is your original Skill." <>
        refusal(summary)

  defp improved(%{summary: %{"changed" => false} = summary} = step),
    do:
      "Microsoft's SkillOpt #{step.tool_version}, its changes proposed by #{Improver.named(summary["improver"])}: it tried changes on the working cases and kept none, so its version is your original Skill." <>
        stopped(summary) <> refusal(summary)

  defp improved(%{summary: summary} = step),
    do:
      "Microsoft's SkillOpt #{step.tool_version}, its changes proposed by #{Improver.named(summary["improver"])}: it tried changes on the working cases and kept those that scored better; " <>
        "in its own check its version solved #{percent(summary["candidate"]["score"])} of the working cases, against #{percent(summary["original"]["score"])} for the original." <>
        stopped(summary) <> refusal(summary)

  # SkillOpt ends at the step's allowance, with its best version so far.
  defp stopped(%{"improver" => %{"allowance" => %{"refused" => 0}}}), do: ""
  defp stopped(_summary), do: " It stopped early, before trying every change."

  # A revision refused for copying the working cases says so.
  defp refusal(%{"copied" => []}), do: ""

  defp refusal(_summary),
    do:
      " It was set aside and not tested: it held a working case's question or answer, which would make its results unfair."

  defp selection(selection) do
    measured =
      Enum.map_join(
        selection["candidates"],
        "; ",
        &"#{label(&1)} #{Selection.solved(selection, &1)}"
      )

    "Selection. On the selection cases: #{measured}. Selected: #{label(selection["selected"])}." <>
      kept(selection)
  end

  defp kept(%{"selected" => "original"} = selection),
    do: " #{capitalise(why_kept(selection))}, so your original was kept."

  defp kept(_selection), do: ""

  # Why the selection kept the original: the revisions it tested solved no
  # more attempts than the original, and the others were set aside.
  defp why_kept(%{"candidates" => ["original"], "refused" => ["colab"]}),
    do: "the Colab run yielded no eligible revision for the selection test"

  defp why_kept(%{"candidates" => candidates, "refused" => refused}) do
    tested = candidates -- ["original"]

    [
      tested != [] &&
        "#{listed(tested)} solved no more attempts at the selection cases than the original",
      refused != [] && "#{listed(refused)} #{were(refused)} set aside for holding working cases"
    ]
    |> Enum.filter(& &1)
    |> Enum.join(", and ")
  end

  defp listed(candidates), do: Enum.map_join(candidates, " and ", &"the #{named(&1)}")

  # What a candidate is called inside a sentence.
  defp named("original"), do: "original Skill"
  defp named("colab"), do: "Colab revision"
  defp named("rewrite"), do: "plain rewrite"
  defp named("skillopt"), do: "SkillOpt revision"

  defp were([_one]), do: "was"
  defp were(_names), do: "were"

  # String.capitalize/1 would lower the rest: "SkillOpt" stays as it is.
  defp capitalise(<<first::utf8, rest::binary>>), do: String.upcase(<<first::utf8>>) <> rest

  defp final_measured("original", cases),
    do:
      "Final test. Your original Skill was kept, so it alone was tested on the #{cases} final cases, which nothing before had seen."

  defp final_measured(selected, cases),
    do:
      "Final test. The #{named(selected)} and your original Skill, each on the #{cases} final cases, which nothing before had seen."

  # Each final case, solved by each Skill, with the totals.
  defp results(%{"selected" => "original"} = final, repeats) do
    rows =
      Enum.map_join(
        final["results"],
        "\n",
        &"| #{&1["task"]} | #{&1["original"]} of #{repeats} |"
      )

    """
    Attempts solved at each final case:

    | Case | Original |
    | --- | --- |
    #{rows}
    | All | #{totals(final, "original")} |\
    """
  end

  defp results(%{"selected" => selected} = final, repeats) do
    rows =
      Enum.map_join(final["results"], "\n", fn result ->
        "| #{result["task"]} | #{result["original"]} of #{repeats} | #{result[selected]} of #{repeats} | #{signed(result[selected] - result["original"])} |"
      end)

    difference =
      final["arms"][selected][@set]["solved"] - final["arms"]["original"][@set]["solved"]

    """
    Attempts solved at each final case:

    | Case | Original | #{label(selected)} | Change |
    | --- | --- | --- | --- |
    #{rows}
    | All | #{totals(final, "original")} | #{totals(final, selected)} | #{signed(difference)} |\
    """
  end

  defp totals(final, arm) do
    %{"solved" => solved, "attempts" => attempts, "score" => score} = final["arms"][arm][@set]
    "#{solved} of #{attempts} (#{percent(score)})"
  end

  defp signed(difference) when difference > 0, do: "+#{difference}"
  defp signed(difference), do: Integer.to_string(difference)

  defp regressed(_regressions, "original"), do: "Regressions: none; your original was kept."

  defp regressed([], _selected),
    do: "Regressions: none; no final case was solved less often than by your original."

  defp regressed(regressions, _selected),
    do:
      "Regressions, the final cases solved less often than by your original: #{Enum.join(regressions, ", ")}."

  defp confidence(_final, "original", _level),
    do:
      "Only your original Skill was tested on the final cases, so there is no difference to weigh."

  defp confidence(final, selected, level) do
    comparison = comparison(final, selected)
    difference = comparison["difference"]

    if difference == 0 do
      "The two versions solved the same number of final attempts, so there is no difference to weigh."
    else
      base_line =
        "If the two versions were equally good, a difference of #{count(abs(difference), "attempt", "attempts")} or more, either way, " <>
          "would turn up by chance #{chance(comparison["p_value"])} times. The agreed line is #{in_100(level)} in 100: " <>
          if(comparison["within_chance"],
            do: "this difference is within chance.",
            else: "this difference is beyond chance."
          ) <>
          " (The chance test compares the two versions case by case: a Cochran-Mantel-Haenszel test.)"

      append_case_level(base_line, comparison["case_level"])
    end
  end

  defp append_case_level(
         base_line,
         %{
           "n_cases" => n_cases,
           "p_value" => cp,
           "improved_cases" => imp,
           "regressed_cases" => reg
         }
       )
       when is_integer(n_cases) and is_number(cp) do
    suffix =
      if n_cases < 6,
        do:
          " (note: fewer than 6 independent cases cannot establish domain-level significance at 5 in 100).",
        else: "."

    base_line <>
      " Across #{count(n_cases, "independent final case", "independent final cases")} " <>
      "(#{imp} improved, #{reg} regressed), the case-clustered paired test gives #{chance(cp)} times by chance" <>
      suffix
  end

  defp append_case_level(base_line, _case_level), do: base_line

  defp chance(p) when p < 0.001, do: "fewer than 1 in 1,000"
  defp chance(p), do: "about #{in_100(p)} in 100"

  # A share as a number of times in 100, to a tenth: "3.2", "5".
  defp in_100(share),
    do: (share * 100.0) |> :erlang.float_to_binary(decimals: 1) |> String.trim_trailing(".0")

  defp pilot_recommendation(%{runbook: %{skills_pilot_success: success}}, %{"verdict" => verdict})
       when is_binary(success) and verdict in ["inconclusive", "not_improved"],
       do:
         " Keep using your original Skill. The selected folder is included to reproduce the test."

  defp pilot_recommendation(_, _), do: ""

  defp reading(%{"verdict" => "not_improved"}, "original", selection),
    do: "#{capitalise(why_kept(selection))}, so your original was kept and nothing improved."

  defp reading(%{"verdict" => "inconclusive"} = final, selected, _selection) do
    difference = comparison(final, selected)["difference"]

    "The #{named(selected)} #{moved(difference)} at the final cases, but a difference that size is within what asking again alone produces: " <>
      "these cases cannot tell it from your original."
  end

  defp reading(%{"verdict" => "improved"} = final, selected, _selection),
    do:
      "The #{named(selected)} #{moved(comparison(final, selected)["difference"])} at the final cases than your original, " <>
        "more than asking again alone produces."

  defp reading(%{"verdict" => "not_improved"} = final, selected, _selection),
    do:
      "The #{named(selected)} #{moved(comparison(final, selected)["difference"])} at the final cases than your original, " <>
        "more than asking again alone produces: keep your original."

  defp moved(0), do: "solved as many attempts"

  defp moved(difference) when difference > 0,
    do: "solved #{count(difference, "attempt", "attempts")} more"

  defp moved(difference), do: "solved #{count(-difference, "attempt", "attempts")} fewer"

  defp met(%{"pass_bar_met" => met, "pass_bar" => pass_bar, "selected" => selected} = final) do
    verdict = if met, do: "meets", else: "does not meet"

    "The #{named(selected)} #{verdict} the pass bar of #{percent(pass_bar)}: " <>
      "it solved #{solved(final, selected)} at the final cases."
  end

  defp next_steps("improved", _sizing, _cases, _job),
    do:
      "The selected version did better than your original by more than chance on these cases. " <>
        "To see whether it holds on other work, test it on fresh cases in a new job."

  defp next_steps(_verdict, sizing, cases, %{success: success, skill_terms: terms}) do
    if Sizing.small?(sizing, cases, success.repeats) do
      clear = Sizing.clear_cases(success.repeats, terms.level)
      total = length(terms.working) + length(terms.selection) + length(terms.final)
      final = length(terms.final)

      "For a clearer answer, a new job with more cases: " <>
        Sizing.clearer(success.repeats, terms.level) <>
        " At the same split, that is about #{div(clear * total + final - 1, final)} cases in all."
    else
      "For a clearer answer, a new job with fresh final cases: more of them, or more repeats, can tell a smaller difference from chance."
    end
  end

  defp count(1, one, _many), do: "1 #{one}"
  defp count(count, _one, many), do: "#{count} #{many}"

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  defp percent(share), do: Measurement.percent(share)
end

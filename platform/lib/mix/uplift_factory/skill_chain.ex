defmodule Mix.UpliftFactory.SkillChain do
  @moduledoc """
  Follows a Skill job along its chain once its success is agreed
  (`mix uplift_factory.agree`) or its cases revised
  (`mix uplift_factory.revise_cases`), printing each step's results as the job
  moves on: the scoring check, the baseline, the plain rewrite, SkillOpt's
  improvement, each with its improver's requests, tokens and cost, the
  selection and the final test. It stops once the job is
  reported, waits for its cases to be revised, or stops.
  """

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    CopiedCases,
    FinalTest,
    Improvement,
    Improver,
    Measurement,
    Rewrite,
    Selection,
    Step
  }

  alias UpliftFactory.Factory.Step.Run

  # The states whose step is still to run.
  @running [:baseline, :rewrite, :improvement, :selection, :final_test]

  @doc """
  Prints each step's results as the job `job_id` moves on, until it stops
  moving. It gives up only when nothing is heard of the job for as long as
  any step may take (`Mix.UpliftFactory.Command.longest_wait/0`), SkillOpt's
  improvement with the slowest improver; a measurement is heard from as each
  attempt finishes.
  """
  @spec follow(String.t(), struct()) :: :ok
  def follow(job_id, actor) do
    state = Command.wait!(job_id, Command.longest_wait())
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state in @running, do: follow(job_id, actor), else: :ok
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:awaiting_cases, job) do
    step = latest(job, :scoring_check)

    [ran("Scoring check", step)] ++
      Enum.map(
        step.summary["failing"],
        &line("Blocked", "#{&1["set"]} case #{&1["case"]}: #{Enum.join(&1["problems"], "; ")}")
      ) ++
      [
        line(
          "Next",
          ~s{Fix or drop each blocked case: mix uplift_factory.revise_cases #{job.id} --fixes <fixes.json> [--drop <case> --reason "<why>"] --revised-by "<who>"}
        )
      ]
  end

  defp moved(:baseline, job) do
    %{summary: summary} = step = latest(job, :scoring_check)

    [
      ran("Scoring check", step),
      line(
        "Cases",
        "all #{summary["sets"] |> Map.values() |> Enum.sum()} score right: each answer passes, each wrong answer and an empty reply fail"
      )
    ]
  end

  defp moved(:rewrite, job) do
    %{summary: summary} = step = step(job, :baseline)

    [
      ran("Baseline", step),
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line("Without Skill", Measurement.solved(summary, "without_skill", "working")),
      line("With Skill", Measurement.solved(summary, "with_skill", "working")),
      line(
        "Difference",
        summary
        |> Measurement.comparison("working", "without_skill", "with_skill")
        |> Measurement.difference()
      )
    ]
  end

  defp moved(:improvement, job) do
    %{summary: summary} = step = step(job, :rewrite)

    [
      ran("Rewrite", step),
      line(
        "Failures",
        "#{length(summary["failures"])} working cases failed with the Skill, in view"
      ),
      line("Changed", if(summary["changed"], do: "yes", else: "no: the rewrite is the original")),
      line("Improver", improver(summary, step)),
      line("Rewritten", Path.join([Run.folder(step), Rewrite.folder(), "SKILL.md"]))
    ] ++ refusal(summary)
  end

  defp moved(:selection, job) do
    %{summary: summary} = step = step(job, :improvement)

    [
      ran("Improvement", step),
      line("Rounds", rounds(summary)),
      line(
        "Working",
        "original #{percent(summary["original"]["score"])}, revision #{percent(summary["candidate"]["score"])}"
      ),
      line("Improver", improver(summary, step)),
      line("Revision", Path.join([Run.folder(step), Improvement.candidate(), "SKILL.md"]))
    ] ++ refusal(summary)
  end

  defp moved(:final_test, job) do
    %{summary: summary} = step = step(job, :selection)

    [ran("Selection", step)] ++
      Enum.map(
        summary["candidates"],
        &line("Candidate", "#{FinalTest.label(&1)}: #{Selection.solved(summary, &1)}")
      ) ++
      Enum.map(
        summary["refused"],
        &line("Candidate", "#{FinalTest.label(&1)}: refused, not measured")
      ) ++ [line("Selected", FinalTest.label(summary["selected"]))]
  end

  defp moved(:reported, job) do
    %{summary: summary} = step = step(job, :final_test)
    selected = summary["selected"]

    [
      ran("Final test", step),
      line("Original", FinalTest.solved(summary, "original") <> " at the final cases")
    ] ++
      selected(summary, selected) ++
      [
        line("Verdict", FinalTest.verdict_words(summary["verdict"])),
        line("Pass bar", if(summary["pass_bar_met"], do: "met", else: "not met")),
        line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
        line("Job", "#{job.id}, reported"),
        line("Next", FinalTest.next())
      ]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp selected(_summary, "original"),
    do: [line("Selected", "the original, so it alone was measured")]

  defp selected(summary, selected) do
    regressions =
      case summary["regressions"] do
        [] -> "none"
        cases -> Enum.join(cases, ", ")
      end

    [
      line("Selected", "#{FinalTest.label(selected)}: #{FinalTest.solved(summary, selected)}"),
      line("Difference", summary |> FinalTest.comparison(selected) |> Measurement.difference()),
      line("Regressions", regressions)
    ]
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  # A revision that copied the working cases is refused as a candidate.
  defp refusal(summary) do
    if CopiedCases.refused?(summary),
      do: [
        line(
          "Refused",
          "it holds #{CopiedCases.words(summary["copied"])}, copied from the working cases; it is not measured"
        )
      ],
      else: []
  end

  # A job checks its cases' scoring again after each revision.
  defp latest(job, kind) do
    job.steps
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime)
  end

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp rounds(%{"rounds" => %{"budget" => budget, "finished" => 0}}),
    do:
      "none of #{budget} finished: its allowance ran out during the first, so no revision could be made and the revision is the original"

  defp rounds(%{
         "rounds" => %{"budget" => budget, "finished" => finished, "kept" => kept},
         "changed" => changed
       }) do
    if changed,
      do: "#{finished} of #{budget} run, #{kept} kept its edits",
      else: "#{finished} of #{budget} run, no edit kept: the revision is the original"
  end

  # The improver's model, its requests sent and refused at its allowance, its
  # tokens, and what the step cost.
  defp improver(
         %{"improver" => %{"tokens" => tokens, "allowance" => allowance} = improver},
         step
       ),
       do:
         "#{Improver.named(improver)}, #{tokens["calls"]} #{if tokens["calls"] == 1, do: "request", else: "requests"} sent and #{allowance["refused"]} refused within its allowance of #{allowance["cents"]} cents, " <>
           "#{tokens["prompt_tokens"]} prompt and #{tokens["completion_tokens"]} completion tokens, " <>
           "#{step.cost_cents |> Decimal.round(2) |> Decimal.normalize() |> Decimal.to_string(:normal)} cents"

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp percent(share), do: Measurement.percent(share)
end

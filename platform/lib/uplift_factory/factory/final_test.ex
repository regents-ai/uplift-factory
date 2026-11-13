defmodule UpliftFactory.Factory.FinalTest do
  @moduledoc """
  A Skill's final test step: the Skill as it arrived and the improvement's
  candidate, each on the unseen tasks, which no earlier step learnt from.
  Prime Intellect's Verifiers asks each task the agreed number of times with
  each Skill, with the baseline's settings, against the same model
  (`runners/measure/measure.py`), and compares the two
  (`UpliftFactory.Factory.Measurement`). It needs no key and costs nothing.

  The pass bar is met when the candidate solves at least the agreed share of
  its attempts at the unseen tasks. The step's summary keeps both scores, the
  comparison, how many attempts at each task each solved, the pass bar and
  whether it was met; `final_test.json` keeps every reply, and `traces.jsonl`
  every message.

  Then it writes the job's report for the customer, `report.md`: what success
  was agreed to mean, the baseline, the improvement, the final test, whether
  the pass bar was met, whether the difference is more than the repeats alone
  produce, the tools' and the model's versions, and a plain reading of the
  result, "no improvement" included, and that it is a Techtree-run
  evaluation, not an independent audit. Once it has run, the job is
  `reported`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Measurement, Workspace}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "measure",
    runner: Uv,
    time_limit: :timer.minutes(60),
    network: :loopback
  }

  @measured "final_test.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  # The Skill the job took in, the candidate in the improvement's folder and the
  # unseen tasks, relative to the workspace, the repeats, and the model and its
  # address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    improvement = Enum.find(steps, &(&1.kind == :improvement))

    %{
      "original" => Workspace.intake(job.id, "skill"),
      "candidate" => Path.join(Run.folder(improvement), Improvement.candidate()),
      "tasks" => job.skill_tasks.unseen,
      "repeats" => job.success.repeats,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("measure.py"),
      "--tasks",
      "unseen=" <> Path.join(workspace, inputs["tasks"]),
      "--arm",
      "original=" <> Path.join(workspace, inputs["original"]),
      "--arm",
      "candidate=" <> Path.join(workspace, inputs["candidate"])
    ] ++ Measurement.args(inputs, @measured)
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        pass_bar = job.success.pass_bar
        summary = json |> Jason.decode!() |> Measurement.summary()
        candidate = summary["arms"]["candidate"]["unseen"]["score"]

        summary =
          Map.merge(summary, %{"pass_bar" => pass_bar, "pass_bar_met" => candidate >= pass_bar})

        File.write!(Path.join(dir, @report), markdown(job, summary))
        {:ok, summary, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_final_test!(job, actor: %System{})

  defp markdown(%{project: project, success: success, steps: steps} = job, final) do
    baseline = Enum.find(steps, &(&1.kind == :baseline)).summary
    improvement = Enum.find(steps, &(&1.kind == :improvement))
    candidate_folder = Path.join(Run.folder(improvement), Improvement.candidate())

    """
    # Skill report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    ## Agreed success

    #{success.statement}

    Pass bar: the Skill solves at least #{percent(success.pass_bar)} of its attempts at the unseen tasks.
    Each task is asked #{times(success.repeats)} in every measurement.
    Agreed by #{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Baseline

    Before any change, each task was asked #{times(success.repeats)} without the Skill and #{times(success.repeats)} with it.

    | | Learning tasks | Unseen tasks |
    | --- | --- | --- |
    | Without the Skill | #{solved(baseline, "without_skill", "learning")} | #{solved(baseline, "without_skill", "unseen")} |
    | With the Skill | #{solved(baseline, "with_skill", "learning")} | #{solved(baseline, "with_skill", "unseen")} |

    With the Skill against without it: on the learning tasks #{difference(baseline, "learning", "without_skill", "with_skill")}; on the unseen tasks #{difference(baseline, "unseen", "without_skill", "with_skill")}.

    ## Improvement

    #{improved(improvement.summary)}

    ## Final test

    The original Skill and the candidate, each on the unseen tasks, which the improvement never saw.

    | | Unseen tasks |
    | --- | --- |
    | Original Skill | #{solved(final, "original", "unseen")} |
    | Candidate Skill | #{solved(final, "candidate", "unseen")} |

    ## Result

    #{met(final)}

    #{reading(improvement.summary, final)}

    ## Method

    Each comparison is a Cochran-Mantel-Haenszel test with each task its own stratum: it asks whether the difference in solved attempts is larger than asking the same tasks again would produce when the two arms are alike. A p value of 0.05 or more is within chance. It speaks to these tasks only; other tasks can differ.

    ## Versions

    - Model: #{final["model"]}, weights #{final["weights"]}, served on this machine by Ollama.
    - Every measurement: the model's own sampling (temperature #{final["settings"]["temperature"]}, top p #{final["settings"]["top_p"]}), at most #{final["settings"]["max_tokens"]} tokens per reply, the model's thinking on, each task asked #{times(success.repeats)} in each arm.
    - Measured with Verifiers #{@tool.version}; improved with SkillOpt #{improvement.tool_version}, at temperature 0.
    - Candidate Skill: `#{candidate_folder}/SKILL.md`, in this project's workspace.

    This is a Techtree-run evaluation, not an independent audit.
    """
  end

  defp improved(%{"changed" => false, "rounds" => rounds}) do
    "SkillOpt ran #{rounds(rounds["budget"])} on the learning tasks and kept no edit, " <>
      "so the candidate is the original Skill."
  end

  defp improved(%{"rounds" => rounds, "edit_budget" => budget} = summary) do
    "SkillOpt ran #{rounds(rounds["budget"])} on the learning tasks, with at most #{budget} edits a round, " <>
      "and kept the edits of #{rounds(rounds["kept"])}: on the learning tasks, asked once each at temperature 0, " <>
      "the candidate solved #{percent(summary["candidate"]["score"])}, against #{percent(summary["original"]["score"])} for the original."
  end

  defp met(%{"pass_bar_met" => met, "pass_bar" => pass_bar} = final) do
    verdict = if met, do: "meets", else: "does not meet"

    "The candidate #{verdict} the pass bar of #{percent(pass_bar)}: " <>
      "it solved #{solved(final, "candidate", "unseen")} at the unseen tasks."
  end

  defp reading(%{"changed" => false}, final) do
    "No improvement: SkillOpt found no edit that did better on the learning tasks, " <>
      "so the original and the candidate are the same Skill and any difference between them comes from asking again: " <>
      difference(final, "unseen", "original", "candidate") <> "."
  end

  defp reading(_improvement, final) do
    comparison = Measurement.comparison(final, "unseen", "original", "candidate")
    count = abs(comparison["difference"])

    cond do
      comparison["within_chance"] ->
        "The candidate's difference from the original on the unseen tasks " <>
          "(#{Measurement.change(comparison)}, #{Measurement.p(comparison)}) " <>
          "is within what asking again alone produces: treat it as no improvement."

      comparison["difference"] > 0 ->
        "The candidate solved #{Measurement.attempts(count)} more at the unseen tasks than the original, " <>
          "more than asking again alone produces (#{Measurement.p(comparison)})."

      true ->
        "The candidate did worse on the unseen tasks, #{Measurement.attempts(count)} fewer than the original, " <>
          "more than asking again alone produces (#{Measurement.p(comparison)}); keep the original."
    end
  end

  defp difference(summary, set, reference, arm),
    do: summary |> Measurement.comparison(set, reference, arm) |> Measurement.difference()

  defp solved(summary, arm, set), do: Measurement.solved(summary, arm, set)

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  defp rounds(1), do: "1 round"
  defp rounds(count), do: "#{count} rounds"

  defp percent(share), do: Measurement.percent(share)
end

defmodule UpliftFactory.Factory.FinalTest do
  @moduledoc """
  A Skill's final test step: the Skill as it arrived and the improvement's
  candidate, each on the unseen tasks, which no earlier step learnt from.
  Prime Intellect's Verifiers runs each task once with each Skill, with the
  baseline's settings, against the same model
  (`runners/skill_measure/measure.py`). It needs no key and costs nothing.

  The pass bar is met when the candidate solves at least the agreed share of
  the unseen tasks. The step's summary keeps both scores, which tasks each
  solved, the pass bar and whether it was met; `final_test.json` keeps every
  reply, and `traces.jsonl` every message.

  Then it writes the job's report for the customer, `report.md`: what success
  was agreed to mean, the baseline, the improvement, the final test, whether
  the pass bar was met, the tools' and the model's versions, and a plain
  reading of the result, "no improvement" included, and that it is a
  Techtree-run evaluation, not an independent audit. Once it has run, the job
  is `reported`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Baseline, Improvement, Workspace}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "skill_measure",
    runner: Uv,
    time_limit: :timer.minutes(30),
    network: :loopback
  }

  @measured "final_test.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  # The Skill the job took in, the candidate in the improvement's folder and the
  # unseen tasks, relative to the workspace, with the model and its address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    improvement = Enum.find(steps, &(&1.kind == :improvement))

    %{
      "original" => Workspace.intake(job.id, "skill"),
      "candidate" => Path.join(Run.folder(improvement), Improvement.candidate()),
      "tasks" => job.success.unseen_tasks,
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
      "--skill",
      "original=" <> Path.join(workspace, inputs["original"]),
      "--skill",
      "candidate=" <> Path.join(workspace, inputs["candidate"]),
      "--model",
      inputs["model"],
      "--ollama",
      inputs["ollama"],
      "--report",
      @measured
    ]
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        pass_bar = job.success.pass_bar
        summary = json |> Jason.decode!() |> Baseline.summary()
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
    baseline = Enum.find(steps, &(&1.kind == :baseline))
    improvement = Enum.find(steps, &(&1.kind == :improvement))
    candidate_folder = Path.join(Run.folder(improvement), Improvement.candidate())

    """
    # Skill report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    ## Agreed success

    #{success.statement}

    Pass bar: the Skill solves at least #{percent(success.pass_bar)} of the unseen tasks.
    Agreed by #{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Baseline

    Before any change, each task was asked once without the Skill and once with it.

    | | Learning tasks | Unseen tasks |
    | --- | --- | --- |
    | Without the Skill | #{solved(baseline.summary, "without_skill", "learning")} | #{solved(baseline.summary, "without_skill", "unseen")} |
    | With the Skill | #{solved(baseline.summary, "with_skill", "learning")} | #{solved(baseline.summary, "with_skill", "unseen")} |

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

    ## Versions

    - Model: #{final["model"]}, weights #{final["weights"]}, served on this machine by Ollama.
    - Every measurement: temperature 0, at most 4096 tokens per reply, the model's thinking on.
    - Measured with Verifiers #{@tool.version}; improved with SkillOpt #{improvement.tool_version}.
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
      "and kept the edits of #{rounds(rounds["kept"])}: on the learning tasks the candidate solved " <>
      "#{percent(summary["candidate"]["score"])}, against #{percent(summary["original"]["score"])} for the original."
  end

  defp met(%{"pass_bar_met" => met, "pass_bar" => pass_bar} = final) do
    verdict = if met, do: "meets", else: "does not meet"

    "The candidate #{verdict} the pass bar of #{percent(pass_bar)}: " <>
      "it solved #{solved(final, "candidate", "unseen")} unseen tasks."
  end

  defp reading(%{"changed" => false}, final) do
    "No improvement: SkillOpt found no edit that did better on the learning tasks. " <>
      chance(final)
  end

  defp reading(_improvement, final) do
    original = final["arms"]["original"]["unseen"]["solved"]
    candidate = final["arms"]["candidate"]["unseen"]["solved"]

    compared =
      cond do
        candidate > original ->
          "The candidate solved #{candidate - original} more unseen tasks than the original."

        candidate == original ->
          "No improvement on the unseen tasks: the candidate solved as many as the original."

        true ->
          "The candidate did worse on the unseen tasks, #{original - candidate} fewer than the original; keep the original."
      end

    compared <> " " <> chance(final)
  end

  defp chance(%{"tasks" => %{"unseen" => count}}) do
    "With #{count} unseen tasks, each is #{percent(1 / count)} of the score, " <>
      "so a difference of a task or two can be chance."
  end

  defp solved(summary, arm, set) do
    %{"solved" => solved, "score" => score} = summary["arms"][arm][set]
    "#{solved} of #{summary["tasks"][set]} (#{percent(score)})"
  end

  defp rounds(1), do: "1 round"
  defp rounds(count), do: "#{count} rounds"

  defp percent(share), do: :erlang.float_to_binary(share * 100.0, decimals: 1) <> "%"
end

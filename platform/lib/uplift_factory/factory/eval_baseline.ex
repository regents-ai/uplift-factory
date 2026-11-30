defmodule UpliftFactory.Factory.EvalBaseline do
  @moduledoc """
  An eval's baseline step: the environment the build step packaged, run
  against the small open model Ollama serves on this machine, each case asked
  the agreed number of times (`repeats`), one attempt at a time, through Prime
  Intellect's Verifiers with the factory's one-reply harness and the settings
  every measurement shares (`UpliftFactory.Factory.Measurement`).
  The environment is loaded from the build step's folder by its package name,
  as an installed environment would be. It needs no key and costs nothing; the
  tool reaches only this machine's own addresses.

  The pass bar is met when the model passes at least the agreed share of its
  attempts at the cases. The step's summary keeps the score, how many attempts
  at each case passed, the pass bar and whether it was met; `baseline.json`
  keeps every reply, and each attempt's folder every message.

  Then it writes the job's report for the customer, `report.md`: the work, what
  a pass was agreed to be, the case review and the cases it rejected, the suite
  and how it is scored (exact match, no judge model), the baseline, each case that did not always pass with one of its
  replies, the tools' and the model's versions and settings, and that it is a
  Techtree-run evaluation, not an independent audit. Once it has run, the job
  is `reported`.
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, Workspace}
  alias UpliftFactory.Factory.Step.Run

  @measured "baseline.json"
  @report "report.md"
  # The case set and the arm, as the measurement names them.
  @set "cases"
  @arm "model"
  # How much of one reply the report shows.
  @reply_length 80

  @impl true
  def tool, do: Measurement.tool()

  # The environment the build step packaged and its cases, relative to the
  # workspace, the repeats, and the model and its address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    build = Enum.find(steps, &(&1.kind == :eval_build))
    environment = Path.join(Run.folder(build), build.summary["environment"])

    %{
      "environment" => environment,
      "cases" => Path.join([environment, "src", build.summary["module"], "cases"]),
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "judge_rubric" => job.success.statement,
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
      "scorer" => inputs["scorer"] || "exact",
      "judge_rubric" => inputs["judge_rubric"],
      "sets" => [Measurement.environment(@set, inputs["environment"], inputs["cases"])],
      "arms" => [Measurement.arm(@arm, inputs["model"])]
    }
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, measurement) do
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    Measurement.write!(dir, @measured, measured)

    pass_bar = job.success.pass_bar
    score = measured["arms"][@arm][@set]["score"]

    summary =
      measured
      |> Measurement.summary()
      |> Map.merge(%{
        "pass_bar" => pass_bar,
        "pass_bar_met" => score >= pass_bar,
        "scorer" => Atom.to_string(job.success.scorer || :exact)
      })

    File.write!(Path.join(dir, @report), markdown(job, summary, measured["results"]))
    {:ok, summary, @report}
  end

  @impl true
  def finish(job), do: Factory.finish_eval_baseline!(job, actor: %System{})

  @doc "The model's attempts at the cases that passed, in a few words: \"30 of 36 attempts (83.3%)\"."
  @spec passed(map()) :: String.t()
  def passed(summary), do: Measurement.solved(summary, @arm, @set)

  # The description is the job's own copy, inside the project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp markdown(
         %{project: project, success: success, review: review, steps: steps} = job,
         summary,
         results
       ) do
    build = Enum.find(steps, &(&1.kind == :eval_build))
    package = build.summary
    folder = Path.join(Run.folder(build), package["environment"])

    description =
      [project.workspace, Workspace.intake(job.id, "eval"), "description.md"]
      |> Path.join()
      |> File.read!()
      |> String.trim()

    """
    # Eval report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    ## Work

    #{description}

    ## Agreed success

    #{success.statement}

    Pass bar: the model passes at least #{Measurement.percent(success.pass_bar)} of its attempts at the cases.
    Each case is asked #{times(success.repeats)}.
    Agreed by #{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Review

    #{reviewed(review)}

    ## Suite

    #{package["cases"]} cases, packaged as the Prime Intellect Verifiers environment `#{package["package"]}` #{package["version"]}, in this project's workspace at `#{folder}`.

    #{scoring_note(success, summary)}

    Verifiers' own check passed on every case: each known-good answer passes (#{package["validation"]["gold"]} of #{package["cases"]}) and an empty attempt fails (#{package["validation"]["noop"]} of #{package["cases"]}). The package's wheel is `#{Path.join(Run.folder(build), package["wheel"])}`. It has not been published.

    ## Baseline

    | | Cases |
    | --- | --- |
    | #{summary["model"]} | #{passed(summary)} |

    #{met(summary)}

    ## Failures

    #{failures(results, success.repeats)}

    ## Versions

    - Model: #{summary["model"]}, weights #{summary["weights"]}, served on this machine by Ollama.
    - Every attempt: the model's own sampling (temperature #{summary["settings"]["temperature"]}, top p #{summary["settings"]["top_p"]}), at most #{summary["settings"]["max_tokens"]} tokens per reply, the model's thinking on, each case asked #{times(success.repeats)}.
    - Packaged with Verifiers #{package["verifiers"]} and Hatchling #{package["hatchling"]}; run with Verifiers #{Measurement.tool().version}.

    This is a Techtree-run evaluation, not an independent audit.
    """
  end

  defp reviewed(review) do
    rejected =
      case review.rejected do
        [] -> "No case was rejected."
        ids -> "Rejected, and left out of the suite: #{Enum.join(ids, ", ")}."
      end

    notes = if review.notes, do: "\n\nNotes: #{String.trim(review.notes)}", else: ""

    "Cases reviewed by #{review.reviewed_by}, #{Calendar.strftime(review.reviewed_at, "%Y-%m-%d %H:%M UTC")}. " <>
      rejected <> notes
  end

  defp met(%{"pass_bar_met" => met, "pass_bar" => pass_bar} = summary) do
    verdict = if met, do: "meets", else: "does not meet"

    "The model #{verdict} the pass bar of #{Measurement.percent(pass_bar)}: it passed #{passed(summary)}."
  end

  defp failures(results, repeats) do
    case Enum.filter(results, &(&1[@arm]["solved"] < repeats)) do
      [] ->
        "Every attempt at every case passed."

      failed ->
        rows =
          Enum.map_join(failed, "\n", fn result ->
            %{"solved" => solved, "replies" => replies} = result[@arm]

            wrong =
              Enum.find(replies, &(String.trim(&1 || "") != result["answer"])) ||
                List.first(replies)

            "| #{result["task"]} | #{cell(result["answer"])} | #{solved} of #{repeats} | #{cell(wrong)} |"
          end)

        "Each case that did not pass every time, with one reply that did not pass.\n\n" <>
          "| Case | Answer | Passed | A reply |\n| --- | --- | --- | --- |\n" <> rows
    end
  end

  # A reply as one table cell: on one line, its pipes kept as text, and cut short.
  # A reply the model never finished within its token limit is empty.
  defp cell(text) do
    text =
      (text || "") |> String.replace(~r/\s+/, " ") |> String.trim() |> String.replace("|", "\\|")

    cond do
      text == "" -> "(no reply)"
      String.length(text) > @reply_length -> String.slice(text, 0, @reply_length) <> "…"
      true -> text
    end
  end

  defp scoring_note(%{scorer: :local_judge}, summary) do
    "Scored by the same local model (#{summary["model"]}, weights #{summary["weights"]}) acting as a deterministic (temperature 0) judge against the agreed pass rubric and each case's reference answer."
  end

  defp scoring_note(%{scorer: :brier}, _summary) do
    "Scored by the strictly proper Brier score `(p - y)^2` over probabilities in `[0, 1]` (lower is better; reward `1 - (p - y)^2`). Invalid or out-of-range forecasts fail closed at score `1.0` (`reward = 0.0`)."
  end

  defp scoring_note(%{scorer: :crps}, _summary) do
    "Scored by strictly proper quantile CRPS `2 * mean(pinball_loss)` over monotonic quantiles in `(0, 1)` (lower is better; reward `1 / (1 + crps)`). Crossing or invalid quantiles fail closed at `reward = 0.0`."
  end

  defp scoring_note(_success, %{"scorer" => "everystate-conform"}) do
    "Scored deterministically by `everystate-conform` against the step's TLA+ state-machine specification and invariants. Non-conforming transitions, invariant violations, and malformed traces fail closed at `reward = 0.0`."
  end

  defp scoring_note(_success, _summary) do
    "An attempt passes when its reply, with the whitespace around it removed, is exactly the case's answer. No judge model scores anything."
  end

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"
end

defmodule UpliftFactory.Factory.SkillRerun do
  @moduledoc """
  A reported Skill job's rerun step: the Skill its selection chose, measured
  again on the selection cases, one attempt at a time, on a model Ollama
  serves on this machine (the selection's model unless another is named),
  each case asked as many times as in the selection, with the settings every
  measurement shares (`UpliftFactory.Factory.Measurement`). The final cases
  are left alone: they are measured once, in the job's final test. It needs no
  key and costs nothing; the tool reaches only this machine's own addresses.

  The rerun is compared with the selection's measurement of the same Skill,
  each case's solved attempts as the selection step's summary keeps them, by
  the chance test every measurement uses. The step's summary keeps both
  scores, the selection's model and weights beside the rerun's, the
  comparison and how many attempts at each case each solved; `rerun.json` is
  its report. The job's report is left as it was. Each rerun is a step of its
  own; once it has run, or failed, the job is `reported` again.
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, SkillTerms}

  @report "rerun.json"
  @set "selection"

  @impl true
  def tool, do: Measurement.tool()

  # The selection cases and the selected Skill's name and folder, relative to
  # the workspace, the repeats and the model's address. The model is the
  # rerun's own choice (`:rerun_skill`'s `model`).
  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    %{summary: selection} = Enum.find(steps, &(&1.kind == :selection))

    %{
      "set" => SkillTerms.folder(job.id, :selection),
      "selected" => selection["selected"],
      "skill" => selection["skill"],
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def design(inputs) do
    %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "scorer" => inputs["scorer"] || "exact",
      "sets" => [Measurement.tasks(@set, inputs["set"])],
      "arms" => [Measurement.arm("rerun", inputs["model"], skill: inputs["skill"])]
    }
  end

  # The selection's arm for the Skill is the one named for the selected candidate.
  @impl true
  def report(dir, job, measurement) do
    selection = Enum.find(job.steps, &(&1.kind == :selection)).summary
    selected = selection["selected"]
    repeats = selection["settings"]["repeats"]
    before = Map.new(selection["results"], &{&1["task"], {&1[selected], repeats}})
    rerun = Measurement.measured(measurement)

    rerun_counts =
      Map.new(
        rerun["results"],
        &{&1["task"], {&1["rerun"]["solved"], length(&1["rerun"]["replies"])}}
      )

    measured =
      rerun
      |> Map.merge(Measurement.model(measurement))
      |> Map.merge(%{
        "selection" => selection |> Map.take(["model", "weights", "selected"]),
        "arms" => Map.put(rerun["arms"], "selection", %{@set => Measurement.score(before)}),
        "comparisons" => [
          Measurement.compare(@set, {"selection", before}, {"rerun", rerun_counts})
        ],
        "results" =>
          Enum.map(
            rerun["results"],
            &Map.put(&1, "selection", %{"solved" => elem(before[&1["task"]], 0)})
          )
      })

    Measurement.write!(dir, @report, measured)

    {:ok, measured |> Measurement.summary() |> Map.put("selection", measured["selection"]),
     @report}
  end

  @impl true
  def finish(job), do: Factory.finish_rerun!(job, actor: %System{})

  @doc "The rerun's comparison with the selection's measurement of the same Skill."
  @spec comparison(map()) :: map()
  def comparison(summary), do: Measurement.comparison(summary, @set, "selection", "rerun")

  @doc ~S|An arm's solved attempts at the selection cases, "selection" or "rerun": "30 of 36 attempts (83.3%)".|
  @spec solved(map(), String.t()) :: String.t()
  def solved(summary, arm), do: Measurement.solved(summary, arm, @set)
end

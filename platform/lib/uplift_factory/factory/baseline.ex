defmodule UpliftFactory.Factory.Baseline do
  @moduledoc """
  A Skill's baseline step: how an agent does on the working cases, without the
  Skill and with it as it arrived. The working cases are the only ones it
  measures: the selection and final cases stay unseen until their own steps.
  Each case is asked the agreed number of times (`repeats`) in each arm, one
  attempt at a time, through Prime Intellect's Verifiers against a small open
  model Ollama serves on this machine, with the same settings in both
  (`UpliftFactory.Factory.Measurement`). The arm with the Skill sends its
  SKILL.md as the system message. It needs no key and costs nothing.

  The tool reaches only this machine's own addresses, and is given only the
  model's name and Ollama's address, both recorded in the step's inputs
  (`:factory_ollama`). When Ollama is not running or does not have the model,
  the step fails saying which; no other model is tried.

  An attempt solves its case when its reply, trimmed, is exactly the answer,
  and an arm's score is the share of its attempts that did. The two arms are
  compared with the Cochran-Mantel-Haenszel test, each case its own stratum,
  which says whether the difference is larger than the repeats alone produce.
  The step's summary keeps the settings, each arm's solved attempts, the
  comparison and how many attempts at each case each arm solved; the report
  (`baseline.json`) also keeps every reply and the weights' digest, and each
  attempt's folder every message sent and received. The attempts with the
  Skill that failed are what the plain rewrite sees
  (`UpliftFactory.Factory.Rewrite`), which the job moves on to.
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, SkillTerms, Workspace}

  @report "baseline.json"

  @impl true
  def tool, do: Measurement.tool()

  # The Skill the job took in and its working cases, relative to the workspace,
  # the repeats, and the model and the address it is served at.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "set" => SkillTerms.folder(job.id, :working),
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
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
      "sets" => [Measurement.tasks("working", inputs["set"])],
      "arms" => [
        Measurement.arm("without_skill", inputs["model"]),
        Measurement.arm("with_skill", inputs["model"], skill: inputs["skill"])
      ]
    }
  end

  # The report names no paths: cases by their ids, and the model's replies.
  @impl true
  def report(dir, _job, measurement) do
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    Measurement.write!(dir, @report, measured)
    {:ok, Measurement.summary(measured), @report}
  end

  @impl true
  def finish(job), do: Factory.finish_baseline!(job, actor: %System{})
end

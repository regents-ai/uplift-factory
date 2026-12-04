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
  alias UpliftFactory.Factory.{ManagedOrder, Measurement, SkillTerms, Workspace}

  require ManagedOrder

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

  # The fixed report filename is under the step directory supplied by Step.Complete.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, measurement) do
    measured = measurement |> Measurement.measured() |> Map.merge(Measurement.model(measurement))
    Measurement.write!(dir, @report, measured)
    summary = Measurement.summary(measured)

    if match?(
         %{skills_pilot_offer: offer} when ManagedOrder.is_managed_skill_offer(offer),
         job.runbook
       ) do
      counts = summary["arms"]["with_skill"]["working"]

      receipt = %{
        "scope" => "working",
        "case_ids" => job.skill_terms.working,
        "solved" => counts["solved"],
        "attempts" => counts["attempts"],
        "threshold_percent" => 90
      }

      summary = Map.put(summary, "qualification", receipt)

      if saturated?(receipt) do
        report = """
        # #{job.project.title}

        ## Starting Skill diagnostic

        Your original Skill answered #{receipt["solved"]} of #{receipt["attempts"]} attempts correctly on the working split using #{summary["model"]}. At most #{receipt["attempts"] - receipt["solved"]} more of those attempts could have been solved. The agreed stopping point was 90%. No revision or final comparison ran. Keep using your original Skill.

        We tested each of these #{length(receipt["case_ids"])} working cases #{job.success.repeats} times using exact-answer scoring: #{Enum.join(receipt["case_ids"], ", ")}. The selection and final cases were held back.

        """

        File.write!(Path.join(dir, "report.md"), report <> diagnostic_terms(job.runbook))
        {:ok, summary, "report.md"}
      else
        {:ok, summary, @report}
      end
    else
      {:ok, summary, @report}
    end
  end

  defp diagnostic_terms(runbook) do
    if ManagedOrder.skills_card?(runbook) do
      ""
    else
      "The pilot costs $20 for this result. The $129 balance of the upfront $149 is refundable.\n" <>
        budget_note(runbook)
    end
  end

  defp budget_note(%{manual_started_at: %DateTime{}, max_gpu_cents: cap}),
    do:
      "\nThe working score reached the agreed stopping point. Colab used 0 cents of the #{cap}-cent compute allowance.\n"

  defp budget_note(_runbook), do: ""

  @impl true
  def finish(%{runbook: %{skills_pilot_offer: offer}} = job)
      when ManagedOrder.is_managed_skill_offer(offer) do
    %{steps: steps} = Factory.get_job!(job.id, load: :steps, actor: %System{})
    baseline = Enum.find(steps, &(&1.kind == :baseline))

    cond do
      saturated?(baseline.summary["qualification"]) ->
        Factory.report_skill_baseline!(job, actor: %System{})

      ManagedOrder.is_colab_skill_offer(offer) and job.runbook.manual_started_at ->
        Factory.start_skill_colab!(job, actor: %System{})

      true ->
        Factory.finish_baseline!(job, actor: %System{})
    end
  end

  def finish(job), do: Factory.finish_baseline!(job, actor: %System{})

  @doc "Whether the original solved at least 90% of its qualification attempts."
  def saturated?(%{"solved" => solved, "attempts" => attempts})
      when is_integer(solved) and is_integer(attempts) and attempts > 0,
      do: solved * 10 >= attempts * 9

  def saturated?(_), do: false
end

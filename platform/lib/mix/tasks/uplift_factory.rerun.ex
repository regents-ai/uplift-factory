defmodule Mix.Tasks.UpliftFactory.Rerun do
  @shortdoc "Measures a reported eval or Skill job again, beside its own earlier measurement"

  @moduledoc """
  Measures the reported job `<job>` again, as a new step with its own files,
  through the factory's job queue on this machine, on the model the factory
  measures with, or on another model Ollama serves on this machine
  (`--model`), with the settings every measurement shares. For an eval job,
  the environment it built, each case asked as many times as in the baseline,
  with Verifiers' own run command (`vf-run`), beside the baseline. For a Skill
  job, the Skill its selection chose, on the selection cases, each asked as
  many times as in the selection, beside the selection's measurement of it;
  the final cases are left alone, measured once in the job's final test. Then
  it prints the rerun's score beside the earlier one, the difference and
  whether it is more than asking again alone produces, and where the rerun's
  report is. The job's report is left as it was. Nothing leaves the machine
  and nothing costs money.

      mix uplift_factory.rerun <job> [--model <name>]

  A model Ollama does not have is pulled first, by hand: `ollama pull <name>`.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EvalRerun, FinalTest, Measurement, SkillRerun}
  alias UpliftFactory.Factory.Step.Run

  @usage "Usage: mix uplift_factory.rerun <job> [--model <name>]"

  # The rerun is heard from as each attempt finishes; one attempt's three tries
  # of at most eight minutes, with Oban's backoff between them, fit well inside
  # this.
  @wait :timer.hours(4)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: [model: :string]) do
      {options, [job_id], []} -> rerun(job_id, options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp rerun(job_id, options) do
    Command.start!()

    actor = %System{}
    model = options[:model] || Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    Command.listen()

    {kind, run} = rerun(job, model, actor)
    state = Command.wait!(job.id, @wait)

    job = Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: actor)

    step =
      job.steps
      |> Enum.filter(&(&1.kind == kind))
      |> Enum.max_by(& &1.inserted_at, DateTime)

    Mix.shell().info(
      Enum.join(
        [
          line("Project", "#{job.project.name} (#{job.project.kind})"),
          line("Job", "#{job.id}, #{job.state}"),
          line(
            "Run with",
            "#{step.tool} #{step.tool_version}, #{run}" <> exit_status(step.exit_status)
          )
        ] ++ if(state == :paused, do: Command.stopped(job), else: measured(kind, step)),
        "\n"
      )
    )
  end

  # Queues the job's rerun step: its kind, and how its attempts run.
  defp rerun(%{project: %{kind: :skill}} = job, model, actor) do
    job |> Factory.rerun_skill(model, actor: actor) |> or_stop()
    {:skill_rerun, "one reply"}
  end

  defp rerun(job, model, actor) do
    job |> Factory.rerun_eval(model, actor: actor) |> or_stop()
    {:eval_rerun, "vf-run"}
  end

  defp measured(_kind, %{summary: %{"error" => error}} = step) do
    [line("Failed", error), line("Output", Path.join(Run.folder(step), "output.log"))]
  end

  defp measured(:skill_rerun, %{summary: summary} = step) do
    [
      line(
        "Selection",
        "#{summary["selection"]["model"]}: #{FinalTest.label(summary["selection"]["selected"])}, #{SkillRerun.solved(summary, "selection")}"
      ),
      line("Rerun", "#{summary["model"]}: #{SkillRerun.solved(summary, "rerun")}"),
      line("Difference", summary |> SkillRerun.comparison() |> Measurement.difference()),
      line(
        "Weights",
        "selection #{summary["selection"]["weights"]}, rerun #{summary["weights"]}"
      ),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path)
    ]
  end

  defp measured(:eval_rerun, %{summary: summary} = step) do
    [
      line(
        "Baseline",
        "#{summary["baseline"]["model"]}: #{EvalRerun.passed(summary, "baseline")}"
      ),
      line("Rerun", "#{summary["model"]}: #{EvalRerun.passed(summary, "rerun")}"),
      line("Difference", summary |> EvalRerun.comparison() |> Measurement.difference()),
      line("Weights", "baseline #{summary["baseline"]["weights"]}, rerun #{summary["weights"]}"),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path)
    ]
  end
end

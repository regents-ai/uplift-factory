defmodule Mix.Tasks.UpliftFactory.Rerun do
  @shortdoc "Measures a reported eval job's environment again, beside its baseline"

  @moduledoc """
  Measures the environment the reported eval job `<job>` built again, as a new
  step with its own files, through the factory's job queue on this machine:
  each case asked as many times as in the baseline, with Verifiers' own run
  command (`vf-run`) and the settings every measurement shares, on the model
  the factory measures with, or on another model Ollama serves on this machine
  (`--model`). Then it prints the rerun's score beside the baseline's, the
  difference and whether it is more than asking again alone produces, and where
  the rerun's report is. The job's report is left as it was. Nothing leaves the
  machine and nothing costs money.

      mix uplift_factory.rerun <job> [--model <name>]

  A model Ollama does not have is pulled first, by hand: `ollama pull <name>`.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EvalRerun, Measurement}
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

    job |> Factory.rerun_eval(model, actor: actor) |> or_stop()
    state = Command.wait!(job.id, @wait)

    job = Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: actor)

    step =
      job.steps
      |> Enum.filter(&(&1.kind == :eval_rerun))
      |> Enum.max_by(& &1.inserted_at, DateTime)

    Mix.shell().info(
      Enum.join(
        [
          line("Project", "#{job.project.name} (#{job.project.kind})"),
          line("Job", "#{job.id}, #{job.state}"),
          line(
            "Run with",
            "#{step.tool} #{step.tool_version}, vf-run" <> exit_status(step.exit_status)
          )
        ] ++ if(state == :paused, do: Command.stopped(job), else: measured(step)),
        "\n"
      )
    )
  end

  defp measured(%{summary: %{"error" => error}} = step) do
    [line("Failed", error), line("Output", Path.join(Run.folder(step), "output.log"))]
  end

  defp measured(%{summary: summary} = step) do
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

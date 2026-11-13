defmodule Mix.Tasks.UpliftFactory.Agree do
  @shortdoc "Records what success means for a Skill job, then measures its baseline"

  @moduledoc """
  Records what success means for the job `<job>`, which waits for it once its
  Skill check has run: a short statement, the folder of task files the Skill is
  measured on, the pass bar (the share of those tasks the Skill must solve,
  from 0 to 1) and who agreed. The tasks are copied into the project's
  workspace, and the baseline runs through the factory's job queue on this
  machine: each task once without the Skill and once with it, on the small open
  model Ollama serves here. Then it prints both scores and where the report is.
  Nothing leaves the machine and nothing costs money.

      mix uplift_factory.agree <job> <tasks folder> --statement "<what success means>" --pass-bar 0.75 --agreed-by "<who agreed>"

  Each task file is `<id>.json`, holding a `prompt` and its `answer`. Once
  recorded, the agreement does not change: a changed agreement is a new job.
  The job then waits for the improvement step.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job
  alias UpliftFactory.Factory.Step.Run

  @usage ~s(Usage: mix uplift_factory.agree <job> <tasks folder> --statement "<what success means>" --pass-bar <0 to 1> --agreed-by "<who agreed>")
  @switches [statement: :string, pass_bar: :float, agreed_by: :string]

  # Three attempts of at most 20 minutes, with Oban's backoff between them, fit inside this.
  @wait :timer.minutes(90)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id, folder], []} -> agree(job_id, Path.expand(folder), options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp agree(job_id, folder, options) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, Job.topic(job.project_id))

    job
    |> Factory.agree(
      %{
        statement: options[:statement],
        tasks: folder,
        pass_bar: options[:pass_bar],
        agreed_by: options[:agreed_by]
      },
      actor: actor
    )
    |> or_stop()

    Command.wait!(job.id, @wait)
    job = Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(lines(job), "\n"))
  end

  defp lines(%Job{project: project, success: success} = job) do
    step = Enum.find(job.steps, &(&1.kind == :baseline))

    [
      line("Project", "#{project.name} (#{project.kind})"),
      line("Job", "#{job.id}, #{job.state}"),
      line("Success", success.statement),
      line("Tasks", success.tasks),
      line("Pass bar", "#{percent(success.pass_bar)} of the tasks solved"),
      line(
        "Agreed",
        "#{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}"
      ),
      line("Baseline", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))
    ] ++ outcome(job, step)
  end

  defp outcome(%Job{state: :awaiting_improvement, success: success}, %{summary: summary} = step) do
    with_skill = summary["with_skill"]

    [
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line("Without Skill", solved(summary["without_skill"], summary["tasks"])),
      line(
        "With Skill",
        solved(with_skill, summary["tasks"]) <> ", " <> bar(with_skill["score"], success.pass_bar)
      ),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Next", "One round of improvement on the Skill, which is not built yet.")
    ]
  end

  defp outcome(%Job{state: :failed}, step) do
    [
      line("Error", step.summary["error"]),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp outcome(%Job{state: :cancelled}, _step),
    do: [line("Stopped", "Someone cancelled the job.")]

  defp solved(%{"solved" => solved, "score" => score}, tasks),
    do: "#{solved} of #{tasks} solved (#{percent(score)})"

  defp bar(score, pass_bar) when score >= pass_bar, do: "meets the pass bar"
  defp bar(_score, _pass_bar), do: "below the pass bar"

  defp percent(share), do: :erlang.float_to_binary(share * 100.0, decimals: 1) <> "%"
end

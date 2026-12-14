defmodule Mix.Tasks.UpliftFactory.ModelClimbCheck do
  @shortdoc "Checks a Model-Climb study folder (pre-GPU soundness & leakage gate)"

  @moduledoc """
  Opens the Model-Climb project `<project>`, or finds it when it is already
  there, takes the study folder (`description.md`, `study.json`, optional
  `dead_ends.json` and `paired_trials.jsonl`) in as a new job, and checks
  through the factory's job queue on this machine whether its pinned parent
  hashes, train/eval leakage separation, and track invariants pass before any
  paid GPU runtime is allocated. Nothing leaves the machine and nothing costs
  money.

      mix uplift_factory.model_climb_check <project> <study folder> --title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job
  alias UpliftFactory.Factory.Step.Run

  @wait :timer.minutes(30)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: Command.owner_switches()) do
      {options, [name, folder], []} ->
        check(name, folder, options)

      _otherwise ->
        Mix.raise(
          "Usage: mix uplift_factory.model_climb_check <project> <study folder> " <>
            Command.owner_usage()
        )
    end
  end

  defp check(name, folder, options) do
    Command.start!()

    actor = %System{}

    project =
      name
      |> Factory.open_project(:model_climb, Command.owner(options), actor: actor)
      |> or_stop()

    Command.listen()

    %Job{id: job_id} =
      project.id |> Factory.open_model_climb(Path.expand(folder), actor: actor) |> or_stop()

    Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(lines(job), "\n"))
  end

  defp lines(%Job{project: project, steps: [step]} = job) do
    [line("Project", "#{project.name} (#{project.kind})")] ++
      Command.owner_lines(project) ++
      [
        line("Workspace", project.workspace),
        line("Job", "#{job.id}, #{job.state}"),
        line("Check", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))
      ] ++ outcome(job, step)
  end

  defp outcome(%Job{state: :awaiting_success} = job, %{summary: summary} = step) do
    [
      line(
        "Study",
        "track #{summary["track"]}, model #{summary["model_config_id"]}, metric #{summary["metric"]} (#{summary["direction"]})"
      ),
      line("Parent", parent_summary(summary)),
      line("Dead ends", Integer.to_string(summary["dead_end_count"] || 0)),
      line("Usable", if(summary["usable"], do: "yes", else: "no")),
      line("Findings", Integer.to_string(length(summary["findings"])))
    ] ++
      Enum.map(summary["findings"], &finding/1) ++
      [line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path), next(job, summary)]
  end

  defp outcome(%Job{state: :failed}, step) do
    [
      line("Error", step.summary["error"]),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp outcome(job, _step), do: Command.stopped(job)

  defp finding(%{"check" => check, "message" => message}),
    do: "  #{String.pad_trailing(check, 18)}#{message}"

  defp next(job, %{"usable" => true}),
    do:
      line(
        "Next",
        "Agree Model-Climb terms: mix uplift_factory.agree #{job.id} --track <weights|architecture|inference> --backend <local|colab> ..."
      )

  defp next(_job, %{"usable" => false}),
    do:
      line("Next", "Fix the study soundness findings and take the folder in again as a new job.")

  defp parent_summary(%{
         "source_kind" => "huggingface",
         "parent_hf_repo" => repo,
         "parent_hf_revision" => rev
       }) do
    "hf:#{repo}@#{rev}"
  end

  defp parent_summary(summary),
    do: "#{summary["parent_version_id"]} (#{summary["parent_content_hash"]})"
end

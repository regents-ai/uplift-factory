defmodule Mix.Tasks.UpliftFactory.ModelCheck do
  @shortdoc "Takes a model job's cases in, checks them and qualifies them"

  @moduledoc """
  Opens the model project `<project>`, or finds it when it is already there,
  and takes cases in as a new job: an eval folder, or the cases of a reported
  eval job (`--eval-job`), less the cases its review rejected. Through the
  factory's job queue on this machine, the Evals line's check reads the cases,
  then the qualification records plain facts about them and says whether they
  are fit to train and measure a small model on, with its reasons. It prints
  both and where their reports are. No model is asked, nothing leaves the
  machine and nothing costs money.

      mix uplift_factory.model_check <project> <eval folder> --title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]
      mix uplift_factory.model_check <project> --eval-job <job> --title "<title>" --company "<company>" --contact-name "<name>" --contact-email <email> [--account <uuid>]

  A project name is lowercase letters and numbers, with single dashes between
  them. Every run names the project's title, what the customer calls the work,
  and its customer: the company, the person to contact and their email, and,
  when there is one, their account (a UUID). A project that is already there
  keeps the title and customer it was opened with; both are printed. The
  folder holds `description.md` and `cases/`, one `<id>.json` file per case
  with a `prompt` and its known-good `answer`. When the cases are fit, the job
  waits for a person to agree what success means (`mix uplift_factory.agree`).
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Qualify}

  # Each step: three attempts, with Oban's backoff between them.
  @wait :timer.minutes(30)

  @impl Mix.Task
  def run(args) do
    {options, positional, invalid} =
      OptionParser.parse(args, strict: [eval_job: :string] ++ Command.owner_switches())

    {eval_job, owner} = Keyword.pop(options, :eval_job)

    case {positional, eval_job, invalid} do
      {[name, folder], nil, []} ->
        check(name, owner, &Factory.open_model(&1, Path.expand(folder), &2))

      {[name], job_id, []} when is_binary(job_id) ->
        check(name, owner, &Factory.open_model_from_eval(&1, job_id, &2))

      _otherwise ->
        Mix.raise(
          "Usage: mix uplift_factory.model_check <project> (<eval folder> | --eval-job <job>) " <>
            Command.owner_usage()
        )
    end
  end

  defp check(name, options, open) do
    Command.start!()

    actor = %System{}

    project =
      name |> Factory.open_project(:model, Command.owner(options), actor: actor) |> or_stop()

    Command.listen()
    %Job{id: job_id} = project.id |> open.(actor: actor) |> or_stop()

    state =
      case Command.wait!(job_id, @wait) do
        :qualify -> Command.wait!(job_id, @wait)
        stopped -> stopped
      end

    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    Mix.shell().info(Enum.join(header(job) ++ outcome(state, job), "\n"))
  end

  defp header(%Job{project: project} = job) do
    source = if job.eval_job_id, do: ["eval job #{job.eval_job_id}"], else: []

    [line("Project", "#{project.name} (#{project.kind})")] ++
      Command.owner_lines(project) ++
      [line("Workspace", project.workspace), line("Job", "#{job.id}, #{job.state}")] ++
      Enum.map(source, &line("Cases from", &1))
  end

  defp outcome(:awaiting_success, job) do
    %{summary: intake} = intake_step = step(job, :model_intake)
    %{summary: %{"facts" => facts} = qualify} = qualify_step = step(job, :qualify)

    [
      line(
        "Check",
        "#{intake_step.tool} #{intake_step.tool_version}" <> exit_status(intake_step.exit_status)
      ),
      line("Cases", "#{intake["cases"]}, usable: #{yes(intake["usable"])}"),
      line("Report", report(intake_step)),
      line(
        "Qualify",
        "#{qualify_step.tool} #{qualify_step.tool_version}" <>
          exit_status(qualify_step.exit_status)
      ),
      line("Grading", facts["grading"]),
      line("Prompts", spread(facts["prompts"])),
      line("Answers", spread(facts["answers"])),
      line("Distinct", "#{facts["distinct_answers"]} answers")
    ] ++
      Enum.map(
        qualify["reasons"],
        &"  #{String.pad_trailing(&1["check"], 12)}#{yes(&1["met"])}: #{&1["message"]}"
      ) ++
      [line("Fit", yes(qualify["fit"])), line("Report", report(qualify_step)), next(job, qualify)]
  end

  defp outcome(_stopped, job), do: Command.stopped(job)

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp report(step), do: Enum.find(step.artifacts, &(&1.kind == :report)).path

  defp spread(nil), do: "none"

  defp spread(lengths), do: Qualify.lengths(lengths)

  defp next(job, %{"fit" => true}) do
    %{"min_held_out_cases" => held_out} = Qualify.thresholds()

    line(
      "Next",
      "A person agrees what success means and how many cases to hold out (at least #{held_out}): mix uplift_factory.agree #{job.id}"
    )
  end

  defp next(_job, %{"fit" => false}),
    do: line("Next", "Fix the cases and take them in again as a new job.")

  defp yes(true), do: "yes"
  defp yes(false), do: "no"
end

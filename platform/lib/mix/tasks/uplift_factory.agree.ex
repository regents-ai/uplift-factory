defmodule Mix.Tasks.UpliftFactory.Agree do
  @shortdoc "Records what success means for a Skill job, then runs it to its report"

  @moduledoc """
  Records what success means for the job `<job>`, which waits for it once its
  Skill check has run: a short statement, the folder of learning tasks the
  improvement may learn from, the folder of unseen tasks kept for the final
  test, the pass bar (the share of the unseen tasks the Skill must solve, from
  0 to 1) and who agreed. The tasks are copied into the project's workspace,
  and the job's steps run one after another through the factory's job queue on
  this machine, on the small open model Ollama serves here:

  1. the baseline: each learning and unseen task once without the Skill and
     once with it;
  2. the improvement: one round of Microsoft's SkillOpt on the learning tasks
     alone, which writes a candidate Skill;
  3. the final test: the Skill and the candidate on the unseen tasks, and the
     job's report.

  It prints each step's results as the step finishes, then whether the pass
  bar was met and where the report is. Nothing leaves the machine and nothing
  costs money.

      mix uplift_factory.agree <job> --learning-tasks <folder> --unseen-tasks <folder> --statement "<what success means>" --pass-bar 0.75 --agreed-by "<who agreed>"

  Each task file is `<id>.json`, holding a `prompt` and its `answer`; no prompt
  may be in both folders. Once recorded, the agreement does not change: a
  changed agreement is a new job.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Job, Step}
  alias UpliftFactory.Factory.Step.Run

  @usage ~s(Usage: mix uplift_factory.agree <job> --learning-tasks <folder> --unseen-tasks <folder> --statement "<what success means>" --pass-bar <0 to 1> --agreed-by "<who agreed>")
  @switches [
    learning_tasks: :string,
    unseen_tasks: :string,
    statement: :string,
    pass_bar: :float,
    agreed_by: :string
  ]

  # Each step: three attempts of at most 45 minutes, with Oban's backoff between them.
  @wait :timer.hours(3)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> agree(job_id, options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp agree(job_id, options) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    Phoenix.PubSub.subscribe(UpliftFactory.PubSub, Job.topic(job.project_id))

    job
    |> Factory.agree(
      %{
        statement: options[:statement],
        learning_tasks: expand(options[:learning_tasks]),
        unseen_tasks: expand(options[:unseen_tasks]),
        pass_bar: options[:pass_bar],
        agreed_by: options[:agreed_by]
      },
      actor: actor
    )
    |> or_stop()
    |> Ash.load!(:project, actor: actor)
    |> agreed()
    |> print()

    follow(job.id, actor)
  end

  # Prints each step's results as its job moves on, until the job stops.
  defp follow(job_id, actor) do
    %Job{state: state} = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state in [:improvement, :final_test], do: follow(job_id, actor)
  end

  defp agreed(%Job{project: project, success: success} = job) do
    [
      line("Project", "#{project.name} (#{project.kind})"),
      line("Job", job.id),
      line("Success", success.statement),
      line("Learning", success.learning_tasks),
      line("Unseen", success.unseen_tasks),
      line("Pass bar", "#{percent(success.pass_bar)} of the unseen tasks solved"),
      line(
        "Agreed",
        "#{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}"
      )
    ]
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:improvement, job) do
    %{summary: summary} = step = step(job, :baseline)

    [
      ran("Baseline", step),
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line("Without Skill", sets(summary, "without_skill")),
      line("With Skill", sets(summary, "with_skill"))
    ]
  end

  defp moved(:final_test, job) do
    %{summary: summary} = step = step(job, :improvement)

    [
      ran("Improvement", step),
      line("Rounds", rounds(summary)),
      line(
        "Learning",
        "original #{percent(summary["original"]["score"])}, candidate #{percent(summary["candidate"]["score"])}"
      ),
      line("Candidate", Path.join([Run.folder(step), Improvement.candidate(), "SKILL.md"]))
    ]
  end

  defp moved(:reported, job) do
    %{summary: summary} = step = step(job, :final_test)

    [
      ran("Final test", step),
      line("Original", solved(summary, "original")),
      line("Candidate", solved(summary, "candidate")),
      line("Pass bar", if(summary["pass_bar_met"], do: "met", else: "not met")),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, reported")
    ]
  end

  defp moved(:failed, job) do
    step = Enum.find(job.steps, &(&1.summary["error"] != nil))

    [
      line("Failed", "#{step.kind}: #{step.summary["error"]}"),
      line("Output", Path.join(Run.folder(step), "output.log"))
    ]
  end

  defp moved(:cancelled, _job), do: [line("Stopped", "Someone cancelled the job.")]

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp sets(summary, arm) do
    Enum.map_join(~w(learning unseen), ", ", fn set ->
      %{"solved" => solved, "score" => score} = summary["arms"][arm][set]
      "#{set} #{solved} of #{summary["tasks"][set]} (#{percent(score)})"
    end)
  end

  defp solved(summary, arm) do
    %{"solved" => solved, "score" => score} = summary["arms"][arm]["unseen"]
    "#{solved} of #{summary["tasks"]["unseen"]} unseen tasks solved (#{percent(score)})"
  end

  defp rounds(%{"rounds" => %{"budget" => budget, "kept" => kept}, "changed" => changed}) do
    if changed,
      do: "#{kept} of #{budget} kept its edits",
      else: "#{budget} run, no edit kept: the candidate is the original"
  end

  defp expand(nil), do: nil
  defp expand(folder), do: Path.expand(folder)

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp percent(share), do: :erlang.float_to_binary(share * 100.0, decimals: 1) <> "%"
end

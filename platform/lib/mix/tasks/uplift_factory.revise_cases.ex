defmodule Mix.Tasks.UpliftFactory.ReviseCases do
  @shortdoc "Fixes or drops the cases a Skill job's scoring check blocked on, then runs the job on"

  @moduledoc """
  Revises the cases of the Skill job `<job>`, which waits for them when its
  scoring check found a case whose known-good answer does not score as
  passing, whose wrong answer or an empty reply does, or that has no wrong
  answer to check. `--fixes` names a JSON file giving, by case id, a case's
  new `answer`, its `wrong` answer, or both:

      {"<case>": {"wrong": "<a plausible wrong answer>"}}

  `--drop` takes a case out of its set for good (given once for each case),
  and `--reason` says why; `--revised-by` says who revised them. Every case
  stays in the set the agreement split it into, and each revision is recorded
  on the job and in its report. The scoring check then runs again and, once
  every case passes, the job runs on to its report, printing each step's
  results as `mix uplift_factory.agree` does. Nothing leaves the machine and
  nothing costs money.

      mix uplift_factory.revise_cases <job> [--fixes <fixes.json>] [--drop <case> --reason "<why>"] --revised-by "<who>"
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias Mix.UpliftFactory.{Command, SkillChain}
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage ~s{Usage: mix uplift_factory.revise_cases <job> [--fixes <fixes.json>] [--drop <case> --reason "<why>"] --revised-by "<who>"}
  @switches [fixes: :string, drop: :keep, reason: :string, revised_by: :string]

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> revise(job_id, options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp revise(job_id, options) do
    fixes = fixes(options[:fixes])
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(actor: actor) |> or_stop()
    Command.listen()

    job
    |> Factory.revise_cases(
      %{
        fixes: fixes,
        dropped: Keyword.get_values(options, :drop),
        reason: options[:reason],
        revised_by: options[:revised_by]
      },
      actor: actor
    )
    |> or_stop()
    |> revised()
    |> print()

    SkillChain.follow(job.id, actor)
  end

  defp fixes(nil), do: %{}

  # The file is on this machine, named by the operator running the command.
  # sobelow_skip ["Traversal.FileModule"]
  defp fixes(file) do
    with {:ok, json} <- File.read(Path.expand(file)),
         {:ok, %{} = fixes} <- Jason.decode(json) do
      fixes
    else
      _unreadable -> Mix.raise("#{file} is not a JSON object of fixes by case id")
    end
  end

  defp revised(job) do
    revision = List.last(job.case_revisions)

    [
      line("Job", "#{job.id}, #{job.state}"),
      line("Fixed", names(revision.fixed)),
      line("Dropped", names(revision.dropped))
    ] ++
      if(revision.reason, do: [line("Reason", revision.reason)], else: []) ++
      [
        line(
          "Revised",
          "#{revision.revised_by}, #{Calendar.strftime(revision.revised_at, "%Y-%m-%d %H:%M UTC")}"
        )
      ]
  end

  defp names([]), do: "none"
  defp names(ids), do: Enum.join(ids, ", ")

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))
end

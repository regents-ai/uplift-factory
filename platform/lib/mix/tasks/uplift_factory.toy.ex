defmodule Mix.Tasks.UpliftFactory.Toy do
  @shortdoc "Runs one line's public sample from its intake to its report"

  @moduledoc """
  Runs the public sample of one of the factory's four lines from its intake to
  its report, through the operator commands the README documents, one after
  another, as a new job in the line's own toy project. Where the chain waits
  for a person, it gives the sample's documented answer through that person's
  own command, saying it is the public sample (`Public sample (toy run)`):

  - `skills`: `skill_check` on `samples/skills/release-slug`, `agree` with its
    cases, then `package`, in the project `toy-release-slug`;
  - `evals`: `eval_check` on `samples/evals/support-triage`, `agree`, then
    `review`, rejecting the office-hours case, in `toy-support-triage`;
  - `environments`: `environment_check` on the csv-dedupe Skill, `agree`, then
    `supply_tasks` with its three tasks, in `toy-csv-dedupe`, its tasks run in
    Docker with no network;
  - `models`: `model_check` on `samples/models/expense-categories`, `agree` on
    Nemotron 3 Nano 4B's own BF16 weights as Ollama serves them here
    (`uplift/nemotron-3-nano-4b:bf16`), then `approve_training`, in
    `toy-expense-categories`.

  Each command prints its lines as each step finishes, and how long it took.
  Then `report` prints where the report and the deliverables are. It stops
  with an error, and exit status 1, when the job is not where the next command
  needs it, or is not reported at the end. Every tool the commands run is the
  real, pinned one; what each needs on this machine is in the README's Toys
  section.

      mix uplift_factory.toy skills|evals|environments|models
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  require Ash.Query

  alias UpliftFactory.Actors
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Job

  @usage "Usage: mix uplift_factory.toy skills|evals|environments|models|forecasting|model_climb"
  @samples Path.expand("../../../../samples", __DIR__)
  @owner [
    "--company",
    "Sample Co",
    "--contact-name",
    "Sam Sample",
    "--contact-email",
    "sam@example.com"
  ]
  @person "Public sample (toy run)"

  @impl Mix.Task
  def run([line]) when line in ~w(skills evals environments models forecasting model_climb) do
    started = System.monotonic_time(:second)
    %{project: project, intake: {intake, material, title}, stages: stages} = toy(line)

    command(intake, [project, sample(material), "--title", title | @owner])
    job_id = newest_job(project)
    expect(job_id, :awaiting_success, intake)

    for {task, args, state} <- stages do
      command(task, [job_id | args])
      expect(job_id, state, task)
    end

    command("uplift_factory.report", [job_id])

    print([
      "",
      line(
        "Toy",
        "#{line}: job #{job_id} reported, #{System.monotonic_time(:second) - started} s in all"
      )
    ])
  end

  def run(_args), do: Mix.raise(@usage)

  defp toy("skills"),
    do: %{
      project: "toy-release-slug",
      intake: {"uplift_factory.skill_check", "skills/release-slug", "Release slugs"},
      stages: [
        {"uplift_factory.agree",
         [
           "--cases",
           sample("skill-cases/release-slug"),
           "--selection",
           "0.2",
           "--final",
           "0.2",
           "--statement",
           "Given a release title, the agent replies with its release slug and nothing else.",
           "--pass-bar",
           "0.8",
           "--repeats",
           "3",
           "--agreed-by",
           @person
         ], :reported},
        {"uplift_factory.package", [], :reported}
      ]
    }

  defp toy("evals"),
    do: %{
      project: "toy-support-triage",
      intake: {"uplift_factory.eval_check", "evals/support-triage", "Support triage"},
      stages: [
        {"uplift_factory.agree",
         [
           "--statement",
           "The reply is exactly the label the team gave the message, and nothing else.",
           "--pass-bar",
           "0.9",
           "--repeats",
           "3",
           "--agreed-by",
           @person
         ], :awaiting_review},
        {"uplift_factory.review",
         [
           "--reviewed-by",
           @person,
           "--notes",
           "The office-hours question could fairly be account or feature.",
           "--reject",
           "office-hours"
         ], :reported}
      ]
    }

  defp toy("environments"),
    do: %{
      project: "toy-csv-dedupe",
      intake:
        {"uplift_factory.environment_check", "environments/csv-dedupe/skill", "CSV duplicates"},
      stages: [
        {"uplift_factory.agree",
         [
           "--statement",
           "Removing duplicate CSV rows: exact duplicates, duplicates by a named column, and duplicates that differ only by spaces.",
           "--task-count",
           "3",
           "--sound-bar",
           "1.0",
           "--repeats",
           "3",
           "--agreed-by",
           @person
         ], :awaiting_tasks},
        {"uplift_factory.supply_tasks", [sample("environments/csv-dedupe/tasks")], :reported}
      ]
    }

  defp toy("models"),
    do: %{
      project: "toy-expense-categories",
      intake: {"uplift_factory.model_check", "models/expense-categories", "Expense categories"},
      stages: [
        {"uplift_factory.agree",
         [
           "--statement",
           "The small model files each expense line under the same category our finance team gives it, as often as the hosted model does.",
           "--candidate-model",
           "uplift/nemotron-3-nano-4b:bf16",
           "--candidate-weights",
           "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
           "--reference-model",
           "gpt-oss:120b",
           "--training-bar",
           "0.1",
           "--replacement-bar",
           "0.9",
           "--held-out",
           "0.3",
           "--repeats",
           "3",
           "--agreed-by",
           @person
         ], :awaiting_training_approval},
        {"uplift_factory.approve_training",
         ["--learning-rate", "0.0001", "--approved-by", @person], :reported}
      ]
    }

  defp toy("forecasting"),
    do: %{
      project: "toy-grid-load-forecast",
      intake: {"uplift_factory.forecast_check", "forecasting", "Daily regional grid load"},
      stages: [
        {"uplift_factory.agree",
         [
           "--statement",
           "Causal 7-day probabilistic demand forecast beats seasonal naive on held-out walk-forward CRPS.",
           "--baseline-model",
           "classical/seasonal-naive",
           "--candidate-model",
           "classical/ets-damped",
           "--horizon",
           "7",
           "--season-length",
           "7",
           "--n-origins",
           "24",
           "--step-size",
           "3",
           "--cutoff-ratio",
           "0.7",
           "--improvement-bar",
           "0.1",
           "--agreed-by",
           @person
         ], :reported},
        {"uplift_factory.package", [], :reported}
      ]
    }

  defp toy("model_climb"),
    do: %{
      project: "toy-deltaleague-model-climb",
      intake:
        {"uplift_factory.model_climb_check", "model-climb/deltaleague-toy",
         "Delta League 1B Architecture Capacity-Packing Sample"},
      stages: [
        {"uplift_factory.agree",
         [
           "--statement",
           "Capacity-packed 2B W8A8 FP8 + Hybrid INT6/INT5 + STE-W8A8 beats baseline on 8-domain bits/byte.",
           "--track",
           "architecture",
           "--backend",
           "local",
           "--improvement-bar",
           "0.02",
           "--level",
           "0.05",
           "--agreed-by",
           @person
         ], :reported},
        {"uplift_factory.package", [], :reported}
      ]
    }

  # A sample's folder, as the README's commands name it from `platform/`.
  defp sample(folder),
    do: @samples |> Path.join(folder) |> Path.relative_to(File.cwd!(), force: true)

  # Runs `task` as an operator types it, and prints how long it took.
  defp command(task, args) do
    print(["", "mix #{task} #{Enum.map_join(args, " ", &quoted/1)}"])
    started = System.monotonic_time(:second)
    Mix.Task.run(task, args)
    print([line("Took", "#{System.monotonic_time(:second) - started} s")])
  end

  defp quoted(arg), do: if(String.contains?(arg, " "), do: ~s("#{arg}"), else: arg)

  # The project's newest job: the one its intake has just opened.
  defp newest_job(project_name) do
    actor = %Actors.System{}
    project = project_name |> Factory.get_project(actor: actor) |> or_stop()

    Job
    |> Ash.Query.filter(project_id == ^project.id)
    |> Ash.Query.sort(inserted_at: :desc)
    |> Ash.Query.limit(1)
    |> Ash.read_one!(actor: actor)
    |> Map.fetch!(:id)
  end

  defp expect(job_id, state, task) do
    case Factory.get_job!(job_id, actor: %Actors.System{}) do
      %Job{state: ^state, paused_at: nil} ->
        :ok

      job ->
        Mix.raise(
          "The toy stopped: after #{task}, job #{job_id} is #{job.state}#{paused(job)}, not #{state}."
        )
    end
  end

  defp paused(%Job{paused_at: nil}), do: ""
  defp paused(_job), do: " and paused"

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))
end

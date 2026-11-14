defmodule Mix.Tasks.UpliftFactory.Agree do
  @shortdoc "Records what success means for a job, then runs a Skill or model job on"

  @moduledoc """
  Records what success means for the job `<job>`, which waits for it once its
  intake check has run. A Skill job then runs to its report through the
  factory's job queue on this machine, on the small open model Ollama serves
  here. Every agreement has a short statement, the pass bar (a share from 0 to
  1), how many times each task or case is asked in every measurement
  (`--repeats`, 3 when not given) and who agreed.

  For a Skill job, it also names the folder of learning tasks the improvement
  may learn from and the folder of unseen tasks kept for the final test; the
  pass bar is the share of the attempts at the unseen tasks the Skill must
  solve. The tasks are copied into the project's workspace, and the steps run
  one after another:

  1. the baseline: each learning and unseen task, asked `repeats` times
     without the Skill and as many with it;
  2. the improvement: one round of Microsoft's SkillOpt on the learning tasks
     alone, which writes a candidate Skill;
  3. the final test: the Skill and the candidate on the unseen tasks, asked
     `repeats` times each, and the job's report.

  It prints each step's results as the step finishes, with whether each
  difference is more than asking again alone produces, then whether the pass
  bar was met and where the report is.

  For an eval job, the statement says what a pass is, and the pass bar is the
  share of the model's attempts at the cases that must pass. The job's cases
  must have passed their intake check. The job then waits for a person to
  review its cases (`mix uplift_factory.review`).

  For an environment job, the statement says what the environment must cover;
  `--task-count` how many tasks it holds; `--sound-bar` the reward (0 to 1) a
  task's known-good solution must reach and an empty or wrong attempt must
  not; `--repeats` how many times each task is asked in its baseline. The job's
  material must have passed its intake check. The job then waits for its tasks
  (`mix uplift_factory.supply_tasks`).

  For a model job, the statement says what the customer wants from the model;
  `--candidate-model` is the small model to train, as Ollama serves it here,
  and `--candidate-weights` the Hugging Face repository (`org/name`) training
  would start from; `--reference-model` the model it would replace;
  `--training-bar` the share (0 to 1) of the held-out attempts the trained
  model must solve beyond what it did before, by more than chance;
  `--replacement-bar` the share of them it must solve to replace the
  reference; `--held-out` the share of the cases held back from training to
  measure it. The job's cases must have been found fit. The cases are split
  once, and the steps run one after another:

  1. the baseline: the candidate and the reference on the held-out cases, each
     asked `repeats` times (a reference Ollama does not serve here is recorded
     as not measured; nothing is pulled);
  2. the training environment: the training cases alone, packaged as a
     Verifiers environment;
  3. the training plan: prime-rl's settings and the training data, checked
     with prime-rl's own loader but not run, and the job's report.

  The job then waits for a person to approve training. Nothing trains.

  Nothing leaves the machine and nothing costs money.

      mix uplift_factory.agree <job> --learning-tasks <folder> --unseen-tasks <folder> --statement "<what success means>" --pass-bar 0.75 [--repeats 3] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what a pass is>" --pass-bar 0.75 [--repeats 3] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what it must cover>" --task-count 3 --sound-bar 1.0 [--repeats 3] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what the model must do>" --candidate-model <ollama name> --candidate-weights <org/name> --reference-model <ollama name> --training-bar 0.1 --replacement-bar 0.9 --held-out 0.3 [--repeats 3] --agreed-by "<who agreed>"

  Each task file is `<id>.json`, holding a `prompt` and its `answer`; no prompt
  may be in both folders. Once recorded, the agreement does not change: a
  changed agreement is a new job.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Improvement, Job, Measurement, ModelBaseline, Step}
  alias UpliftFactory.Factory.Step.Run

  @usage ~s{Usage: mix uplift_factory.agree <job> [--learning-tasks <folder> --unseen-tasks <folder>] --statement "<what success means>" (--pass-bar <0 to 1> | --task-count <count> --sound-bar <0 to 1> | --candidate-model <name> --candidate-weights <org/name> --reference-model <name> --training-bar <0 to 1> --replacement-bar <0 to 1> --held-out <0 to 1>) [--repeats <count>] --agreed-by "<who agreed>"}
  @switches [
    learning_tasks: :string,
    unseen_tasks: :string,
    statement: :string,
    pass_bar: :float,
    task_count: :integer,
    sound_bar: :float,
    candidate_model: :string,
    candidate_weights: :string,
    reference_model: :string,
    training_bar: :float,
    replacement_bar: :float,
    held_out: :float,
    repeats: :integer,
    agreed_by: :string
  ]

  # The longest time without news: the improvement's three tries of at most 45
  # minutes, with Oban's backoff between them. A measurement is heard from as
  # each attempt finishes.
  @wait :timer.hours(4)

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
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    Command.listen()

    job
    |> agree(job.project.kind, Map.new(options), actor)
    |> or_stop()
    |> Ash.load!(:project, actor: actor)
    |> agreed()
    |> print()

    case job.project.kind do
      kind when kind in [:skill, :model] ->
        follow(job.id, actor)

      :eval ->
        print([line("Next", "A person reviews the cases: mix uplift_factory.review #{job.id}")])

      :environment ->
        print([
          line(
            "Next",
            "An operator supplies the tasks in Harbor's format: mix uplift_factory.supply_tasks #{job.id} <tasks folder>"
          )
        ])
    end
  end

  defp agree(job, :skill, options, actor) do
    options =
      Map.merge(options, %{
        learning_tasks: expand(options[:learning_tasks]),
        unseen_tasks: expand(options[:unseen_tasks])
      })

    Factory.agree_skill(job, options, actor: actor)
  end

  defp agree(job, :eval, options, actor), do: Factory.agree_eval(job, options, actor: actor)

  defp agree(job, :model, options, actor), do: Factory.agree_model(job, options, actor: actor)

  defp agree(job, :environment, options, actor) do
    {count, options} = Map.pop(options, :task_count)
    Factory.agree_environment(job, Map.put(options, :tasks, count), actor: actor)
  end

  # Prints each step's results as its job moves on, until the job stops.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])

    if state in [:improvement, :final_test, :training_package, :training_plan],
      do: follow(job_id, actor)
  end

  defp agreed(%Job{project: project} = job) do
    %{agreed_by: agreed_by, agreed_at: agreed_at} =
      job.success || job.coverage || job.model_success

    [line("Project", "#{project.name} (#{project.kind})"), line("Job", job.id)] ++
      terms(job) ++
      [line("Agreed", "#{agreed_by}, #{Calendar.strftime(agreed_at, "%Y-%m-%d %H:%M UTC")}")]
  end

  defp terms(%Job{project: %{kind: :skill}, success: success, skill_tasks: tasks}) do
    [
      line("Success", success.statement),
      line("Learning", tasks.learning),
      line("Unseen", tasks.unseen),
      line("Pass bar", "#{percent(success.pass_bar)} of the attempts at the unseen tasks solved"),
      line("Repeats", "each task asked #{success.repeats} times in every measurement")
    ]
  end

  defp terms(%Job{project: %{kind: :eval}, success: success}) do
    [
      line("A pass", success.statement),
      line("Pass bar", "#{percent(success.pass_bar)} of the attempts at the cases passed"),
      line("Repeats", "each case asked #{success.repeats} times")
    ]
  end

  defp terms(%Job{project: %{kind: :environment}, coverage: coverage}) do
    [
      line("Coverage", coverage.statement),
      line("Tasks", Integer.to_string(coverage.tasks)),
      line(
        "Sound bar",
        "a known-good solution scores at least #{coverage.sound_bar}, an empty or wrong attempt less"
      ),
      line("Repeats", "each task asked #{coverage.repeats} times in its baseline")
    ]
  end

  defp terms(%Job{project: %{kind: :model}, model_success: success}) do
    [
      line("Success", success.statement),
      line(
        "Candidate",
        "#{success.candidate_model}, from the weights #{success.candidate_weights}"
      ),
      line("Reference", success.reference_model),
      line(
        "Training bar",
        "#{percent(success.training_bar)} more of the held-out attempts solved after training, by more than chance"
      ),
      line("Replace bar", "#{percent(success.replacement_bar)} of the held-out attempts solved"),
      line(
        "Split",
        "#{length(success.training_cases)} training cases, #{length(success.held_out_cases)} held out"
      ),
      line("Held out", Enum.join(success.held_out_cases, ", ")),
      line("Repeats", "each case asked #{success.repeats} times in every measurement")
    ]
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:improvement, job) do
    %{summary: summary} = step = step(job, :baseline)

    [
      ran("Baseline", step),
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line("Without Skill", sets(summary, "without_skill")),
      line("With Skill", sets(summary, "with_skill")),
      line("Difference", differences(summary, "without_skill", "with_skill"))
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
      line("Difference", differences(summary, "original", "candidate")),
      line("Pass bar", if(summary["pass_bar_met"], do: "met", else: "not met")),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, reported")
    ]
  end

  defp moved(:training_package, job) do
    %{summary: summary} = step = step(job, :model_baseline)

    [
      ran("Baseline", step),
      line("Candidate", ModelBaseline.measured(summary, "candidate") <> " at the held-out cases"),
      line("Reference", ModelBaseline.measured(summary, "reference"))
    ] ++
      Enum.map(
        summary["comparisons"],
        &line("Difference", Measurement.difference(&1) <> ", candidate against reference")
      )
  end

  defp moved(:training_plan, job) do
    %{summary: summary} = step = step(job, :training_package)

    [
      ran("Training env", step),
      line(
        "Package",
        "#{summary["package"]} #{summary["version"]}, #{summary["cases"]} training cases"
      ),
      line("Wheel", Path.join(Run.folder(step), summary["wheel"]))
    ]
  end

  defp moved(:awaiting_training_approval, job) do
    %{summary: summary} = step = step(job, :training_plan)
    folder = Run.folder(step)

    [
      ran("Training plan", step),
      line("Settings", Path.join(folder, summary["plan"]["settings"])),
      line(
        "Data",
        "#{Path.join(folder, summary["plan"]["dataset"])}, #{summary["dataset"]["rows"]} rows"
      ),
      line("Loader", loader(summary["settings"])),
      line("Steps", "#{summary["plan"]["max_steps"]} planned; nothing has trained"),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, awaiting training approval")
    ]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp loader(%{"valid" => true}), do: "prime-rl's own loader accepts the settings"

  defp loader(%{"valid" => false}),
    do: "prime-rl's own loader refuses the settings; see the report"

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp sets(summary, arm),
    do: Enum.map_join(~w(learning unseen), ", ", &"#{&1} #{Measurement.solved(summary, arm, &1)}")

  defp differences(summary, reference, arm) do
    Enum.map_join(summary["tasks"] |> Map.keys() |> Enum.sort(), ", ", fn set ->
      "#{set} " <>
        (summary |> Measurement.comparison(set, reference, arm) |> Measurement.difference())
    end)
  end

  defp solved(summary, arm),
    do: Measurement.solved(summary, arm, "unseen") <> " at the unseen tasks"

  defp rounds(%{"rounds" => %{"budget" => budget, "kept" => kept}, "changed" => changed}) do
    if changed,
      do: "#{kept} of #{budget} kept its edits",
      else: "#{budget} run, no edit kept: the candidate is the original"
  end

  defp expand(nil), do: nil
  defp expand(folder), do: Path.expand(folder)

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp percent(share), do: Measurement.percent(share)
end

defmodule Mix.Tasks.UpliftFactory.SupplyTasks do
  @shortdoc "Supplies an environment job's tasks in Harbor's format and runs them to its report"

  @moduledoc """
  Takes the tasks folder in or generates tasks from the agreed environment's
  CSV cases, then runs them through the factory's
  job queue on this machine, one step after another:

  1. the task check: each task loaded with Harbor's own task loader;
  2. the soundness check: each task run in Harbor's own trials with its
     known-good solution and with nothing, each time in a fresh container with
     no network; a task is sound when its known-good solution reaches the sound
     bar and doing nothing does not;
  3. with at least as many sound tasks as were agreed, the baseline: each sound
     task attempted `repeats` times by the small open model Ollama serves here,
     in the agreed one-reply or multi-turn mode; and the job's report.

  It prints each step's results as the step finishes, then where the report is.
  Nothing leaves the machine, nothing is pulled or built, and nothing costs
  money. Both modes are compatibility tests: the candidate and the verifier
  use the same trial container, so grading assumes no tampering.

      mix uplift_factory.supply_tasks <job> <tasks folder>
      mix uplift_factory.supply_tasks <job> --generate-csv <image@sha256:digest>
      mix uplift_factory.supply_tasks <job> --generate <image@sha256:digest>
      mix uplift_factory.supply_tasks <job> --generate-colab <image@sha256:digest> [--gpu L4|G4|A100|H100] [--method auto|repo2rlenv|skill2env]

  For generation, the input folder to the job contains `environment-cases.json`
  naming format `csv-dedupe/1` and exactly the agreed number of cases. Each has
  `id`, `file` (a CSV directly inside `examples/`) and one `operation`:
  `exact`, `trimmed` or `by-column` (also give its `column`). The image
  must already be on this machine and contain Bash, head and Python 3.

  The folder holds one folder per task in Harbor's task format (Harbor 0.28.0,
  task schema 1.4): `instruction.md`; `task.toml`, with every network mode
  `"no-network"` and, under `[environment]`, `docker_image` naming an image
  already on this machine by digest alone, with no tag (`"name@sha256:..."`);
  `environment/`, files copied into the task's container, with no `Dockerfile`
  and no `docker-compose.yaml`; `tests/test.sh`, which writes the task's reward
  to `/logs/verifier/reward.txt`; and `solution/solve.sh`, a known-good
  solution.
  There must be at least as many usable tasks as were agreed.

  Tasks with findings, or that the soundness check refuses, leave the job
  waiting for its tasks: fix them and supply the folder again. With too few
  sound tasks the job is reported without a baseline.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EnvironmentBaseline, Soundness, Step}

  # Each step: three attempts of at most two hours, with Oban's backoff between them.
  @wait :timer.hours(7)

  @usage "Usage: mix uplift_factory.supply_tasks <job> (<tasks folder> | --generate-csv <image@sha256:digest> | --generate <image@sha256:digest> | --generate-colab <image@sha256:digest> [--gpu auto|L4|G4|A100|H100] [--method auto|repo2rlenv|skill2env])"

  @switches [
    generate_csv: :string,
    generate: :string,
    generate_colab: :string,
    gpu: :string,
    method: :string
  ]

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} ->
        run_generated(job_id, options)

      {[], [job_id, folder], []} ->
        start(job_id, &Factory.supply_tasks(&1, Path.expand(folder), actor: &2))

      _other ->
        Mix.raise(@usage)
    end
  end

  defp run_generated(job_id, options) do
    case {options[:generate_csv], options[:generate], options[:generate_colab]} do
      {image, nil, nil} when is_binary(image) ->
        start(job_id, &Factory.generate_tasks(&1, image, %{generator: :csv}, actor: &2))

      {nil, image, nil} when is_binary(image) ->
        start(job_id, &Factory.generate_tasks(&1, image, %{generator: :llm}, actor: &2))

      {nil, nil, image} when is_binary(image) ->
        params =
          %{generator: :colab, method: parse_method(options[:method])}
          |> maybe_put_gpu(parse_gpu(options[:gpu]))

        start(job_id, &Factory.generate_tasks(&1, image, params, actor: &2))

      _other ->
        Mix.raise(@usage)
    end
  end

  defp parse_gpu(nil), do: nil
  defp parse_gpu("auto"), do: :auto
  defp parse_gpu("AUTO"), do: :auto
  defp parse_gpu("L4"), do: :L4
  defp parse_gpu("G4"), do: :G4
  defp parse_gpu("A100"), do: :A100
  defp parse_gpu("H100"), do: :H100

  defp parse_gpu(other),
    do: Mix.raise("Unsupported --gpu #{other}; use auto, L4, G4, A100, or H100")

  defp parse_method(nil), do: :auto
  defp parse_method("auto"), do: :auto
  defp parse_method("repo2rlenv"), do: :repo2rlenv
  defp parse_method("skill2env"), do: :skill2env

  defp parse_method(other),
    do: Mix.raise("Unsupported --method #{other}; use auto, repo2rlenv, or skill2env")

  defp maybe_put_gpu(params, nil), do: params
  defp maybe_put_gpu(params, gpu), do: Map.put(params, :gpu, gpu)

  defp start(job_id, supply) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    drain_notifications()
    Command.listen()

    supply.(job, actor) |> or_stop()

    print([
      line("Project", "#{job.project.name} (#{job.project.kind})"),
      line("Job", job.id)
    ])

    follow(job.id, actor)
  end

  # Prints each step's results as its job moves on, until the job stops.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state in [:task_check, :soundness, :environment_baseline], do: follow(job_id, actor)
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:task_check, job), do: generated(latest(job, :task_generation))
  defp moved(:soundness, job), do: checked(job, latest(job, :task_check))
  defp moved(:environment_baseline, job), do: sound(latest(job, :soundness))

  defp moved(:awaiting_tasks, job) do
    step = job.steps |> Enum.filter(& &1.finished_at) |> Enum.max_by(& &1.finished_at, DateTime)

    ran =
      case step.kind do
        :task_generation -> generated(step)
        :task_check -> checked(job, step)
        :soundness -> sound(step)
      end

    next =
      if step.kind == :task_generation,
        do: "Fix the generation input in a new job or supply Harbor tasks for this job.",
        else: "Fix the tasks and supply the folder again."

    ran ++ [line("Next", next)]
  end

  defp moved(:reported, job) do
    ran =
      case latest(job, :environment_baseline) do
        nil ->
          sound(latest(job, :soundness)) ++ [line("Baseline", "none: too few tasks are sound")]

        baseline ->
          baseline(baseline)
      end

    ran ++ [line("Job", "#{job.id}, reported")]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp generated(%{summary: %{"usable" => false, "reason" => reason}} = step),
    do: [ran("Generate", step), line("Finding", reason), line("Report", report(step))]

  defp generated(%{summary: %{"tasks" => tasks}} = step),
    do: [
      ran("Generate", step),
      line("Tasks", Enum.join(tasks, ", ")),
      line("Report", report(step))
    ]

  defp checked(job, %{summary: summary} = step) do
    [
      ran("Check", step),
      line("Tasks", "#{summary["tasks"]} supplied, #{summary["wanted"]} agreed"),
      line("Usable", Enum.join(summary["usable_tasks"], ", ")),
      line("Findings", Integer.to_string(length(summary["findings"])))
    ] ++
      Enum.flat_map(summary["findings"], &finding/1) ++
      [line("Copied to", job.tasks), line("Report", report(step))]
  end

  defp finding(%{"check" => check, "tasks" => tasks, "message" => message, "details" => details}) do
    named = if tasks == [], do: "", else: ": #{Enum.join(tasks, ", ")}"

    ["  #{String.pad_trailing(check, 12)}#{message}#{named}"] ++
      Enum.map(details, fn {task, detail} -> "    #{task}: #{detail}" end)
  end

  defp sound(%{summary: %{"refused" => [_ | _] = refused}} = step) do
    [ran("Soundness", step), line("Refused", "#{length(refused)} tasks, before anything started")] ++
      Enum.map(refused, &"  #{&1["task"]}: #{&1["reason"]}") ++
      [line("Report", report(step))]
  end

  defp sound(%{summary: summary} = step) do
    [
      ran("Soundness", step),
      line("Containers", containers(summary["containers"])),
      line("Sound", "#{Soundness.sound(summary)}: #{Enum.join(summary["sound_tasks"], ", ")}")
    ] ++
      for(
        %{"sound" => false} = task <- summary["tasks"],
        do: "  #{task["task"]}: #{task["reason"]}"
      ) ++
      [line("Report", report(step))]
  end

  defp baseline(%{summary: summary} = step) do
    [
      ran("Baseline", step),
      line("Model", "#{summary["model"]} (#{summary["weights"]})"),
      line(
        "Attempts",
        "each sound task #{summary["repeats"]} times, with #{EnvironmentBaseline.mode(summary)}"
      ),
      line("Containers", containers(summary["containers"])),
      line("Passed", EnvironmentBaseline.passed(summary))
    ] ++
      Enum.map(summary["tasks"], &"  #{&1["task"]}: #{&1["passed"]} of #{length(&1["rewards"])}") ++
      [line("Report", report(step))]
  end

  defp containers(%{"started" => started, "network" => network, "left" => left}),
    do: "#{started} started, every one with network #{network}, #{left} left"

  defp latest(job, kind) do
    job.steps
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime, fn -> nil end)
  end

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp report(step), do: Enum.find(step.artifacts, &(&1.kind == :report)).path

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp drain_notifications do
    receive do
      {:notification, :factory_jobs, _payload} -> drain_notifications()
    after
      0 -> :ok
    end
  end
end

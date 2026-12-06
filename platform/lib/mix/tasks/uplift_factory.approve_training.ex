defmodule Mix.Tasks.UpliftFactory.ApproveTraining do
  @shortdoc "Records a person's approval of a model job's training, then runs it to its report"

  @moduledoc """
  Records a person's approval of the training of the model job `<job>`, which
  waits for it once its training plan is written: the learning rate training
  runs at (`--learning-rate`, above 0), which the plan leaves to prime-rl's
  default, and who approved (`--approved-by`).

  Then it runs the job to its report through the factory's job queue on this
  machine:

  1. the training: a LoRA adapter trained on this Mac's own GPU with Hugging
     Face's TRL and PEFT, on the plan's weights, settings and training rows,
     at the approved learning rate, and the trained model served by Ollama
     here (`UpliftFactory.Factory.Training`);
  2. the final test: the trained model on the held-out cases, each asked the
     agreed number of times, compared with the candidate before training by
     the chance test, and the job's report
     (`UpliftFactory.Factory.ModelFinalTest`).

  It prints each step's results as the step finishes: the training's losses,
  times and adapter folder, then the verdict on the training bar, whether the
  replacement bar was met and where the report is (`mix uplift_factory.report`
  prints each adapter file's sha256). The weights must be in this machine's
  Hugging Face cache, fetched once beforehand (the README's Model training
  section); nothing is
  downloaded, nothing leaves the machine and nothing costs money. It is a
  small local run, not a GPU run with prime-rl.

      mix uplift_factory.approve_training <job> --learning-rate 0.0001 --approved-by "<who approved>"

  Once recorded, the approval does not change: training again is a new job.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{FinalTest, Job, Measurement, ModelFinalTest, Step}
  alias UpliftFactory.Factory.Step.Run

  @usage ~s(Usage: mix uplift_factory.approve_training <job> --learning-rate <above 0> [--backend local|colab] [--gpu auto|L4|G4|A100|H100] [--mode sft|rl] [--optimizer adamw|muon] --approved-by "<who approved>")
  @switches [
    learning_rate: :float,
    backend: :string,
    gpu: :string,
    mode: :string,
    optimizer: :string,
    approved_by: :string
  ]
  @backends %{"local" => :local, "colab" => :colab}
  @gpus %{"AUTO" => :auto, "L4" => :L4, "G4" => :G4, "A100" => :A100, "H100" => :H100}
  @modes %{"sft" => :sft, "rl" => :rl}
  @optimizers %{"adamw" => :adamw, "muon" => :muon}

  # The longest time without news: up to four hours for a Colab GPU training run.
  @wait :timer.hours(5)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> approve(job_id, parse_options(Map.new(options)))
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp parse_options(options) do
    options
    |> parse_atom(:backend, @backends, "--backend must be local or colab")
    |> parse_atom(:gpu, @gpus, "--gpu must be auto, L4, G4, A100 or H100", &String.upcase/1)
    |> parse_atom(:mode, @modes, "--mode must be sft or rl")
    |> parse_atom(:optimizer, @optimizers, "--optimizer must be adamw or muon")
  end

  defp parse_atom(options, key, allowed, message, norm \\ &String.downcase/1) do
    case Map.fetch(options, key) do
      {:ok, raw} ->
        case Map.fetch(allowed, norm.(raw)) do
          {:ok, atom} -> Map.put(options, key, atom)
          :error -> Mix.raise(message)
        end

      :error ->
        options
    end
  end

  defp approve(job_id, options) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    Command.listen()

    %Job{training_approval: approval} =
      job |> Factory.approve_training(options, actor: actor) |> or_stop()

    backend_line =
      case approval.backend do
        :colab -> "colab #{approval.gpu} (#{approval.mode}, #{approval.optimizer || :adamw})"
        _local -> "local Mac MPS (sft)"
      end

    print([
      line("Project", "#{job.project.name} (#{job.project.kind})"),
      line("Job", job.id),
      line("Backend", backend_line),
      line("Learning rate", rate(approval.learning_rate)),
      line(
        "Approved",
        "#{approval.approved_by}, #{Calendar.strftime(approval.approved_at, "%Y-%m-%d %H:%M UTC")}"
      )
    ])

    follow(job.id, actor)
  end

  # Prints each step's results as its job moves on, until the job stops.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state == :model_final_test, do: follow(job_id, actor)
  end

  # The job has just moved to `state`: the step before it has run.
  defp moved(:model_final_test, job) do
    %{summary: summary} = step = Enum.find(job.steps, &(&1.kind in [:training, :training_gpu]))
    %{"losses" => losses, "seconds" => seconds} = summary

    loss_lines =
      case losses do
        [first | _rest] ->
          [
            line(
              "Loss",
              "#{loss(first)} at the first step, #{loss(List.last(losses))} at the last"
            )
          ]

        [] ->
          []
      end

    colab_lines =
      case summary do
        %{"colab" => %{"gpu" => gpu, "compute_units_used" => cu}} ->
          [line("Colab", "#{gpu}, #{if cu, do: "#{cu} CU", else: "unmeasured CU"}")]

        _local ->
          []
      end

    [
      ran("Training", step),
      line(
        "Trained",
        "#{summary["steps"]} steps of #{summary["batch_size"]} rows on #{summary["cases"]} training cases, LoRA rank #{summary["lora"]["rank"]}, on #{summary["machine"]["chip"]}"
      )
    ] ++
      loss_lines ++
      colab_lines ++
      [
        line("Took", "#{seconds["train"]} s training, #{seconds["total"]} s in all"),
        line("Served", "#{summary["served"]["model"]} (#{summary["served"]["weights"]})"),
        line("Adapter", Path.join(Run.folder(step), summary["adapter"]["folder"]))
      ]
  end

  defp moved(:reported, job) do
    %{summary: summary} = step = step(job, :model_final_test)

    [
      ran("Final test", step),
      line("Before", ModelFinalTest.before(summary) <> " at the held-out cases"),
      line("After", ModelFinalTest.solved(summary) <> " at the held-out cases"),
      line(
        "Difference",
        summary |> ModelFinalTest.comparison() |> Measurement.difference()
      ),
      line("Verdict", FinalTest.verdict_words(summary["verdict"])),
      line(
        "Replace bar",
        "#{Measurement.percent(summary["replacement_bar"])}, #{met(summary["replacement_met"])}"
      ),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, reported")
    ]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp loss(%{"loss" => loss}), do: :erlang.float_to_binary(loss / 1, decimals: 4)

  defp rate(rate), do: :erlang.float_to_binary(rate, [{:decimals, 12}, :compact])

  defp met(true), do: "met"
  defp met(false), do: "not met"

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))
end

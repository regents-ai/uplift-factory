defmodule UpliftFactory.Factory.ModelChainTest do
  # Invariant: a model job runs end to end through the job queue, from its
  # intake to the stop where training waits for a person's approval, against
  # the model Ollama serves on this machine, and nothing trains.
  # - Its cases are checked and found fit, then split once into training and
  #   held-out cases.
  # - The baseline asks the candidate each held-out case the agreed number of
  #   times; a reference Ollama does not serve is recorded as not measured, and
  #   no comparison is made.
  # - The training environment and the training plan hold the training cases
  #   and no held-out case; prime-rl's own loader accepts the plan.
  # - The report says that no training has run and names the reference as not
  #   measured; every file a step left is kept as an artifact with its sha256,
  #   and none names a folder of this machine.
  # - The report command serves the job at its stop.
  #
  # Runs the real, pinned check, qualification, Verifiers, Hatchling and
  # prime-rl's loader against local Ollama, so only when asked for: with the
  # wheels in this machine's uv cache (`uv sync --frozen` in `runners/eval_build`,
  # `runners/measure` and `runners/training_plan`), Ollama running and
  # `nemotron-3-nano:4b` pulled, `mix test --include ollama`.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Owner
  alias UpliftFactory.ReportCommand
  alias UpliftFactory.StepJobs

  @moduletag :ollama
  @moduletag timeout: :timer.minutes(90)

  @sample Path.expand("../../../../samples/models/expense-categories", __DIR__)
  @repeats 1
  # Only nemotron-3-nano:4b is served here; this one is not, and is not pulled.
  @reference "model-chain-test-absent:1b"
  @actor %System{}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(90)
      )

    project = Factory.open_project!("model-chain-test-#{Ecto.UUID.generate()}", :model, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project, job: Factory.open_model!(project.id, @sample, actor: @actor)}
  end

  test "a model job runs from its intake to the training approval stop",
       %{project: project, job: job} do
    intake = run(job, :model_intake)
    assert intake.summary["usable"]
    qualify = run(job, :qualify)
    assert qualify.summary["fit"]

    terms = %{
      statement: "The small model files each expense line as the finance team does.",
      candidate_model: "nemotron-3-nano:4b",
      candidate_weights: "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
      reference_model: @reference,
      training_bar: 0.1,
      replacement_bar: 0.9,
      held_out: 0.3,
      repeats: @repeats,
      agreed_by: "Ada"
    }

    %{model_success: success} =
      job.id |> Factory.get_job!(actor: @actor) |> Factory.agree_model!(terms, actor: @actor)

    held_out = success.held_out_cases

    baseline = run(job, :model_baseline)

    assert %{
             "tasks" => %{"held_out" => 11},
             "arms" => %{"candidate" => %{"held_out" => score}} = arms,
             "comparisons" => [],
             "models" => %{
               "candidate" => %{"model" => "nemotron-3-nano:4b", "weights" => "sha256:" <> _digest},
               "reference" => %{
                 "model" => @reference,
                 "weights" => nil,
                 "not_measured" => "no reference model on this machine"
               }
             }
           } = baseline.summary

    refute Map.has_key?(arms, "reference")
    assert score["attempts"] == 11 * @repeats
    assert baseline.summary["results"] |> Enum.map(& &1["task"]) |> Enum.sort() == held_out

    package = run(job, :training_package)
    assert %{"cases" => 25, "package" => package_name} = package.summary
    assert package_name == project.name <> "-train"
    folder = Path.join(project.workspace, Step.Run.folder(package))
    module = String.replace(package_name, "-", "_")
    packaged = folder |> Path.join("environment/src/#{module}/cases") |> File.ls!()
    assert packaged |> Enum.map(&Path.basename(&1, ".json")) |> Enum.sort() == success.training_cases

    plan = run(job, :training_plan)
    assert Factory.get_job!(job.id, actor: @actor).state == :awaiting_training_approval
    assert plan.summary["settings"]["valid"]
    assert plan.summary["cases"] == success.training_cases
    assert plan.summary["dataset"]["rows"] == 25

    rows = File.read!(Path.join([project.workspace, Step.Run.folder(plan), "plan/dataset/train.jsonl"]))

    for id <- held_out do
      prompt = Path.join([@sample, "cases", id <> ".json"]) |> File.read!() |> Jason.decode!() |> Map.fetch!("prompt")
      refute rows =~ Jason.encode!(prompt)
    end

    report = Enum.find(plan.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"
    markdown = File.read!(Path.join(project.workspace, report.path))
    assert markdown =~ "No training has run"
    assert markdown =~ "#{@reference} (reference) | not measured: no reference model on this machine"
    refute markdown =~ "$"

    for step <- [intake, qualify, baseline, package, plan], artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    assert ReportCommand.paths(job.id, ["Report", "Environment", "Settings"]) == %{
             "Report" => Path.join(project.workspace, report.path),
             "Environment" => Path.join(folder, "environment"),
             "Settings" => Path.join([project.workspace, Step.Run.folder(plan), "plan/sft.toml"])
           }
  end

  # Runs the job's step of `kind` as its background jobs would, and gives it back
  # with its artifacts. A measuring step has no exit status of its own: each
  # attempt's tool has one.
  defp run(job, kind) do
    job |> step(kind) |> StepJobs.run!()
    finished = step(job, kind)
    assert %{finished_at: %DateTime{}} = finished
    assert finished.exit_status == if(kind in Kind.measuring(), do: nil, else: 0)
    finished
  end

  defp step(job, kind) do
    job.id
    |> Factory.get_job!(load: [steps: :artifacts], actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.find(&(&1.kind == kind))
  end
end

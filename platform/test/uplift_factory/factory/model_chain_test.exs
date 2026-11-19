defmodule UpliftFactory.Factory.ModelChainTest do
  # Invariant: a model job runs end to end, step by step as its background jobs
  # would, from its intake through the stop where training waits for a
  # person's approval, then its training on this Mac and the trained model's
  # final test, to its report, against the models Ollama serves on this machine.
  # - Its cases are checked and found fit, then split once into training and
  #   held-out cases.
  # - The baseline asks the candidate, Nemotron 3 Nano 4B's own BF16 weights,
  #   each held-out case the agreed number of times; a reference Ollama does not
  #   serve is recorded as not measured, and no comparison is made.
  # - The training environment and the training plan hold the training cases
  #   and no held-out case; prime-rl's own loader accepts the plan. At the stop,
  #   the report says that no training has run, and the report command serves
  #   the job.
  # - Training reads the plan alone and trains its LoRA adapter for the plan's
  #   steps; the trained model, served under the job's name, is measured on
  #   every held-out case, compared with the candidate before training, and
  #   given the verdict the agreed bar and the chance test give.
  # - Every file a step left is kept as an artifact with its sha256, none names
  #   a folder of this machine, and the report command serves the reported job
  #   with its adapter.
  #
  # Runs the real, pinned check, qualification, Verifiers, Hatchling, prime-rl's
  # loader and TRL with PEFT on Apple's GPU against local Ollama, so only when
  # asked for, with the README's Toys set-up done (`uv sync --frozen` in
  # `runners/eval_build`, `runners/measure`, `runners/training_plan` and
  # `runners/model_training`, the weights fetched once): `mix test --include
  # model_training`. Both models made by the test are removed afterwards.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, ModelFinalTest, Step}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Owner
  alias UpliftFactory.ReportCommand
  alias UpliftFactory.StepJobs

  @moduletag :model_training
  @moduletag timeout: :timer.minutes(90)

  @sample Path.expand("../../../../samples/models/expense-categories", __DIR__)
  @repeats 1
  @candidate "uplift/nemotron-3-nano-4b:bf16"
  @weights "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16"
  # Not served here, and not pulled.
  @reference "model-chain-test-absent:1b"
  @actor %System{}

  setup do
    # The test holds its connection for as long as the real tools run.
    :ok =
      Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo,
        ownership_timeout: :timer.minutes(90)
      )

    project =
      Factory.open_project!("model-chain-test-#{Ecto.UUID.generate()}", :model, Owner.params(),
        actor: @actor
      )

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project, job: Factory.open_model!(project.id, @sample, actor: @actor)}
  end

  test "a model job runs from its intake through its training approval and training to its report",
       %{project: project, job: job} do
    intake = run(job, :model_intake)
    assert intake.summary["usable"]
    qualify = run(job, :qualify)
    assert qualify.summary["fit"]

    terms = %{
      statement: "The small model files each expense line as the finance team does.",
      candidate_model: @candidate,
      candidate_weights: @weights,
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

    original_model = "uplift/baseline:#{job.id}"

    on_exit(fn ->
      Req.request!(
        method: :delete,
        url: "http://127.0.0.1:11434/api/delete",
        json: %{model: original_model}
      )
    end)

    baseline = run(job, :model_baseline)

    assert %{
             "tasks" => %{"held_out" => 11},
             "arms" => %{"candidate" => %{"held_out" => score}} = arms,
             "comparisons" => [],
             "models" => %{
               "candidate" => %{
                 "model" => ^original_model,
                 "weights" => "sha256:" <> _ = original_digest
               },
               "reference" => %{
                 "model" => @reference,
                 "weights" => nil,
                 "not_measured" => "no reference model on this machine"
               }
             },
             "model_source" => %{
               "source" => %{"repository" => @weights} = source,
               "served" => %{"model" => ^original_model, "weights" => source_digest}
             }
           } = baseline.summary

    assert source_digest == original_digest

    refute Map.has_key?(arms, "reference")
    assert score["attempts"] == 11 * @repeats
    assert baseline.summary["results"] |> Enum.map(& &1["task"]) |> Enum.sort() == held_out

    package = run(job, :training_package)
    assert %{"cases" => 25, "package" => package_name} = package.summary
    assert package_name == project.name <> "-train"
    folder = Path.join(project.workspace, Step.Run.folder(package))
    module = String.replace(package_name, "-", "_")
    packaged = folder |> Path.join("environment/src/#{module}/cases") |> File.ls!()

    assert packaged |> Enum.map(&Path.basename(&1, ".json")) |> Enum.sort() ==
             success.training_cases

    plan = run(job, :training_plan)
    assert Factory.get_job!(job.id, actor: @actor).state == :awaiting_training_approval
    assert plan.summary["settings"]["valid"]
    assert plan.summary["cases"] == success.training_cases
    assert plan.summary["dataset"]["rows"] == 25

    rows =
      File.read!(
        Path.join([project.workspace, Step.Run.folder(plan), "plan/dataset/train.jsonl"])
      )

    for id <- held_out do
      prompt =
        Path.join([@sample, "cases", id <> ".json"])
        |> File.read!()
        |> Jason.decode!()
        |> Map.fetch!("prompt")

      refute rows =~ Jason.encode!(prompt)
    end

    report = Enum.find(plan.artifacts, &(&1.kind == :report))
    assert Path.basename(report.path) == "report.md"
    markdown = File.read!(Path.join(project.workspace, report.path))
    assert markdown =~ "No training has run"

    assert markdown =~
             "#{@reference} (reference) | not measured: no reference model on this machine"

    refute markdown =~ "$"

    assert ReportCommand.paths(job.id, ["Report", "Environment", "Settings"]) == %{
             "Report" => Path.join(project.workspace, report.path),
             "Environment" => Path.join(folder, "environment"),
             "Settings" => Path.join([project.workspace, Step.Run.folder(plan), "plan/sft.toml"])
           }

    trained_model = "uplift/#{project.name}:#{job.id}"

    on_exit(fn ->
      Req.request!(
        method: :delete,
        url: "http://127.0.0.1:11434/api/delete",
        json: %{model: trained_model}
      )
    end)

    job.id
    |> Factory.get_job!(actor: @actor)
    |> Factory.approve_training!(%{learning_rate: 1.0e-4, approved_by: "Grace"}, actor: @actor)

    training = run(job, :training)

    assert Kind.runner(:training).reads(training.inputs) == [
             Path.join(Step.Run.folder(plan), "plan")
           ]

    assert %{
             "steps" => 10,
             "batch_size" => 8,
             "cases" => 25,
             "rows" => 80,
             "lora" => %{"rank" => 16, "alpha" => 32.0, "dropout" => dropout},
             "weights" => ^source,
             "optimizer" => %{"learning_rate" => 1.0e-4},
             "losses" => losses,
             "served" => %{
               "model" => ^trained_model,
               "weights" => "sha256:" <> _ = trained_digest
             },
             "adapter" => %{"folder" => "adapter", "files" => adapter_files}
           } = training.summary

    assert {dropout, length(losses)} == {0.0, 10}

    for {name, file} <- adapter_files do
      artifact =
        Enum.find(
          training.artifacts,
          &(&1.path == Path.join([Step.Run.folder(training), "adapter", name]))
        )

      assert {artifact.sha256, artifact.size_bytes} == {file["sha256"], file["size_bytes"]}
    end

    assert Map.keys(adapter_files) |> Enum.sort() == [
             "adapter_config.json",
             "adapter_model.safetensors"
           ]

    # The adapter names the weights it goes on, never a folder of this machine.
    adapter_config =
      [project.workspace, Step.Run.folder(training), "adapter", "adapter_config.json"]
      |> Path.join()
      |> File.read!()
      |> Jason.decode!()

    assert {adapter_config["base_model_name_or_path"], adapter_config["revision"]} ==
             {@weights, training.summary["weights"]["revision"]}

    final = run(job, :model_final_test)
    assert Factory.get_job!(job.id, actor: @actor).state == :reported

    assert %{
             "tasks" => %{"held_out" => 11},
             "arms" => %{"trained" => %{"held_out" => trained}},
             "before" => before,
             "comparisons" => [comparison],
             "model" => ^trained_model,
             "weights" => ^trained_digest
           } = final.summary

    assert trained["attempts"] == 11 * @repeats
    assert before == score
    assert final.summary["results"] |> Enum.map(& &1["task"]) |> Enum.sort() == held_out

    counts = fn arm, results -> Map.new(results, &{&1["task"], {&1[arm], @repeats}}) end

    assert comparison ==
             Measurement.compare(
               "held_out",
               {"candidate", counts.("candidate", baseline.summary["results"])},
               {"trained", counts.("trained", final.summary["results"])}
             )

    gain = trained["score"] - before["score"]
    assert final.summary["verdict"] == ModelFinalTest.verdict(comparison, gain, 0.1)
    assert final.summary["replacement_met"] == trained["score"] >= 0.9

    final_report = Enum.find(final.artifacts, &(&1.kind == :report))
    markdown = File.read!(Path.join(project.workspace, final_report.path))
    assert markdown =~ adapter_files["adapter_model.safetensors"]["sha256"]
    refute markdown =~ "$"

    for step <- [intake, qualify, baseline, package, plan, training, final],
        artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    assert ReportCommand.paths(job.id, ["Report", "Adapter"]) == %{
             "Report" => Path.join(project.workspace, final_report.path),
             "Adapter" => Path.join([project.workspace, Step.Run.folder(training), "adapter"])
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

defmodule UpliftFactory.Factory.ModelToolsTest do
  # Invariant: the Models line's own tools work as their steps say, with no
  # model and no network.
  # - A model job's intake and qualification run end to end through the job
  #   queue: fit cases leave it waiting for its agreement with every reason met;
  #   too few cases are a finished step that says no, with the reason, and its
  #   success cannot be agreed.
  # - The training plan, written from training cases alone, is accepted by
  #   prime-rl's own loader for the Nemotron 3 Nano 4B weights and its rows read
  #   back as its trainer reads them; for weights no renderer matches, the
  #   loader's refusal is the finding, not a crash.
  #
  # Runs the real tools in their pinned environments, so only when asked for and
  # with their wheels already in this machine's uv cache (`uv sync --frozen` in
  # `runners/eval_build` and `runners/training_plan`): `mix test --include
  # eval_build`, `mix test --include training_plan`.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.TrainingPlan
  alias UpliftFactory.Owner

  @sample Path.expand("../../../../samples/models/expense-categories", __DIR__)
  @eval Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    project = Factory.open_project!("model-tools-test-#{Ecto.UUID.generate()}", :model, Owner.params(), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project}
  end

  @tag :eval_build
  test "fit cases leave a model job waiting for its agreement", %{project: project} do
    {job, qualify} = qualify(project, @sample)

    assert job.state == :awaiting_success
    assert %{"fit" => true, "facts" => facts, "reasons" => reasons} = qualify.summary
    assert %{"cases" => 36, "distinct_answers" => 6} = facts
    assert facts["answers"]["words"] == %{"shortest" => 1, "median" => 1, "longest" => 1}
    assert Enum.map(reasons, &{&1["check"], &1["met"]}) == [{"usable", true}, {"enough", true}, {"prompts", true}, {"answers", true}]
  end

  @tag :eval_build
  test "too few cases are not fit, and the job's success is not agreed", %{project: project} do
    {job, qualify} = qualify(project, @eval)

    assert job.state == :awaiting_success
    assert %{"fit" => false, "facts" => %{"cases" => 12}, "reasons" => reasons} = qualify.summary
    assert Map.new(reasons, &{&1["check"], &1["met"]}) == %{"usable" => true, "enough" => false, "prompts" => true, "answers" => true}

    terms = %{
      statement: "The label.",
      candidate_model: "nemotron-3-nano:4b",
      candidate_weights: "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
      reference_model: "gpt-oss:120b",
      training_bar: 0.1,
      replacement_bar: 0.9,
      held_out: 0.3,
      agreed_by: "Ada"
    }

    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_model(job, terms, actor: @actor)
  end

  @tag :training_plan
  test "prime-rl's own loader accepts the plan for the 4B weights, and refuses unmatched weights",
       %{project: project} do
    training = Path.join(project.workspace, "training")
    File.mkdir_p!(Path.join(training, "cases"))
    File.cp!(Path.join(@sample, "description.md"), Path.join(training, "description.md"))
    kept = @sample |> Path.join("cases") |> File.ls!() |> Enum.sort() |> Enum.take(25)
    for file <- kept, do: File.cp!(Path.join([@sample, "cases", file]), Path.join([training, "cases", file]))

    plan = plan(project, "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16", "accepted")
    assert plan["cases"] == Enum.map(kept, &Path.basename(&1, ".json"))
    assert plan["renderer"]["name"] == "nemotron-3" and plan["renderer"]["how"] == "named"
    assert plan["plan"]["max_steps"] == 10

    assert plan["settings"] == %{
             "valid" => true,
             "model" => "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
             "renderer" => "nemotron-3",
             "lora" => %{"rank" => 16, "alpha" => 32.0},
             "data" => "dataset",
             "max_steps" => 10,
             "validation" => false,
             "evaluation" => false
           }

    assert plan["dataset"] == %{"rows" => 25, "columns" => ["completion", "prompt"]}

    rows =
      [project.workspace, "accepted", "plan/dataset/train.jsonl"]
      |> Path.join()
      |> File.read!()
      |> String.split("\n", trim: true)
      |> Enum.map(&Jason.decode!/1)

    answers = Enum.map(kept, &(Path.join([@sample, "cases", &1]) |> File.read!() |> Jason.decode!()))

    assert Enum.map(rows, &{hd(&1["prompt"])["content"], hd(&1["completion"])["content"]}) ==
             Enum.map(answers, &{&1["prompt"], &1["answer"]})

    refused = plan(project, "example/unregistered-1b", "refused")
    assert refused["renderer"]["how"] == "none"
    assert refused["settings"]["valid"] == false
    assert refused["settings"]["message"] =~ "no typed renderer is registered for 'example/unregistered-1b'"
  end

  defp qualify(project, material) do
    job = Factory.open_model!(project.id, material, actor: @actor)
    assert %{success: 2} = Oban.drain_queue(queue: :factory, with_recursion: true)

    job = Factory.get_job!(job.id, load: [steps: :artifacts], actor: @actor)
    qualify = Enum.find(job.steps, &(&1.kind == :qualify))
    assert %{exit_status: 0, finished_at: %DateTime{}} = qualify

    for step <- job.steps, artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      refute file =~ project.workspace
    end

    {job, qualify}
  end

  # Runs the training plan's tool as its step does, on the training folder alone.
  defp plan(project, model, folder) do
    tool = TrainingPlan.tool()
    dir = Path.join(project.workspace, folder)
    File.mkdir_p!(dir)
    inputs = %{"training" => "training", "model" => model, "run_name" => "model-tools-test"}
    reads = [Path.join(project.workspace, "training")]
    result = tool.runner.run(tool, TrainingPlan.args(inputs, project.workspace, dir), dir, reads: reads)
    assert result.exit_status == 0, result.output
    dir |> Path.join("plan.json") |> File.read!() |> Jason.decode!()
  end
end

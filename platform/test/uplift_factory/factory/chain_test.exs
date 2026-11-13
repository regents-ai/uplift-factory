defmodule UpliftFactory.Factory.BaselineTest do
  # Invariant: a Skill's baseline runs end to end through the job queue against
  # the model Ollama serves on this machine. Each agreed task runs once without
  # the Skill and once with it; the step keeps both scores and each task's result
  # in its summary, the report and the traces are kept as artifacts with their
  # sha256 and size, naming no folder of this machine, and the job then waits
  # for the improvement step. Without Ollama, or without its model, the step
  # fails naming what is missing, and its job with it.
  #
  # Runs the real, pinned Verifiers against local Ollama, so only when asked for:
  # with the wheels in this machine's uv cache (`uv sync --frozen` in
  # `runners/skill_baseline`), Ollama running and `nemotron-3-nano:4b` pulled,
  # `mix test --include ollama`.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Factory.Step.Workers.Run

  @moduletag :ollama
  @moduletag timeout: :timer.minutes(20)

  @skill Path.expand("../../../../samples/skills/hello-world-starter-v1", __DIR__)
  @tasks Path.expand("../../../../samples/tasks/hello-world", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("baseline-test-#{Ecto.UUID.generate()}", :skill, actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)

    # The Skill check has its own end-to-end test; this one starts after it.
    job =
      project.id
      |> Factory.open_job!(@skill, actor: @actor)
      |> Factory.finish_intake!(actor: @actor)

    %{project: project, job: job}
  end

  test "a Skill's baseline is measured without the Skill and with it",
       %{project: project, job: job} do
    {job, step} = run_baseline(job)

    assert job.state == :awaiting_improvement
    assert %{exit_status: 0, summary: summary} = step
    assert summary["model"] == "nemotron-3-nano:4b"
    assert "sha256:" <> _digest = summary["weights"]

    task_ids = @tasks |> File.ls!() |> Enum.map(&Path.rootname/1) |> Enum.sort()
    assert summary["tasks"] == length(task_ids)
    assert Enum.map(summary["results"], & &1["task"]) == task_ids

    for arm <- ["without_skill", "with_skill"] do
      solved = Enum.count(summary["results"], & &1[arm])
      assert summary[arm] == %{"solved" => solved, "score" => solved / length(task_ids)}
    end

    assert step.artifacts |> Enum.map(& &1.kind) |> Enum.sort() == [:file, :output, :report]

    for artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    report = Enum.find(step.artifacts, &(&1.kind == :report))
    json = project.workspace |> Path.join(report.path) |> File.read!() |> Jason.decode!()
    assert json["settings"] == %{"temperature" => 0.0, "max_tokens" => 512, "thinking" => false}

    for result <- json["results"], arm <- ["without_skill", "with_skill"] do
      assert is_binary(result[arm]["reply"])
    end
  end

  # A failed attempt is logged as an error; the log is kept out of the test output.
  @tag capture_log: true
  test "without Ollama, the baseline fails naming the address it tried", %{job: job} do
    {:ok, listener} = :gen_tcp.listen(0, ip: {127, 0, 0, 1})
    {:ok, port} = :inet.port(listener)
    :gen_tcp.close(listener)
    address = "http://127.0.0.1:#{port}"
    put_ollama(address: address)

    {job, step} = fail_baseline(job)
    assert job.state == :failed
    assert step.summary["error"] =~ address
  end

  @tag capture_log: true
  test "without the model, the baseline fails naming the model", %{job: job} do
    model = "uplift-factory-missing-model:0b"
    put_ollama(model: model)

    {job, step} = fail_baseline(job)
    assert job.state == :failed
    assert step.summary["error"] =~ model
  end

  defp run_baseline(job) do
    step = agree(job)
    perform_job(Run, args(step))
    finished(step)
  end

  defp fail_baseline(job) do
    step = agree(job)

    assert_raise Ash.Error.Unknown, fn ->
      perform_job(Run, args(step), attempt: 3, max_attempts: 3)
    end

    finished(step)
  end

  defp agree(job) do
    terms = %{statement: "Each word gets its token.", tasks: @tasks, pass_bar: 0.75, agreed_by: "Ada"}
    job = Factory.agree!(job, terms, actor: @actor)
    %{steps: steps} = Factory.get_job!(job.id, load: :steps, actor: @actor)
    Enum.find(steps, &(&1.kind == :baseline))
  end

  defp args(%Step{} = step), do: %{"primary_key" => %{"id" => step.id}, "job_id" => step.job_id}

  defp finished(step) do
    job = Factory.get_job!(step.job_id, load: [steps: :artifacts], actor: @actor)
    {job, Enum.find(job.steps, &(&1.id == step.id))}
  end

  defp put_ollama(settings) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    Application.put_env(:uplift_factory, :factory_ollama, Keyword.merge(ollama, settings))
    on_exit(fn -> Application.put_env(:uplift_factory, :factory_ollama, ollama) end)
  end
end

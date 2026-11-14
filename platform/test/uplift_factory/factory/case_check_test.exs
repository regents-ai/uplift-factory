defmodule UpliftFactory.Factory.CaseCheckTest do
  # Invariant: an eval job's intake runs end to end through the job queue. The
  # check runs on the copy in the workspace, names cases by their ids, and each
  # file the step left is recorded with its sha256 and size. Usable material
  # leaves the job waiting for its agreement; material with findings is a
  # finished step that names each finding's cases, and its success cannot be
  # agreed.
  #
  # Runs the real check in its pinned environment, so only when asked for and
  # with its wheels already in this machine's uv cache (`uv sync --frozen` in
  # `runners/eval_build`): `mix test --include eval_build`.
  use ExUnit.Case, async: false

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Owner

  @moduletag :eval_build

  @sample Path.expand("../../../../samples/evals/support-triage", __DIR__)
  @actor %System{}

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("case-check-test-#{Ecto.UUID.generate()}", :eval, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    %{project: project}
  end

  test "usable cases leave the job waiting for its agreement", %{project: project} do
    {job, step} = check(project, @sample)

    assert job.state == :awaiting_success
    assert step.summary == %{"cases" => 12, "min_cases" => 10, "usable" => true, "findings" => []}
  end

  test "material with findings names each finding's cases, and is not agreed",
       %{project: project} do
    material = Path.join(project.workspace, "broken")
    cases = Path.join(material, "cases")
    File.mkdir_p!(cases)
    File.write!(Path.join(material, "description.md"), "Labels a message.")

    for {id, body} <- [
          {"one", %{prompt: "Label: refund please", answer: "billing"}},
          {"two", %{prompt: "Label: refund please", answer: "bug"}},
          {"spaced", %{prompt: "Label: the app crashed", answer: " bug "}},
          {"no-answer", %{prompt: "Label: hello"}}
        ],
        do: File.write!(Path.join(cases, id <> ".json"), Jason.encode!(body))

    {job, step} = check(project, material)

    assert job.state == :awaiting_success
    assert %{"cases" => 4, "usable" => false, "findings" => findings} = step.summary

    assert Map.new(findings, &{&1["check"], &1["cases"]}) == %{
             "shape" => ["no-answer"],
             "spaces" => ["spaced"],
             "duplicate" => ["one", "two"],
             "too_few" => []
           }

    terms = %{statement: "The label.", pass_bar: 0.9, agreed_by: "Ada"}
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_eval(job, terms, actor: @actor)
  end

  defp check(project, material) do
    job = Factory.open_eval!(project.id, material, actor: @actor)
    assert %{success: 1} = Oban.drain_queue(queue: :factory)

    job = Factory.get_job!(job.id, load: [steps: :artifacts], actor: @actor)
    [step] = job.steps
    assert %{exit_status: 0, finished_at: %DateTime{}} = step
    assert step.artifacts |> Enum.map(& &1.kind) |> Enum.sort() == [:output, :report]

    for artifact <- step.artifacts do
      file = File.read!(Path.join(project.workspace, artifact.path))
      assert artifact.sha256 == Base.encode16(:crypto.hash(:sha256, file), case: :lower)
      assert artifact.size_bytes == byte_size(file)
      refute file =~ project.workspace
    end

    {job, step}
  end
end

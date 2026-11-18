defmodule UpliftFactory.Factory.AgreementTest do
  # Invariant: what success means is agreed once per Skill job, after its Skill
  # check and before anything else, and the job then moves itself along the chain.
  # - Agreeing records the statement, the pass bar, the repeats (3 unless given)
  #   and who agreed; splits the cases once, seeded by the job's id, into
  #   working, selection and final cases, with the split's sha256 and the rules
  #   its selection and verdict follow; copies each set into its own folder;
  #   moves the job to its scoring check and queues it on the three sets, all
  #   together.
  # - The split is the same for the same seed and cases, in whatever order, and
  #   anyone can recompute its sha256.
  # - Once recorded, the agreement and its split never change: a second
  #   agreement is refused and leaves the first, its copies and its one check as
  #   they were.
  # - A job agrees only while it waits for its agreement, only on a folder of
  #   case files no two of which share a prompt, at shares that leave every set a
  #   case; a refused agreement leaves no agreement, no copy and no step.
  # - Each step, once run, moves the job on and queues the next step in the same
  #   transaction: scoring check, baseline, rewrite, improvement, selection, final
  #   test, then reported, in that order only, each step given the one set it
  #   may see.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, SkillTerms, Step, Success}
  alias UpliftFactory.Factory.Step.Workers.Run
  alias UpliftFactory.Owner
  alias UpliftFactory.PlannedBaseline

  @skill PlannedBaseline.skill()
  @cases PlannedBaseline.cases()
  @actor %System{}

  # The improver a job agrees unless it names another: the model Ollama serves here.
  @improver %{
    "name" => "local",
    "protocol" => "openai_compatible",
    "address" => "http://127.0.0.1:11434/v1",
    "model" => "nemotron-3-nano:4b",
    "key_env" => nil,
    "temperature" => 1.0,
    "top_p" => 0.95,
    "seed" => 42,
    "effort" => nil,
    "price" => %{"prompt" => "0", "completion" => "0"}
  }

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("agreement-test-#{Ecto.UUID.generate()}", :skill, Owner.params(), actor: @actor)

    on_exit(fn -> File.rm_rf!(project.workspace) end)
    job = Factory.open_skill!(project.id, @skill, actor: @actor)
    %{project: project, job: job}
  end

  test "agreeing records what success means, splits the cases and queues their scoring check",
       %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)

    assert {:ok, %Job{state: :scoring_check, success: %Success{} = success, skill_terms: terms}} =
             Factory.agree_skill(job, Map.delete(terms(), :repeats), actor: @actor)

    assert %{
             statement: "Each title gets its release slug.",
             pass_bar: 0.8,
             repeats: 3,
             agreed_by: "Ada"
           } = success

    assert %DateTime{} = success.agreed_at

    # Four final and four selection cases of the twenty, the rest working, seeded by the job.
    assert %SkillTerms{seed: seed, working: working, selection: selection, final: final} = terms
    assert seed == job.id
    assert {length(working), length(selection), length(final)} == {12, 4, 4}
    assert Enum.sort(working ++ selection ++ final) == ids(@cases)
    assert %{working: working, selection: selection, final: final} == SkillTerms.split(seed, ids(@cases), 0.2, 0.2)
    assert terms.split_sha256 == digest(seed, working, selection, final)
    assert {terms.measure, terms.candidates, terms.level} == {:solved_attempts, ~w(original rewrite skillopt), 0.05}
    assert {terms.improver.name, terms.improver.model, terms.improver.key_env} == {"local", "nemotron-3-nano:4b", nil}

    for {set, ids} <- [working: working, selection: selection, final: final] do
      assert copied(project, SkillTerms.folder(job.id, set)) == Map.take(contents(@cases), Enum.map(ids, &"#{&1}.json"))
    end

    assert [_check, %Step{kind: :scoring_check, costs_money: false, finished_at: nil} = check] = steps(job)
    assert {check.tool, check.tool_version} == {"verifiers", "0.4.1"}

    assert check.inputs == %{
             "working" => "jobs/#{job.id}/intake/working-cases",
             "selection" => "jobs/#{job.id}/intake/selection-cases",
             "final" => "jobs/#{job.id}/intake/final-cases"
           }

    assert_enqueued(
      worker: Run,
      queue: :factory,
      args: %{"primary_key" => %{"id" => check.id}, "job_id" => job.id}
    )
  end

  test "the split is the same for the same seed and cases in any order, and its sha256 recomputes" do
    ids = ids(@cases)
    split = SkillTerms.split("a seed", ids, 0.25, 0.3)

    assert SkillTerms.split("a seed", Enum.shuffle(ids), 0.25, 0.3) == split
    refute SkillTerms.split("another seed", ids, 0.25, 0.3) == split
    assert {length(split.final), length(split.selection), length(split.working)} == {6, 5, 9}
    assert Enum.sort(split.working ++ split.selection ++ split.final) == ids
    assert SkillTerms.digest("a seed", split) == digest("a seed", split.working, split.selection, split.final)
  end

  test "an agreement is made once and never changes", %{project: project, job: job} do
    job = Factory.finish_intake!(job, actor: @actor)
    agreed = Factory.agree_skill!(job, terms(), actor: @actor)
    other = case_folder(project, "other-cases", %{"one" => "Say yes.", "two" => "Say no."})

    for job <- [agreed, job] do
      assert {:error, %Ash.Error.Invalid{}} =
               Factory.agree_skill(
                 job,
                 %{terms() | cases: other, statement: "Changed.", pass_bar: 0.1},
                 actor: @actor
               )
    end

    assert %Job{success: success, skill_terms: split} = Factory.get_job!(job.id, actor: @actor)
    assert {success, split} == {agreed.success, agreed.skill_terms}

    assert project
           |> copied(SkillTerms.folder(job.id, :final))
           |> Map.keys() == Enum.map(split.final, &"#{&1}.json")

    assert [_check, %Step{kind: :scoring_check}] = steps(job)
  end

  test "a job agrees only while it waits, on case files that share no prompt, leaving every set a case",
       %{project: project, job: job} do
    assert {:error, %Ash.Error.Invalid{}} = Factory.agree_skill(job, terms(), actor: @actor)

    job = Factory.finish_intake!(job, actor: @actor)
    [first | _rest] = @cases |> Path.join("*.json") |> Path.wildcard()
    %{"prompt" => prompt} = first |> File.read!() |> Jason.decode!()

    unanswered = folder_of(project, "unanswered", %{"one" => ~s({"prompt": "Say yes."})})
    numbered = folder_of(project, "numbered", %{"one" => ~s({"prompt": "Say one.", "answer": 1})})

    extra =
      folder_of(project, "extra", %{"one" => ~s({"prompt": "Say yes.", "answer": "yes", "hint": "yes"})})

    shared = Path.join(project.workspace, "shared")
    File.cp_r!(@cases, shared)
    File.write!(Path.join(shared, "again.json"), Jason.encode!(%{prompt: prompt, answer: "again"}))
    two = case_folder(project, "two-cases", %{"one" => "Say yes.", "two" => "Say no."})

    for refused <- [
          %{terms() | cases: @skill},
          %{terms() | cases: unanswered},
          %{terms() | cases: numbered},
          %{terms() | cases: extra},
          %{terms() | cases: shared},
          %{terms() | cases: two},
          %{terms() | selection: 0.5, final: 0.5},
          %{terms() | selection: 0.0},
          %{terms() | final: 1.0},
          %{terms() | pass_bar: 1.5},
          %{terms() | repeats: 0},
          %{terms() | statement: nil},
          %{terms() | agreed_by: nil},
          Map.put(terms(), :improver, "nowhere")
        ] do
      assert {:error, %Ash.Error.Invalid{}} = Factory.agree_skill(job, refused, actor: @actor)
    end

    assert %Job{state: :awaiting_success, success: nil, skill_terms: nil} =
             Factory.get_job!(job.id, actor: @actor)

    assert File.ls!(Path.join([project.workspace, "jobs", job.id, "intake"])) == ["skill"]
    assert [%Step{kind: :skill_check}] = steps(job)
  end

  test "each step moves its job on and queues the next, given only the set it may see",
       %{project: project} do
    job = PlannedBaseline.agreed!(project, %{terms() | repeats: 5})
    working = SkillTerms.folder(job.id, :working)

    # Nothing moves on from the scoring check but its own result.
    for move <- [
          &Factory.finish_baseline/2,
          &Factory.finish_rewrite/2,
          &Factory.finish_improvement/2,
          &Factory.finish_selection/2,
          &Factory.finish_final_test/2
        ] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    job = PlannedBaseline.checked!(job)
    assert job.state == :baseline
    baseline = PlannedBaseline.step(job, :baseline)

    assert baseline.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "set" => working,
             "repeats" => 5,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => baseline.id}})

    assert {:ok, %Job{state: :rewrite} = job} = Factory.finish_baseline(job, actor: @actor)
    rewrite = PlannedBaseline.step(job, :rewrite)
    assert {rewrite.tool, rewrite.tool_version} == {"uplift-factory-skill-improvement", "0.1.0"}

    skill_bytes = byte_size(File.read!(Path.join([project.workspace, "jobs", job.id, "intake/skill/SKILL.md"])))

    assert rewrite.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "cases" => working,
             "failures" => [],
             "improver" => @improver,
             "limit" => %{
               "calls" => 1,
               "prompt_tokens" => skill_bytes + 4096,
               "completion_tokens" => 6144 + 2 * skill_bytes
             },
             "time_limit" => :timer.minutes(25)
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => rewrite.id}})

    PlannedBaseline.ran!(rewrite, %{"copied" => []})
    assert {:ok, %Job{state: :improvement} = job} = Factory.finish_rewrite(job, actor: @actor)
    improvement = PlannedBaseline.step(job, :improvement)
    assert {improvement.tool, improvement.tool_version} == {"skillopt", "0.2.0+22c1ed8"}

    # Twelve working cases make two groups of up to eight: six requests a round,
    # each with the Skill and eight cases, each case its Skill, file and reply twice.
    largest = working_cases(project, working) |> Enum.map(&byte_size/1) |> Enum.max()
    each = 2 * (skill_bytes + largest) + 2 * 4096

    assert improvement.inputs == %{
             "skill" => "jobs/#{job.id}/intake/skill",
             "tasks" => working,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434",
             "rounds" => 1,
             "edit_budget" => 4,
             "improver" => @improver,
             "limit" => %{
               "calls" => 6,
               "prompt_tokens" => skill_bytes + 8 * max(each, 6144 + 2 * skill_bytes) + 4096,
               "completion_tokens" => 6144 + 2 * skill_bytes
             },
             "time_limit" => :timer.minutes(45)
           }

    refute rewrite.costs_money or improvement.costs_money

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => improvement.id}})

    PlannedBaseline.ran!(improvement, %{"copied" => []})
    assert {:ok, %Job{state: :selection} = job} = Factory.finish_improvement(job, actor: @actor)
    selection = PlannedBaseline.step(job, :selection)

    assert selection.inputs == %{
             "set" => SkillTerms.folder(job.id, :selection),
             "candidates" => ~w(original rewrite skillopt),
             "skills" => %{
               "original" => "jobs/#{job.id}/intake/skill",
               "rewrite" => Path.join(Step.Run.folder(rewrite), "rewrite"),
               "skillopt" => Path.join(Step.Run.folder(improvement), "candidate")
             },
             "repeats" => 5,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => selection.id}})

    # The selection's result names the Skill the final test measures.
    skill = Path.join(Step.Run.folder(rewrite), "rewrite")
    PlannedBaseline.ran!(selection, %{"selected" => "rewrite", "skill" => skill})
    assert {:ok, %Job{state: :final_test} = job} = Factory.finish_selection(job, actor: @actor)
    final = PlannedBaseline.step(job, :final_test)

    assert final.inputs == %{
             "set" => SkillTerms.folder(job.id, :final),
             "original" => "jobs/#{job.id}/intake/skill",
             "selected" => "rewrite",
             "skill" => skill,
             "repeats" => 5,
             "model" => "nemotron-3-nano:4b",
             "ollama" => "http://127.0.0.1:11434"
           }

    assert_enqueued(worker: Run, args: %{"primary_key" => %{"id" => final.id}})

    assert {:ok, %Job{state: :reported} = job} = Factory.finish_final_test(job, actor: @actor)

    for move <- [
          &Factory.finish_intake/2,
          &Factory.finish_scoring_check/2,
          &Factory.refuse_cases/2,
          &Factory.finish_baseline/2,
          &Factory.finish_rewrite/2,
          &Factory.finish_improvement/2,
          &Factory.finish_selection/2,
          &Factory.finish_final_test/2,
          &Factory.fail_job/2,
          &Factory.cancel_job/2
        ] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    assert job |> steps() |> Enum.map(& &1.kind) ==
             ~w(skill_check scoring_check baseline rewrite improvement selection final_test)a
  end

  test "a job moves along the chain only in order", %{project: project} do
    job = PlannedBaseline.agreed!(project)

    for move <- [&Factory.finish_rewrite/2, &Factory.finish_selection/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    job = job |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)

    for move <- [&Factory.finish_improvement/2, &Factory.finish_selection/2, &Factory.finish_final_test/2] do
      assert {:error, %Ash.Error.Invalid{}} = move.(job, actor: @actor)
    end

    assert {:ok, %Job{state: :cancelled}} = Factory.cancel_job(job, actor: @actor)
  end

  defp terms, do: PlannedBaseline.terms()

  # The sha256 of the split as JSON, its keys in order: final, seed, selection, working.
  defp digest(seed, working, selection, final) do
    json =
      ~s({"final":#{Jason.encode!(final)},"seed":#{Jason.encode!(seed)},"selection":#{Jason.encode!(selection)},"working":#{Jason.encode!(working)}})

    :sha256 |> :crypto.hash(json) |> Base.encode16(case: :lower)
  end

  defp case_folder(project, name, prompts) do
    files = Map.new(prompts, fn {id, prompt} -> {id, Jason.encode!(%{prompt: prompt, answer: id})} end)
    folder_of(project, name, files)
  end

  defp folder_of(project, name, files) do
    folder = Path.join(project.workspace, name)
    File.mkdir_p!(folder)
    for {id, json} <- files, do: File.write!(Path.join(folder, "#{id}.json"), json)
    folder
  end

  defp working_cases(project, folder) do
    folder = Path.join(project.workspace, folder)
    folder |> File.ls!() |> Enum.map(&File.read!(Path.join(folder, &1)))
  end

  defp ids(folder), do: folder |> File.ls!() |> Enum.map(&Path.rootname/1) |> Enum.sort()

  defp copied(project, folder), do: contents(Path.join(project.workspace, folder))

  defp contents(folder) do
    for file <- File.ls!(folder), into: %{}, do: {file, File.read!(Path.join(folder, file))}
  end

  defp steps(job) do
    job.id
    |> Factory.get_job!(load: :steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.sort_by(& &1.inserted_at, DateTime)
  end
end

defmodule UpliftFactory.PlannedBaseline do
  @moduledoc """
  A Skill job agreed on the sample cases (`terms/0`), its scoring check
  recorded as passed, with its baseline planned as the step's run plans it
  (`UpliftFactory.Factory.Step.Plan`), but with Ollama's answer given: the
  model served by `weights/0`. Its attempts are made through their own action,
  each queuing its start. Any other measuring step is planned the same way
  (`plan_step!/2`), an attempt finished as its run records it (`finish!/2`),
  a whole measurement run so (`measure!/3`), and a tool's step recorded as its
  run records it (`ran!/2`), the two revisions with their Skills
  (`revised!/3`). Running the real tools is the end-to-end tests' work
  (`chain_test.exs`).
  """

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Improvement, Improver, Measurement, Rewrite, Step}
  alias UpliftFactory.Factory.Step.{Kind, Run}

  @skill Path.expand("../../../samples/skills/release-slug", __DIR__)
  @cases Path.expand("../../../samples/skill-cases/release-slug", __DIR__)
  @weights "sha256:" <> String.duplicate("0", 64)
  @actor %System{}
  # The report each revision's tool writes.
  @reports %{Rewrite => "rewrite.json", Improvement => "improvement.json"}

  @doc "The weights the planned model is served by."
  @spec weights() :: String.t()
  def weights, do: @weights

  @doc "The sample Skill's folder."
  @spec skill() :: Path.t()
  def skill, do: @skill

  @doc "The sample Skill's twenty cases."
  @spec cases() :: Path.t()
  def cases, do: @cases

  @doc """
  The sample's agreement: four selection and four final cases of the twenty,
  each asked once in every measurement.
  """
  @spec terms() :: map()
  def terms,
    do: %{
      statement: "Each title gets its release slug.",
      cases: @cases,
      selection: 0.2,
      final: 0.2,
      pass_bar: 0.8,
      repeats: 1,
      agreed_by: "Ada"
    }

  @doc "A new job of `project`, its Skill checked, agreed on `terms`: waiting on its scoring check."
  @spec agreed!(UpliftFactory.Factory.Project.t(), map()) :: struct()
  def agreed!(project, terms \\ terms()) do
    project.id
    |> Factory.open_skill!(@skill, actor: @actor)
    |> Factory.finish_intake!(actor: @actor)
    |> Factory.agree_skill!(terms, actor: @actor)
  end

  @doc "The job's scoring check recorded as passed, every case scoring right: the job at its baseline."
  @spec checked!(struct()) :: struct()
  def checked!(job) do
    ran!(step(job, :scoring_check), %{"scorer" => "the sample's", "sets" => %{}, "failing" => []})
    Factory.finish_scoring_check!(job, actor: @actor)
  end

  @doc """
  A new job of `project` at its baseline, each case asked once in each arm:
  the job, its baseline step with its plan, and the step's attempts, ordered by
  case set, case and arm.
  """
  @spec plan!(UpliftFactory.Factory.Project.t()) :: {struct(), struct(), [Attempt.t()]}
  def plan!(project) do
    job = project |> agreed!() |> checked!()
    {step, attempts} = plan_step!(project, step(job, :baseline))
    {job, step, attempts}
  end

  @doc "The measuring step `step` of `project`, planned, with its attempts made: the step and its attempts."
  @spec plan_step!(UpliftFactory.Factory.Project.t(), struct()) :: {struct(), [Attempt.t()]}
  def plan_step!(project, step) do
    File.mkdir_p!(Path.join(project.workspace, Run.folder(step)))
    design = Kind.measurer(step.kind).design(step.inputs)
    served = Map.new(design["arms"], &{&1["model"], @weights})
    {:ok, plan, attempts} = Measurement.plan(design, served, project.workspace)
    step = Ash.Seed.update!(step, %{started_at: DateTime.utc_now(), plan: plan})

    attempts
    |> Enum.map(&Map.merge(&1, %{step_id: step.id, job_id: step.job_id}))
    |> Ash.bulk_create!(Attempt, :plan, actor: @actor, return_errors?: true, stop_on_error?: true)

    {step, attempts(step)}
  end

  @doc "The step's attempts, ordered by case set, case, arm and when each was made."
  @spec attempts(struct()) :: [Attempt.t()]
  def attempts(step) do
    step
    |> Ash.load!(:attempts, actor: @actor)
    |> Map.fetch!(:attempts)
    |> Enum.sort_by(&{&1.case_set, &1.case_id, &1.arm, DateTime.to_unix(&1.inserted_at, :microsecond)})
  end

  @doc """
  The measuring step `step` of `project` planned and run, each attempt
  finished as its run records it, solved when `solved` says so, and the step
  completed as its background job completes it: the step, finished.
  """
  @spec measure!(UpliftFactory.Factory.Project.t(), struct(), (Attempt.t() -> boolean())) ::
          struct()
  def measure!(project, step, solved) do
    {step, attempts} = plan_step!(project, step)
    for attempt <- attempts, do: finish!(attempt, solved.(attempt))

    {:ok, _step} =
      Oban.Testing.perform_job(
        Step.Workers.Complete,
        %{"primary_key" => %{"id" => step.id}, "job_id" => step.job_id},
        repo: UpliftFactory.Repo,
        prefix: "uplift_factory_app"
      )

    Ash.get!(Step, step.id, actor: @actor)
  end

  @doc """
  The job's plain rewrite and SkillOpt's revision recorded as their runs record
  them, each with its own copy of the sample Skill, `lines` (`"rewrite"`,
  `"skillopt"`) added to its SKILL.md, its report read by its step's kind, its
  improver the job's, and its cost the improver's tokens at its price: the job
  at its selection.
  """
  @spec revised!(UpliftFactory.Factory.Project.t(), struct(), %{String.t() => String.t()}) ::
          struct()
  def revised!(project, job, lines \\ %{"rewrite" => "Rewritten.", "skillopt" => "Improved."}) do
    %{model: model} = improver = job.skill_terms.improver

    reported!(project, job, step(job, :rewrite), Rewrite, lines["rewrite"], %{
      "failures" => [],
      "changed" => true,
      "improver" => %{
        "model" => model,
        "settings" => settings(improver, [:temperature, :top_p, :seed, :effort]),
        "tokens" => %{"calls" => 1, "prompt_tokens" => 100, "completion_tokens" => 200}
      }
    })

    job = Factory.finish_rewrite!(job, actor: @actor)

    reported!(project, job, step(job, :improvement), Improvement, lines["skillopt"], %{
      "changed" => true,
      "rounds" => %{"budget" => 1, "kept" => 1},
      "edit_budget" => 4,
      "original" => %{"score" => 0.5},
      "candidate" => %{"score" => 0.75},
      "tokens" => %{"calls" => 20, "prompt_tokens" => 2000, "completion_tokens" => 4000},
      "improver" => %{
        "model" => model,
        "settings" => settings(improver, [:temperature]),
        "tokens" => %{"calls" => 10, "prompt_tokens" => 1000, "completion_tokens" => 2000}
      }
    })

    Factory.finish_improvement!(job, actor: @actor)
  end

  # The improver's `names` settings that are set, as its revision's tool sends
  # them, and a reply limit.
  defp settings(improver, names) do
    for {name, value} <- Map.take(improver, names), value != nil, into: %{"max_tokens" => 8192} do
      {Atom.to_string(name), if(is_atom(value), do: Atom.to_string(value), else: value)}
    end
  end

  # The revision step `step` of `kind` run: its Skill written with `line`, its
  # tool's `report`, read as the step's run reads it.
  defp reported!(project, job, step, kind, line, report) do
    dir = Path.join(project.workspace, Run.folder(step))
    skill!(project, Path.join(Run.folder(step), revision(kind)), line)
    File.write!(Path.join(dir, @reports[kind]), Jason.encode!(report))
    {:ok, summary, _report} = kind.report(dir, Ash.load!(job, :project, actor: @actor), "")
    step |> ran!(summary) |> Ash.Seed.update!(%{cost_cents: Improver.cost(step.inputs, summary)})
  end

  defp revision(Rewrite), do: Rewrite.folder()
  defp revision(Improvement), do: Improvement.candidate()

  @doc "`attempt` finished as its run records it, its case solved or not."
  @spec finish!(Attempt.t(), boolean()) :: Attempt.t()
  def finish!(attempt, solved) do
    Ash.Seed.update!(attempt, %{
      state: :finished,
      outcome: if(solved, do: :passed, else: :failed),
      score: if(solved, do: 1.0, else: 0.0),
      reply: if(solved, do: "the-answer", else: "a-wrong-reply"),
      answer: "the-answer",
      weights: @weights,
      prompt_tokens: 10,
      completion_tokens: 10,
      finished_at: DateTime.utc_now()
    })
  end

  @doc "The tool's step `step` finished as its run records it, with `summary`."
  @spec ran!(struct(), map()) :: struct()
  def ran!(step, summary) do
    now = DateTime.utc_now()
    Ash.Seed.update!(step, %{started_at: now, finished_at: now, exit_status: 0, summary: summary})
  end

  # A copy of the sample Skill at `folder` of the project's workspace, `line`
  # added to its SKILL.md.
  defp skill!(project, folder, line) do
    copy = Path.join(project.workspace, folder)
    File.mkdir_p!(Path.dirname(copy))
    File.cp_r!(@skill, copy)
    File.write!(Path.join(copy, "SKILL.md"), "\n" <> line <> "\n", [:append])
  end

  @doc "The job's latest step of `kind`."
  @spec step(struct(), atom()) :: struct()
  def step(job, kind) do
    job
    |> Ash.load!(:steps, actor: @actor)
    |> Map.fetch!(:steps)
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime)
  end
end

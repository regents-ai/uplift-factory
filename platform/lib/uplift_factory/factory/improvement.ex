defmodule UpliftFactory.Factory.Improvement do
  @moduledoc """
  A Skill's improvement step: Microsoft's SkillOpt improves the Skill on the
  working cases, for a bounded number of rounds
  (`runners/skill_improvement/improve.py`). Each round it runs the Skill on
  them, has its optimiser reflect on what failed and what worked, merges what
  it proposes into at most `edit_budget` edits, and keeps the edited Skill only
  when it solves more of the working cases than the Skill it started from.
  SkillOpt keeps its two parts apart. The part that answers the cases is the
  model the job measures, the one Ollama serves on this machine, at
  temperature 0, so SkillOpt's check compares the Skills and not the model's
  sampling. The optimiser, which proposes the edits, is the job's improver
  (`UpliftFactory.Factory.Improver`), the plain rewrite's model, with a reply
  limit sized to the Skill, and never above the 16,384 tokens SkillOpt itself
  allows; SkillOpt sends it the improver's temperature and nothing else of its
  sampling, so its proposals differ from run to run. SkillOpt asks only an
  OpenAI-compatible improver: it has no backend for Anthropic's Messages API
  that sends an effort, so the tool refuses an Anthropic improver before it
  asks anything, and the step fails saying so.

  It costs the optimiser's tokens at the improver's price. Its estimate is
  the most requests a round can make (an analysis of each group of up to 8
  failed or solved cases, a merge for each analysis after the first in each
  group and one of the two groups, and a choice among the edits: twice the
  groups the working cases make, and two more), each with a prompt of the
  Skill and up to 8 cases, each case's Skill, file and 4,096-token reply
  twice, or as many merged proposals, and the whole reply. That bound is read
  from SkillOpt's code, not promised by it.

  The step is given the working cases and nothing else: its inputs, the
  tool's arguments and the folders it may read name no other cases, so the
  selection and final cases stay unseen. The round and edit budgets are
  recorded in its inputs.

  SkillOpt's revision is written into the step's own folder, `candidate/`, a
  copy of the Skill with SKILL.md replaced by SkillOpt's best; the Skill the
  job took in is never changed. A revision that holds a working case's prompt
  or right answer is refused as a candidate
  (`UpliftFactory.Factory.CopiedCases`), the step's summary naming what it
  copied (`copied`). The report (`improvement.json`) keeps SkillOpt's version
  and source, the model that answered and its tokens, the improver's model,
  the settings sent to it, its requests and their tokens, the share of the
  working cases the original and the revision solved, and how many rounds kept
  their edits; `skillopt/` keeps every round's attempts, proposed edits and
  Skill versions. The tool reaches this machine's own addresses and the
  improver's port; without Ollama or its model, or the improver's key, the
  improver or its model, the step fails saying which. Once it has run, the
  job moves on to the selection (`UpliftFactory.Factory.Selection`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{CopiedCases, Improver, SkillTerms, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  # SkillOpt from its main branch, which still calls itself 0.2.0: the 0.2.0
  # release leaves out the prompts its optimiser reads (runners/skill_improvement).
  @tool %Tool{
    name: "skillopt",
    version: "0.2.0+45f65ca",
    command: "python",
    environment: "skill_improvement",
    runner: Uv,
    time_limit: :timer.minutes(45),
    network: :loopback
  }

  @rounds 1
  @edit_budget 4
  # improve.py's MINIBATCH_SIZE and MAX_TOKENS: the cases in each of SkillOpt's
  # groups, and the most tokens of each reply that answers one.
  @minibatch 8
  @answer_tokens 4096
  # The most tokens SkillOpt lets its optimiser's reply use when it edits a
  # Skill in patches (`max_completion_tokens` in its gradient/reflect.py and
  # gradient/aggregate.py), whatever reply limit it is given.
  @optimiser_tokens 16_384
  @report "improvement.json"

  @doc "The folder, inside the step's own, that holds the candidate Skill."
  @spec candidate() :: Path.t()
  def candidate, do: "candidate"

  @impl true
  def tool, do: @tool

  # The Skill the job took in and its working cases, relative to the workspace,
  # the model that answers them and the address it is served at, the budgets,
  # and the improver, its price and the most its requests may use.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{project: %{workspace: workspace}, skill_terms: terms} =
      Ash.load!(job, :project, actor: %System{})

    skill = Workspace.intake(job.id, "skill")
    tasks = SkillTerms.folder(job.id, :working)
    skill_bytes = File.stat!(Path.join([workspace, skill, "SKILL.md"])).size
    folder = Path.join(workspace, tasks)
    case_bytes = folder |> File.ls!() |> Enum.map(&File.stat!(Path.join(folder, &1)).size)
    groups = div(length(case_bytes) + @minibatch - 1, @minibatch)
    answered = 2 * (skill_bytes + Enum.max(case_bytes)) + 2 * @answer_tokens
    reply = min(@optimiser_tokens, Improver.reply_tokens(terms.improver, skill_bytes))
    each = max(answered, reply)

    terms.improver
    |> Improver.inputs(
      @rounds * 2 * (groups + 1),
      skill_bytes + min(@minibatch, length(case_bytes)) * each,
      reply
    )
    |> Map.merge(%{
      "skill" => skill,
      "tasks" => tasks,
      "model" => ollama[:model],
      "ollama" => ollama[:address],
      "rounds" => @rounds,
      "edit_budget" => @edit_budget
    })
  end

  # The folders are given relative to the step's own, where the tool runs, as
  # SkillOpt records them in its files.
  @impl true
  def args(inputs, workspace, dir) do
    [
      @tool |> Uv.environment() |> Path.join("improve.py"),
      "--tasks",
      from(dir, Path.join(workspace, inputs["tasks"])),
      "--skill",
      from(dir, Path.join(workspace, inputs["skill"])),
      "--model",
      inputs["model"],
      "--ollama",
      inputs["ollama"]
    ] ++
      Improver.args(inputs, [:temperature]) ++
      [
        "--rounds",
        Integer.to_string(inputs["rounds"]),
        "--edit-budget",
        Integer.to_string(inputs["edit_budget"])
      ]
  end

  @impl true
  def reads(inputs), do: [inputs["skill"], inputs["tasks"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        summary =
          json
          |> Jason.decode!()
          |> Map.take(
            ~w(skillopt model weights tokens improver edit_budget rounds tasks original candidate changed)
          )
          |> Map.put("copied", CopiedCases.copied(job, Path.join(dir, candidate())))

        {:ok, summary, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_improvement!(job, actor: %System{})

  defp from(dir, path), do: Path.relative_to(path, dir, force: true)
end

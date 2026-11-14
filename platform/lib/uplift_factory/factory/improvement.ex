defmodule UpliftFactory.Factory.Improvement do
  @moduledoc """
  A Skill's improvement step: Microsoft's SkillOpt improves the Skill on the
  working cases, for a bounded number of rounds
  (`runners/skill_improvement/improve.py`). Each round it runs the Skill on
  them, has the model reflect on what failed and what worked, merges what it
  proposes into at most `edit_budget` edits, and keeps the edited Skill only
  when it solves more of the working cases than the Skill it started from. The
  model Ollama serves on this machine plays both parts, its thinking on. The
  part that answers the cases runs at temperature 0, so SkillOpt's check
  compares the Skills and not the model's sampling. The part that proposes the
  edits samples as the plain rewrite does, with a limit sized to the Skill (at
  temperature 0 its thinking repeats itself until no tokens are left, and the
  round ends with no edit); SkillOpt fixes no seed for it, so its proposals
  differ from run to run. It needs no key and costs nothing.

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
  and source, the settings each part used, the share of the working cases the
  original and the revision solved, how many rounds kept their edits, and the
  tokens used; `skillopt/` keeps every round's attempts, proposed edits and Skill
  versions. The tool reaches only this machine's own addresses; without Ollama
  or its model the step fails saying which. Once it has run, the job moves on
  to the selection (`UpliftFactory.Factory.Selection`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{CopiedCases, SkillTerms, Workspace}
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
  @report "improvement.json"

  @doc "The folder, inside the step's own, that holds the candidate Skill."
  @spec candidate() :: Path.t()
  def candidate, do: "candidate"

  @impl true
  def tool, do: @tool

  # The Skill the job took in and its working cases, relative to the workspace,
  # the model, the address it is served at, and the budgets.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "tasks" => SkillTerms.folder(job.id, :working),
      "model" => ollama[:model],
      "ollama" => ollama[:address],
      "rounds" => @rounds,
      "edit_budget" => @edit_budget
    }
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
      inputs["ollama"],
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
            ~w(skillopt model weights edit_budget rounds tasks original candidate changed tokens)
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

defmodule UpliftFactory.Factory.Rewrite do
  @moduledoc """
  A Skill's plain rewrite (`runners/skill_improvement/rewrite.py`): the model
  Ollama serves on this machine, the one SkillOpt also uses, asked once, with
  one fixed instruction, to rewrite the Skill's SKILL.md, with the working
  cases the Skill failed in the baseline in view: each one's prompt, its
  answer and the reply given with the Skill, the first failed repeat of each.
  Nothing is tried again, scored or chosen: it is the single plain revision
  SkillOpt's is measured against in the selection
  (`UpliftFactory.Factory.Selection`). It asks with the model's thinking on
  and its own sampling, as the measurements do, with a fixed seed (at
  temperature 0 the thinking repeats itself until no tokens are left); the
  instruction keeps the new SKILL.md to twice the original's length, and the
  reply has room for the thinking and that much Skill. It needs no key and
  costs nothing.

  The step is given the Skill, the working cases and the baseline's failed
  attempts at them, and reads nothing else: no selection or final case is in
  its inputs, its arguments or the folders it may read. The instruction asks
  for rules and guidance only, never the cases, their prompts or their
  answers; a rewrite that holds one anyway is refused as a candidate
  (`UpliftFactory.Factory.CopiedCases`), its summary naming what it copied
  (`copied`). The rewrite is written into the step's own folder, `rewrite/`,
  a copy of the Skill with SKILL.md replaced; the Skill the job took in is
  never changed. The report (`rewrite.json`) keeps the model and its weights,
  the settings, the instruction's sha256, the failures' case ids, both
  SKILL.md files' sha256, whether it changed and the tokens used; `prompt.md`
  and `reply.json` keep the message sent and the reply. The tool reaches only
  this machine's own addresses; without Ollama or its model the step fails
  saying which. Once it has run, the job moves on to SkillOpt's improvement
  (`UpliftFactory.Factory.Improvement`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, CopiedCases, Measurement, SkillTerms, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  # The factory's own runner, in SkillOpt's pinned environment.
  @tool %Tool{
    name: "uplift-factory-skill-improvement",
    version: "0.1.0",
    command: "python",
    environment: "skill_improvement",
    runner: Uv,
    time_limit: :timer.minutes(25),
    network: :loopback
  }

  @report "rewrite.json"

  @doc "The folder, inside the step's own, that holds the rewritten Skill."
  @spec folder() :: Path.t()
  def folder, do: "rewrite"

  @impl true
  def tool, do: @tool

  # The Skill the job took in, its working cases and the baseline's failed
  # attempts with the Skill at them, relative to the workspace, the model and
  # the address it is served at.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)

    %{
      "skill" => Workspace.intake(job.id, "skill"),
      "cases" => SkillTerms.folder(job.id, :working),
      "failures" => failures(job),
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("rewrite.py"),
      "--skill",
      Path.join(workspace, inputs["skill"]),
      "--cases",
      Path.join(workspace, inputs["cases"])
    ] ++
      Enum.flat_map(inputs["failures"], &["--failure", Path.join(workspace, &1)]) ++
      [
        "--model",
        inputs["model"],
        "--ollama",
        inputs["ollama"],
        "--report",
        @report
      ]
  end

  @impl true
  def reads(inputs), do: [inputs["skill"], inputs["cases"] | inputs["failures"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        copied = CopiedCases.copied(job, Path.join(dir, folder()))
        {:ok, json |> Jason.decode!() |> Map.put("copied", copied), @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_rewrite!(job, actor: %System{})

  # The report of the first failed latest attempt at each working case, with the
  # Skill, in the baseline.
  defp failures(job) do
    job_id = job.id

    Attempt
    |> Ash.Query.filter(
      job_id == ^job_id and step.kind == :baseline and arm == "with_skill" and outcome == :failed and
        latest
    )
    |> Ash.Query.sort([:case_id, :repeat])
    |> Ash.read!(actor: %System{})
    |> Enum.uniq_by(& &1.case_id)
    |> Enum.map(&Path.join(Attempt.Run.folder(&1), Measurement.attempt_report()))
  end
end

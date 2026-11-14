defmodule UpliftFactory.Factory.Rewrite do
  @moduledoc """
  A Skill's plain rewrite (`runners/skill_improvement/rewrite.py`): the job's
  improver (`UpliftFactory.Factory.Improver`), the model that also proposes
  SkillOpt's edits, asked once, with one fixed instruction, to rewrite the
  Skill's SKILL.md, with the working cases the Skill failed in the baseline in
  view: each one's prompt, its answer and the reply given with the Skill, the
  first failed repeat of each. Nothing is tried again, scored or chosen: it is
  the single plain revision SkillOpt's is measured against in the selection
  (`UpliftFactory.Factory.Selection`). It asks with the improver's settings,
  its sampling or its effort; the instruction keeps the new SKILL.md to twice
  the original's length, and the reply has room for the improver's thinking
  and that much Skill. It costs the improver's tokens at its price; its
  estimate is one request of the prompt's bytes, with room for the
  instruction, and the whole reply, and it is sent only when the step's
  allowance covers it (`UpliftFactory.Factory.Step.Reserve`).

  The step is given the Skill, the working cases and the baseline's failed
  attempts at them, and reads nothing else: no selection or final case is in
  its inputs, its arguments or the folders it may read. The instruction asks
  for rules and guidance only, never the cases, their prompts or their
  answers; a rewrite that holds one anyway is refused as a candidate
  (`UpliftFactory.Factory.CopiedCases`), its summary naming what it copied
  (`copied`). The rewrite is written into the step's own folder, `rewrite/`,
  a copy of the Skill with SKILL.md replaced; the Skill the job took in is
  never changed. The report (`rewrite.json`) keeps the improver's model, the
  settings sent, its request and the tokens used, its allowance and what it
  spent, the instruction's sha256, the failures' case ids, both SKILL.md
  files' sha256 and whether it changed; `prompt.md` and `reply.json` keep the
  message sent and the reply. The tool reaches this machine's own addresses
  and the improver's port; without its key, the improver or its model the
  step fails saying which. When the allowance is too small for the request,
  nothing is sent; when the improver declines to answer, or its reply breaks
  off, is cut off at its limit or holds no Skill, the reply was paid for.
  Either way the report says why (`error`) beside the tokens used: the step
  keeps what the reply cost and fails its job, and the request is not made
  again (`UpliftFactory.Factory.Step.Run`). Once it has run, the job moves on
  to SkillOpt's improvement (`UpliftFactory.Factory.Improvement`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, CopiedCases, Improver, Measurement, SkillTerms, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @report "rewrite.json"

  @doc "The folder, inside the step's own, that holds the rewritten Skill."
  @spec folder() :: Path.t()
  def folder, do: "rewrite"

  # The factory's own runner, in SkillOpt's pinned environment, for as long as
  # the slowest improver may take: each step runs within its own improver's
  # time limit (`UpliftFactory.Factory.Improver.limited/2`).
  @impl true
  def tool do
    %Tool{
      name: "uplift-factory-skill-improvement",
      version: "0.1.0",
      command: "python",
      environment: "skill_improvement",
      runner: Uv,
      time_limit: Improver.longest(:rewrite),
      network: :loopback
    }
  end

  # The Skill the job took in, its working cases and the baseline's failed
  # attempts with the Skill at them, relative to the workspace, and the
  # improver, its price and its one request's limit: a prompt of the Skill and,
  # for each failure, its case file and the reply given.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def inputs(job) do
    %{project: %{workspace: workspace}, skill_terms: terms} =
      Ash.load!(job, :project, actor: %System{})

    skill = Workspace.intake(job.id, "skill")
    cases = SkillTerms.folder(job.id, :working)
    failed = failed(job)
    skill_bytes = File.stat!(Path.join([workspace, skill, "SKILL.md"])).size

    failed_bytes =
      Enum.map(failed, fn attempt ->
        File.stat!(Path.join([workspace, cases, attempt.case_id <> ".json"])).size +
          byte_size(attempt.reply || "")
      end)

    terms.improver
    |> Improver.inputs(
      :rewrite,
      1,
      skill_bytes + Enum.sum(failed_bytes),
      Improver.reply_tokens(terms.improver, skill_bytes)
    )
    |> Map.merge(%{
      "skill" => skill,
      "cases" => cases,
      "failures" =>
        Enum.map(failed, &Path.join(Attempt.Run.folder(&1), Measurement.attempt_report()))
    })
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      tool() |> Uv.environment() |> Path.join("rewrite.py"),
      "--skill",
      Path.join(workspace, inputs["skill"]),
      "--cases",
      Path.join(workspace, inputs["cases"])
    ] ++
      Enum.flat_map(inputs["failures"], &["--failure", Path.join(workspace, &1)]) ++
      Improver.args(inputs, [:temperature, :top_p, :seed, :effort]) ++
      ["--report", @report]
  end

  @impl true
  def reads(inputs), do: [inputs["skill"], inputs["cases"] | inputs["failures"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        {:ok, json |> Jason.decode!() |> copied(job, dir), @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, tool())}
    end
  end

  # A request that was not sent, or a reply that was not whole, left no rewrite to look into.
  defp copied(%{"error" => _reason} = summary, _job, _dir), do: summary

  defp copied(summary, job, dir),
    do: Map.put(summary, "copied", CopiedCases.copied(job, Path.join(dir, folder())))

  @impl true
  def finish(job), do: Factory.finish_rewrite!(job, actor: %System{})

  # The first failed latest attempt at each working case, with the Skill, in
  # the baseline.
  defp failed(job) do
    job_id = job.id

    Attempt
    |> Ash.Query.filter(
      job_id == ^job_id and step.kind == :baseline and arm == "with_skill" and outcome == :failed and
        latest
    )
    |> Ash.Query.sort([:case_id, :repeat])
    |> Ash.read!(actor: %System{})
    |> Enum.uniq_by(& &1.case_id)
  end
end

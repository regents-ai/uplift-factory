defmodule UpliftFactory.Factory.SkillCheck do
  @moduledoc """
  A Skill's intake step: NVIDIA SkillEvaluator's quality check on the Skill as it
  came in. It reads SKILL.md and the files beside it and scores them against the
  Agent Skills format. It needs no key, model, scanner or Docker and makes no
  network call. (SkillEvaluator's `validate` runs scanners it downloads on first
  use, so it is not this step.)

  A Skill that falls short is a finished step with findings, not a failed one:
  the report says it did not pass, and the step keeps its findings in its
  summary. The step fails only when the tool writes no report.

  The tool's JSON report names the files it read by their full paths; they are
  rewritten relative to the workspace before the report is kept.

  Once it has run, its job waits for a person to agree what success means.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.Tool

  @tool %Tool{
    name: "skillevaluator",
    version: "1.2.0",
    command: "skillevaluator",
    environment: "skill_evaluator",
    runner: UpliftFactory.Runner.Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  # The score SkillEvaluator itself passes a Skill at.
  @min_score 70
  @report "skillevaluator-quality.json"

  @impl true
  def tool, do: @tool

  # The Skill the job took in, relative to the workspace.
  @impl true
  def inputs(job), do: %{"skill" => Workspace.intake(job.id, "skill"), "min_score" => @min_score}

  @impl true
  def args(%{"skill" => skill, "min_score" => min_score}, workspace, dir) do
    [
      "quality-check",
      Path.join(workspace, skill),
      "--min-score",
      Integer.to_string(min_score),
      "-r",
      "json",
      "-o",
      dir
    ]
  end

  @impl true
  def reads(inputs), do: [inputs["skill"]]

  # The report is rewritten in place with its paths relative to `workspace`.
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, %{project: %{workspace: workspace}}, output) do
    path = Path.join(dir, @report)

    case File.read(path) do
      {:ok, json} ->
        relative =
          json
          |> Jason.decode!(objects: :ordered_objects)
          |> relative(workspace)
          |> Jason.encode!(pretty: true)

        File.write!(path, relative)
        {:ok, summary(Jason.decode!(relative)), @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_intake!(job, actor: %System{})

  defp relative(%Jason.OrderedObject{values: values} = object, workspace),
    do: %{
      object
      | values: Enum.map(values, fn {key, value} -> {key, relative(value, workspace)} end)
    }

  defp relative(list, workspace) when is_list(list), do: Enum.map(list, &relative(&1, workspace))
  defp relative(text, workspace) when is_binary(text), do: Workspace.relative(text, workspace)
  defp relative(value, _workspace), do: value

  defp summary(%{"overall_passed" => passed, "finding_groups" => groups, "results" => [result]}) do
    %{
      "passed" => passed,
      "score" => result["quality"]["overall_score"],
      "grade" => result["quality"]["grade"],
      "findings" => Enum.map(groups, &Map.take(&1, ~w(severity check_name message suggestion)))
    }
  end
end

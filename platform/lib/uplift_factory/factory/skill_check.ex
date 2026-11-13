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
  """

  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.Tool

  @tool %Tool{
    name: "skillevaluator",
    version: "0.9.0",
    command: "skillevaluator",
    environment: "skill_evaluator",
    runner: UpliftFactory.Runner.Uv,
    time_limit: :timer.minutes(5)
  }

  # The score SkillEvaluator itself passes a Skill at.
  @min_score 70
  @report "skillevaluator-quality.json"

  @doc "The pinned tool this step runs."
  @spec tool() :: Tool.t()
  def tool, do: @tool

  @doc "The step's inputs for the Skill at `skill`, relative to the workspace."
  @spec inputs(Path.t()) :: map()
  def inputs(skill), do: %{"skill" => skill, "min_score" => @min_score}

  @doc "The tool's arguments, writing its report into `dir`."
  @spec args(map(), Path.t(), Path.t()) :: [String.t()]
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

  @doc """
  Reads the report the tool wrote into `dir`, rewrites it there with its paths
  relative to `workspace`, and gives the step's summary and the report's file name.
  """
  @spec report(Path.t(), Path.t()) :: {:ok, map(), String.t()} | {:error, String.t()}
  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  def report(dir, workspace) do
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
        {:error, "#{@tool.name} wrote no report; its output is in output.log"}
    end
  end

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

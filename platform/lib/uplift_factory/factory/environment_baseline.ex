defmodule UpliftFactory.Factory.EnvironmentBaseline do
  @moduledoc """
  An environment's baseline (`runners/environment_check/baseline.py`): each
  task its soundness check found sound, attempted the agreed number of times
  (`repeats`) by the small open model Ollama serves on this machine, in
  Harbor's own trials (Harbor 0.26.0), each attempt in a fresh container with
  no network, from the task's image already on this machine and named by
  digest.

  Each attempt uses the agreed baseline mode. The one-reply mode runs one
  script without returning its output to the model. Multi-turn mode returns
  command results to the model before its next reply in the same container.
  Harbor's task verifier scores the resulting state in both modes. The
  candidate and verifier share the container, so scores assume the candidate
  leaves grading intact.

  The tool reaches only this machine's own addresses and Docker's socket
  (`network: :containers`), and fails the step unless each attempt had one
  container, with no network, and none was left, as the soundness check does
  (`UpliftFactory.Factory.Soundness`). The step's summary keeps each task's
  rewards and passed attempts, the totals, the model, its weights and its
  settings. `baseline.json` also lists every container. One-reply diagnostics
  are kept separately in `one-reply/`; multi-turn conversations stay in memory.

  Then it writes the job's report (`UpliftFactory.Factory.EnvironmentReport`),
  and the job is `reported`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EnvironmentReport, Measurement, Soundness}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "harbor",
    version: "0.26.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(120),
    network: :containers
  }

  @measured "baseline.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  # The tasks the job took in last, relative to the workspace, the sound ones
  # among them, the repeats, the pass bar, and the model and its address.
  @impl true
  def inputs(job) do
    ollama = Application.fetch_env!(:uplift_factory, :factory_ollama)
    soundness = Soundness.latest(job)

    %{
      "tasks" => job.tasks,
      "sound_tasks" => soundness.summary["sound_tasks"],
      "soundness" => Path.join(Run.folder(soundness), "soundness.json"),
      "repeats" => job.coverage.repeats,
      "mode" => to_string(job.coverage.baseline_mode || :one_reply),
      "pass_bar" => job.coverage.sound_bar,
      "model" => ollama[:model],
      "ollama" => ollama[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("baseline.py"),
      "--tasks",
      Path.join(workspace, inputs["tasks"])
    ] ++
      Enum.flat_map(inputs["sound_tasks"], &["--task", &1]) ++
      soundness_arg(inputs["soundness"], workspace) ++
      [
        "--pass-bar",
        to_string(inputs["pass_bar"]),
        "--repeats",
        Integer.to_string(inputs["repeats"]),
        "--mode",
        inputs["mode"] || "one_reply",
        "--model",
        inputs["model"],
        "--ollama",
        inputs["ollama"],
        "--report",
        @measured
      ]
  end

  @impl true
  def reads(inputs), do: Enum.reject([inputs["tasks"], inputs["soundness"]], &is_nil/1)

  defp soundness_arg(nil, _workspace), do: []
  defp soundness_arg(path, workspace), do: ["--soundness", Path.join(workspace, path)]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        # Every container stays listed in the report file; the summary keeps their count.
        summary =
          json |> Jason.decode!() |> Map.update!("containers", &Map.delete(&1, "containers"))

        markdown = EnvironmentReport.markdown(job, Soundness.latest(job).summary, summary)
        File.write!(Path.join(dir, @report), markdown)
        {:ok, summary, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_environment_baseline!(job, actor: %System{})

  @doc "The model's attempts at the sound tasks that passed, in a few words: \"2 of 9 attempts (22.2%)\"."
  @spec passed(map()) :: String.t()
  def passed(summary),
    do:
      "#{summary["passed"]} of #{summary["attempts"]} attempts (#{Measurement.percent(summary["score"])})"

  @doc "How an attempt in the recorded baseline ran."
  @spec mode(map()) :: String.t()
  def mode(%{"mode" => "multi_turn", "settings" => %{"max_turns" => turns}}),
    do: "up to #{turns} replies with container command results between replies"

  def mode(_summary),
    do: "one reply and one script, with no command results returned to the model"
end

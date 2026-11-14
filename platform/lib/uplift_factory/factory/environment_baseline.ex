defmodule UpliftFactory.Factory.EnvironmentBaseline do
  @moduledoc """
  An environment's baseline (`runners/environment_check/baseline.py`): each
  task its soundness check found sound, attempted the agreed number of times
  (`repeats`) by the small open model Ollama serves on this machine, in
  Harbor's own trials (Harbor 0.24.0), each attempt in a fresh container with
  no network, from the task's image already on this machine and named by
  digest.

  Each attempt is one reply, not an agent run
  (`runners/environment_check/one_reply.py`): the model is asked once, from the
  tool over this machine's own address, for one bash script; the script runs
  once in the container; and the task's own check scores the container as the
  script left it. The model never sees the container. An attempt passes when it
  reaches the sound bar, the reward the task's known-good solution reached. It
  needs no key and costs nothing.

  The tool reaches only this machine's own addresses and Docker's socket
  (`network: :containers`), and fails the step unless each attempt had one
  container, with no network, and none was left, as the soundness check does
  (`UpliftFactory.Factory.Soundness`). The step's summary keeps each task's
  rewards and passed attempts, the totals, the model, its weights and its
  settings; `baseline.json` also lists every container, and `trials/` keeps
  Harbor's own records of each attempt, with the message, the reply and the
  script in `agent/reply.json`.

  Then it writes the job's report (`UpliftFactory.Factory.EnvironmentReport`),
  and the job is `reported`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EnvironmentReport, Measurement, Soundness}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "harbor",
    version: "0.24.0",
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

    %{
      "tasks" => job.tasks,
      "sound_tasks" => Soundness.latest(job).summary["sound_tasks"],
      "repeats" => job.coverage.repeats,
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
      [
        "--pass-bar",
        to_string(inputs["pass_bar"]),
        "--repeats",
        Integer.to_string(inputs["repeats"]),
        "--model",
        inputs["model"],
        "--ollama",
        inputs["ollama"],
        "--report",
        @measured
      ]
  end

  @impl true
  def reads(inputs), do: [inputs["tasks"]]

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
end

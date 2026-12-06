defmodule UpliftFactory.Factory.EnvironmentBaseline do
  @moduledoc """
  An environment's baseline (`runners/environment_check/baseline.py`): each
  task its soundness check found sound, attempted the agreed number of times
  (`repeats`) by the small open model Ollama serves on this machine, in
  Harbor's own trials (Harbor 0.28.0), each attempt in a fresh container with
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

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{EnvironmentReport, Measurement, Soundness}
  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "harbor",
    version: "0.28.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(20),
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
  def design(inputs) do
    mode = inputs["mode"] || "one_reply"

    %{
      "runner" => "attempt.py",
      "harbor" => true,
      "tasks" => inputs["tasks"],
      "sound_tasks" => inputs["sound_tasks"],
      "soundness" => inputs["soundness"],
      "repeats" => inputs["repeats"],
      "mode" => mode,
      "pass_bar" => inputs["pass_bar"],
      "ollama" => inputs["ollama"],
      "arms" => [Measurement.arm(mode, inputs["model"])]
    }
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, %Measurement{plan: plan, attempts: attempts, weights: weights}) do
    by_task =
      attempts
      |> Enum.sort_by(& &1.repeat)
      |> Enum.group_by(& &1.case_id)

    decoded = Enum.map(attempts, &Jason.decode!(&1.reply))
    first = hd(decoded)
    model = hd(plan["arms"])["model"]
    all_containers = Enum.flat_map(decoded, &(&1["containers"]["containers"] || []))
    started = Enum.sum(Enum.map(decoded, & &1["containers"]["started"]))
    left = Enum.sum(Enum.map(decoded, & &1["containers"]["left"]))
    networks = decoded |> Enum.map(& &1["containers"]["network"]) |> Enum.uniq()

    if networks != ["none"] or left != 0 or started != length(attempts) do
      {:error, "Harbor container isolation proof failed across environment attempts"}
    else
      tasks =
        Enum.map(plan["sound_tasks"], fn task ->
          tried = Map.fetch!(by_task, task)
          rewards = Enum.map(tried, & &1.score)
          meta = tried |> hd() |> Map.fetch!(:reply) |> Jason.decode!()

          %{
            "task" => task,
            "rewards" => rewards,
            "passed" => Enum.count(tried, &(&1.outcome == :passed)),
            "file_hashes" => meta["file_hashes"]
          }
        end)

      total_attempts = length(attempts)
      total_passed = Enum.sum(Enum.map(tasks, & &1["passed"]))

      measured = %{
        "harbor" => first["harbor"],
        "docker" => first["docker"],
        "model" => model,
        "weights" => weights[model],
        "mode" => plan["mode"],
        "settings" => first["settings"],
        "ask" => first["ask"],
        "pass_bar" => plan["pass_bar"],
        "repeats" => plan["repeats"],
        "containers" => %{
          "started" => started,
          "network" => "none",
          "left" => 0,
          "containers" => all_containers
        },
        "tasks" => tasks,
        "attempts" => total_attempts,
        "passed" => total_passed,
        "score" => total_passed / total_attempts
      }

      Measurement.write!(dir, @measured, measured)
      summary = Map.update!(measured, "containers", &Map.delete(&1, "containers"))
      markdown = EnvironmentReport.markdown(job, Soundness.latest(job).summary, summary)
      File.write!(Path.join(dir, @report), markdown)
      {:ok, summary, @report}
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

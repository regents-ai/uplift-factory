defmodule UpliftFactory.Factory.Soundness do
  @moduledoc """
  An environment's soundness check (`runners/environment_check/soundness.py`):
  each task the task check accepted, run twice with Harbor's own trial runner
  (Harbor 0.28.0), each time in a fresh container with no network, from the
  task's image already on this machine and named by digest: once with Harbor's
  oracle agent, which runs the task's known-good solution, and once with its
  no-op agent, which does nothing. The task's own check gives each run its
  reward. A task is sound when its known-good solution reaches the agreed sound
  bar and doing nothing does not; any other task is dropped, with the reason.

  The tool reaches only this machine's own addresses and Docker's socket
  (`network: :containers`). Its environment for Harbor
  (`runners/environment_check/no_network_docker.py`) runs every container with
  no network, pulls nothing and builds nothing, and refuses, before anything
  starts, a task that asks for a network or whose image is not on this machine
  by digest. The tool reads every container Docker starts while it runs, with
  its network mode, from Docker itself (`runners/environment_check/trials.py`),
  and fails the step unless each trial had one container, with no network, and
  none was left.

  Refused tasks leave the job waiting for its tasks again. With at least as
  many sound tasks as were agreed, the job goes on to their baseline
  (`UpliftFactory.Factory.EnvironmentBaseline`). With fewer it stops, reported:
  this step writes the job's report (`UpliftFactory.Factory.EnvironmentReport`),
  with no baseline. The step's summary keeps each task's rewards and verdict;
  `soundness.json` also lists every container, and `trials/` keeps Harbor's own
  records and logs of each run.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.EnvironmentReport
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "harbor",
    version: "0.28.0",
    command: "python",
    environment: "environment_check",
    runner: Uv,
    time_limit: :timer.minutes(30),
    network: :containers
  }

  @measured "soundness.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  # The tasks the job took in last, relative to the workspace, and the sound bar.
  @impl true
  def inputs(job), do: %{"tasks" => job.tasks, "sound_bar" => job.coverage.sound_bar}

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("soundness.py"),
      "--tasks",
      Path.join(workspace, inputs["tasks"]),
      "--sound-bar",
      to_string(inputs["sound_bar"]),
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
        summary = json |> Jason.decode!() |> summary(job.coverage.tasks)

        case summary do
          %{"refused" => [], "enough" => false} ->
            File.write!(Path.join(dir, @report), EnvironmentReport.markdown(job, summary, nil))
            {:ok, summary, @report}

          _refused_or_enough ->
            {:ok, summary, @measured}
        end

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  # The step has just recorded its summary in this transaction.
  @impl true
  def finish(job) do
    case latest(job) do
      %{summary: %{"refused" => [_ | _]}} -> Factory.refuse_tasks!(job, actor: %System{})
      %{summary: %{"enough" => true}} -> Factory.finish_soundness!(job, actor: %System{})
      %{summary: %{"enough" => false}} -> Factory.stop_soundness!(job, actor: %System{})
    end
  end

  @doc "A soundness check's sound tasks, in a few words: \"2 of 3 tasks sound, 3 agreed\"."
  @spec sound(map()) :: String.t()
  def sound(%{"sound_tasks" => sound, "tasks" => tasks, "wanted" => wanted}),
    do: "#{length(sound)} of #{length(tasks)} tasks sound, #{wanted} agreed"

  @doc "The job's latest soundness check."
  @spec latest(UpliftFactory.Factory.Job.t()) :: UpliftFactory.Factory.Step.t()
  def latest(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    Enum.max_by(Enum.filter(steps, &(&1.kind == :soundness)), & &1.inserted_at, DateTime)
  end

  # Every container stays listed in the report file; the summary keeps their count.
  defp summary(measured, wanted) do
    sound = for %{"sound" => true, "task" => task} <- measured["tasks"], do: task

    measured
    |> Map.take(~w(harbor docker sound_bar refused tasks autofa))
    |> Map.merge(%{
      "sound_tasks" => sound,
      "wanted" => wanted,
      "enough" => measured["refused"] == [] and length(sound) >= wanted,
      "containers" => measured["containers"] && Map.delete(measured["containers"], "containers")
    })
    |> maybe_normalize_autofa()
  end

  defp maybe_normalize_autofa(%{"autofa" => %{} = autofa} = summary) do
    Map.put(
      summary,
      "autofa",
      Map.take(
        autofa,
        ~w(schema clean flagged_count rollouts_checked contaminated_pass_count digest)
      )
    )
  end

  defp maybe_normalize_autofa(summary), do: Map.delete(summary, "autofa")
end

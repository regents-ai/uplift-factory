defmodule UpliftFactory.Factory.EvalRerun do
  @moduledoc """
  A reported eval's rerun step: the environment its build step packaged,
  measured again with Verifiers' own run command (`vf-run`,
  `runners/measure/rerun.py`) on a model Ollama serves on this machine (the
  baseline's model unless another is named), each case asked as many times as
  in the baseline, with the settings every measurement shares
  (`UpliftFactory.Factory.Measurement`). It needs no key and costs nothing; the
  tool reaches only this machine's own addresses.

  The rerun is compared with the job's baseline by the chance test every
  measurement uses. The step's summary keeps both scores, the baseline's model
  and weights beside the rerun's, the comparison and how many attempts at each
  case each passed; `rerun.json` is its report, and `runs/rerun/` keeps what the
  run command wrote, every attempt with its reward. The job's report is left as
  it was. Each rerun is a step of its own; once it has run, or failed, the job
  is `reported` again.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Measurement
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.4.1",
    command: "python",
    environment: "measure",
    runner: Uv,
    time_limit: :timer.minutes(60),
    network: :loopback
  }

  @report "rerun.json"
  @set "cases"

  @impl true
  def tool, do: @tool

  # The environment the build step packaged and the baseline's report, relative
  # to the workspace, the repeats and the model's address. The model is the
  # rerun's own choice (`:rerun`'s `model`).
  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    build = Enum.find(steps, &(&1.kind == :eval_build))
    baseline = Enum.find(steps, &(&1.kind == :eval_baseline))

    %{
      "environment" => Path.join(Run.folder(build), build.summary["environment"]),
      "baseline" => Path.join(Run.folder(baseline), "baseline.json"),
      "repeats" => job.success.repeats,
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("rerun.py"),
      "--environment",
      Path.join(workspace, inputs["environment"]),
      "--baseline",
      Path.join(workspace, inputs["baseline"])
    ] ++ Measurement.args(inputs, @report)
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} ->
        measured = Jason.decode!(json)

        {:ok, measured |> Measurement.summary() |> Map.put("baseline", measured["baseline"]),
         @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_rerun!(job, actor: %System{})

  @doc "The rerun's comparison with the baseline."
  @spec comparison(map()) :: map()
  def comparison(summary), do: Measurement.comparison(summary, @set, "baseline", "rerun")

  @doc ~S|An arm's passed attempts at the cases, "baseline" or "rerun": "30 of 36 attempts (83.3%)".|
  @spec passed(map(), String.t()) :: String.t()
  def passed(summary, arm), do: Measurement.solved(summary, arm, @set)
end

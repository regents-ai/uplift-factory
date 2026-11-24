defmodule UpliftFactory.Factory.EvalRerun do
  @moduledoc """
  A reported eval's rerun step: the environment its build step packaged,
  measured again with Verifiers' own run command (`vf-run`,
  `runners/measure/rerun.py`), one attempt at a time, on a model Ollama serves
  on this machine (the baseline's model unless another is named), each case
  asked as many times as in the baseline, with the settings every measurement
  shares (`UpliftFactory.Factory.Measurement`). It needs no key and costs
  nothing; the tool reaches only this machine's own addresses.

  The rerun is compared with the job's baseline, each case's passed attempts
  as the baseline step's summary keeps them, by the chance test every
  measurement uses. The step's summary keeps both scores, the baseline's model
  and weights beside the rerun's, the comparison and how many attempts at each
  case each passed; `rerun.json` is its report, and each attempt's folder keeps
  what the run command wrote, `runs/rerun/`, the attempt with its reward. The
  job's report is left as it was. Each rerun is a step of its own; once it has
  run, or failed, the job is `reported` again.
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Measurement
  alias UpliftFactory.Factory.Step.Run

  @report "rerun.json"
  @set "cases"

  @impl true
  def tool, do: Measurement.tool()

  # The environment the build step packaged and its cases, relative to the
  # workspace, the repeats and the model's address. The model is the rerun's
  # own choice (`:rerun`'s `model`).
  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    build = Enum.find(steps, &(&1.kind == :eval_build))
    environment = Path.join(Run.folder(build), build.summary["environment"])

    %{
      "environment" => environment,
      "cases" => Path.join([environment, "src", build.summary["module"], "cases"]),
      "repeats" => job.success.repeats,
      "scorer" => Atom.to_string(job.success.scorer || :exact),
      "judge_rubric" => job.success.statement,
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def design(inputs) do
    %{
      "runner" => "rerun.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "scorer" => inputs["scorer"] || "exact",
      "judge_rubric" => inputs["judge_rubric"],
      "sets" => [Measurement.environment(@set, inputs["environment"], inputs["cases"])],
      "arms" => [Measurement.arm("rerun", inputs["model"])]
    }
  end

  # The baseline's arm is the eval baseline's one arm, "model".
  @impl true
  def report(dir, job, measurement) do
    baseline = Enum.find(job.steps, &(&1.kind == :eval_baseline)).summary
    repeats = baseline["settings"]["repeats"]
    before = Map.new(baseline["results"], &{&1["task"], {&1["model"], repeats}})
    rerun = Measurement.measured(measurement)

    rerun_counts =
      Map.new(
        rerun["results"],
        &{&1["task"], {&1["rerun"]["solved"], length(&1["rerun"]["replies"])}}
      )

    measured =
      rerun
      |> Map.merge(Measurement.model(measurement))
      |> Map.merge(%{
        "run" => "vf-run",
        "baseline" => Map.take(baseline, ["model", "weights"]),
        "arms" => Map.put(rerun["arms"], "baseline", %{@set => Measurement.score(before)}),
        "comparisons" => [
          Measurement.compare(@set, {"baseline", before}, {"rerun", rerun_counts})
        ],
        "results" =>
          Enum.map(
            rerun["results"],
            &Map.put(&1, "baseline", %{"solved" => elem(before[&1["task"]], 0)})
          )
      })

    Measurement.write!(dir, @report, measured)
    {:ok, measured |> Measurement.summary() |> Map.put("baseline", measured["baseline"]), @report}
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

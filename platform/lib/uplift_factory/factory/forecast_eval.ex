defmodule UpliftFactory.Factory.ForecastEval do
  @moduledoc """
  A forecasting job's walk-forward evaluation step (`runners/forecasting/evaluate.py`):
  enforces the commercial license allowlist, constructs the immutable causal
  temporal split (`split/train-series.csv` <= cutoff, `split/held-out.csv` > cutoff),
  runs rolling-origin evaluation with strictly causal history slices (`t <= origin_ts`),
  scores CRPS, WQL, MASE, and 80% coverage, tests overlapping-horizon significance
  with Diebold-Mariano HLN/HAC (`lag = horizon - 1`), and writes `forecast_eval.json`
  plus the customer's `report.md`. Once it finishes, the job is `:reported`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{FinalTest, Measurement, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "forecasting-eval",
    version: "0.1.0",
    command: "python",
    environment: "forecasting",
    runner: Uv,
    time_limit: :timer.minutes(15),
    network: :none
  }

  @measured "forecast_eval.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(%{forecast_terms: terms} = job) do
    %{
      "dataset" => Workspace.intake(job.id, "forecasting"),
      "baseline_model" => terms.baseline_model,
      "candidate_model" => terms.candidate_model,
      "horizon" => terms.horizon,
      "season_length" => terms.season_length,
      "n_origins" => terms.n_origins,
      "step_size" => terms.step_size,
      "cutoff_ratio" => terms.cutoff_ratio,
      "improvement_bar" => terms.improvement_bar,
      "level" => terms.level
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("evaluate.py"),
      "--dataset",
      Path.join(workspace, inputs["dataset"]),
      "--baseline",
      inputs["baseline_model"],
      "--candidate",
      inputs["candidate_model"],
      "--horizon",
      Integer.to_string(inputs["horizon"]),
      "--season-length",
      Integer.to_string(inputs["season_length"]),
      "--n-origins",
      Integer.to_string(inputs["n_origins"]),
      "--step-size",
      Integer.to_string(inputs["step_size"]),
      "--cutoff-ratio",
      Float.to_string(inputs["cutoff_ratio"]),
      "--improvement-bar",
      Float.to_string(inputs["improvement_bar"]),
      "--level",
      Float.to_string(inputs["level"]),
      "--split-dir",
      "split",
      "--report",
      @measured
    ]
  end

  @impl true
  def reads(%{"dataset" => dataset}), do: [dataset]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        data = Jason.decode!(json)
        File.write!(Path.join(dir, @report), markdown(job, data))
        {:ok, Map.drop(data, ["origins"]), @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_forecast_eval!(job, actor: %System{})

  # `workspace` is the project's own folder.
  # sobelow_skip ["Traversal.FileModule"]
  defp markdown(%{project: project, forecast_terms: terms} = job, data) do
    scoring = data["scoring"]
    signal = data["signal_contract"]
    base_m = scoring["baseline_metrics"]
    cand_m = scoring["candidate_metrics"]
    [ci_lo, ci_hi] = scoring["ci_95"]

    description =
      [project.workspace, Workspace.intake(job.id, "forecasting"), "description.md"]
      |> Path.join()
      |> File.read!()
      |> String.trim()

    """
    # #{project.title}

    Walk-forward forecasting report, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d")}.

    ## Work

    #{description}

    ## Agreement

    What success means, as agreed by #{terms.agreed_by} on #{Calendar.strftime(terms.agreed_at, "%Y-%m-%d")}:

    > #{terms.statement}

    - Baseline model: `#{terms.baseline_model}` (`#{data["licenses"]["baseline"]["license"]}`).
    - Candidate model: `#{terms.candidate_model}` (`#{signal["license"]}`, weights `#{signal["weights_sha256"]}`).
    - Causal split: training history strictly `<= #{signal["cutoff_ts"]}`, held-out tail strictly after (`split_sha256`: `#{signal["split_sha256"]}`).
    - Walk-forward protocol: #{scoring["n_origins"]} rolling origins, horizon #{signal["horizon"]} (#{signal["freq"]}), season length #{signal["season_length"]}, step size #{terms.step_size}.
    - Improvement bar: candidate beats baseline by at least #{Measurement.percent(terms.improvement_bar)} relative CRPS reduction, beyond chance (`p < #{terms.level}`).

    ## Results

    | Arm | CRPS (lower is better) | WQL | MASE | 80% Coverage |
    | --- | ---: | ---: | ---: | ---: |
    | Baseline (`#{terms.baseline_model}`) | #{fmt(base_m["crps"])} | #{fmt(base_m["wql"])} | #{fmt(base_m["mase"])} | #{Measurement.percent(base_m["coverage_80"])} |
    | Candidate (`#{terms.candidate_model}`) | #{fmt(cand_m["crps"])} | #{fmt(cand_m["wql"])} | #{fmt(cand_m["mase"])} | #{Measurement.percent(cand_m["coverage_80"])} |

    - CRPS delta (candidate - baseline): #{signed_float(scoring["delta"])} (#{Measurement.percent(scoring["relative_improvement"])} relative reduction).
    - Moving-block bootstrap 95% CI: [#{fmt(ci_lo)}, #{fmt(ci_hi)}].

    ## Significance

    Diebold-Mariano test with Harvey-Leybourne-Newbold adjustment and Newey-West Bartlett HAC variance (lag #{scoring["hac_lag"]} for overlapping horizon #{signal["horizon"]}): `DM = #{fmt(scoring["dm_stat"])}`, #{Measurement.p(scoring)} (#{Measurement.verdict(scoring)}).

    ## Verdict

    **#{FinalTest.verdict_words(data["verdict"])}.** Improvement bar (#{Measurement.percent(terms.improvement_bar)}): #{if data["improvement_bar_met"], do: "met", else: "not met"}.

    ## Signal Contract

    - Schema: `#{signal["schema"]}`
    - Causality: `#{signal["as_of_semantics"]}`
    - Quantiles: #{Enum.map_join(signal["quantiles"], ", ", &to_string/1)}

    This is a Techtree-run walk-forward evaluation, not an independent audit.
    """
  end

  defp fmt(num) when is_number(num), do: :erlang.float_to_binary(num / 1, decimals: 4)
  defp signed_float(num) when is_number(num) and num > 0, do: "+" <> fmt(num)
  defp signed_float(num) when is_number(num), do: fmt(num)
end

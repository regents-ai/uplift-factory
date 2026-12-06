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

  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def inputs(%{forecast_terms: terms} = job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})
    dataset = Workspace.intake(job.id, "forecasting")
    cand_preds_rel = Path.join(dataset, "candidate-predictions.jsonl")

    base = %{
      "dataset" => dataset,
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

    base =
      if File.regular?(Path.join(project.workspace, cand_preds_rel)),
        do: Map.put(base, "candidate_predictions", cand_preds_rel),
        else: base

    case Map.get(terms, :weights_sha256) do
      sha when is_binary(sha) and sha != "" -> Map.put(base, "weights_sha256", sha)
      _ -> base
    end
  end

  @impl true
  def args(inputs, workspace, _dir) do
    pred_args =
      case inputs["candidate_predictions"] do
        path when is_binary(path) and path != "" ->
          ["--candidate-predictions", Path.join(workspace, path)]

        _ ->
          []
      end

    sha_args =
      case inputs["weights_sha256"] do
        sha when is_binary(sha) and sha != "" -> ["--weights-sha256", sha]
        _ -> []
      end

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
    ] ++ pred_args ++ sha_args
  end

  @impl true
  def reads(%{"dataset" => dataset, "candidate_predictions" => preds})
      when is_binary(preds) and preds != "",
      do: [dataset, preds]

  def reads(%{"dataset" => dataset}), do: [dataset]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        data = Jason.decode!(json)
        maybe_copy_candidate_predictions(dir, job, data)
        File.write!(Path.join(dir, @report), markdown(job, data))
        {:ok, Map.drop(data, ["origins"]), @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  # `evaluate.py` writes `split/candidate-predictions.jsonl` directly into `--split-dir`;
  # only copy from fallback locations if a legacy/custom caller omitted copying it.
  # sobelow_skip ["Traversal.FileModule"]
  defp maybe_copy_candidate_predictions(dir, job, data) do
    dest = Path.join(dir, "split/candidate-predictions.jsonl")
    recorded_sha = get_in(data, ["split", "files", "candidate-predictions.jsonl"])

    if is_binary(recorded_sha) and not File.regular?(dest) do
      %{project: project} = Ash.load!(job, :project, actor: %System{})

      intake_preds =
        Path.join([
          project.workspace,
          Workspace.intake(job.id, "forecasting"),
          "candidate-predictions.jsonl"
        ])

      local_preds = Path.join(dir, "candidate-predictions.jsonl")

      src =
        cond do
          File.regular?(local_preds) -> local_preds
          File.regular?(intake_preds) -> intake_preds
          true -> nil
        end

      if src do
        File.mkdir_p!(Path.dirname(dest))
        File.cp!(src, dest)
      end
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

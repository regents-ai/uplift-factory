defmodule UpliftFactory.Factory.Measurement do
  @moduledoc """
  What every measuring step shares (`runners/measure/measure.py`): the tool's
  common arguments, how its report is summed up on the step, and how its
  numbers read.

  Each task is asked `repeats` times in each arm; an arm's score on a set is
  the share of its attempts that solved their task. Two arms on the same set
  are compared with the Cochran-Mantel-Haenszel test, each task its own
  stratum: a difference with a p value of 0.05 or more is within what the
  repeats alone produce.
  """

  @doc "The measuring tool's arguments every measurement shares: repeats, model, address and report."
  @spec args(map(), String.t()) :: [String.t()]
  def args(inputs, report) do
    [
      "--repeats",
      Integer.to_string(inputs["repeats"]),
      "--model",
      inputs["model"],
      "--ollama",
      inputs["ollama"],
      "--report",
      report
    ]
  end

  @doc """
  A measurement's summary: the model, its weights, the settings, the number of
  tasks in each set, each arm's solved attempts on each set, the test and the
  comparisons between arms, and how many attempts at each task each arm solved.
  """
  @spec summary(map()) :: map()
  def summary(report) do
    arms = Map.keys(report["arms"])

    report
    |> Map.take(~w(model weights settings tasks arms test comparisons))
    |> Map.put(
      "results",
      Enum.map(report["results"], fn result ->
        Map.merge(
          Map.take(result, ~w(task_set task)),
          Map.new(arms, &{&1, result[&1]["solved"]})
        )
      end)
    )
  end

  @doc "The comparison of `arm` against `reference` on `set`."
  @spec comparison(map(), String.t(), String.t(), String.t()) :: map()
  def comparison(summary, set, reference, arm),
    do:
      Enum.find(
        summary["comparisons"],
        &(&1["task_set"] == set and &1["arms"] == [reference, arm])
      )

  @doc ~S|An arm's solved attempts on a set: "12 of 30 attempts (40.0%)".|
  @spec solved(map(), String.t(), String.t()) :: String.t()
  def solved(summary, arm, set) do
    %{"solved" => solved, "attempts" => attempts, "score" => score} = summary["arms"][arm][set]
    "#{solved} of #{attempts} attempts (#{percent(score)})"
  end

  @doc ~S|A comparison in a few words: "+9 attempts, more than chance (p = 0.008)".|
  @spec difference(map()) :: String.t()
  def difference(comparison),
    do: "#{change(comparison)}, #{verdict(comparison)} (#{p(comparison)})"

  @doc ~S|A comparison's change in solved attempts: "+9 attempts", "0 attempts", "-1 attempt".|
  @spec change(map()) :: String.t()
  def change(%{"difference" => difference}) when difference > 0, do: "+" <> attempts(difference)
  def change(%{"difference" => difference}), do: attempts(difference)

  @doc ~S|A number of attempts: "1 attempt", "-3 attempts".|
  @spec attempts(integer()) :: String.t()
  def attempts(count) when abs(count) == 1, do: "#{count} attempt"
  def attempts(count), do: "#{count} attempts"

  @doc "Whether a comparison is within chance, in two or three words."
  @spec verdict(map()) :: String.t()
  def verdict(%{"within_chance" => true}), do: "within chance"
  def verdict(%{"within_chance" => false}), do: "more than chance"

  @doc ~S|A comparison's p value: "p = 0.412", or "p < 0.001".|
  @spec p(map()) :: String.t()
  def p(%{"p_value" => p}) when p < 0.001, do: "p < 0.001"
  def p(%{"p_value" => p}), do: "p = " <> :erlang.float_to_binary(p / 1, decimals: 3)

  @doc ~S|A share as a percentage: "40.0%".|
  @spec percent(number()) :: String.t()
  def percent(share), do: :erlang.float_to_binary(share * 100.0, decimals: 1) <> "%"
end

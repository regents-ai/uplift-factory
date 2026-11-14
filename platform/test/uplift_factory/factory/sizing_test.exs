defmodule UpliftFactory.Factory.SizingTest do
  # Invariant: the sizing recorded at agreement is exact for the final test's
  # own chance test. Below the smallest difference no way of falling across the
  # cases counts as improved; from it on, some way does; from the sure
  # difference on, every way does. Checked against every way the final test's
  # attempts can fall, for small numbers of cases and repeats.
  use ExUnit.Case, async: true

  alias UpliftFactory.Factory.{Measurement, Sizing}

  @shapes [{1, 1}, {1, 3}, {2, 2}, {3, 3}, {4, 3}, {5, 2}, {6, 1}, {8, 1}, {3, 5}, {4, 4}]

  test "the smallest and the sure difference match every way the attempts can fall" do
    level = Measurement.level()

    for {cases, repeats} <- @shapes do
      attempts = cases * repeats
      p_values = p_values(cases, repeats)
      counts? = fn difference, pick -> pick.(p_values[difference]) < level end

      smallest = Enum.find(1..attempts, &counts?.(&1, fn ps -> Enum.min(ps) end))
      failing = Enum.reject(1..attempts, &counts?.(&1, fn ps -> Enum.max(ps) end))

      sure =
        case List.last(failing, 0) do
          ^attempts -> nil
          last -> last + 1
        end

      assert Sizing.sizing(cases, repeats, level) == %{smallest_difference: smallest, sure_difference: sure},
             "#{cases} cases asked #{repeats} times"

      if smallest, do: assert(Enum.all?(smallest..attempts, &counts?.(&1, fn ps -> Enum.min(ps) end)))
    end
  end

  test "a final test too small to count a quarter of its attempts is warned of; the clear number of cases is not" do
    level = Measurement.level()
    assert Sizing.small?(Sizing.sizing(4, 3, level), 4, 3)

    for repeats <- [1, 2, 3, 5] do
      clear = Sizing.clear_cases(repeats, level)
      refute Sizing.small?(Sizing.sizing(clear, repeats, level), clear, repeats)
      assert Sizing.small?(Sizing.sizing(clear - 1, repeats, level), clear - 1, repeats)
    end
  end

  # Every chance-test p value a positive difference can have, by difference:
  # each case is the original's and the selected Skill's solved attempts, and
  # the order of the cases does not matter.
  defp p_values(cases, repeats) do
    outcomes = for original <- 0..repeats, selected <- 0..repeats, do: {original, selected}

    outcomes
    |> multisets(cases)
    |> Enum.map(fn arrangement ->
      difference = Enum.sum(Enum.map(arrangement, fn {original, selected} -> selected - original end))
      indexed = Enum.with_index(arrangement)
      original = Map.new(indexed, fn {{solved, _}, i} -> {i, {solved, repeats}} end)
      selected = Map.new(indexed, fn {{_, solved}, i} -> {i, {solved, repeats}} end)
      {difference, Measurement.p_value(original, selected)}
    end)
    |> Enum.filter(fn {difference, _p} -> difference > 0 end)
    |> Enum.group_by(&elem(&1, 0), &elem(&1, 1))
  end

  defp multisets(_outcomes, 0), do: [[]]
  defp multisets([], _count), do: []

  defp multisets([outcome | rest] = outcomes, count),
    do: Enum.map(multisets(outcomes, count - 1), &[outcome | &1]) ++ multisets(rest, count)
end

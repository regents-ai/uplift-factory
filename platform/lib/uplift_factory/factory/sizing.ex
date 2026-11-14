defmodule UpliftFactory.Factory.Sizing do
  @moduledoc """
  How large a difference a Skill job's final test can tell from chance, from
  its number of final cases and repeats alone, worked out exactly, before
  anything runs, with the final test's own chance test
  (`UpliftFactory.Factory.Measurement.p_value/2`) at the agreed level.

  The final test asks each final case `repeats` times with the original Skill
  and as many with the selected one, and counts the difference in solved
  attempts. How sure the chance test is of a difference depends on how it falls
  across the cases. It is surest when the difference falls on as few cases as
  it can: cases the original never solved and the selected Skill always did,
  then one case with the rest. It is least sure when the difference is spread
  so that each case is solved about `repeats` times by the two Skills
  together. For each difference from 1 to every attempt, both arrangements are
  built and put through the chance test:

  - `smallest_difference`: the smallest difference that can count as improved,
    when it falls on as few cases as it can. No smaller difference counts,
    however it falls.
  - `sure_difference`: the smallest difference from which every difference
    counts as improved, however it falls.

  Either is nil when no difference these cases can show counts. A test is
  `small?/3` when its sure difference is more than a quarter of the selected
  Skill's attempts, or there is none: a real improvement smaller than that may
  well read as inconclusive. Small jobs are not refused, only warned of.
  """

  alias UpliftFactory.Factory.Measurement

  # The largest sure difference, as a share of a Skill's final attempts, that
  # is not warned of.
  @clear_share 0.25

  @type t :: %{smallest_difference: pos_integer() | nil, sure_difference: pos_integer() | nil}

  @doc "The sizing of a final test of `cases` final cases, each asked `repeats` times with each Skill."
  @spec sizing(non_neg_integer(), pos_integer(), float()) :: t()
  def sizing(cases, repeats, level) do
    attempts = cases * repeats
    differences = 1..attempts//1
    counts? = &counts?(&1, repeats, level)

    %{
      smallest_difference: Enum.find(differences, &counts?.(least_spread(&1, repeats))),
      sure_difference:
        differences
        |> Enum.reject(&counts?.(most_spread(&1, cases, repeats)))
        |> List.last(0)
        |> sure(attempts)
    }
  end

  @doc """
  Whether a final test of `cases` final cases asked `repeats` times is too
  small to tell a modest improvement from chance (see the module's doc).
  """
  @spec small?(t(), non_neg_integer(), pos_integer()) :: boolean()
  def small?(%{sure_difference: nil}, _cases, _repeats), do: true
  def small?(%{sure_difference: sure}, cases, repeats), do: sure > @clear_share * cases * repeats

  @doc "The fewest final cases, each asked `repeats` times, whose final test is not `small?/3` at `level`."
  @spec clear_cases(pos_integer(), float()) :: pos_integer()
  def clear_cases(repeats, level) do
    1
    |> Stream.iterate(&(&1 + 1))
    |> Enum.find(&(not small?(sizing(&1, repeats, level), &1, repeats)))
  end

  @doc """
  The sizing in plain words: "With 4 final cases asked 3 times (12 attempts
  with each Skill), only a difference of 5 or more solved attempts can count
  as improved, and only when it falls on few cases; 7 or more counts however
  it falls."
  """
  @spec words(t(), non_neg_integer(), pos_integer()) :: String.t()
  def words(sizing, cases, repeats),
    do:
      "With #{cases(cases)} asked #{times(repeats)} (#{cases * repeats} attempts with each Skill), " <>
        limit(sizing)

  @doc ~S"""
  What a clearer final test needs at `repeats` and `level`, in plain words:
  "16 final cases asked 3 times would let any difference of a quarter of the
  attempts or more count as improved, however it falls."
  """
  @spec clearer(pos_integer(), float()) :: String.t()
  def clearer(repeats, level),
    do:
      "#{cases(clear_cases(repeats, level))} asked #{times(repeats)} would let any difference of a quarter " <>
        "of the attempts or more count as improved, however it falls."

  defp limit(%{smallest_difference: nil}),
    do:
      "no difference can count as improved: even a Skill that solved every attempt the original missed would read as inconclusive."

  defp limit(%{smallest_difference: smallest, sure_difference: smallest}),
    do:
      "only a difference of #{smallest} or more solved attempts can count as improved, however it falls across the cases."

  defp limit(%{smallest_difference: smallest, sure_difference: nil}),
    do:
      "only a difference of #{smallest} or more solved attempts can count as improved, and only when it falls on few cases; " <>
        "no difference counts however it falls."

  defp limit(%{smallest_difference: smallest, sure_difference: sure}),
    do:
      "only a difference of #{smallest} or more solved attempts can count as improved, and only when it falls on few cases; " <>
        "#{sure} or more counts however it falls."

  defp cases(1), do: "1 final case"
  defp cases(count), do: "#{count} final cases"

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  # The difference after the last that fails however it falls, or none when
  # even every attempt fails.
  defp sure(attempts, attempts), do: nil
  defp sure(last_failing, _attempts), do: last_failing + 1

  # An arrangement is a list of cases, each the original's and the selected
  # Skill's solved attempts.
  defp counts?(arrangement, repeats, level) do
    cases = Enum.with_index(arrangement)
    original = Map.new(cases, fn {{solved, _selected}, i} -> {i, {solved, repeats}} end)
    selected = Map.new(cases, fn {{_original, solved}, i} -> {i, {solved, repeats}} end)
    Measurement.p_value(original, selected) < level
  end

  # `difference` on as few cases as it can: cases the original never solved
  # and the selected Skill always did, then one case with the rest.
  defp least_spread(difference, repeats) do
    full = List.duplicate({0, repeats}, div(difference, repeats))
    if rem(difference, repeats) == 0, do: full, else: [{0, rem(difference, repeats)} | full]
  end

  # `difference` spread over all `cases` so that each is solved `repeats`
  # times by the two Skills together, or one of them once fewer when the
  # difference's parity does not allow every case that: the original's solved
  # attempts are handed out from the first case on.
  defp most_spread(difference, cases, repeats) do
    odd = rem(cases * repeats - difference, 2)
    totals = [repeats - odd | List.duplicate(repeats, cases - 1)]

    {arrangement, 0} =
      Enum.map_reduce(totals, div(cases * repeats - odd - difference, 2), fn total, left ->
        original = min(left, total)
        {{original, total - original}, left - original}
      end)

    arrangement
  end
end

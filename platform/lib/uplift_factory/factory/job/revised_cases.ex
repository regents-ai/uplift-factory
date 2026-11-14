defmodule UpliftFactory.Factory.Job.RevisedCases do
  @moduledoc """
  A revision of a Skill job's cases (`:revise_cases`) names at least one of
  the cases the job has now, fixes each one it fixes with a new answer, a
  wrong answer or both, all text, does not both fix and drop a case, says why
  when it drops any, and leaves every set at least one case.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Factory.Job.ReviseCases

  @impl true
  def validate(%{data: job} = changeset, _opts, _context) do
    fixes = Ash.Changeset.get_argument(changeset, :fixes)
    dropped = changeset |> Ash.Changeset.get_argument(:dropped) |> Enum.uniq()
    reason = Ash.Changeset.get_argument(changeset, :reason)
    cases = ReviseCases.current(job)
    named = Map.keys(fixes) ++ dropped

    cond do
      named == [] ->
        {:error, field: :fixes, message: "Name at least one case to fix or drop"}

      (unknown = named -- Map.keys(cases)) != [] ->
        {:error, field: :fixes, message: "The job has no case named #{Enum.join(unknown, ", ")}"}

      (both = Enum.filter(dropped, &Map.has_key?(fixes, &1))) != [] ->
        {:error,
         field: :dropped, message: "Fix or drop a case, not both: #{Enum.join(both, ", ")}"}

      not Enum.all?(fixes, fn {_id, fix} -> fix?(fix) end) ->
        {:error,
         field: :fixes, message: "A fix gives a case's answer, its wrong answer or both, as text"}

      dropped != [] and reason in [nil, ""] ->
        {:error, field: :reason, message: "Say why the cases are dropped"}

      (emptied = emptied(cases, dropped)) != [] ->
        {:error,
         field: :dropped, message: "Dropping these leaves no #{Enum.join(emptied, " or ")} cases"}

      true ->
        :ok
    end
  end

  defp fix?(fix) when is_map(fix) and map_size(fix) > 0,
    do: Enum.all?(fix, fn {key, value} -> key in ["answer", "wrong"] and is_binary(value) end)

  defp fix?(_fix), do: false

  # The sets every one of whose cases would be dropped.
  defp emptied(cases, dropped) do
    left = cases |> Map.drop(dropped) |> Map.values() |> Enum.map(&elem(&1, 0))
    for set <- [:working, :selection, :final], set not in left, do: Atom.to_string(set)
  end
end

defmodule UpliftFactory.Factory.Job.CaseFiles do
  @moduledoc """
  The cases a Skill job agrees on are one folder of case files: `<id>.json`, a
  JSON object with a `prompt` and its known-good `answer`, and a plausible
  `wrong` answer where one is known, all text, and nothing else. No two cases
  share a prompt, so a final case's text is in no other set; and there are
  enough of them for the agreed shares to give every set at least one
  (`UpliftFactory.Factory.SkillTerms.sizes/3`).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Factory.SkillTerms

  @refusal "Give a folder of case files: each <id>.json holds a prompt, its answer and, where known, a wrong answer, all text"

  @impl true
  def validate(changeset, _opts, _context) do
    cases = changeset |> Ash.Changeset.get_argument(:cases) |> files() |> Enum.map(&read/1)
    selection = Ash.Changeset.get_argument(changeset, :selection)
    final = Ash.Changeset.get_argument(changeset, :final)

    cond do
      selection + final >= 1 ->
        {:error, field: :final, message: "The selection and final shares leave no working cases"}

      cases == [] or not Enum.all?(cases) ->
        {:error, field: :cases, message: @refusal}

      shared = shared(cases) ->
        {:error,
         field: :cases, message: "Two cases share a prompt: #{Enum.join(shared, " and ")}"}

      cases
      |> length()
      |> SkillTerms.sizes(selection, final)
      |> Map.values()
      |> Enum.any?(&(&1 < 1)) ->
        {:error,
         field: :final,
         message:
           "#{length(cases)} cases are too few to give the working, selection and final sets a case each at these shares"}

      true ->
        :ok
    end
  end

  @doc "The case files in `folder`, in order."
  @spec files(Path.t()) :: [Path.t()]
  def files(folder), do: folder |> Path.join("*.json") |> Path.wildcard() |> Enum.sort()

  @doc "A case file's id."
  @spec id(Path.t()) :: String.t()
  def id(file), do: Path.basename(file, ".json")

  @doc "The case in `file`, with its `id`, or nil when it is not a case file."
  # The folder is on this machine, named by an operator, or the job's own intake.
  # sobelow_skip ["Traversal.FileModule"]
  @spec read(Path.t()) :: map() | nil
  def read(file) do
    with {:ok, json} <- File.read(file),
         {:ok, %{"prompt" => _prompt, "answer" => _answer} = case_file} <- Jason.decode(json),
         true <- valid?(case_file) do
      Map.put(case_file, "id", id(file))
    else
      _not_a_case -> nil
    end
  end

  @doc "Whether `case_file` holds a prompt, answer, optional wrong answer, and optional contrast kind (`intervene` or `back_off`), all text."
  @spec valid?(map()) :: boolean()
  def valid?(case_file) do
    keys_ok? = case_file |> Map.keys() |> Enum.all?(&(&1 in ~w(prompt answer wrong kind)))
    values_ok? = case_file |> Map.values() |> Enum.all?(&is_binary/1)
    kind = Map.get(case_file, "kind")
    kind_ok? = is_nil(kind) or kind in ~w(intervene back_off)
    keys_ok? and values_ok? and kind_ok?
  end

  defp shared(cases) do
    cases
    |> Enum.group_by(& &1["prompt"], & &1["id"])
    |> Map.values()
    |> Enum.find(&match?([_one, _other | _rest], &1))
  end
end

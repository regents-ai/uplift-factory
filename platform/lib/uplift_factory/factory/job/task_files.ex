defmodule UpliftFactory.Factory.Job.TaskFiles do
  @moduledoc """
  The tasks agreed for a job are a folder of task files: at least one, each
  `<id>.json` holding a JSON object with a `prompt` and its `answer`, both text,
  and nothing else.
  """

  use Ash.Resource.Validation

  @refusal "Give a folder of task files: each <id>.json holds a prompt and its answer, both text"

  @impl true
  def validate(changeset, _opts, _context) do
    files = changeset |> Ash.Changeset.get_argument(:tasks) |> files()

    if files != [] and Enum.all?(files, &task?/1),
      do: :ok,
      else: {:error, field: :tasks, message: @refusal}
  end

  @doc "The task files in `folder`."
  @spec files(Path.t()) :: [Path.t()]
  def files(folder), do: folder |> Path.join("*.json") |> Path.wildcard() |> Enum.sort()

  # The folder is on this machine, named by an operator, the only caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp task?(file) do
    with {:ok, json} <- File.read(file),
         {:ok, %{"prompt" => prompt, "answer" => answer} = task} when map_size(task) == 2 <-
           Jason.decode(json) do
      is_binary(prompt) and is_binary(answer)
    else
      _not_a_task -> false
    end
  end
end

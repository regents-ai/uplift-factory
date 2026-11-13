defmodule UpliftFactory.Factory.Job.TaskFiles do
  @moduledoc """
  The tasks agreed for a job are two folders of task files, the learning tasks
  and the unseen tasks. Each holds at least one task file: `<id>.json`, a JSON
  object with a `prompt` and its `answer`, both text, and nothing else. No
  prompt is in both, so the final test asks only what the improvement never saw.
  """

  use Ash.Resource.Validation

  @sets [:learning_tasks, :unseen_tasks]
  @refusal "Give a folder of task files: each <id>.json holds a prompt and its answer, both text"
  @shared "The unseen tasks must not repeat a learning task's prompt"

  @impl true
  def validate(changeset, _opts, _context) do
    tasks = Map.new(@sets, &{&1, changeset |> Ash.Changeset.get_argument(&1) |> tasks()})

    case Enum.find(@sets, &(tasks[&1] == :error)) do
      nil -> apart(tasks)
      set -> {:error, field: set, message: @refusal}
    end
  end

  @doc "The task files in `folder`."
  @spec files(Path.t()) :: [Path.t()]
  def files(folder), do: folder |> Path.join("*.json") |> Path.wildcard() |> Enum.sort()

  defp apart(%{learning_tasks: learning, unseen_tasks: unseen}) do
    if MapSet.disjoint?(prompts(learning), prompts(unseen)),
      do: :ok,
      else: {:error, field: :unseen_tasks, message: @shared}
  end

  defp prompts(tasks), do: MapSet.new(tasks, & &1["prompt"])

  defp tasks(folder) do
    tasks = folder |> files() |> Enum.map(&task/1)
    if tasks != [] and Enum.all?(tasks), do: tasks, else: :error
  end

  # The folder is on this machine, named by an operator, the only caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp task(file) do
    with {:ok, json} <- File.read(file),
         {:ok, %{"prompt" => prompt, "answer" => answer} = task} when map_size(task) == 2 <-
           Jason.decode(json),
         true <- is_binary(prompt) and is_binary(answer) do
      task
    else
      _not_a_task -> nil
    end
  end
end

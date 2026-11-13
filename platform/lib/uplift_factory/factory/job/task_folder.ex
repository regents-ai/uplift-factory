defmodule UpliftFactory.Factory.Job.TaskFolder do
  @moduledoc """
  An environment job takes supplied tasks only from a folder that holds at
  least one task folder. Whether each is a sound task in Harbor's format is the
  task check's to say (`UpliftFactory.Factory.TaskCheck`).
  """

  use Ash.Resource.Validation

  # The folder is on this machine, named by an operator, the only caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def validate(changeset, _opts, _context) do
    folder = Ash.Changeset.get_argument(changeset, :tasks)

    if File.dir?(folder) and folder |> File.ls!() |> Enum.any?(&File.dir?(Path.join(folder, &1))),
      do: :ok,
      else: {:error, field: :tasks, message: "Give a folder that holds one folder per task"}
  end
end

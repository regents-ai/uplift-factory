defmodule UpliftFactory.Factory.Job.Material do
  @moduledoc """
  A job opens only on a project of its line's kind (`kind`), and only on a
  folder shaped as that line takes it in:

  - `:skill`: a folder that holds SKILL.md;
  - `:eval`: a folder that holds `description.md` and a `cases/` folder. Whether
    the cases are usable is the intake step's to say
    (`UpliftFactory.Factory.CaseCheck`).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Project

  @impl true
  def validate(changeset, opts, _context) do
    kind = Keyword.fetch!(opts, :kind)
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    material = Ash.Changeset.get_argument(changeset, :material)

    case Ash.get(Project, project_id, actor: %System{}) do
      {:ok, %Project{kind: ^kind}} ->
        folder(kind, material)

      {:ok, %Project{kind: other}} ->
        {:error,
         field: :project_id, message: "This is #{line(other)} project, not #{line(kind)} project"}

      {:error, _not_found} ->
        {:error, field: :project_id, message: "No project has this id"}
    end
  end

  defp line(:eval), do: "an eval"
  defp line(:environment), do: "an environment"
  defp line(kind), do: "a #{kind}"

  # The folder is on this machine, named by an operator, the only caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:skill, material) do
    if File.regular?(Path.join(material, "SKILL.md")),
      do: :ok,
      else: {:error, field: :material, message: "Give a Skill folder that holds SKILL.md"}
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:eval, material) do
    if File.regular?(Path.join(material, "description.md")) and
         File.dir?(Path.join(material, "cases")),
       do: :ok,
       else:
         {:error,
          field: :material, message: "Give an eval folder that holds description.md and cases/"}
  end
end

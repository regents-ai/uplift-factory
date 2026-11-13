defmodule UpliftFactory.Factory.Job.SkillIntake do
  @moduledoc """
  A job opens only on a Skill project, the one line that runs so far, and only on
  a folder that holds SKILL.md.
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Project

  @impl true
  def validate(changeset, _opts, _context) do
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    material = Ash.Changeset.get_argument(changeset, :material)

    case Ash.get(Project, project_id, actor: %System{}) do
      {:ok, %Project{kind: :skill}} ->
        skill_folder(material)

      {:ok, %Project{}} ->
        {:error, field: :project_id, message: "Only Skill projects open jobs so far"}

      {:error, _not_found} ->
        {:error, field: :project_id, message: "No project has this id"}
    end
  end

  defp skill_folder(material) do
    if File.regular?(Path.join(material, "SKILL.md")),
      do: :ok,
      else: {:error, field: :material, message: "Give a Skill folder that holds SKILL.md"}
  end
end

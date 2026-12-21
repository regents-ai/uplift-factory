defmodule UpliftFactory.Factory.Job.Material do
  @moduledoc """
  A job opens only on a project of its line's kind (`kind`), and only on a
  folder shaped as that line takes it in:

  - `:skill`: a folder that holds SKILL.md;
  - `:eval` and `:model`: a folder that holds `description.md` and a `cases/`
    folder. Whether the cases are usable is the intake step's to say
    (`UpliftFactory.Factory.CaseCheck`, or for a model
    `UpliftFactory.Factory.ModelIntake`);
  - `:environment`: a Skill folder or a repository folder, with no file whose
    name says it keeps a secret (`.env` and its variants, `.envrc`, `.netrc`,
    private keys and certificates), so nothing that holds a key is copied in.
    Whether the material is usable is the intake step's to say
    (`UpliftFactory.Factory.SourceCheck`).
  """

  use Ash.Resource.Validation

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.Project

  @impl true
  def validate(changeset, opts, _context) do
    kind = Keyword.fetch!(opts, :kind)
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    material = Ash.Changeset.get_argument(changeset, :material)

    expected_project_kind =
      cond do
        kind in [:agent_bench, :trace_autofa] -> :eval
        kind == :codebase_rl -> :model
        true -> kind
      end

    case Ash.get(Project, project_id, actor: %System{}) do
      {:ok, %Project{kind: ^expected_project_kind}} ->
        folder(kind, material)

      {:ok, %Project{kind: other}} ->
        {:error,
         field: :project_id,
         message: "This is #{line(other)} project, not #{line(expected_project_kind)} project"}

      {:error, _not_found} ->
        {:error, field: :project_id, message: "No project has this id"}
    end
  end

  # Files whose names say they keep a secret; `.env.example` and its like are
  # templates without values.
  @secrets ~r{(^|/)(\.env(\.(?!example$|sample$|template$)[^/]+)?|\.envrc|\.netrc|id_(rsa|dsa|ecdsa|ed25519)|[^/]+\.(pem|key|p12|pfx))$}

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
  defp folder(kind, material) when kind in [:eval, :model] do
    if File.regular?(Path.join(material, "description.md")) and
         File.dir?(Path.join(material, "cases")),
       do: :ok,
       else:
         {:error,
          field: :material, message: "Give an eval folder that holds description.md and cases/"}
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:agent_bench, material) do
    with true <- File.dir?(material),
         [] <- secrets(material) do
      :ok
    else
      false ->
        {:error, field: :material, message: "Give a personal agent setup folder"}

      secrets ->
        {:error,
         field: :material,
         message: "Remove the files that keep secrets first: #{Enum.join(secrets, ", ")}"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:trace_autofa, material) do
    with true <- File.dir?(material),
         [] <- secrets(material) do
      :ok
    else
      false ->
        {:error, field: :material, message: "Give an evaluation trace folder"}

      secrets ->
        {:error,
         field: :material,
         message: "Remove the files that keep secrets first: #{Enum.join(secrets, ", ")}"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:codebase_rl, material) do
    has_request? =
      File.regular?(Path.join(material, "codebase-rl/request.json")) or
        File.regular?(Path.join(material, "request.json"))

    with true <- File.dir?(material) and has_request?,
         [] <- secrets(material) do
      :ok
    else
      false ->
        {:error,
         field: :material,
         message: "Give a Codebase RL intake folder containing codebase-rl/request.json"}

      secrets ->
        {:error,
         field: :material,
         message: "Remove the files that keep secrets first: #{Enum.join(secrets, ", ")}"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:environment, material) do
    with true <- File.dir?(material),
         [] <- secrets(material) do
      :ok
    else
      false ->
        {:error, field: :material, message: "Give a Skill folder or a repository folder"}

      secrets ->
        {:error,
         field: :material,
         message: "Remove the files that keep secrets first: #{Enum.join(secrets, ", ")}"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:forecasting, material) do
    if File.regular?(Path.join(material, "description.md")) and
         File.regular?(Path.join(material, "series.csv")),
       do: :ok,
       else:
         {:error,
          field: :material,
          message: "Give a forecasting folder that holds description.md and series.csv"}
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp folder(:model_climb, material) do
    with true <-
           File.regular?(Path.join(material, "description.md")) and
             File.regular?(Path.join(material, "study.json")),
         [] <- secrets(material) do
      :ok
    else
      false ->
        {:error,
         field: :material,
         message: "Give a Model-Climb study folder that holds description.md and study.json"}

      secrets ->
        {:error,
         field: :material,
         message: "Remove the files that keep secrets first: #{Enum.join(secrets, ", ")}"}
    end
  end

  defp secrets(material) do
    material
    |> Path.join("**")
    |> Path.wildcard(match_dot: true)
    |> Enum.map(&Path.relative_to(&1, material))
    |> Enum.filter(&Regex.match?(@secrets, &1))
  end
end

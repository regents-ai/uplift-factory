defmodule UpliftFactory.Factory.Workspace do
  @moduledoc """
  Where a project's files live: one folder per project under the workspaces
  folder (`UPLIFT_FACTORY_WORKSPACES`, by default `~/uplift-factory-workspaces`),
  outside any git checkout. The customer's material and everything each run
  writes stay there; the database keeps only records of them.

  Inside a workspace, each job keeps the material it took in under
  `jobs/<job>/intake/` (a Skill job's Skill in `skill/` and, once agreed, its
  cases in `working-cases/`, `selection-cases/` and `final-cases/`, and any it
  dropped since in `dropped-cases/`; an
  eval job's material in `eval/`; an environment job's Skill or repository in
  `source/` and each supply of its tasks in `tasks-<n>/`; a model job's cases in
  `eval/` and, once agreed, its training cases in `training/` and its held-out
  cases in `held-out/`) and each step's files under `jobs/<job>/steps/<step>/`.

  A workspace's path is kept with every link in it followed, as the tools report
  the paths they read, so their paths can be made relative to the workspace.
  """

  @doc "The folder every project's workspace is in, with every link in its path followed."
  @spec root() :: Path.t()
  def root, do: :uplift_factory |> Application.fetch_env!(:factory_workspaces) |> real_path()

  @doc "The workspace of the project named `name`."
  @spec for_project(String.t()) :: Path.t()
  def for_project(name), do: Path.join(root(), name)

  @doc """
  Where the job `job_id` keeps the `material` it took in (one of the folders
  above), relative to its workspace, as every path a step keeps is.
  """
  @spec intake(String.t(), String.t()) :: Path.t()
  def intake(job_id, material), do: Path.join(["jobs", job_id, "intake", material])

  @doc "`text` with every path inside `workspace` made relative to it."
  @spec relative(String.t(), Path.t()) :: String.t()
  def relative(text, workspace), do: String.replace(text, workspace <> "/", "")

  defp real_path(path) do
    path
    |> Path.expand()
    |> Path.split()
    |> Enum.reduce(fn part, resolved -> follow(Path.join(resolved, part)) end)
  end

  defp follow(path) do
    case File.read_link(path) do
      {:ok, target} -> target |> Path.expand(Path.dirname(path)) |> real_path()
      {:error, _not_a_link} -> path
    end
  end

  @doc "Every regular file under `dir`, without following links, relative to it, in order."
  @spec files(Path.t()) :: [Path.t()]
  def files(dir) do
    case File.lstat(dir) do
      {:ok, %{type: :directory}} -> dir |> entries("") |> Enum.sort()
      _ -> []
    end
  end

  defp entries(root, relative) do
    case File.ls(Path.join(root, relative)) do
      {:ok, names} -> Enum.flat_map(names, &entry(root, Path.join(relative, &1)))
      {:error, _} -> []
    end
  end

  defp entry(root, relative) do
    case File.lstat(Path.join(root, relative)) do
      {:ok, %{type: :regular}} -> [relative]
      {:ok, %{type: :directory}} -> entries(root, relative)
      _ -> []
    end
  end
end

defmodule UpliftFactory.Factory.Artifact.BuildPackage do
  @moduledoc """
  Builds a reported job's package for its customer
  (`UpliftFactory.Factory.Package`) and records it on the step that wrote the report:
  the archive's path, sha256 and size, and the project's customer as they are
  now. The package's files are worked out first, and refused with the reason
  when they cannot be a package. Its folder and archive are written before the
  transaction opens, into the job's `package/` folder, which must not be there
  yet, so a job has one package. A package that is not saved leaves nothing
  behind.
  """

  use Ash.Resource.Change

  require Ash.Query

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Attempt, Package}

  @impl true
  def change(changeset, _opts, _context) do
    job_id = Ash.Changeset.get_argument(changeset, :job_id)

    # The same latest attempts used in the measurements' reports, and only
    # on the steps whose customer packages need those input fingerprints.
    attempts =
      Ash.Query.filter(
        Attempt,
        latest and state == :finished and outcome in [:passed, :failed] and
          step.kind in [:baseline, :eval_baseline, :model_baseline, :model_final_test]
      )

    with {:ok, job} <-
           Factory.get_job(job_id,
             load: [:project, steps: [:artifacts, attempts: attempts]],
             actor: %System{}
           ),
         {:ok, files} <- Package.files(job) do
      final = Package.final_step(job)
      archive = Path.join(Package.folder(job.id), Package.name(job) <> ".tar.gz")

      changeset
      |> Ash.Changeset.force_change_attributes(%{
        step_id: final.id,
        kind: :package,
        path: archive,
        customer: job.project.customer
      })
      |> Ash.Changeset.before_transaction(
        &write(&1, job, files, DateTime.to_unix(final.finished_at))
      )
      |> Ash.Changeset.after_transaction(&remove_unsaved/2)
    else
      {:error, message} when is_binary(message) ->
        Ash.Changeset.add_error(changeset, field: :job_id, message: message)

      {:error, error} ->
        Ash.Changeset.add_error(changeset, error)
    end
  end

  # The package's paths are built from the project's checked name and the job's id.
  # sobelow_skip ["Traversal.FileModule"]
  defp write(changeset, job, files, mtime) do
    workspace = job.project.workspace
    folder = Path.join(workspace, Package.folder(job.id))

    case File.mkdir(folder) do
      :ok ->
        archive = Path.join(workspace, Ash.Changeset.get_attribute(changeset, :path))
        Package.write!(files, Path.join(folder, Package.name(job)), archive, mtime)
        data = File.read!(archive)

        changeset
        |> Ash.Changeset.put_context(:package_folder, folder)
        |> Ash.Changeset.force_change_attributes(%{
          sha256: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower),
          size_bytes: byte_size(data)
        })

      {:error, :eexist} ->
        Ash.Changeset.add_error(changeset,
          field: :job_id,
          message: "This job's package is already built"
        )
    end
  end

  defp remove_unsaved(%{context: %{package_folder: folder}}, {:error, _error} = result) do
    File.rm_rf!(folder)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end

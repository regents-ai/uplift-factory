defmodule Mix.Tasks.UpliftFactory.Package do
  @shortdoc "Builds a reported Skills job's package for its customer"

  @moduledoc """
  Builds the package of the reported Skills job `<job>` for its customer
  (`UpliftFactory.Factory.Package`): one folder and one `.tar.gz` of it, in the
  job's own `package/` folder of the project's workspace, recorded on the job
  with the archive's sha256 and size and who it is for. It prints where both
  are, the archive's sha256 and size, and how many files it holds.

  The package holds the report, the original and the selected Skill, the final
  cases, a manifest and what the customer needs to repeat the final test on
  their own computer (`rerun/README.md`). A job has one package. A package
  whose files come to more than 5 MB, or name a folder of this machine, is
  refused with the reason. It runs no model and nothing leaves the machine.

      mix uplift_factory.package <job>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [line: 2, or_stop: 1]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Package, Workspace}

  @usage "Usage: mix uplift_factory.package <job>"

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: []) do
      {[], [job_id], []} -> package(job_id)
      _otherwise -> Mix.raise(@usage)
    end
  end

  # Building a package needs only the database, not the site or its job queue.
  defp package(job_id) do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)

    Ecto.Migrator.with_repo(UpliftFactory.Repo, fn _repo ->
      actor = %System{}
      package = job_id |> Factory.build_package(actor: actor) |> or_stop()
      job = Factory.get_job!(job_id, load: :project, actor: actor)
      archive = Path.join(job.project.workspace, package.path)
      folder = Path.join([job.project.workspace, Package.folder(job.id), Package.name(job)])

      [
        line("Package", archive),
        line("Folder", folder),
        line("Sha256", package.sha256),
        line("Size", "#{package.size_bytes} bytes"),
        line("Files", Integer.to_string(length(Workspace.files(folder))))
      ]
      |> Enum.join("\n")
      |> Mix.shell().info()
    end)
  end
end

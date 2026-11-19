defmodule UpliftFactory.Factory.PackageTest do
  # Invariant: a reported Skills job's package for its customer unpacks into one
  # folder, named as the package, holding the agreed layout and nothing else:
  # the manifest, the report, the original and the selected Skill, the final
  # cases and the rerun. Its manifest's files are every other file with its
  # sha256 and size, relative to that folder. It holds no path of this machine,
  # nothing of this service's name, no working or selection case, and nothing of
  # the customer but the project's title. The archive is the same, byte for
  # byte, each time it is built from the same job. A job has one package; a job
  # that is not reported, a package over 5 MB and one that names a folder of
  # this machine or this service are refused, and a refusal leaves nothing
  # behind.
  use ExUnit.Case, async: false
  use Oban.Testing, repo: UpliftFactory.Repo, prefix: "uplift_factory_app"

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Package, Workspace}
  alias UpliftFactory.{Owner, PlannedBaseline, ReportCommand}

  @actor %System{}
  @repeats 3
  @rerun ~w(.python-version README.md final_test.py measure.py one_reply.py pyproject.toml skill_tasks.py uv.lock)

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)

    project =
      Factory.open_project!("package-test-#{Ecto.UUID.generate()}", :skill, Owner.params(),
        actor: @actor
      )

    on_exit(fn -> File.rm_rf!(project.workspace) end)

    job =
      project
      |> PlannedBaseline.agreed!(%{PlannedBaseline.terms() | repeats: @repeats})
      |> PlannedBaseline.checked!()

    PlannedBaseline.measure!(
      project,
      PlannedBaseline.step(job, :baseline),
      &(&1.arm == "with_skill" and &1.repeat == 1)
    )

    %{
      project: project,
      job: PlannedBaseline.revised!(project, Factory.get_job!(job.id, actor: @actor))
    }
  end

  test "the package holds the agreed layout and nothing of this machine, the same bytes each time",
       %{project: project, job: job} do
    measure!(project, job, :selection, %{
      "original" => [0, 0, 0, 0],
      "rewrite" => [3, 3, 3, 3],
      "skillopt" => [0, 0, 0, 0]
    })

    final =
      measure!(project, job, :final_test, %{"original" => [0, 0, 1, 0], "rewrite" => [3, 3, 3, 2]})

    assert {:ok, package} = Factory.build_package(job.id, actor: @actor)
    archive_path = Path.join(project.workspace, package.path)
    archive = File.read!(archive_path)

    assert {package.kind, package.step_id, package.size_bytes} ==
             {:package, final.id, byte_size(archive)}

    assert package.sha256 == sha256(archive)
    assert package.customer.contact_email == "ada@example.com"

    name = Package.name(Factory.get_job!(job.id, load: :project, actor: @actor))
    files = unpack(archive, name)
    names = Enum.map(files, &elem(&1, 0))
    final_cases = Enum.map(job.skill_terms.final, &"cases/final/#{&1}.json")
    rerun = Enum.map(@rerun, &"rerun/#{&1}")

    assert names ==
             Enum.sort(
               ["manifest.json", "report.md", "original/SKILL.md", "selected/SKILL.md"] ++
                 final_cases ++ rerun
             )

    # The folder beside the archive, named as its one folder, holds the same files.
    folder = Path.join([project.workspace, Package.folder(job.id), name])
    assert Enum.map(Workspace.files(folder), &{&1, File.read!(Path.join(folder, &1))}) == files

    files = Map.new(files)
    manifest = Jason.decode!(files["manifest.json"], objects: :ordered_objects)

    assert keys(manifest) ==
             ~w(schema line title job_id created_at success verdict summary selection cases setup files)

    assert keys(manifest["summary"]) ==
             ~w(repeats final_cases original selected difference p_value pass_bar pass_bar_met regressions cost_cents attempts retries)

    assert %{
             "schema" => "uplift-package/1",
             "line" => "skills",
             "title" => "Release slugs",
             "verdict" => "improved"
           } =
             plain(manifest)

    assert %{
             "final_cases" => 4,
             "original" => %{"solved" => 1, "attempts" => 12},
             "selected" => %{"candidate" => "rewrite", "solved" => 11, "attempts" => 12},
             "difference" => 10,
             "regressions" => 0,
             "cost_cents" => "0"
           } = plain(manifest["summary"])

    assert manifest["summary"]["p_value"] < 0.05

    assert Enum.map(manifest["selection"], &{&1["candidate"], &1["selected"]}) == [
             {"original", false},
             {"rewrite", true},
             {"skillopt", false}
           ]

    assert Enum.map(manifest["cases"], & &1["id"]) == job.skill_terms.final
    assert keys(manifest["setup"]) == ~w(model tools limits split)

    assert plain(manifest["setup"]["split"]) == %{
             "working" => 12,
             "selection" => 4,
             "final" => 4,
             "digest" => job.skill_terms.split_sha256
           }

    assert manifest["files"] |> Enum.map(&plain/1) ==
             for(
               path <- names -- ["manifest.json"],
               do: %{
                 "path" => path,
                 "sha256" => sha256(files[path]),
                 "size_bytes" => byte_size(files[path])
               }
             )

    # Nothing of this machine or this service, of the other cases or of the customer but the title.
    tar = :zlib.gunzip(archive)
    refute tar =~ "/Users/"
    refute tar =~ project.workspace
    refute tar =~ Workspace.root()
    refute tar =~ ~r/uplift[-_ ]?factory/i
    for id <- job.skill_terms.working ++ job.skill_terms.selection, do: refute(tar =~ id)
    for detail <- ["ada@example.com", "Ada Lovelace", "Example Co"], do: refute(tar =~ detail)

    # Built again from the same job, the archive is the same; a second package is refused.
    again = Path.join(project.workspace, "again")

    {:ok, rebuilt} =
      Package.files(Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: @actor))

    Package.write!(
      rebuilt,
      Path.join(again, name),
      Path.join(again, "package.tar.gz"),
      DateTime.to_unix(final.finished_at)
    )

    assert File.read!(Path.join(again, "package.tar.gz")) == archive

    assert {:error, error} = Factory.build_package(job.id, actor: @actor)
    assert Exception.message(error) =~ "already built"
    assert File.read!(archive_path) == archive

    # The internal report names the project's owner and where the package is.
    assert ReportCommand.paths(job.id, ["Title", "Customer", "Package"]) == %{
             "Title" => "Release slugs",
             "Customer" => "Example Co; Ada Lovelace, ada@example.com",
             "Package" => archive_path
           }
  end

  test "when the original was kept, it is the selected Skill and there is no difference to weigh",
       %{project: project, job: job} do
    measure!(project, job, :selection, %{
      "original" => [2, 2, 2, 2],
      "rewrite" => [2, 2, 2, 2],
      "skillopt" => [1, 1, 1, 1]
    })

    measure!(project, job, :final_test, %{"original" => [3, 3, 3, 0]})

    assert {:ok, package} = Factory.build_package(job.id, actor: @actor)
    name = Package.name(Factory.get_job!(job.id, load: :project, actor: @actor))

    files =
      project.workspace |> Path.join(package.path) |> File.read!() |> unpack(name) |> Map.new()

    manifest = Jason.decode!(files["manifest.json"])

    assert %{"verdict" => "not_improved", "summary" => %{"p_value" => nil, "difference" => 0}} =
             manifest

    assert manifest["summary"]["selected"] == %{
             "candidate" => "original",
             "solved" => 9,
             "attempts" => 12
           }

    assert files["selected/SKILL.md"] == files["original/SKILL.md"]
  end

  test "a job that is not reported, a package over 5 MB and one naming a folder of this machine or this service are refused, leaving nothing",
       %{project: project, job: job} do
    measure!(project, job, :selection, %{
      "original" => [0, 0, 0, 0],
      "rewrite" => [3, 3, 3, 3],
      "skillopt" => [0, 0, 0, 0]
    })

    assert refused(job) =~ "only a reported job has a package"

    measure!(project, job, :final_test, %{"original" => [0, 0, 0, 0], "rewrite" => [3, 3, 3, 3]})
    skill = Path.join(project.workspace, Workspace.intake(job.id, "skill"))
    package = Path.join(project.workspace, Package.folder(job.id))

    File.write!(Path.join(skill, "large.bin"), :crypto.strong_rand_bytes(6_000_000))
    assert refused(job) =~ "over the 5 MB a package may hold"
    refute File.exists?(package)

    File.rm!(Path.join(skill, "large.bin"))
    File.write!(Path.join(skill, "notes.md"), "Kept at #{project.workspace}\n")
    assert refused(job) =~ "original/notes.md in the package names a folder of this machine"
    refute File.exists?(package)

    for name <- ["UpliftFactory.Factory", "uplift-factory-measure", "UPLIFT_Factory"] do
      File.write!(Path.join(skill, "notes.md"), "Made with #{name}\n")
      assert refused(job) =~ "original/notes.md in the package names this service"
      refute File.exists?(package)
    end

    File.rm!(Path.join(skill, "notes.md"))
    assert {:ok, _package} = Factory.build_package(job.id, actor: @actor)
  end

  # The step of `kind` measured, each arm solving the given number of repeats of
  # each of its cases, in the order of their ids: the step.
  defp measure!(project, job, kind, counts) do
    job = Factory.get_job!(job.id, actor: @actor)
    ids = if kind == :selection, do: job.skill_terms.selection, else: job.skill_terms.final

    PlannedBaseline.measure!(project, PlannedBaseline.step(job, kind), fn attempt ->
      attempt.repeat <=
        Enum.at(Map.fetch!(counts, attempt.arm), Enum.find_index(ids, &(&1 == attempt.case_id)))
    end)
  end

  defp refused(job) do
    assert {:error, error} = Factory.build_package(job.id, actor: @actor)
    Exception.message(error)
  end

  # The archive's files, each relative to the one folder every entry is under, `name`.
  defp unpack(archive, name) do
    {:ok, entries} = :erl_tar.extract({:binary, archive}, [:compressed, :memory])

    for {entry, data} <- entries do
      assert [^name, path] = entry |> List.to_string() |> String.split("/", parts: 2)
      {path, data}
    end
  end

  defp keys(%Jason.OrderedObject{values: values}), do: Enum.map(values, &elem(&1, 0))

  defp plain(%Jason.OrderedObject{values: values}),
    do: Map.new(values, fn {key, value} -> {key, plain(value)} end)

  defp plain(values) when is_list(values), do: Enum.map(values, &plain/1)
  defp plain(value), do: value

  defp sha256(data), do: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower)
end

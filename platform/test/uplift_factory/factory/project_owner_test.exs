defmodule UpliftFactory.Factory.ProjectOwnerTest do
  # Invariant: every project has an owner from its first intake: a title and a
  # customer (company, contact name and email, an optional account id), given by
  # the intake commands' options. A project without them, or with an email that
  # is not one, is not opened; a project opened again keeps the owner it was
  # opened with.
  use ExUnit.Case, async: false

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Workspace

  @actor %System{}
  @argv [
    "--title",
    "Release slugs",
    "--company",
    "Example Co",
    "--contact-name",
    "Ada Lovelace",
    "--contact-email",
    "ada@example.com"
  ]

  setup do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    name = "owner-test-#{Ecto.UUID.generate()}"
    on_exit(fn -> File.rm_rf!(Workspace.for_project(name)) end)
    %{name: name}
  end

  test "a project opened with its owner keeps it, and keeps it when opened again", %{name: name} do
    account = Ecto.UUID.generate()
    project = open!(name, @argv ++ ["--account", account])

    assert project.title == "Release slugs"

    assert Map.take(project.customer, [:company, :contact_name, :contact_email, :account_id]) == %{
             company: "Example Co",
             contact_name: "Ada Lovelace",
             contact_email: "ada@example.com",
             account_id: account
           }

    again = open!(name, ~w(--title Other --company Other --contact-name Other --contact-email other@example.com))
    assert {again.id, again.title, again.customer.company} == {project.id, "Release slugs", "Example Co"}
    assert Command.owner_lines(again) |> Enum.map(&String.split(&1, ~r/\s+/, parts: 2)) == [
             ["Title", "Release slugs"],
             ["Customer", "Example Co; Ada Lovelace, ada@example.com; account #{account}"]
           ]
  end

  test "a project without its owner, or with an email that is not one, is not opened", %{name: name} do
    assert {:error, %Ash.Error.Invalid{}} = open(name, ["--company", "Example Co"])
    assert {:error, %Ash.Error.Invalid{}} = open(name, @argv -- ["--title", "Release slugs"])

    assert {:error, error} = open(name, List.replace_at(@argv, -1, "ada"))
    assert Exception.message(error) =~ "Give an email address"
    assert {:error, %Ash.Error.Invalid{}} = open(name, @argv ++ ["--account", "not-a-uuid"])
  end

  defp open(name, argv) do
    {options, [], []} = OptionParser.parse(argv, strict: Command.owner_switches())
    Factory.open_project(name, :skill, Command.owner(options), actor: @actor)
  end

  defp open!(name, argv) do
    {:ok, project} = open(name, argv)
    project
  end
end

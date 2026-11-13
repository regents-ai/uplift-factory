defmodule UpliftFactory.SchemaPrefixTest do
  # Regression: ash_postgres 2.10.0 through 2.15.2 built `Ash.update_many` and upserts
  # with only the resource's own schema or tenant as the prefix, never the Repo's
  # (upserts through MERGE from 2.10.0 unless it was turned off, and always from
  # 2.13.1), so on the shared database they went to an unqualified table: `public`'s
  # copy when one exists, an error when none does. ash-project/ash_postgres#910 keeps
  # the Repo's prefix. platform/mix.exs pins the commit that carries it; run this
  # before moving that pin. Each table below is made inside the test's own
  # transaction, which always rolls back.
  use ExUnit.Case, async: true

  alias UpliftFactory.Repo
  alias UpliftFactory.SchemaPrefixProbe

  @site Repo.default_prefix()
  @table "schema_prefix_probes"

  setup do
    owner = Ecto.Adapters.SQL.Sandbox.start_owner!(Repo)
    on_exit(fn -> Ecto.Adapters.SQL.Sandbox.stop_owner(owner) end)

    for schema <- [@site, "public"] do
      Ecto.Adapters.SQL.query!(
        Repo,
        ~s(CREATE TABLE "#{schema}".#{@table} ) <>
          "(id uuid PRIMARY KEY, name text NOT NULL UNIQUE, amount bigint NOT NULL)",
        []
      )
    end

    :ok
  end

  test "a create, a read, an update and a destroy touch only the site's schema" do
    probe = create("kept", 1)
    assert rows(@site) == [["kept", 1]]
    assert rows("public") == []

    # The same row in public, which a write sent there would change or remove.
    decoy("kept", probe.id)

    probe = probe |> Ash.Changeset.for_update(:update, %{amount: 2}) |> Ash.update!()
    assert rows(@site) == [["kept", 2]]
    assert [%{amount: 2}] = Ash.read!(SchemaPrefixProbe)

    Ash.destroy!(probe)
    assert rows(@site) == []
    assert rows("public") == [["kept", 100]]
  end

  test "an upsert, of one record or many, lands only in the site's schema" do
    # Public already holds the name, so an upsert sent there would update it.
    decoy("taken", Ash.UUID.generate())

    upsert("taken", 1)
    assert rows(@site) == [["taken", 1]]

    upsert("taken", 2)
    assert rows(@site) == [["taken", 2]]

    assert %Ash.BulkResult{status: :success} =
             Ash.bulk_create(
               [%{name: "taken", amount: 3}, %{name: "new", amount: 1}],
               SchemaPrefixProbe,
               :upsert,
               return_errors?: true
             )

    assert rows(@site) == [["new", 1], ["taken", 3]]
    assert rows("public") == [["taken", 100]]
  end

  test "updating many records at once changes only the site's rows" do
    # PostgreSQL 17 (`UpliftFactory.Repo.min_pg_version/0`) makes this one MERGE.
    assert Ash.DataLayer.data_layer_can?(SchemaPrefixProbe, :update_many)

    first = create("first", 1)
    second = create("second", 1)
    decoy("first", first.id)
    decoy("second", second.id)

    # Ash 3.37.2 raises when `return_records?` is left out of `Ash.update_many`.
    assert %Ash.BulkResult{status: :success, records: records} =
             Ash.update_many(
               [{first, %{amount: 5}}, {second, %{amount: 6}}],
               SchemaPrefixProbe,
               :update,
               return_errors?: true,
               return_records?: true
             )

    assert records |> Enum.map(& &1.amount) |> Enum.sort() == [5, 6]
    assert rows(@site) == [["first", 5], ["second", 6]]
    assert rows("public") == [["first", 100], ["second", 100]]
  end

  defp create(name, amount),
    do:
      SchemaPrefixProbe
      |> Ash.Changeset.for_create(:create, %{name: name, amount: amount})
      |> Ash.create!()

  defp upsert(name, amount),
    do:
      SchemaPrefixProbe
      |> Ash.Changeset.for_create(:upsert, %{name: name, amount: amount})
      |> Ash.create!()

  defp decoy(name, id) do
    Ecto.Adapters.SQL.query!(
      Repo,
      "INSERT INTO public.#{@table} (id, name, amount) VALUES ($1::text::uuid, $2, 100)",
      [id, name]
    )
  end

  defp rows(schema) do
    %{rows: rows} =
      Ecto.Adapters.SQL.query!(
        Repo,
        ~s(SELECT name, amount FROM "#{schema}".#{@table} ORDER BY name),
        []
      )

    rows
  end
end

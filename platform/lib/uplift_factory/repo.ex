defmodule UpliftFactory.Repo do
  use AshPostgres.Repo, otp_app: :uplift_factory

  # This product's own tables live in this schema of the shared database, beside
  # the other products' schemas (`regents_app`, `autolaunch_app`, ...). Resources
  # that read tables owned elsewhere name their schema themselves.
  @schema "uplift_factory_app"

  # The shared database runs PostgreSQL 17.
  def min_pg_version, do: %Version{major: 17, minor: 0, patch: 0}
  # pg_trgm's trigram indexes serve text search (`contains` on a case-insensitive
  # argument, which runs as ILIKE).
  def installed_extensions, do: ["ash-functions", "pg_trgm"]
  def default_prefix, do: @schema

  # Ash qualifies reads with `default_prefix/0`; writes, upserts, `Ash.update_many`
  # and plain Ecto queries take the prefix from here instead (upserts and
  # `update_many` since ash-project/ash_postgres#910).
  # An explicit prefix, such as a resource's own schema, always wins over this default.
  def default_options(_operation), do: [prefix: @schema]

  # PostgreSQL's own catalog (`pg_class`, `pg_namespace`, ...) is never in this
  # schema, so a read of it drops the default above. ErrorTracker's migration
  # reads it.
  def prepare_query(_operation, %{from: %{source: {"pg_" <> _table, nil}}} = query, opts),
    do: {query, Keyword.delete(opts, :prefix)}

  def prepare_query(_operation, query, opts), do: {query, opts}

  @doc "Creates the product schema if needed and runs every migration in `path` against it."
  def migrate!(path) do
    Ecto.Adapters.SQL.query!(__MODULE__, "CREATE SCHEMA IF NOT EXISTS #{@schema}", [])
    Ecto.Migrator.run(__MODULE__, path, :up, all: true, prefix: @schema)
  end
end

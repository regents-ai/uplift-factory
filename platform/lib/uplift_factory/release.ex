defmodule UpliftFactory.Release do
  @moduledoc false

  @app :uplift_factory
  @platform_schema "regent_names"

  @table_exists """
  SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = $1 AND c.relname = $2 AND c.relkind IN ('r', 'p')
  )
  """
  @schema_exists "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = $1)"

  # Every shared library with its own schema and ledger, in the order their
  # changes apply.
  @shared [
    {:regent_identity, "regent_identity", RegentIdentity.Migrator},
    {:regent_agents, "regent_agents", RegentAgents.Migrator},
    {:regent_points, "regent_points", RegentPoints.Migrator},
    {:regent_payments, "regent_payments", RegentPayments.Migrator}
  ]

  def migrate do
    with_release_repo(fn repo ->
      # Read-only release prerequisites; shared migrations require separate
      # founder authority (`migrate_shared/0`). The shared code this release
      # carries reads tables and columns from every migration its pinned library
      # ships, so each must already be in that schema's own ledger. Every missing
      # version is named at once.
      unapplied = unapplied_shared_migrations(repo)

      if unapplied != [] do
        raise "These separately approved shared migrations must be applied before deployment: " <>
                Enum.join(unapplied, ", ")
      end

      RegentAgents.Migrator.require_pairing_history!(repo)
      repo.migrate!(migrations_path())
    end)
  end

  @doc """
  Applies the shared database changes this release's pinned libraries carry
  that the database has not applied, and prints each one, or `none`. Run as
  `/app/bin/migrate-shared`.

  Every site carries this same command. A deployment never runs it: `migrate/0`
  refuses while a shared change is missing and applies none. Each change needs
  the founder's own named go; the site whose release first carries it runs this
  from the new image before that deployment, because only that image carries
  the change's file. Each library's ledger takes a migration lock, so two sites
  running it at once apply each change once.
  """
  def migrate_shared do
    applied =
      with_release_repo(fn repo ->
        unapplied = unapplied_shared_migrations(repo)
        if unapplied != [], do: apply_shared(repo)
        unapplied
      end)

    case applied do
      [] -> IO.puts("none")
      applied -> IO.puts("applied: #{Enum.join(applied, ", ")}")
    end
  end

  defp unapplied_shared_migrations(repo) do
    for {app, schema, _migrator} <- carried_shared(),
        {:down, version, _name} <-
          Ecto.Migrator.migrations(repo, [Application.app_dir(app, "priv/repo/migrations")],
            prefix: schema,
            skip_table_creation: true,
            migration_lock: false
          ),
        do: "#{schema} #{version}"
  end

  @doc """
  Prepares an empty staging database for the first deployment: creates a
  staging-only copy of the tables this repository reads but does not own
  (`regent_names.platform_human_users`), in the local fixture's shape, applies
  every shared change this release carries, as `migrate_shared/0` does in
  production, then runs every migration into `uplift_factory_app`. It refuses a database that already
  carries migration state or the regent_names schema and repairs nothing: recovery
  from a half-finished bootstrap is to destroy and recreate the staging database.
  """
  def bootstrap_staging do
    # Read before anything opens a connection, so no configuration mistake can
    # point this command at a database outside staging.
    if System.get_env("UPLIFT_FACTORY_DEPLOYMENT_ROLE") != "staging",
      do: raise("bootstrap-staging requires UPLIFT_FACTORY_DEPLOYMENT_ROLE to be exactly staging")

    with_release_repo(fn repo ->
      prefix = repo.default_prefix()
      source = migration_source(repo)

      if table_exists?(repo, prefix, source) do
        raise "#{prefix}.#{source} already exists: destroy and recreate the staging database"
      end

      %{rows: [[schema?]]} = Ecto.Adapters.SQL.query!(repo, @schema_exists, [@platform_schema])

      if schema? do
        raise "#{@platform_schema} schema already exists: destroy and recreate the staging database"
      end

      # The fixture is the only definition of these tables' shape in the repository.
      UpliftFactory.LocalDatabaseFixture.create_shared_tables!()
      apply_shared(repo)
      repo.migrate!(migrations_path())
    end)
  end

  @doc """
  Prints what a deployed database and the release disagree about: the migrations
  the release carries that the database has not applied (`pending:`), the
  versions the database has applied whose file the release does not carry
  (`applied-without-file:`), and the shared changes the release carries that
  their own ledgers do not hold (`shared-pending:`, each as schema and version;
  a deployment is refused while one is listed, and `migrate_shared/0` applies
  them), or `none`.
  It applies nothing, creates nothing, and takes no migration lock.
  """
  def pending_migrations do
    {pending, applied_without_file, shared} =
      with_release_repo(fn repo ->
        {pending, applied_without_file} = disagreements(repo)
        {pending, applied_without_file, unapplied_shared_migrations(repo)}
      end)

    if pending == [] and applied_without_file == [] and shared == [], do: IO.puts("none")
    if pending != [], do: IO.puts("pending: #{Enum.join(pending, " ")}")

    if applied_without_file != [],
      do: IO.puts("applied-without-file: #{Enum.join(applied_without_file, " ")}")

    if shared != [], do: IO.puts("shared-pending: #{Enum.join(shared, ", ")}")
  end

  @doc """
  Prints the `count` statements on this site's schema that took the most
  database time (`UpliftFactory.TopQueries`), `count` being a whole number from 1
  to 100 as text. Run as `/app/bin/top-queries [count]`. It only reads, and
  never creates `pg_stat_statements`.
  """
  def top_queries(count) do
    limit = UpliftFactory.TopQueries.limit!(count)
    IO.puts(with_serving_repo(&UpliftFactory.TopQueries.report(&1, limit)))
  end

  @doc """
  Prints every reported room message still in a room, most reported first: its
  id, room, how many reports and why, who wrote it and its first line, or
  `none`. Run as `/app/bin/room-reports`. It changes nothing.
  """
  def room_reports do
    {:ok, reported} = with_site_data(&UpliftFactory.Rooms.Moderation.reported/0)

    case reported do
      [] -> IO.puts("none")
      reported -> Enum.each(reported, &IO.puts(report_line(&1)))
    end
  end

  defp report_line(%{message: message, reports: reports, reasons: reasons}) do
    why = Enum.map_join(reasons, ", ", fn {reason, count} -> "#{reason} #{count}" end)
    first_line = message.body |> String.split("\n", parts: 2) |> hd() |> String.slice(0, 120)

    "#{message.id}  #{message.room}  #{reports} #{if reports == 1, do: "report", else: "reports"} (#{why})  " <>
      "by #{message |> UpliftFactory.Rooms.Message.author() |> UpliftFactory.PublicIdentity.words()}, " <>
      "#{Calendar.strftime(message.inserted_at, "%Y-%m-%d %H:%M UTC")}\n  #{first_line}"
  end

  @doc """
  Removes the room message `message_id` for `reason`, keeping a record of the
  removal, and prints what it did. Run as
  `/app/bin/remove-room-message <message id> <reason>`. A message that is not
  there changes nothing. A page that has the room open drops the message the
  next time it loads: this command runs beside the site, not inside it.
  """
  def remove_room_message(message_id, reason) do
    case with_site_data(fn -> UpliftFactory.Rooms.Moderation.remove(message_id, reason) end) do
      {:ok, message} ->
        IO.puts("Removed #{message.id} from #{message.room}. The reason is on record.")

      {:error, :not_found} ->
        IO.puts("No room message has that id. Nothing changed.")

      {:error, error} ->
        raise "The message was not removed: #{Exception.message(error)}"
    end
  end

  # An operator's command reads and changes rows through the site's own actions,
  # which publish what they change, so the publisher runs for as long as `fun`
  # does. Nothing else of the site starts.
  defp with_site_data(fun) do
    with_release_repo(fn _repo ->
      {:ok, _started} = Application.ensure_all_started(:phoenix_pubsub)

      {:ok, publisher} =
        Supervisor.start_link([{Phoenix.PubSub, name: UpliftFactory.PubSub}],
          strategy: :one_for_one
        )

      try do
        fun.()
      after
        Supervisor.stop(publisher)
      end
    end)
  end

  defp disagreements(repo) do
    path = migrations_path()
    prefix = repo.default_prefix()

    unless table_exists?(repo, prefix, migration_source(repo)),
      do: raise("no schema_migrations table: run bootstrap-staging first")

    migrations =
      Ecto.Migrator.migrations(repo, [path],
        prefix: prefix,
        skip_table_creation: true,
        migration_lock: false
      )

    # Ecto names an applied version with no file after a placeholder marker. The
    # set of versions the release actually carries answers the same question
    # without depending on that marker's text.
    carried =
      for file <- Path.wildcard(Path.join(path, "*.exs")),
          {version, "_" <> _name} <- [file |> Path.basename() |> Integer.parse()],
          into: MapSet.new(),
          do: version

    {for({:down, version, _name} <- migrations, do: version),
     for({:up, version, _name} <- migrations, version not in carried, do: version)}
  end

  defp apply_shared(repo), do: Enum.each(carried_shared(), fn {_, _, m} -> m.up(repo) end)

  # A shared library this site does not carry has no tables it reads or changes.
  defp carried_shared do
    carried = Application.spec(@app, :applications)
    for {app, _schema, _migrator} = shared <- @shared, app in carried, do: shared
  end

  defp table_exists?(repo, prefix, table) do
    %{rows: [[exists?]]} = Ecto.Adapters.SQL.query!(repo, @table_exists, [prefix, table])
    exists?
  end

  defp migration_source(repo), do: repo.config()[:migration_source] || "schema_migrations"

  # Loads the app and starts only its database connection, on the release
  # login, for as long as `fun` runs; returns what `fun` returns.
  defp with_release_repo(fun) do
    :ok = Application.ensure_loaded(@app)
    Application.put_env(@app, UpliftFactory.Repo, UpliftFactory.DatabaseConfig.release_config!())
    {:ok, result, _started} = Ecto.Migrator.with_repo(UpliftFactory.Repo, fun)
    result
  end

  # A read-only report connects as the running site does, on the serving login with
  # its statement, lock and idle limits, so a slow report gives up before it holds
  # up the shared database, and sees the site's own statements. One connection.
  defp with_serving_repo(fun) do
    :ok = Application.ensure_loaded(@app)

    Application.put_env(
      @app,
      UpliftFactory.Repo,
      Keyword.put(UpliftFactory.DatabaseConfig.runtime_config!(:prod), :pool_size, 1)
    )

    {:ok, result, _started} = Ecto.Migrator.with_repo(UpliftFactory.Repo, fun)
    result
  end

  defp migrations_path, do: Application.app_dir(@app, "priv/repo/migrations")
end

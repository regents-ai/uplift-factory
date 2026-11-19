defmodule Mix.Tasks.UpliftFactory.SetupLocalAuth do
  use Mix.Task

  @shortdoc "Prepares the guarded local Uplift Factory database"

  # Only the database connection runs, so a database without the job tables yet
  # can still be brought up to date.
  @impl true
  def run(_args) do
    unless Mix.env() == :dev, do: Mix.raise("local database setup is dev only")
    Mix.Task.run("app.config")

    {:ok, _, _} =
      Ecto.Migrator.with_repo(UpliftFactory.Repo, fn _repo ->
        UpliftFactory.LocalDatabaseFixture.ensure_human_accounts!()
      end)

    Mix.shell().info("Local Uplift Factory database is ready.")
  end
end

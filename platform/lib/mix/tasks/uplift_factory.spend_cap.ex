defmodule Mix.Tasks.UpliftFactory.SpendCap do
  @shortdoc "Sets a factory project's spend cap, in whole cents"

  @moduledoc """
  Sets the spend cap of the project `<project>` to `<cents>`, a whole number of
  cents, zero or more: the most its steps and attempts may cost together. It
  is refused when it would be below what the project has already committed
  (what its steps and attempts have cost and what its unfinished steps and
  running attempts hold). Setting it spends nothing; it is only a limit. It
  prints the project, the cap before and after, and what is committed.

      mix uplift_factory.spend_cap <project> <cents>
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [cents: 1, line: 2, or_stop: 1]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  @usage "Usage: mix uplift_factory.spend_cap <project> <cents>"

  @impl Mix.Task
  def run(args) do
    with {[], [name, cents], []} <- OptionParser.parse(args, strict: []),
         {cents, ""} <- Integer.parse(cents) do
      set(name, cents)
    else
      _otherwise -> Mix.raise(@usage)
    end
  end

  # Setting the cap needs only the database, not the site or its job queue.
  defp set(name, cents) do
    Mix.Task.run("app.config")
    Logger.configure(level: :warning)

    Ecto.Migrator.with_repo(UpliftFactory.Repo, fn _repo ->
      actor = %System{}
      project = name |> Factory.get_project(actor: actor) |> or_stop()

      capped =
        project
        |> Factory.set_spend_cap(cents, load: :committed_cents, actor: actor)
        |> or_stop()

      Mix.shell().info(
        Enum.join(
          [
            line("Project", "#{capped.name} (#{capped.kind})"),
            line("Cap before", cents(Decimal.new(project.spend_cap_cents))),
            line("Cap now", cents(Decimal.new(capped.spend_cap_cents))),
            line("Committed", cents(capped.committed_cents))
          ],
          "\n"
        )
      )
    end)
  end
end

defmodule UpliftFactory.Runner do
  @moduledoc """
  How the factory runs one tool: as an operating-system process, in a working
  folder, with a bare environment. The process gets only the settings the step
  names (`allowed_env`), never the server's own keys, and it dies with the
  Elixir process that started it: a cancelled or timed-out job leaves nothing
  running.

  `UpliftFactory.Runner.Uv` runs a Python tool from its pinned environment.
  """

  defmodule Tool do
    @moduledoc """
    One pinned tool: its name and version, the command it runs, the folder under
    `runners/` that pins its environment, the runner that starts it, the longest
    a run may take, and whether a run costs money.
    """
    @enforce_keys [:name, :version, :command, :environment, :runner, :time_limit]
    defstruct [:name, :version, :command, :environment, :runner, :time_limit, costs_money: false]

    @type t :: %__MODULE__{
            name: String.t(),
            version: String.t(),
            command: String.t(),
            environment: String.t(),
            runner: module(),
            time_limit: pos_integer(),
            costs_money: boolean()
          }
  end

  @typedoc """
  How a run went: the exit status (`:timeout` when it ran past the tool's time
  limit and was stopped), everything it printed, and the files in its working
  folder afterwards, relative to that folder.
  """
  @type result :: %{
          exit_status: non_neg_integer() | :timeout,
          output: String.t(),
          files: [Path.t()]
        }

  @callback run(Tool.t(), args :: [String.t()], dir :: Path.t(), allowed_env :: [String.t()]) ::
              result()
end

defmodule UpliftFactory.Runner do
  @moduledoc """
  How the factory runs one tool: as an operating-system process, in a working
  folder, with a bare environment and only the network its tool names. Inside
  the workspaces it reads and writes its working folder alone, and reads only
  the paths named for it (`:reads`), so a step sees only the files it may. The
  process gets only the settings named for it (`:env`), never the server's own
  keys, and it dies with the Elixir process that started it: a cancelled or
  timed-out job leaves nothing running.

  `UpliftFactory.Runner.Uv` runs a Python tool from its pinned environment.
  """

  defmodule Tool do
    @moduledoc """
    One pinned tool: its name and version, the command it runs, the folder under
    `runners/` that pins its environment, the runner that starts it, the longest
    a run may take, and the network it may reach.

    `network` is `:none`, nothing at all; `:loopback`, this machine's own
    addresses and nothing else (a model Ollama serves here, say); or
    `:containers`, those and the socket of this machine's Docker Engine, for a
    tool that runs task containers, each with no network of its own.
    """
    @enforce_keys [:name, :version, :command, :environment, :runner, :time_limit, :network]
    defstruct [
      :name,
      :version,
      :command,
      :environment,
      :runner,
      :time_limit,
      :network
    ]

    @type t :: %__MODULE__{
            name: String.t(),
            version: String.t(),
            command: String.t(),
            environment: String.t(),
            runner: module(),
            time_limit: pos_integer(),
            network: :none | :loopback | :containers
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

  @typedoc """
  What a run may use besides its tool and its working folder: `reads`, the
  folders and files inside the workspaces it may read, as full paths with every
  link followed, as a workspace's own are (`UpliftFactory.Factory.Workspace`);
  `env`, the names of the server's settings passed on to it; `ports`, remote
  TCP ports it may reach besides its tool's network, on any address, with
  names resolved. Any left out is none.
  """
  @type options :: [reads: [Path.t()], env: [String.t()], ports: [pos_integer()]]

  @callback run(Tool.t(), args :: [String.t()], dir :: Path.t(), options()) :: result()
end

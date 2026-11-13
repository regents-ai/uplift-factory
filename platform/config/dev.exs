import Config

# The wallet-button workshop at /showcase/onchain sends to a lab chain on this
# machine: `anvil --port 58600`.
config :uplift_factory, :lab_chain, %{
  chain_id: 31_337,
  name: "Lab chain",
  rpc_url: "http://127.0.0.1:58600"
}

config :uplift_factory, :chain_nodes, %{
  84_532 => "https://sepolia.base.org",
  8453 => "https://mainnet.base.org",
  31_337 => "http://127.0.0.1:58600"
}

# The browser walk's server (test/browser/walk.sh) never leaves the machine. Its
# chain nodes and sign-in service are a closed port on this machine, so their reads
# fail at once, and any other request outside it is refused and fails the walk
# (UpliftFactory.WalkOffline).
walk? = System.get_env("UPLIFT_FACTORY_WALK") == "true"

if walk? do
  closed = "http://127.0.0.1:9"

  config :uplift_factory, :chain_nodes, %{
    84_532 => closed,
    8453 => closed,
    31_337 => closed
  }

  config :regent_agents, :siwa, url: closed, audience: "uplift-factory"
  config :req, default_options: [adapter: UpliftFactory.WalkOffline]
  config :uplift_factory, :walk_outside_file, Path.expand("../tmp/walk-outside.txt", __DIR__)
  config :uplift_factory, :indexnow_key, "walk-indexnow-key"
  # The walk is many visitors from this one machine. Each check arrives with its own
  # address in Fly's header (test/browser/support/test.ts), and the server keys its
  # request limits by that header, as it does behind Fly, so one run of many checks
  # never spends a single visitor's budget.
  config :uplift_factory, :behind_fly_proxy, true
  # Every signed-in check is the same one person, who so posts to rooms far more often
  # than any real person does; their allowance is wide enough that no check is slowed.
  config :uplift_factory, :limits, room_post: [limit: 1_000, window_seconds: 60]
end

# Several sites run side by side locally, each on the port named by PORT.
port = String.to_integer(System.get_env("PORT", "4000"))

config :uplift_factory, UpliftFactoryWeb.Endpoint,
  url: [host: "localhost", port: port],
  http: [ip: {127, 0, 0, 1}, port: port],
  check_origin: ["http://localhost:#{port}", "http://127.0.0.1:#{port}"],
  # The walk's server runs as a release does, with no code reloader and no live reload.
  # The code reloader checks the build on every request and every live connection, one
  # at a time, which made pages answer so slowly on a busy machine that their live
  # connections gave up and checks timed out; live reload adds a socket to each page.
  # The walk builds into its own folder (test/browser/walk.sh), so this never
  # recompiles the everyday build.
  code_reloader: not walk?,
  # Signal listeners added while the server runs are picked up on reload.
  reloadable_compilers: [:ash_signals, :phoenix_live_view, :elixir, :app],
  # `make readiness` sets this to off, so error pages answer as they do in a release.
  debug_errors: System.get_env("UPLIFT_FACTORY_DEBUG_ERRORS", "on") == "on",
  secret_key_base: "6ihHqnWB0px5FXmoddiKg3V2NLeiM0k0UsFs5DwmIADSX35FFdeSs5VNICCc3iU5",
  # The browser walk builds the pages' scripts and styles before its server starts
  # (playwright.config.ts), so nothing rebuilds them and reloads a page while a check
  # is on it.
  watchers:
    if(walk?,
      do: [],
      else: [
        esbuild: {Esbuild, :install_and_run, [:uplift_factory, ~w(--sourcemap=inline --watch)]}
      ]
    ),
  live_reload:
    if(walk?,
      do: [],
      else: [
        web_console_logger: true,
        patterns: [
          ~r"priv/static/(?!uploads/).*\.(js|css|png|jpeg|jpg|gif|svg)$"E,
          ~r"lib/uplift_factory_web/router\.ex$"E,
          ~r"lib/uplift_factory_web/(controllers|live|components)/.*\.(ex|heex)$"E
        ]
      ]
    )

config :logger, :default_formatter, format: "[$level] $message\n"

config :phoenix, :stacktrace_depth, 20

config :phoenix, :plug_init_mode, :runtime

config :phoenix_live_view,
  debug_heex_annotations: true,
  debug_attributes: true,
  enable_expensive_runtime_checks: true

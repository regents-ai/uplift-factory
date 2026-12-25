import Config

config :mdex_native, syntax_highlighter: :lumis

# The chat page's free stand-in model (`UpliftFactory.Chat.StandIn`).
config :req_llm, custom_providers: [UpliftFactory.Chat.StandIn]

config :regent_identity, repo: UpliftFactory.Repo, ash_domains: [RegentIdentity]

# The Privy accounts that run this site: they see the saved errors at
# /admin/errors and may remove an agent's picture (`RegentAgents.Checks.Admin`).
# Set at runtime (config/runtime.exs).
config :uplift_factory, :admins, []

# Ash 3.33 requires an explicit string length unit. Codepoints match how
# PostgreSQL counts `length()`, so `max_length` bounds stored size; graphemes
# (`:mixed`) do not, because one grapheme can carry unbounded combining marks
# (CVE-2026-82752).
config :ash, default_string_length_count: :codepoints

# The name this site goes by in the shared Regent libraries. A site copied
# from the template changes it here and nowhere else.
site = "template"

config :uplift_factory,
  site: site,
  ash_domains: [
    UpliftFactory.Activity,
    UpliftFactory.Chat,
    UpliftFactory.Accounts,
    UpliftFactory.Agents,
    UpliftFactory.Dms,
    UpliftFactory.Epistemic,
    UpliftFactory.Factory,
    UpliftFactory.Messages,
    UpliftFactory.Polls,
    UpliftFactory.Notes,
    UpliftFactory.Points,
    UpliftFactory.Rooms
  ],
  ecto_repos: [UpliftFactory.Repo],
  generators: [timestamp_type: :utc_datetime]

# The pinned Python environments the factory runs its tools in, one folder each
# (UpliftFactory.Runner.Uv). Where a project's workspace lives is set at runtime.
config :uplift_factory, :factory_runners, Path.expand("../../runners", __DIR__)

# The model a Skill's baseline is measured with, served by Ollama on this machine
# (UpliftFactory.Factory.Baseline). The step reaches only this machine's own
# addresses, so the address is always a local one.
config :uplift_factory, :factory_ollama,
  address: "http://127.0.0.1:11434",
  model: "nemotron-3-nano:4b"

# The models a Skill job may agree to have its Skill revised by, by name
# (UpliftFactory.Factory.Improver): the protocol it is asked in, its address, the
# model, the name of the server's environment variable holding its key (nil: no
# key; never the key itself), its reply's room for thinking, besides two tokens for
# each byte of the Skill, how long the plain rewrite and SkillOpt's improvement may
# each run with it, and its protocol's settings. An OpenAI-compatible one has the
# sampling it is asked with (nil: not sent); an Anthropic one has its effort and no
# sampling. `local` is the model Ollama serves on this machine, through Ollama's
# OpenAI-compatible address, sampled as nemotron-3-nano publishes it.
# `opus-5-5-xhigh` is Claude Opus 5.5 at extra-high effort, whose thinking counts
# against its reply's limit: 64,000 tokens of room, Anthropic's starting point at
# that effort. Its time limits assume it writes at least about 45 tokens a second, a
# guess not yet measured: a whole reply of SkillOpt's, 80,384 tokens, then takes 30
# minutes, 22 of them, a round's most at 80 working cases, 11 hours, and SkillOpt's
# own work with the model it tests an hour more; the rewrite's one reply, 65,048
# tokens for a Skill like the sample one, 25 minutes. Each needs its model's price
# below.
config :uplift_factory, :factory_improvers, %{
  "local" => %{
    protocol: :openai_compatible,
    address: "http://127.0.0.1:11434/v1",
    model: "nemotron-3-nano:4b",
    key_env: nil,
    thinking_tokens: 6144,
    time_limits: %{rewrite: :timer.minutes(25), improvement: :timer.minutes(45)},
    temperature: 1.0,
    top_p: 0.95,
    seed: 42
  },
  "opus-5-5-xhigh" => %{
    protocol: :anthropic,
    address: "https://api.anthropic.com",
    model: "claude-opus-5-5",
    key_env: "ANTHROPIC_API_KEY",
    thinking_tokens: 64_000,
    time_limits: %{rewrite: :timer.minutes(45), improvement: :timer.hours(12)},
    effort: :xhigh
  }
}

# What each model the factory measures or revises with costs, in cents per million
# prompt and completion tokens, as decimal strings (UpliftFactory.Factory.Measurement,
# UpliftFactory.Factory.Improver). An attempt's or an improving step's cost is its
# recorded tokens at this price; a measurement asks only models priced here, and an
# improver without a price is refused. A model served by Ollama on this machine
# costs nothing; a model job's trained model is priced as the model it was trained
# from (UpliftFactory.Factory.ModelFinalTest). uplift/nemotron-3-nano-4b:bf16 is
# Nemotron 3 Nano 4B's own BF16 weights, served here by the Models toy's set-up
# (runners/model_training/serve.py). Claude Opus 5.5 costs 4 dollars per million
# input tokens and 20 per million output tokens, its thinking among them; the
# factory never asks it to cache a prompt, so no cache price applies.
config :uplift_factory, :factory_prices, %{
  "nemotron-3-nano:4b" => %{prompt: "0", completion: "0"},
  "nemotron-3-nano:30b" => %{prompt: "0", completion: "0"},
  "uplift/nemotron-3-nano-4b:bf16" => %{prompt: "0", completion: "0"},
  "uplift/qwen3-30b-a3b:bf16" => %{prompt: "0", completion: "0"},
  "qwen3:4b" => %{prompt: "0", completion: "0"},
  "qwen3:8b" => %{prompt: "0", completion: "0"},
  "qwen3:14b" => %{prompt: "0", completion: "0"},
  "qwen3:32b" => %{prompt: "0", completion: "0"},
  "qwen2.5:3b" => %{prompt: "0", completion: "0"},
  "qwen2.5:7b" => %{prompt: "0", completion: "0"},
  "qwen2.5-coder:3b" => %{prompt: "0", completion: "0"},
  "qwen2.5-coder:7b" => %{prompt: "0", completion: "0"},
  "gpt-oss:20b" => %{prompt: "0", completion: "0"},
  "gpt-oss:120b" => %{prompt: "0", completion: "0"},
  "llama3.2:3b" => %{prompt: "0", completion: "0"},
  "gemma3:4b" => %{prompt: "0", completion: "0"},
  "gemma3:12b" => %{prompt: "0", completion: "0"},
  "claude-opus-5-5" => %{prompt: "400", completion: "2000"}
}

# Colab Compute Unit billing rates for SpendJournal reservations and cost
# reconciliation (cents per CU and measured burn rate per GPU tier).
config :uplift_factory, :factory_colab,
  cents_per_cu: "10",
  gpu_rates_per_hr: %{
    "L4" => "2.33",
    "A100" => "10.50",
    "G4" => "11.20",
    "H100" => "12.00",
    "auto" => "11.20",
    "CPU" => "0.20"
  }

# The Docker Engine an environment's soundness check and baseline start their task
# containers on, by its socket, the one socket their tool may reach
# (UpliftFactory.Runner.Uv, network :containers): Docker Desktop's on this Mac, as
# `docker context inspect` gives it for its context, desktop-linux.
config :uplift_factory, :factory_docker, socket: Path.expand("~/.docker/run/docker.sock")

config :uplift_factory, UpliftFactory.Repo,
  database: "uplift_factory_disabled",
  hostname: "127.0.0.1",
  port: 1,
  pool_size: 1,
  migration_default_prefix: "uplift_factory_app"

# Each paired agent's reading from the sign-in service, kept five minutes. Older
# readings leave with the generation the collector drops every ten minutes.
config :uplift_factory, UpliftFactory.Agents.ActivityReading,
  gc_interval: :timer.minutes(10),
  max_size: 10_000

# The hosted identity wallet of each account and connected app, which never changes
# once the sign-in service has given it. One that leaves with a collected generation is asked for again.
config :uplift_factory, UpliftFactory.Agents.HostedAddress,
  gc_interval: :timer.hours(12),
  max_size: 100_000

# Background jobs live in the site's own schema, beside its tables. Queues hear
# about new jobs through Erlang process groups. Each queue holds one class of work
# (skills/elixir-stack/references/oban.md, "Queues"), so a slow or failing service
# holds up only the jobs that wait on it: `default` and `points` work on the
# database alone; `ens` and `points_chain` read a chain; `chat_responses`,
# `conversations` and `labels` ask a model; `outside_calls` makes every other call
# to another website (the notes webhook, IndexNow). `ens` keeps a crowd signing in
# at once (one lookup each, seconds long for a name with a picture) from holding up
# the Points chain reads. `factory` runs the factory's tools on this machine, one
# at a time, so each attempt at a case has the local model to itself, and holds no
# connection while a tool runs (UpliftFactory.Factory.Step,
# UpliftFactory.Factory.Attempt). Oban's Lifeline goes by time alone, over every
# queue, so it takes a job still running for one whose machine stopped only once
# no factory tool could still be running: UpliftFactory.Application.oban/1 sets it
# from the longest a factory job runs, and AshOban adds each trigger's sweep to
# `cron`.
config :uplift_factory, Oban,
  repo: UpliftFactory.Repo,
  prefix: "uplift_factory_app",
  notifier: Oban.Notifiers.PG,
  # A database job holds a connection while it runs, so `default` and `points`
  # together take 3 of the pool's 5 (UpliftFactory.DatabaseConfig) and leave 2 for
  # page requests.
  queues: [
    default: 1,
    points: 2,
    points_chain: 2,
    ens: 3,
    chat_responses: [limit: 10],
    conversations: [limit: 10],
    labels: 3,
    outside_calls: 3,
    factory: 1,
    # Parallel remote Colab VMs (isolated per-step --config & spend.json); runtime-tunable via UPLIFT_FACTORY_GPU_CONCURRENCY (1..12).
    factory_gpu: 4
  ],
  # Regents alone runs RegentPoints.TallyPeriods, the shared NFT bonus tally at each period end.
  cron: [
    crontab: [
      {"17 4 * * *", UpliftFactory.ErrorPruner},
      # Sign-in session rows no browser can still hold.
      {"43 4 * * *", UpliftFactory.Accounts.SessionPruner},
      # This release's public pages, sent to IndexNow once per release. The hourly
      # job only queues the sending, which runs in `outside_calls`, so it is
      # database work.
      {"@hourly", UpliftFactory.IndexNow, queue: :default},
      # From the Points start, the one-time points for what accounts have that has not
      # earned; once a run succeeds, no other runs that day.
      {"@hourly", RegentPoints.StartAwards},
      # One line for each kind of shared reading a producer rereads on notice.
      {"* * * * *", UpliftFactory.SharedReading.Heal, args: %{kind: "room_activity"}},
      {"* * * * *", UpliftFactory.SharedReading.Heal, args: %{kind: "points_board"}},
      # Poll external Techtree paid orders (completely inert until UPLIFT_FACTORY_SITE_URL is set).
      {"*/2 * * * *", UpliftFactory.Factory.OrderBridge, queue: :outside_calls},
      # Reap orphaned Colab VMs from write-ahead spend.json journals and retry undelivered orders.
      {"*/5 * * * *", UpliftFactory.Factory.Reconciler, queue: :outside_calls},
      # Nightly blind-reviewer calibration gauntlet & cost-aware routing audit.
      {"15 5 * * *", UpliftFactory.Epistemic.ReviewerGauntletWorker, queue: :default}
    ]
  ],
  pruner: [max_age: {7, :days}]

config :uplift_factory, :session_bootstrap_rate_limit, limit: 30, window_seconds: 300

# Agents sign in through the shared sign-in service, which checks every signed
# request (UpliftFactoryWeb.Plugs.AgentWallet), and pair with a person's account
# through the agent pairing every Regent site shares (RegentAgents). `allowed` is
# what an agent may do here in each status, as GET /api/agents/v1/whoami tells it
# and the agent guides list it: true to the routes and policies, so change it with them.
config :regent_agents,
  repo: UpliftFactory.Repo,
  pubsub: UpliftFactory.PubSub,
  notifications: UpliftFactory.Notifications,
  account: {UpliftFactory.Agents.PairedAccount, :account},
  allowed: %{
    "not_paired" => [
      "Read this site's public pages, docs and chat rooms, also with the about, docs, rooms_list, rooms_messages and rooms_message tools.",
      "Check your status here at any time.",
      "Post one message in a room as yourself.",
      "Pair with the code your person makes with Pair New Agent on their Agents page."
    ],
    "person_not_here" => [
      "Read this site's public pages, docs and chat rooms, also with the about, docs, rooms_list, rooms_messages and rooms_message tools.",
      "Check your status here at any time.",
      "Post one message in a room as yourself."
    ],
    "paired" => [
      "Read this site's public pages, docs and chat rooms, also with the about, docs, rooms_list, rooms_messages and rooms_message tools.",
      "Check your status here at any time, and check in for your person.",
      "Read, add, search, change and delete your person's notes.",
      "Post in rooms for your person, and change or delete their room messages.",
      "Search the chat rooms.",
      "Read your person's latest activity.",
      "Read your person's Points.",
      "Pin your person's notes, each pin paid with 1 USDC from your own wallet."
    ]
  },
  ash_domains: [RegentAgents],
  siwa: [url: "https://siwa.regents.sh", audience: "uplift-factory"]

# Paid actions, through the Regents payments library shared by every Regent
# site: an agent's note pin (UpliftFactory.Payments.NotePin), paid in USDC from
# its wallet on Base. The records live in the shared
# `regent_payments` schema; this site reads and writes only its own rows.
config :regent_payments,
  repo: UpliftFactory.Repo,
  site: site,
  ash_domains: [RegentPayments],
  offers: [UpliftFactory.Payments.NotePin]

# Jev picks a label for each saved note while the server has an OpenRouter key
# (UpliftFactory.Notes.Labels); the whole site asks at most daily_questions a day,
# and one person at most person_daily_questions of them.
config :uplift_factory, :note_labels,
  model: "~typesafe/jev-latest",
  daily_questions: 500,
  person_daily_questions: 50

# How often one person or agent may save each kind of writing, and how often one
# client address may post, like or search, each window (UpliftFactory.Limits). A
# guest post is one no person stands behind: an unpaired agent's one post. A like
# and a like taken back share `like`: two a second for a whole minute is more than
# anyone liking their way through a room, and every open page of the room hears
# each one, so a script toggling a like many times a second is stopped.
config :uplift_factory, :limits,
  room: [limit: 3, window_seconds: 86_400],
  poll: [limit: 3, window_seconds: 86_400],
  room_post: [limit: 10, window_seconds: 60],
  room_post_address: [limit: 30, window_seconds: 60],
  like: [limit: 120, window_seconds: 60],
  like_address: [limit: 300, window_seconds: 60],
  guest_post_address: [limit: 10, window_seconds: 3600],
  note: [limit: 30, window_seconds: 60],
  chat_message: [limit: 10, window_seconds: 60],
  dm: [limit: 300, window_seconds: 3600],
  report: [limit: 10, window_seconds: 3600],
  message: [limit: 10, window_seconds: 3600],
  message_address: [limit: 30, window_seconds: 3600],
  search_address: [limit: 300, window_seconds: 60],
  wallet_read: [limit: 30, window_seconds: 60]

# The build /capabilities.json names. Only a deployed image has one (config/runtime.exs).
config :uplift_factory, :build, %{commit: nil, release: nil}

# Which name a signed-in person is shown by when they have both: `:chosen`, the
# display name they chose, or `:ens`, their wallet's ENS name. Each site picks one.
config :uplift_factory, :name_first, :chosen

# Rate limits key on the direct peer. Production turns on Fly's client header.
config :uplift_factory, :behind_fly_proxy, false

# Metrics listen on loopback, on a port the system picks, so this site runs beside the
# other sites' local servers without taking the one port they all name in production.
config :uplift_factory, :metrics_listener, ip: {127, 0, 0, 1}, port: 0

# The engine's own measurements (memory, run queues, process counts), taken every
# 10 seconds by telemetry_poller's default poller and exported as `vm.*` metrics.
config :telemetry_poller, :default, period: 10_000

# The chains whose newest block the site's pages show, each with how often it is
# read, in milliseconds: Base, once an hour, for /showcase/figures, and again
# after a confirmed on-chain press or a press of the page's read-again icon. The
# readers run only where the site serves pages (`UpliftFactory.ChainHead`).
config :uplift_factory, :chain_heads, %{8453 => 3_600_000}

# Who reads a chain again when a person's action may have changed it
# (`UpliftFactory.ChainRefresh`).
config :uplift_factory, UpliftFactory.ChainRefresh, readers: [UpliftFactory.ChainHead]

# The chain the wallet page at /showcase/wallet sends on: Base Sepolia, a test
# network, so nothing it sends moves value.
config :uplift_factory, :wallet_chain, %{
  chain_id: 84_532,
  name: "Base Sepolia",
  rpc_url: "https://sepolia.base.org"
}

# The node the server reads each chain through, by chain id. A wallet adds a chain
# with its public `rpc_url` above; the server may read through a private node or a
# lab fork instead, and this address never reaches the browser.
config :uplift_factory, :chain_nodes, %{
  84_532 => "https://sepolia.base.org",
  8453 => "https://mainnet.base.org"
}

# A sign-in lasts 30 days: the cookie expires then, and
# `UpliftFactory.Accounts.SessionAuthority` reads this same limit.
config :uplift_factory, :session_options,
  store: :cookie,
  key: "_uplift_factory_key",
  signing_salt: "OLoeAaio",
  same_site: "Lax",
  secure: false,
  http_only: true,
  max_age: 30 * 24 * 60 * 60

# A signed agent's live feed (`GET /api/v1/feed`): how many one machine holds open
# at once, how many of those may be agents not paired with a person, and how often a
# quiet feed sends a keep-alive line. Fly's proxy closes a connection that sends
# nothing for 60 seconds.
config :uplift_factory, UpliftFactoryWeb.FeedController,
  max_open: 200,
  max_unpaired: 20,
  keep_alive_ms: 25_000

config :uplift_factory, UpliftFactoryWeb.Endpoint,
  url: [host: "localhost"],
  adapter: Bandit.PhoenixAdapter,
  render_errors: [
    formats: [
      html: UpliftFactoryWeb.ErrorHTML,
      json: UpliftFactoryWeb.ErrorJSON,
      md: UpliftFactoryWeb.ErrorMD
    ],
    layout: false
  ],
  pubsub_server: UpliftFactory.PubSub,
  live_view: [signing_salt: "RH19ZPg2"]

config :esbuild,
  version: "0.28.2",
  uplift_factory: [
    args:
      ~w(js/app.ts js/privy_bridge.tsx --bundle --splitting --format=esm --target=es2022 --outdir=../priv/static/assets/js --chunk-names=chunks/[name]-[hash] --asset-names=chunks/[name]-[hash] --external:/fonts/* --external:/images/* --alias:@=. --loader:.woff2=file --loader:.woff=file --loader:.ttf=file),
    cd: Path.expand("../assets", __DIR__),
    env: %{"NODE_PATH" => [Mix.Project.deps_path(), Mix.Project.build_path()]}
  ]

config :logger, :default_formatter,
  format: "$time $metadata[$level] $message\n",
  metadata: [:request_id, :visit, :actor, :surface, :event]

# Failed requests, pages and jobs are saved in the site's own schema and shown
# to the site's admins at /admin/errors. Only server faults are saved, with only
# where each one happened (UpliftFactory.SavedErrors), and UpliftFactory.ErrorPruner
# clears each one a week after it was last seen.
config :error_tracker,
  repo: UpliftFactory.Repo,
  otp_app: :uplift_factory,
  prefix: "uplift_factory_app",
  ignorer: UpliftFactory.SavedErrors,
  filter: UpliftFactory.SavedErrors

config :phoenix, :json_library, Jason

# Points launch is explicit: nothing earns until Sean sets the start time. The five
# start actions are approved (Sean, 13 November), so the Points page lists them.
# Every site reads the one shared regent_points schema; Regents owns its migrations.
config :regent_points,
  repo: UpliftFactory.Repo,
  pubsub: UpliftFactory.PubSub,
  accounts: UpliftFactory.Points.Accounts,
  chain_client: UpliftFactory.ChainClient,
  ash_domains: [RegentPoints],
  program_id: "regents-points-v1",
  starts_at: nil,
  approved_rules: ~w(account.activated social.x social.github social.farcaster agent.activated),
  adapters: %{
    "account.activated" => UpliftFactory.Points.AccountActivated,
    "agent.activated" => UpliftFactory.Points.PairedAgent,
    "social.farcaster" => UpliftFactory.Points.LinkedSocial,
    "social.github" => UpliftFactory.Points.LinkedSocial,
    "social.x" => UpliftFactory.Points.LinkedSocial,
    "template.first_agent_note" => UpliftFactory.Points.AgentNote
  }

# The Claude connector's sign-in, through the person's verified account
# (UpliftFactory.OAuth). Its one permission lets the app pair with the account and
# check in; nothing else. config/runtime.exs switches it on and sets its issuer
# and resource from the site's own address. Lifetimes are the library's, not set
# here: a Bearer token lives at most an hour and a refresh token 30 days
# (RegentOAuth.configure/1). A refresh token used again within 30 seconds of its
# rotation is only refused, as the app's own retry; later, it disconnects the app
# (`@refresh_grace_seconds` in RegentOAuth.Protocol).
config :uplift_factory, UpliftFactory.OAuth,
  brand: "platform",
  scope: "regent.identity.manage",
  permission: {"Pairs", "an agent identity with your account"},
  # Once paired, the app works here as that agent (UpliftFactory.OAuth.agent_scope/0).
  additional_scopes: %{
    "uplift-factory.agent" => {"Acts", "as your paired agent here, with its rights"}
  },
  never: "signs with your wallets or moves money"

# The connector's identity tools (RegentMCPAgents): which site's signers they use
# at the sign-in service, and the words a refused tool call ends with.
# config/runtime.exs switches them on with the connector and gives the key.
config :regent_mcp_agents, :config,
  audience: "uplift-factory",
  refusal:
    "Call get_identity to see where this connection stands. Not paired: ask your person for a new code from Pair New Agent on their Agents page. Asked to connect: your person connects this app to Uplift Factory again."

config :phoenix, :filter_parameters, [
  "password",
  "payment",
  "code",
  "code_verifier",
  "access_token",
  "refresh_token",
  "client_secret",
  "client_assertion",
  "id_token",
  "_csrf_token"
]

import_config "#{config_env()}.exs"

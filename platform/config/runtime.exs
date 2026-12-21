import Config

require Logger

config :uplift_factory, :privy,
  app_id: System.get_env("PRIVY_APP_ID"),
  verification_key: System.get_env("PRIVY_VERIFICATION_KEY")

# Each factory project keeps its customer's material and every run's files in its
# own workspace under this folder, outside any git checkout.
config :uplift_factory,
       :factory_workspaces,
       System.get_env("UPLIFT_FACTORY_WORKSPACES", Path.expand("~/uplift-factory-workspaces"))

# Optional bridge to a public Techtree site for automated order intake & package
# delivery (UpliftFactory.Factory.OrderBridge). Supports either a local token
# file (`UPLIFT_FACTORY_OPERATOR_TOKEN_FILE`) or a cloud secret env var
# (`UPLIFT_FACTORY_OPERATOR_TOKEN`, e.g. on Fly.io). Inert until configured.
site_url = System.get_env("UPLIFT_FACTORY_SITE_URL")
token_file = System.get_env("UPLIFT_FACTORY_OPERATOR_TOKEN_FILE")
token_env = System.get_env("UPLIFT_FACTORY_OPERATOR_TOKEN")

if is_binary(site_url) and site_url != "" and
     ((is_binary(token_file) and token_file != "") or
        (is_binary(token_env) and token_env != "")) do
  case URI.new(site_url) do
    {:ok, %URI{scheme: scheme, host: host}}
    when scheme in ["http", "https"] and host not in [nil, ""] ->
      config :uplift_factory, :factory_site_bridge, %{
        site_url: site_url,
        token_file: if(is_binary(token_file) and token_file != "", do: token_file),
        token_env:
          if(is_binary(token_env) and token_env != "", do: "UPLIFT_FACTORY_OPERATOR_TOKEN"),
        worker_id: System.get_env("UPLIFT_FACTORY_WORKER_ID") || System.get_env("FLY_MACHINE_ID"),
        path_prefix:
          System.get_env("UPLIFT_FACTORY_ORDERS_PATH_PREFIX", "/api/v1/techtree/factory/orders")
      }

    _invalid ->
      raise "UPLIFT_FACTORY_SITE_URL must be an http or https address"
  end
end

# Without its Privy settings a local server answers every page while nobody can
# sign in, so it refuses to start. A worktree holds no settings files of its own.
# Other mix tasks, such as migrations and code generation, run without them.
if config_env() == :dev and
     Phoenix.Endpoint.server?(:uplift_factory, UpliftFactoryWeb.Endpoint) do
  for name <- ~w(PRIVY_APP_ID PRIVY_VERIFICATION_KEY), System.get_env(name, "") == "" do
    raise """
    #{name} is not set, so nobody could sign in. Start the site with its settings loaded:
    direnv exec <main checkout>/platform mix phx.server
    """
  end
end

# Visit lines (UpliftFactoryWeb.VisitLog) have a handler of their own, sized for a crowd
# acting at once, which the application adds as it starts. Every other line stays on
# the default handler, whose limit of 500 a second still guards against a flood of
# errors.
config :uplift_factory, :logger, [
  UpliftFactoryWeb.VisitLog.handler(%{type: :standard_io}, Logger.default_formatter())
]

# The server reads a chain through its own node when one is set, such as a
# private node whose address carries a key, or a local copy of the chain for a
# lab run; wallets still add the public address. The wallet chain's node is
# UPLIFT_FACTORY_CHAIN_NODE_URL; Points reads NFTs through the Base one.
%{chain_id: wallet_chain_id} = Application.fetch_env!(:uplift_factory, :wallet_chain)

node_overrides =
  for {chain_id, setting} <- [
        {wallet_chain_id, "UPLIFT_FACTORY_CHAIN_NODE_URL"},
        {8453, "UPLIFT_FACTORY_BASE_NODE_URL"}
      ],
      node_url = System.get_env(setting),
      into: %{} do
    case URI.new(node_url) do
      {:ok, %URI{scheme: scheme, host: host}}
      when scheme in ["http", "https"] and host not in [nil, ""] ->
        {chain_id, node_url}

      _invalid ->
        raise "#{setting} must be an http or https address"
    end
  end

config :uplift_factory,
       :chain_nodes,
       Map.merge(Application.fetch_env!(:uplift_factory, :chain_nodes), node_overrides)

# The Privy accounts that run this site, comma separated (config/config.exs).
if admins = System.get_env("REGENT_CREDITS_ADMINS") do
  admins = admins |> String.split(",", trim: true) |> Enum.map(&String.trim/1)
  config :uplift_factory, :admins, admins
  config :regent_agents, admins: admins
end

# Payments in USDC are verified and settled by Coinbase's hosted x402
# facilitator, whose address is public. CDP_API_KEY_ID and CDP_API_KEY_SECRET
# are its credentials; without them the site still starts, and a payment
# answers that the payment service can't be reached.
config :regent_payments, RegentPayments.Facilitator,
  url: X402.Facilitator.Auth.CDP.facilitator_url(),
  auth:
    (case {System.get_env("CDP_API_KEY_ID"), System.get_env("CDP_API_KEY_SECRET")} do
       {id, secret} when id not in [nil, ""] and secret not in [nil, ""] ->
         {X402.Facilitator.Auth.CDP, api_key_id: id, api_key_secret: secret}

       _absent ->
         nil
     end)

# The Regents wallet on Base that paid actions are paid into. Until it is set,
# an agent's pin answers that paid pins are not set up here.
config :uplift_factory, :payments_wallet_address, System.get_env("PAYMENTS_WALLET_ADDRESS")

# Agents' signed requests are checked by this sign-in service instead, such as one
# running on this machine.
broker_url = System.get_env("UPLIFT_FACTORY_SIWA_BROKER_URL")

if broker_url do
  config :regent_agents, :siwa, url: broker_url, audience: "uplift-factory"
end

# The Claude connector, behind one switch (UpliftFactory.OAuth.enabled?/0): its
# sign-in under /oauth and /.well-known/oauth-*, its identity tools at /mcp
# (UpliftFactory.Agents.Connection), Claude in the pairing box and the Claude guide at
# /agents/claude, which /agents, the sitemap, /llms.txt and /agents.md then name.
# Anything but "true" leaves all of it off. Switch it on only after the
# migrations have run. The connector's identities are held by the same sign-in
# service, asked with this site's own key there.
claude_connector? = System.get_env("UPLIFT_FACTORY_CLAUDE_CONNECTOR_ENABLED") == "true"

hosted_signing_key = System.get_env("SIWA_HOSTED_SIGNING_KEY")

if claude_connector? and
     not (is_binary(hosted_signing_key) and
            Regex.match?(~r/\A[A-Za-z0-9_-]{32,}\z/, hosted_signing_key)) do
  raise "UPLIFT_FACTORY_CLAUDE_CONNECTOR_ENABLED is true, so SIWA_HOSTED_SIGNING_KEY must be " <>
          "this site's hosted signing key from the sign-in service: 32 or more letters, " <>
          "digits, - or _"
end

# The connector's sign-in answers at the site's own address and its MCP address
# is under it: https://PHX_HOST in production, the endpoint's own address
# elsewhere. Each code and token has these written on it as it is issued, and one
# whose values differ from the running site's is refused (docs/oauth-reference.md).
site_url =
  if config_env() == :prod do
    case String.trim(System.get_env("PHX_HOST", "")) do
      "" -> nil
      host -> "https://" <> host
    end
  else
    url = Application.fetch_env!(:uplift_factory, UpliftFactoryWeb.Endpoint)[:url]
    URI.to_string(%URI{scheme: url[:scheme] || "http", host: url[:host], port: url[:port]})
  end

config :uplift_factory, UpliftFactory.OAuth,
  enabled?: claude_connector?,
  issuer: site_url,
  resource: site_url && site_url <> "/mcp"

config :regent_mcp_agents, :config,
  enabled?: claude_connector?,
  hosted_signer: [
    base_url: broker_url || Application.fetch_env!(:regent_agents, :siwa)[:url],
    key: hosted_signing_key
  ]

# Claude is offered in the pairing box, and accepted by the pair request, only
# while its connector is on.
config :regent_agents, hosted_pairing: if(claude_connector?, do: [:claude], else: [])

# This site's own key for reading what paired agents have done from the sign-in
# service (RegentAgents.Activity).
config :regent_agents, :activity_read_token, System.get_env("SIWA_ACTIVITY_READ_TOKEN")

# Each saved note is posted to this address when it is set (UpliftFactory.Notes.Webhook).
if webhook_url = System.get_env("UPLIFT_FACTORY_NOTES_WEBHOOK_URL") do
  case URI.new(webhook_url) do
    {:ok, %URI{scheme: scheme, host: host}}
    when scheme in ["http", "https"] and host not in [nil, ""] ->
      config :uplift_factory, :notes_webhook_url, webhook_url

    _invalid ->
      raise "UPLIFT_FACTORY_NOTES_WEBHOOK_URL must be an http or https address"
  end
end

# Search engines that read IndexNow hear about this site's new and changed public
# pages when this key is set (UpliftFactory.IndexNow). It is public: the site serves it.
if indexnow_key = System.get_env("UPLIFT_FACTORY_INDEXNOW_KEY") do
  unless Regex.match?(~r/\A[a-zA-Z0-9-]{8,128}\z/, indexnow_key),
    do: raise("UPLIFT_FACTORY_INDEXNOW_KEY must be 8 to 128 letters, digits or dashes")

  config :uplift_factory, :indexnow_key, indexnow_key
end

# Each sign-in reads the wallet's ENS name from Ethereum mainnet while this
# endpoint is set (UpliftFactory.Accounts.EnsIdentity).
if ethereum_read_rpc_url = System.get_env("ETHEREUM_READ_RPC_URL") do
  case URI.new(ethereum_read_rpc_url) do
    {:ok, %URI{scheme: "https", host: host}} when host not in [nil, ""] ->
      config :uplift_factory, :ethereum_read_rpc_url, ethereum_read_rpc_url

    _invalid ->
      raise "ETHEREUM_READ_RPC_URL must be an https address"
  end
end

# Jev labels saved notes while this key is set (UpliftFactory.Notes.Labels).
if openrouter_key = System.get_env("OPENROUTER_API_KEY") do
  config :regent_jev, api_key: openrouter_key
end

# A local stand-in for OpenRouter's decisions endpoint, so development makes no paid call.
if jev_endpoint = System.get_env("OPENROUTER_DECISIONS_URL") do
  case URI.new(jev_endpoint) do
    {:ok, %URI{scheme: scheme, host: host}}
    when scheme in ["http", "https"] and host not in [nil, ""] ->
      config :regent_jev, endpoint: jev_endpoint

    _invalid ->
      raise "OPENROUTER_DECISIONS_URL must be an http or https address"
  end
end

# Production must say out loud whether the product surfaces are open, and any
# value but "on" or "off" stops the boot.
app_surfaces? =
  case {config_env(), System.get_env("UPLIFT_FACTORY_APP_SURFACES")} do
    {:prod, nil} -> raise ~s(UPLIFT_FACTORY_APP_SURFACES must be set to "on" or "off")
    {_env, setting} when setting in [nil, "on"] -> true
    {_env, "off"} -> false
    {_env, other} -> raise ~s(UPLIFT_FACTORY_APP_SURFACES must be "on" or "off", got "#{other}")
  end

config :uplift_factory, :app_surfaces, app_surfaces?

Logger.info("App surfaces #{if app_surfaces?, do: "enabled", else: "disabled"}")

# The showcase pages, the motion lab and the build skills (UpliftFactoryWeb.Showcase).
# Production must choose "public" (the hosted demo) or "off" (a new site), and any
# other value stops the boot. Development is "local" unless told otherwise.
showcase =
  case {config_env(), System.get_env("UPLIFT_FACTORY_SHOWCASE")} do
    {:prod, "public"} -> :public
    {:prod, "off"} -> :off
    {:prod, _setting} -> raise ~s(UPLIFT_FACTORY_SHOWCASE must be set to "public" or "off")
    {_env, setting} when setting in [nil, "local"] -> :local
    {_env, "public"} -> :public
    {_env, "off"} -> :off
    {_env, _setting} -> raise ~s(UPLIFT_FACTORY_SHOWCASE must be "local", "public" or "off")
  end

config :uplift_factory, :showcase, showcase

Logger.info("Showcase #{showcase}")

migrating? = System.get_env("UPLIFT_FACTORY_RELEASE_COMMAND") == "migrate"

database_config =
  if config_env() == :prod and migrating?,
    do: UpliftFactory.DatabaseConfig.release_config!(),
    else: UpliftFactory.DatabaseConfig.runtime_config!(config_env())

config :uplift_factory, UpliftFactory.Repo, database_config

# A developer's machine on the remote database (UpliftFactory.DatabaseConfig.remote?/0)
# runs no job queue and no Oban plugin, so the serving machines alone run the site's
# jobs, and its server starts only when it listens on this machine alone.
if config_env() == :dev and UpliftFactory.DatabaseConfig.remote?() do
  listeners =
    :uplift_factory
    |> Application.fetch_env!(UpliftFactoryWeb.Endpoint)
    |> Keyword.take([:http, :https])

  unless Enum.all?(listeners, fn {_scheme, options} -> options[:ip] == {127, 0, 0, 1} end),
    do: raise("On the remote database the server listens on 127.0.0.1 alone (config/dev.exs)")

  config :uplift_factory, Oban, queues: false, plugins: false
end

# On this machine's own database each factory command is an engine of its own, so
# Oban's notices go through the database: a pause or cancel given in one reaches the
# job another follows and the attempt it runs (Mix.UpliftFactory.Command).
if config_env() == :dev and not UpliftFactory.DatabaseConfig.remote?() do
  config :uplift_factory, Oban, notifier: Oban.Notifiers.Postgres
end

# Runtime-configurable parallel Colab GPU concurrency (`UPLIFT_FACTORY_GPU_CONCURRENCY`, clamped 1..12).
# Leaves `:factory` pinned at 1 for local Ollama/Docker safety and never re-enables queues when
# `queues: false` (e.g. dev pointed at the remote database).
case System.get_env("UPLIFT_FACTORY_GPU_CONCURRENCY") do
  raw when is_binary(raw) and raw != "" ->
    case Integer.parse(String.trim(raw)) do
      {parsed, ""} when parsed >= 1 ->
        clamped = min(max(parsed, 1), 12)
        oban_cfg = Application.get_env(:uplift_factory, Oban, [])

        case Keyword.get(oban_cfg, :queues) do
          queues when is_list(queues) ->
            config :uplift_factory, Oban, queues: Keyword.put(queues, :factory_gpu, clamped)

          _disabled ->
            :ok
        end

      _invalid ->
        raise "UPLIFT_FACTORY_GPU_CONCURRENCY must be an integer between 1 and 12, got: #{inspect(raw)}"
    end

  _unset ->
    :ok
end

unless migrating? do
  config :uplift_factory,
         UpliftFactory.Notifications,
         UpliftFactory.DatabaseConfig.notifications_config!(config_env())
end

if config_env() == :prod do
  config :uplift_factory, :session_options, secure: true, http_only: true

  # One JSON object a line, which Fly Sentinel reads, carrying only the visit
  # fields (UpliftFactoryWeb.VisitLog), from both handlers. Release commands write the
  # same shape.
  json = LoggerJSON.Formatters.Basic.new(metadata: UpliftFactoryWeb.VisitLog.fields())
  config :logger, :default_handler, formatter: json

  config :uplift_factory, :logger, [
    UpliftFactoryWeb.VisitLog.handler(%{type: :standard_io}, json)
  ]

  unless migrating? do
    host = String.trim(System.fetch_env!("PHX_HOST"))
    secret_key_base = System.fetch_env!("SECRET_KEY_BASE")

    if host == "", do: raise("PHX_HOST must not be empty")
    if byte_size(secret_key_base) < 64, do: raise("SECRET_KEY_BASE must be at least 64 bytes")

    config :uplift_factory, UpliftFactoryWeb.Endpoint,
      server: true,
      url: [host: host, port: 443, scheme: "https"],
      http: [
        ip: {0, 0, 0, 0, 0, 0, 0, 0},
        port: String.to_integer(System.get_env("PORT", "4000"))
      ],
      secret_key_base: secret_key_base

    # The commit the image was built from, and the tag of the Fly image this
    # machine runs (the part after the registry path and app name).
    config :uplift_factory, :build, %{
      commit: System.fetch_env!("SOURCE_COMMIT"),
      release: "FLY_IMAGE_REF" |> System.fetch_env!() |> String.split(":") |> List.last()
    }
  end
end

# The operator certifies this personal account's T4 maximum billable lifetime,
# all-in maximum rate and expiry. An absent certificate permits no allocation.
if policy = System.get_env("UPLIFT_FACTORY_SKILLS_COLAB_POLICY") do
  config :uplift_factory, :skills_colab_policy, Jason.decode!(policy)
end

if image = System.get_env("UPLIFT_FACTORY_MANAGED_HARBOR_IMAGE") do
  config :uplift_factory, :managed_harbor_image, image
end

if policies = System.get_env("UPLIFT_FACTORY_MANAGED_MODEL_COLAB_POLICIES") do
  config :uplift_factory, :managed_model_colab_policies, Jason.decode!(policies)
end

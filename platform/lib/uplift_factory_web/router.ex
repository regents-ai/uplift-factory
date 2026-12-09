defmodule UpliftFactoryWeb.Router do
  @moduledoc "Every route, with the pipeline and live session that admit it."
  use UpliftFactoryWeb, :router
  use ErrorTracker.Web, :router

  alias UpliftFactoryWeb.{ContentSecurityPolicy, Live.Session, Showcase}

  # The policy is built by ContentSecurityPolicy; Sobelow cannot evaluate its value.
  # sobelow_skip ["Config.CSP"]
  pipeline :browser do
    plug :accepts, ["html"]
    plug :fetch_session
    plug :enforce_session_authority
    plug :fetch_live_flash
    plug UpliftFactoryWeb.Plugs.Theme
    plug UpliftFactoryWeb.Plugs.Panels
    plug :put_root_layout, html: {UpliftFactoryWeb.Layouts, :root}
    plug UpliftFactoryWeb.Plugs.LaunchGate
    plug :protect_from_forgery

    # These pages can start sign-in.
    plug :put_secure_browser_headers, %{
      "content-security-policy" => ContentSecurityPolicy.sign_in()
    }
  end

  pipeline :api do
    plug :accepts, ["json"]
    plug UpliftFactoryWeb.Plugs.LaunchGate
  end

  # The health read and the documents' JSON, open like the pages they mirror.
  pipeline :open_api do
    plug :accepts, ["json"]
  end

  # The Claude connector's sign-in (UpliftFactory.OAuth). API credentials never use
  # cookies; consent uses the verified browser and CSRF pipeline. The resource's
  # metadata also answers under its /mcp path, where RFC 9728 places it.
  scope "/", UpliftFactoryWeb do
    pipe_through :api
    get "/.well-known/oauth-protected-resource", OAuthController, :resource_metadata
    get "/.well-known/oauth-protected-resource/mcp", OAuthController, :resource_metadata
    get "/.well-known/oauth-authorization-server", OAuthController, :server_metadata
    post "/oauth/register", OAuthController, :register, log: false
    post "/oauth/token", OAuthController, :token, log: false
    post "/oauth/revoke", OAuthController, :revoke, log: false
  end

  scope "/oauth", UpliftFactoryWeb do
    pipe_through :browser
    get "/authorize", OAuthController, :authorize, log: false
    post "/authorize", OAuthController, :approve, log: false
    get "/connections", OAuthController, :connections, log: false
    post "/connections/revoke", OAuthController, :revoke_connection, log: false
  end

  # The hosted MCP server: AshAi runs the tools the capabilities list as hosted
  # (`UpliftFactoryWeb.Capabilities.hosted_tools/0`), each as its Ash action with its
  # policies. McpAgent admits the request first: POST /mcp alone, JSON, one call,
  # no query string and no page from another site; then an agent signing with its
  # wallet or an app connected with a Bearer token from the sign-in above, never
  # neither. A connected app whose identity is paired calls as that agent. So
  # AshAi's own origin check takes whatever McpAgent let through.
  # A tool's input is checked as its action takes it, and refused with the code
  # HTTP gives (`UpliftFactoryWeb.ToolErrors.check_input/3`). No session, cookie or
  # CSRF token is read. Each account has its own budget here; the endpoint counts
  # each address first. Nothing is kept between requests. Tool calls carry pairing
  # codes, so nothing is logged. There is no `:accepts`: the endpoint already answers
  # /mcp in JSON, so a GET for an event stream hears McpAgent's 405, not a 406.
  pipeline :mcp do
    plug UpliftFactoryWeb.Plugs.LaunchGate
    plug UpliftFactoryWeb.Plugs.McpAgent
  end

  scope "/" do
    pipe_through :mcp

    forward "/mcp",
            AshAi.Mcp.Router,
            [
              otp_app: :uplift_factory,
              tools: UpliftFactoryWeb.Capabilities.hosted_tools(),
              mcp_name: "uplift_factory",
              instructions:
                "Uplift Factory, where people keep notes, talk in rooms and pair the agents that work for them. " <>
                  "Every call is signed by an agent's own wallet, or carries the token of an app a person connected " <>
                  "to their account here. An agent reads a room with rooms_messages and posts with rooms_post, " <>
                  "and leaves a private message for the site's team with messages_leave; " <>
                  "regents mcp --site #{Application.compile_env!(:uplift_factory, :site)} signs each call for it. A connected app keeps one Regents identity: call " <>
                  "register_identity, then get_identity. If it is not paired, call pair_identity with the one-use " <>
                  "code your person gives you, your name and your harness, and call check_in so your person sees " <>
                  "you are active. Once paired, you work here as that agent: the room tools are yours as they are " <>
                  "any paired agent's. Never ask for a password, a private key or a wallet signature.",
              list_ttl_ms: 0,
              read_ttl_ms: 0,
              cache_scope: "private",
              allowed_origins: &is_binary/1,
              tool_argument_transformer: &UpliftFactoryWeb.ToolErrors.check_input/3
            ],
            log: false
  end

  # An agent's request, signed with its wallet; the signature is its only sign-in.
  pipeline :agent_api do
    plug :accepts, ["json"]
    plug UpliftFactoryWeb.Plugs.LaunchGate
    plug UpliftFactoryWeb.Plugs.AgentWallet
  end

  # The profile API's owner: the person signed in here, with the forms token on a
  # change, or the person a paired agent acts for (UpliftFactoryWeb.Plugs.ProfileOwner).
  pipeline :profile_owner do
    plug UpliftFactoryWeb.Plugs.ProfileOwner
  end

  # A signed agent's live feed: the agent pipeline with no `:accepts`, since the
  # answer is an event stream, which a JSON-only door would refuse.
  pipeline :agent_feed do
    plug UpliftFactoryWeb.Plugs.LaunchGate
    plug UpliftFactoryWeb.Plugs.AgentWallet
  end

  # The saved errors: the site's admins only (RegentPrivy.Owners). The check runs
  # before anything else answers, so anyone else gets exactly what a missing page
  # gives the same request; an admin's page then gets its formats, its headers and a
  # policy carrying this request's nonce (UpliftFactoryWeb.ErrorsAdmin).
  # The policy is built by ContentSecurityPolicy; Sobelow cannot evaluate its value.
  # sobelow_skip ["Config.CSP"]
  pipeline :errors_admin do
    plug :fetch_session
    plug :enforce_session_authority
    plug RegentPrivy.Owners, sign_in: UpliftFactoryWeb.ErrorsAdmin, router: __MODULE__
    plug :accepts, ["html"]
    plug :protect_from_forgery

    plug :put_secure_browser_headers, %{
      "content-security-policy" => ContentSecurityPolicy.reading(),
      "referrer-policy" => "no-referrer"
    }

    plug UpliftFactoryWeb.ErrorsAdmin
  end

  # The team's own pages after the admin check above: the site's page frame.
  pipeline :admin_page do
    plug :fetch_live_flash
    plug UpliftFactoryWeb.Plugs.Theme
    plug :put_root_layout, html: {UpliftFactoryWeb.Layouts, :root}
  end

  defp enforce_session_authority(conn, _opts),
    do: UpliftFactoryWeb.PrivySessionController.enforce_authority(conn)

  # The showcase setting guards every page below (UpliftFactoryWeb.Showcase).
  pipeline :showcase do
    plug Showcase, :pages
  end

  pipeline :wallet_lab do
    plug Showcase, :lab
  end

  pipeline :motion_lab do
    plug Showcase, :motion_lab
  end

  # The showcase pages are HTML; only the catalog also answers JSON. Each pipeline
  # negotiates its formats first, so a refusal carries no page headers, and sends
  # the headers of a page that can start sign-in.
  @showcase_headers %{"content-security-policy" => ContentSecurityPolicy.sign_in()}

  # The policy is built by ContentSecurityPolicy; Sobelow cannot evaluate its value.
  # sobelow_skip ["Config.CSP"]
  pipeline :showcase_browser do
    plug :accepts, ["html"]
    plug :showcase_page
    plug :put_secure_browser_headers, @showcase_headers
  end

  # The policy is built by ContentSecurityPolicy; Sobelow cannot evaluate its value.
  # sobelow_skip ["Config.CSP"]
  pipeline :showcase_catalog do
    plug :accepts, ["html", "json"]
    plug :showcase_page
    plug :put_secure_browser_headers, @showcase_headers
  end

  # The browser pipeline without the launch gate: the showcase is open or absent.
  pipeline :showcase_page do
    plug :fetch_session
    plug :enforce_session_authority
    plug :fetch_live_flash
    plug UpliftFactoryWeb.Plugs.Theme
    plug :put_root_layout, html: {UpliftFactoryWeb.Layouts, :root}
    plug :protect_from_forgery
  end

  # The catalog also frames its own preview, so its policy replaces the one above.
  # The policy is built by ContentSecurityPolicy; Sobelow cannot evaluate its value.
  # sobelow_skip ["Config.CSP"]
  pipeline :framed_preview do
    plug :put_secure_browser_headers, %{
      "content-security-policy" => ContentSecurityPolicy.showcase()
    }
  end

  scope "/showcase", UpliftFactoryWeb.Showcase do
    pipe_through [:showcase, :showcase_catalog, :framed_preview]
    get "/catalog", CatalogController, :show
    get "/style.css", CatalogController, :style
  end

  scope "/showcase", UpliftFactoryWeb do
    pipe_through [:showcase, :showcase_browser, :framed_preview]

    live_session :showcase_catalog,
      session: {Session, :render_context, []},
      on_mount: [{Showcase, :pages}, {Session, :load_human}] do
      live "/", ShowcaseLive, :index
      live "/preview", ShowcaseLive, :preview
    end
  end

  scope "/showcase", UpliftFactoryWeb do
    pipe_through [:showcase, :showcase_browser]

    live_session :showcase,
      session: {Session, :render_context, []},
      on_mount: [{Showcase, :pages}, {Session, :load_human}] do
      live "/privy", PrivyShowcaseLive, :index
      live "/wallet", WalletShowcaseLive, :index
      live "/payments", PaymentsShowcaseLive, :index
      live "/funds", FundsShowcaseLive, :index
      live "/discussion", DiscussionShowcaseLive, :index
      live "/figures", FiguresShowcaseLive, :index
      live "/grammar", GrammarShowcaseLive, :nouns
      live "/grammar/verbs", GrammarShowcaseLive, :verbs
      live "/grammar/layers", GrammarShowcaseLive, :layers
    end
  end

  scope "/showcase", UpliftFactoryWeb do
    pipe_through [:wallet_lab, :showcase_browser]

    live_session :wallet_lab,
      session: {Session, :render_context, []},
      on_mount: [{Showcase, :lab}, {Session, :load_human}] do
      live "/onchain", OnchainShowcaseLive, :index
    end
  end

  scope "/", UpliftFactoryWeb do
    get "/healthz", HealthController, :show
    get "/openapi.json", PublicPagesController, :openapi
    get "/api-contract.openapiv3.yaml", PublicPagesController, :api_contract
    get "/sitemap.xml", PublicPagesController, :sitemap
    get "/robots.txt", PublicPagesController, :robots
    get "/llms.txt", PublicPagesController, :llms
    get "/agents.md", PublicPagesController, :agents
    get "/skill.md", PublicPagesController, :skill_guide
    get "/agents/:agent/skill.md", PublicPagesController, :agent_skill_guide
    get "/capabilities.json", PublicPagesController, :capabilities
    get "/.well-known/security.txt", PublicPagesController, :security
    get "/indexnow-key.txt", PublicPagesController, :indexnow_key
    get "/.well-known/api-catalog", PublicPagesController, :api_catalog
  end

  # The build skills and the agent guide (UpliftFactoryWeb.AgentSkills).
  scope "/", UpliftFactoryWeb do
    pipe_through :showcase
    get "/build/skill.md", PublicPagesController, :build_skill
    get "/.well-known/agent-skills/*path", PublicPagesController, :agent_skill
  end

  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :open_api
    get "/health", HealthController, :status
    get "/about", PublicPagesController, :document, assigns: %{document: "/about"}
    get "/docs", PublicPagesController, :document, assigns: %{document: "/docs"}
  end

  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :api
    get "/sites/:site/tools", SiteToolsController, :tools
    get "/siwa/help", SiteToolsController, :siwa_help
    post "/notes/list", NotesController, :index
    post "/notes", NotesController, :create
    get "/notes/:id", NotesController, :show
    patch "/notes/:id", NotesController, :update
    delete "/notes/:id", NotesController, :delete
    get "/rooms", RoomsController, :index
    get "/rooms/:room/messages", RoomsController, :messages
    get "/rooms/:room/messages/:id", RoomsController, :message
    get "/polls", PollsController, :index
    get "/polls/:poll", PollsController, :show
  end

  # The person's own shared profile (RegentIdentity.HTTP), for its owner.
  scope "/api/v1" do
    pipe_through [:api, :profile_owner]
    forward "/profile", RegentIdentity.HTTP
  end

  # An agent pairs with the person who gave it a code, and checks in; both are
  # signed, and RegentAgents.HTTP checks each signature itself.
  scope "/api/agents" do
    pipe_through :api
    forward "/v1", RegentAgents.HTTP
  end

  scope "/api/v1" do
    pipe_through :agent_api
    post "/rooms", UpliftFactoryWeb.RoomsController, :create
    patch "/rooms/:room", UpliftFactoryWeb.RoomsController, :topic
    post "/rooms/:room/messages", UpliftFactoryWeb.RoomsController, :post
    patch "/rooms/:room/messages/:id", UpliftFactoryWeb.RoomsController, :update
    delete "/rooms/:room/messages/:id", UpliftFactoryWeb.RoomsController, :delete
    post "/rooms/:room/messages/:id/like", UpliftFactoryWeb.RoomsController, :like
    delete "/rooms/:room/messages/:id/like", UpliftFactoryWeb.RoomsController, :unlike
    post "/rooms/:room/messages/:id/report", UpliftFactoryWeb.RoomsController, :report
    post "/messages/:topic", UpliftFactoryWeb.MessagesController, :leave
    post "/polls", UpliftFactoryWeb.PollsController, :create
    post "/polls/:poll/vote", UpliftFactoryWeb.PollsController, :vote
    post "/polls/:poll/end", UpliftFactoryWeb.PollsController, :end_poll
    get "/agents/me", UpliftFactoryWeb.AgentsController, :profile
    patch "/agents/me", UpliftFactoryWeb.AgentsController, :edit_profile
  end

  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :agent_feed
    get "/feed", FeedController, :show
  end

  # After /agents/me, so "me" never reads as an agent's id.
  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :api
    get "/agents/:id", AgentsController, :show
  end

  # What only a paired agent does: search, pins and label ratings on its
  # person's notes, their Points, reading their activity and marking
  # it read, room search, and mutes.
  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :api
    post "/rooms/search", PairedAgentController, :search_rooms
    get "/mutes", PairedAgentController, :mutes
    post "/mutes", PairedAgentController, :add_mute
    delete "/mutes/:id", PairedAgentController, :remove_mute
    get "/account/points", PairedAgentController, :points
    post "/activity", PairedAgentController, :activity
    post "/activity/read", PairedAgentController, :mark_activity_read
    post "/notes/search", PairedAgentController, :search_notes
    get "/notes/:id/pin-price", PairedAgentController, :pin_price
    post "/notes/:id/pin", PairedAgentController, :pin_note
    post "/notes/:id/unpin", PairedAgentController, :unpin_note
    post "/notes/:id/archive", PairedAgentController, :archive_note
    post "/notes/:id/unarchive", PairedAgentController, :unarchive_note
    post "/note-labels/:id/report", PairedAgentController, :report_label
  end

  # Public machine-readable recipe catalog (Prime Intellect /api/v1/recipes schema v2 compatible).
  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :open_api
    get "/recipes", RecipesController, :index
    get "/recipes/:org/:name", RecipesController, :show
  end

  # A paired agent's direct messages, as its person has them on /dms.
  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :api
    get "/dms", DmsController, :index
    get "/dms/blocked", DmsController, :blocked
    post "/dms", DmsController, :open
    post "/dms/:conversation/history", DmsController, :history
    post "/dms/:conversation/messages", DmsController, :send_message
    post "/dms/:conversation/block", DmsController, :block
    post "/dms/:conversation/unblock", DmsController, :unblock
  end

  # A paired agent's chats with the assistant, as its person has them on /chat.
  scope "/api/v1", UpliftFactoryWeb do
    pipe_through :api
    get "/chat", ChatController, :index
    post "/chat/messages", ChatController, :send_message
    post "/chat/:conversation/history", ChatController, :history
  end

  scope "/", UpliftFactoryWeb do
    pipe_through :browser

    live_session :home, session: {Session, :render_context, []} do
      live "/", HomeLive, :home
    end

    get "/too-many-pages", TooManyPagesController, :show

    get "/auth/csrf", PrivySessionController, :csrf
    post "/auth/privy/failure", PrivySessionController, :failure
    post "/visit-log", VisitLogController, :create, log: false
    post "/auth/privy/session", PrivySessionController, :create
    get "/auth/session", PrivySessionController, :show
    delete "/auth/privy/session", PrivySessionController, :delete

    live_session :product_shell,
      session: {Session, :render_context, []},
      on_mount: [UpliftFactoryWeb.Live.LaunchGateHook, {Session, :load_human}] do
      live "/app", ShellLive, :app
      live "/app/activity", ShellLive, :activity
      live "/notes", ShellLive, :notes
      live "/rooms/:room", ShellLive, :room
      live "/dms", ShellLive, :dms
      live "/dms/:conversation_id", ShellLive, :dm
      live "/polls", ShellLive, :polls
      live "/polls/:poll_id", ShellLive, :poll
      live "/chat", ShellLive, :chat
      live "/chat/:conversation_id", ShellLive, :conversation
      live "/design", ShellLive, :design
      live "/account", ShellLive, :account
      live "/account/agents", ShellLive, :account_agents
      live "/account/points", ShellLive, :points
      live "/account/wallets", ShellLive, :wallets
      live "/account/connections", ShellLive, :connections
      live "/pair", ShellLive, :pair
      # The reading pages (UpliftFactoryWeb.Components.Reading).
      live "/agents", ShellLive, :agents
      live "/agents/:agent", ShellLive, :agent
      live "/docs", ShellLive, :docs
      live "/changelog", ShellLive, :changelog
      live "/about", ShellLive, :about
      live "/privacy", ShellLive, :privacy
      live "/terms", ShellLive, :terms

      scope "/" do
        pipe_through :showcase
        live "/skills", ShellLive, :skills
      end
    end
  end

  scope "/admin" do
    pipe_through :errors_admin

    error_tracker_dashboard("/errors",
      on_mount: [{RegentPrivy.Owners, UpliftFactoryWeb.ErrorsAdmin}],
      csp_nonce_assign_key: %{script: :csp_nonce, style: :csp_nonce}
    )
  end

  scope "/admin", UpliftFactoryWeb do
    pipe_through [:errors_admin, :admin_page]

    live_session :admin,
      session: {Session, :render_context, []},
      on_mount: [
        {RegentPrivy.Owners, UpliftFactoryWeb.ErrorsAdmin},
        {UpliftFactoryWeb.ErrorsAdmin, :admin}
      ] do
      live "/messages", AdminMessagesLive, :index
      live "/factory", AdminFactoryLive, :index
      live "/epistemic", AdminEpistemicLive, :index
    end
  end

  # The motion lab: public once the site opens, unless the showcase is off.
  scope "/", UpliftFactoryWeb do
    pipe_through [:motion_lab, :browser]

    live_session :motion_lab,
      session: {Session, :render_context, []},
      on_mount: [{Showcase, :motion_lab}, UpliftFactoryWeb.Live.LaunchGateHook] do
      live "/animations", AnimationsLive, :index
      live "/animations/crown", CrownLive, :index
      live "/animations/cube", WorldCubeLive, :index
      live "/animations/foil", FoilCardsLive, :index
      live "/animations/buttons", SiteButtonsLive, :index
      live "/animations/twin-cube", TwinCubeLive, :index
      live "/animations/keyfleet", KeyfleetHeroLive, :index
      live "/animations/header-footer", HeaderFooterLive, :short
      live "/animations/header-footer/long", HeaderFooterLive, :long
      live "/animations/harbour", HarbourLive, :index
      live "/animations/harbour/:place", HarbourLive, :place
      live "/animations/wonders", WondersLive, :index
      live "/animations/swarm-city", SwarmCityLive, :index
      live "/animations/swarm-city/:place", SwarmCityLive, :place
      live "/animations/datascape", DatascapeLive, :index
      live "/animations/frosted-glass", FrostedGlassLive, :index
      live "/animations/menu", MenuLabLive, :index
      live "/animations/parts", PartsLabLive, :index
      live "/animations/value", ValueLabLive, :index
      live "/animations/ask", AskLabLive, :index
      live "/animations/glow", GlowLabLive, :index
      live "/animations/ink", InkLabLive, :index
      live "/animations/grain", GrainLabLive, :index
      live "/animations/cards", CardsLabLive, :index
      live "/animations/particles", ParticlesLabLive, :index
      live "/animations/cells", CellsLabLive, :index
    end
  end
end

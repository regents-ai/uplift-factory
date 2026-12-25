defmodule UpliftFactory.MixProject do
  use Mix.Project

  # Shared Regent libraries, each pinned to one published commit. To move a pin,
  # change its ref and run `mix deps.update <name>`.
  @elixir_utils "https://github.com/regents-ai/elixir-utils.git"
  @elixir_utils_ref "d06bbc9f12919126386667dd74f3af7b63795e0d"
  @design_system "https://github.com/regents-ai/design-system.git"
  @design_system_ref "e5f2bb483a47e39d269bdbdeab9302162468005f"

  def project do
    [
      app: :uplift_factory,
      version: "0.1.0",
      elixir: "~> 1.20",
      elixirc_paths: ["lib"],
      start_permanent: false,
      aliases: aliases(),
      deps: deps(),
      compilers: [:ash_signals, :phoenix_live_view] ++ Mix.compilers(),
      listeners: [Phoenix.CodeReloader],
      usage_rules: usage_rules()
    ]
  end

  def application do
    [
      mod: {UpliftFactory.Application, []},
      extra_applications: [:logger, :runtime_tools]
    ]
  end

  defp deps do
    [
      # regent_mcp_agents names regent_oauth, regent_agents and regent_agent_access
      # by sibling paths; these pins replace them.
      {:regent_oauth,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "oauth", override: true},
      # Boruta 2.3.9 with the token ownership fix from upstream PR 87 (EEF-CVE-2026-49758).
      {:boruta,
       git: "https://github.com/regents-ai/regents.git",
       ref: "ac8a06b866b8dd85cf0d199d3d25ae34ff84d2d8",
       depth: 1,
       override: true},
      # The Claude connector's identity tools at /mcp (UpliftFactory.Agents.Connection).
      {:regent_mcp_agents, git: @elixir_utils, ref: @elixir_utils_ref, sparse: "mcp_agents"},
      {:lumis, "~> 0.10"},
      {:req_llm, "~> 1.33"},
      {:castore, "~> 1.0"},
      {:phoenix, "~> 1.8.19"},
      {:phoenix_live_reload, "~> 1.7", only: :dev},
      {:phoenix_live_view, "~> 1.2.18", override: true},
      {:ash, "~> 3.42"},
      # ash_postgres at its v2.16.0 tag, which carries #910: upserts use the
      # repo's prefix, which picks each site's schema on the shared database. It
      # stands in for the Hex release that ash_money and ash_double_entry ask for.
      {:ash_postgres,
       git: "https://github.com/ash-project/ash_postgres.git",
       ref: "e36aa20a9f000f3f3bd89b0816fa9460156cb13c",
       override: true},
      {:ash_phoenix, "~> 2.3.27"},
      {:oban, "~> 2.24"},
      {:nebulex, "~> 3.1"},
      {:nebulex_local, "~> 3.1"},
      {:ash_oban, "~> 0.10.3"},
      # The factory's chain of steps for each job (UpliftFactory.Factory.Job).
      {:ash_state_machine, "~> 0.3.1"},
      # Runs each factory tool as an OS process that dies with the job running it
      # (UpliftFactory.Runner.Uv).
      {:muontrap, "~> 2.1"},
      {:ash_ai, "~> 1.5"},
      {:igniter, "== 0.9.0", only: :dev, runtime: false},
      {:usage_rules, "~> 1.3", only: :dev, runtime: false},
      {:mdex, "== 0.16.0"},
      {:mdex_native, "== 0.5.0"},
      # regent_identity pins its own elixir-utils commit; this pin replaces it.
      {:regent_privy,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "privy", override: true},
      {:regent_identity,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "ash_components/identity"},
      {:regent_agents,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "ash_components/agents", override: true},
      {:regent_ui, git: @design_system, ref: @design_system_ref, sparse: "regent_ui"},
      {:regent_agent_access,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "agent_access", override: true},
      # regent_identity and regent_agents name regent_format by path; this pin replaces it.
      {:regent_format,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "format", override: true},
      # regent_payments names regent_chain by a sibling path; this pin replaces it.
      {:regent_chain,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "chain", override: true},
      {:regent_points, git: @elixir_utils, ref: @elixir_utils_ref, sparse: "points"},
      {:regent_payments,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "ash_components/payments"},
      # ethers 0.8.0 is retired for security (GHSA-638g-r4mp-5grm, GHSA-g6rh-m2c7-cxjq);
      # x402 0.9.6 matches regents.sh's latest verified release.
      {:ethers, "== 1.0.2", override: true},
      {:x402, "== 0.9.6", override: true},
      {:ens_elixir, git: @elixir_utils, ref: @elixir_utils_ref, sparse: "ens"},
      # ethers and jsv still ask for idna 7; ens_elixir needs 8 (EEF-CVE-2026-117678).
      {:idna, "~> 8.0", override: true},
      # ens_elixir names siwa by a sibling path; this pin replaces it.
      {:siwa,
       git: @elixir_utils,
       ref: @elixir_utils_ref,
       sparse: "siwa/siwa-elixir/apps/siwa",
       override: true},
      {:regent_jev, git: @elixir_utils, ref: @elixir_utils_ref, sparse: "jev"},
      # The site's unexpected-failure lines (RegentHttp.UnexpectedFailure) and its crash
      # saving (RegentHttp.ErrorSaving). regent_jev and regent_oauth name regent_http by a sibling path;
      # this pin replaces it.
      {:regent_http, git: @elixir_utils, ref: @elixir_utils_ref, sparse: "http", override: true},
      {:simple_sat, "~> 0.1"},
      # Cachex 4.1.1 on consuming sites requires 6.x; Nebulex accepts 6.x or 7.x.
      {:ex_hash_ring, "== 6.0.4"},
      {:sourceror, "~> 1.12", only: :dev, runtime: false},
      {:esbuild, "~> 0.10", runtime: Mix.env() == :dev},
      {:logger_json, "~> 7.0"},
      {:telemetry_metrics, "~> 1.0"},
      {:peep, "~> 5.0"},
      {:telemetry_poller, "~> 1.3"},
      {:error_tracker, "~> 0.9"},
      # 3.1.1 has the EEF-CVE-2026-97853 advisory in Decimal.round/3 and 3.2.0 has
      # EEF-CVE-2026-137152 in Decimal.parse/1.
      {:decimal, "== 3.2.1"},
      {:jason, "~> 1.2"},
      {:req, "== 0.7.5"},
      {:bandit, "~> 1.16"},
      {:credo, "~> 1.7", only: :dev, runtime: false},
      {:ex_slop, "~> 0.4", only: :dev, runtime: false},
      {:credo_ash,
       git: @elixir_utils, ref: @elixir_utils_ref, sparse: "credo_ash", only: :dev, runtime: false},
      {:sobelow, "~> 0.20", only: :dev, runtime: false}
    ]
    |> local_shared_dependencies()
  end

  # Local verification of an unreleased shared change. Production always uses
  # reviewed published pins; this override cannot enter a release build.
  defp local_shared_dependencies(deps) do
    case {Mix.env(), System.get_env("REGENT_ELIXIR_UTILS_PATH")} do
      {:prod, nil} ->
        deps

      {:prod, _} ->
        raise "local shared libraries are forbidden in production"

      {_, nil} ->
        deps

      {_, root} ->
        paths = %{
          regent_oauth: "oauth",
          regent_mcp_agents: "mcp_agents",
          regent_agents: "ash_components/agents",
          regent_identity: "ash_components/identity",
          regent_points: "points",
          regent_privy: "privy",
          regent_payments: "ash_components/payments",
          regent_chain: "chain",
          regent_agent_access: "agent_access",
          siwa: "siwa/siwa-elixir/apps/siwa"
        }

        Enum.map(deps, &local_dependency(&1, paths, root))
    end
  end

  defp local_dependency({name, _opts} = dep, paths, root) do
    case paths[name] do
      nil -> dep
      path -> {name, path: Path.join(root, path), override: true}
    end
  end

  defp local_dependency(dep, _paths, _root), do: dep

  # `mix usage_rules.sync` writes the marked block at the end of AGENTS.md: how to
  # read the installed version's docs, and links to each package's own rules in deps/.
  defp usage_rules do
    [
      file: "AGENTS.md",
      usage_rules: [
        {:usage_rules, sub_rules: []},
        {:usage_rules, sub_rules: :all, main: false, link: :markdown},
        {:ash, link: :markdown},
        {~r/^ash_/, link: :markdown},
        {:phoenix, sub_rules: ["phoenix", "liveview", "html"], link: :markdown},
        {:req_llm, link: :markdown}
      ]
    ]
  end

  defp aliases do
    [
      # Packages install without running their own install scripts, as the image does.
      setup: ["deps.get", "cmd npm ci --ignore-scripts", "assets.setup", "assets.build"],
      # The record of run migrations lives in the product's schema, where the
      # release and the local setup keep it (UpliftFactory.Repo.migrate!/1); Ecto
      # would otherwise read and write one in `public`, which knows none of them.
      "ash.migrate": ["ash.migrate --prefix uplift_factory_app"],
      "assets.setup": ["esbuild.install --if-missing"],
      "assets.build": [
        "compile",
        "regent_ui.assets",
        "regent_identity.assets",
        "regent_privy.assets",
        "regent_agent_access.assets",
        "esbuild uplift_factory"
      ],
      "assets.deploy": [
        "regent_ui.assets",
        "regent_identity.assets",
        "regent_privy.assets",
        "regent_agent_access.assets",
        "esbuild uplift_factory --minify",
        "phx.digest"
      ],
      precommit: [
        "compile --warnings-as-errors",
        "deps.unlock --check-unused",
        "cmd mix hex.audit",
        "format --check-formatted",
        "credo --strict",
        "cmd env SOBELOW_HOME=_build/sobelow mix sobelow --exit",
        # Ash 3.32.1's retained policy-check compile dependencies (ash #2886) set the floor.
        # ErrorTracker's dashboard route adds one link: the router reads its on_mount at compile time.
        # Each Ash domain adds one for each of its resources (it reads them at compile time), and
        # each signed-agent controller adds one (it reads AgentWallet's refusals into its error table).
        # A generic action adds one for the module it runs (Ash checks `run` at compile time).
        # The capability check adds one: it names the chat domain, whose tools are never hosted.
        # The hosted MCP forward adds two: the router reads its tools from the capability list,
        # and its input check from ToolErrors (AshAi takes it only as a function), at compile time.
        # The identity tools' policy check adds one (`Agents.Connection.Caller`: Ash reads an
        # `authorize_if` check module at compile time).
        # The hosted MCP server's address budgets add one: McpAgent builds them at compile time
        # with ClientAddress's key.
        # A Skill job's terms add two: Job keeps them (SkillTerms) and they keep the job's
        # improver (Improver), embedded resources Ash reads at compile time, each calling
        # the factory's own code (Sizing, Workspace; Measurement's cost).
        # UpliftFactory.Epistemic adds three (Campaign, Claim, Event) as Ash domain resources.
        "xref graph --label compile-connected --fail-above 57",
        "ash.codegen --check",
        "usage_rules.sync --check",
        "uplift_factory.route_handoff --check",
        "uplift_factory.sync_api_contract --check",
        "regent_ui.assets",
        "regent_identity.assets",
        "regent_privy.assets",
        "regent_agent_access.assets",
        "cmd npm run typecheck"
      ]
    ]
  end
end

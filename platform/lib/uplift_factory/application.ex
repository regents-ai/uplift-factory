defmodule UpliftFactory.Application do
  @moduledoc false

  use Application

  alias UpliftFactory.Factory.Step.Kind

  @impl true
  def start(_type, _args) do
    # Every outbound TLS connection trusts castore's list, not the operating
    # system's: castore drops a compromised root as soon as Mozilla does, which a
    # Debian image can lag by weeks. Req, Finch and Mint read this list through
    # `:public_key.cacerts_get/0`, so it is loaded before anything connects.
    :ok = :public_key.cacerts_load(CAStore.file_path())
    # The Claude connector stays off until its one switch turns it on
    # (config/runtime.exs); these only check and store its settings.
    :ok = RegentOAuth.configure(UpliftFactory.OAuth)
    :ok = RegentMCPAgents.configure!()
    :ok = RegentHttp.UnexpectedFailure.attach_jobs()
    :ok = RegentHttp.ErrorSaving.attach()
    :ok = UpliftFactory.IdleDisconnects.attach()
    :ok = UpliftFactoryWeb.VisitLog.Events.attach()
    :ok = UpliftFactory.Health.attach()
    # Visit lines' own handler (config/runtime.exs), and the default handler leaves them to it.
    :ok = Logger.add_handlers(:uplift_factory)

    :ok =
      :logger.add_handler_filter(:default, :visits, UpliftFactoryWeb.VisitLog.default_filter())

    serving? = Phoenix.Endpoint.server?(:uplift_factory, UpliftFactoryWeb.Endpoint)

    children =
      [
        UpliftFactoryWeb.Telemetry,
        UpliftFactory.Accounts.RequestRateLimiter,
        {Task.Supervisor, name: UpliftFactory.SiteTools.Reads},
        UpliftFactory.SiteTools,
        UpliftFactory.Repo,
        # The payment service's connections, after the repository its records use.
        RegentPayments.Supervisor,
        {Phoenix.PubSub, name: UpliftFactory.PubSub},
        UpliftFactoryWeb.Presence,
        # The figures every visitor sees alike, then the readers that keep them.
        # Each reader stores its first reading as it starts, so every key is
        # there before the endpoint below serves a page.
        UpliftFactory.SharedReading,
        UpliftFactory.Agents.ActivityReading,
        # The wallet of each connected app's own identity, asked for once.
        UpliftFactory.Agents.HostedAddress,
        # Each agent's reading for an open account menu, unlinked from the page.
        {Task.Supervisor, name: UpliftFactory.Agents.Reads},
        # The chain is read, rooms counted and the Points board read only where
        # pages are served, so a task or a test never calls a node or reads the
        # database before it asks to.
        if(serving?, do: UpliftFactory.ChainHead.children()),
        if(serving?, do: UpliftFactory.Rooms.Activity),
        if(serving?, do: UpliftFactory.Points.Board),
        # After PubSub: a pairing made or ended on any Regent site reaches the
        # pages showing it.
        UpliftFactory.SharedChanges,
        {Oban, oban(Application.fetch_env!(:uplift_factory, Oban))},
        UpliftFactoryWeb.Live.OpenPages,
        # Counts this machine's open agent feeds.
        UpliftFactoryWeb.FeedController,
        UpliftFactoryWeb.Telemetry.site_poller(),
        UpliftFactoryWeb.Endpoint,
        # Metrics are served beside the site, never by a process that only runs a task.
        if(serving?, do: UpliftFactoryWeb.Metrics)
      ]
      |> List.flatten()
      |> Enum.reject(&is_nil/1)

    Supervisor.start_link(children, strategy: :one_for_one, name: UpliftFactory.Supervisor)
  end

  @doc """
  Oban's settings with AshOban's sweep for every trigger in the site's domains. A
  machine that runs no queue (`queues: false`, config/runtime.exs) runs none of the
  triggers' jobs, so their queues need not be there.

  Lifeline takes a job still running after the longest a factory background job
  runs (`UpliftFactory.Factory.Step.Kind.longest_run/0`) for one whose machine
  stopped, and runs it again. It goes by time alone and over every queue, so
  any job it takes back has outlived every factory tool: one still running is
  never taken while its tool may still be at work.
  """
  def oban(settings) do
    settings = Keyword.put(settings, :lifeline, rescue_after: Kind.longest_run())

    AshOban.config(Application.fetch_env!(:uplift_factory, :ash_domains), settings,
      require?: settings[:queues] != false
    )
  end

  @impl true
  def config_change(changed, _new, removed) do
    UpliftFactoryWeb.Endpoint.config_change(changed, removed)
    :ok
  end
end

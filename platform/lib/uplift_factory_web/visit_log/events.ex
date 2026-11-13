defmodule UpliftFactoryWeb.VisitLog.Events do
  @moduledoc """
  Turns the framework's own `:telemetry` events into visit lines
  (`UpliftFactoryWeb.VisitLog.record/4`); a page's own `page` line comes from
  `UpliftFactoryWeb.VisitLog.on_mount/4`:

  - `request`: a page or file answered over HTTP, by route and outcome.
  - `tool.call`: an `/api` call or a hosted MCP call at `/mcp`, named by the tool
    or command the caller gave in `x-regent-client`, else by its route; the
    outcome is `ok` or the error code the answer carried; `client` names the
    program that called. The answer is read as it is sent, while a plug the
    router forwards to (`RegentAgents.HTTP`, `RegentIdentity.HTTP`, AshAi's MCP
    router) holds the request with only the rest of its path, so the call is
    told by its whole path (`UpliftFactoryWeb.VisitLog.call?/1`).
  - `press`: an event a page or one of its components handled, as `View:event`.
    A wallet step reports what the wallet answered: `sent`, `signed` or why
    nothing was sent.
  - `action`: an Ash create, update, destroy or generic action, as
    `resource.action`, with its time.
  - `job`: a background job's run, by worker and how it ended.
  - `outgoing`: a call to another site, by method and host, and its status.
  - `step` `signed_in`: the browser's sign-in exchange bound it to an account
    (the answer says `x-ash-session-changed: true`; a refresh of the account it
    already has is not one). The line is written as the answer is sent, before
    the request knows the account, so its actor is the browser's from before;
    the page reloads at once, signed in, and that next line of the same visit
    names the account. The visit id alone, with no cookie beyond `_visit`, ties
    the account to the visit's `arrival` (docs/logging-replay-plan.md, "First
    touch").
  - `step` `note_created`: the template's value action
    (`UpliftFactoryWeb.VisitLog.value/2`), from Ash's telemetry for the
    `UpliftFactory.Notes.Signals` `:note_committed` signal. Ash emits that signal
    only after a create has committed, and only when it answered
    `{:ok, record}`; an action's own `:stop` event comes whether it succeeded or
    failed. A site maps its own value action's `:after_transaction` signal to its
    name in `values/0` here.

  Actions and outgoing calls are written only inside a request, page or job, so
  the chain reader's own polling writes nothing.
  """

  import Plug.Conn, only: [get_resp_header: 2]

  alias UpliftFactoryWeb.VisitLog

  # The reasons the wallet hook reports (`Failure` in send_step.ts).
  @wallet_failures ~w(step_unknown wallet_unavailable network_mismatch wallet_declined insufficient_funds send_unconfirmed sign_unconfirmed)
  @domain_apps [:uplift_factory, :regent_identity, :regent_agents, :regent_points]

  @doc "Attaches every handler; called once at start."
  def attach do
    ash =
      for app <- @domain_apps,
          domain <- Application.fetch_env!(app, :ash_domains),
          kind <- [:create, :update, :destroy, :action],
          do: [:ash, Ash.Domain.Info.short_name(domain), kind, :stop]

    events = [
      [:phoenix, :endpoint, :stop],
      [:phoenix, :live_view, :handle_event, :stop],
      [:phoenix, :live_view, :handle_event, :exception],
      [:phoenix, :live_component, :handle_event, :stop],
      [:phoenix, :live_component, :handle_event, :exception],
      [:oban, :job, :start],
      [:oban, :job, :stop],
      [:oban, :job, :exception],
      [:finch, :request, :stop],
      [:ash, :signal, :emitted]
    ]

    :telemetry.attach_many("uplift-factory-visit-log", events ++ ash, &__MODULE__.handle/4, nil)
  end

  @doc false
  def handle([:phoenix, :endpoint, :stop], %{duration: duration}, %{conn: conn}, _config) do
    unless quiet?(conn) do
      Logger.metadata(actor: VisitLog.actor(requester(conn)))
      route = VisitLog.route(UpliftFactoryWeb.Router, conn.method, conn.request_path, conn.host)

      if VisitLog.call?(conn) do
        VisitLog.record(
          "tool.call",
          VisitLog.client(conn) || route,
          answer(conn),
          ms(duration),
          VisitLog.caller(conn)
        )
      else
        requested(conn, route, ms(duration))
      end
    end
  end

  # A page's account can change while it is open, so each line reads it afresh.
  def handle([:phoenix, :live_view, :handle_event, ending], measurements, metadata, _config) do
    Logger.metadata(actor: VisitLog.actor(metadata.socket.assigns[:access_context]))
    pressed(metadata.socket.view, ending, measurements, metadata)
  end

  # A component runs in its page's process and has none of the page's assigns, so
  # the page's own `actor` stays.
  def handle([:phoenix, :live_component, :handle_event, ending], measurements, metadata, _config),
    do: pressed(metadata.component, ending, measurements, metadata)

  # A job runs in its own process; its lines say so, and carry no visit.
  def handle([:oban, :job, :start], _measurements, _metadata, _config),
    do: Logger.metadata(surface: "job", visit: nil, actor: nil)

  def handle([:oban, :job, _ending], %{duration: duration}, %{job: job, state: state}, _config),
    do: VisitLog.record("job", VisitLog.short(job.worker), state, ms(duration))

  def handle(
        [:finch, :request, :stop],
        %{duration: duration},
        %{request: request, result: result},
        _config
      ) do
    if Logger.metadata()[:surface] do
      VisitLog.record(
        "outgoing",
        "#{request.method} #{request.host}",
        reply(result),
        ms(duration)
      )
    end
  end

  def handle(
        [:ash, :signal, :emitted],
        _measurements,
        %{signal_module: UpliftFactory.Notes.Signals, name: :note_committed, actor: actor},
        _config
      ),
      do: VisitLog.value("note_created", actor)

  def handle([:ash, :signal, :emitted], _measurements, _metadata, _config), do: :ok

  def handle([:ash, _domain, _kind, :stop], %{duration: duration}, metadata, _config) do
    if Logger.metadata()[:surface] do
      VisitLog.record(
        "action",
        "#{metadata.resource_short_name}.#{metadata.action}",
        nil,
        ms(duration)
      )
    end
  end

  defp pressed(owner, ending, measurements, metadata) do
    outcome = if ending == :exception, do: "failed", else: wallet(metadata.event, metadata.params)

    VisitLog.record(
      "press",
      "#{VisitLog.short(owner)}:#{metadata.event}",
      outcome,
      ms(measurements[:duration])
    )
  end

  defp requested(conn, route, ms) do
    VisitLog.record("request", route, answer(conn), ms)
    if signed_in?(conn, route), do: VisitLog.step("signed_in")
  end

  # Only a bind: an exchange that refreshes the account the browser already has is
  # not a new sign-in.
  defp signed_in?(%Plug.Conn{method: "POST", status: status} = conn, "/auth/privy/session"),
    do: status in 200..299 and get_resp_header(conn, "x-ash-session-changed") == ["true"]

  defp signed_in?(_conn, _route), do: false

  # Who asked: the API's own actor, the hosted MCP server's (kept for Ash on the
  # connection), else the browser session's account.
  defp requester(%Plug.Conn{assigns: assigns} = conn),
    do: assigns[:actor] || Ash.PlugHelpers.get_actor(conn) || assigns[:current_human_account]

  # The health check and the browser's own reports would only describe themselves.
  defp quiet?(%Plug.Conn{path_info: ["healthz"]}), do: true
  defp quiet?(%Plug.Conn{path_info: ["visit-log"]}), do: true
  defp quiet?(_conn), do: false

  defp answer(%Plug.Conn{status: status}) when status in 200..399, do: "ok"

  defp answer(conn) do
    with body when not is_nil(body) <- conn.resp_body,
         {:ok, %{"error" => %{"code" => code}}} when is_binary(code) <-
           Jason.decode(IO.iodata_to_binary(body)) do
      code
    else
      _no_code -> "status_#{conn.status}"
    end
  end

  defp wallet("step_sent", _params), do: "sent"
  defp wallet("step_signed", _params), do: "signed"
  defp wallet("step_failed", %{"reason" => reason}) when reason in @wallet_failures, do: reason
  defp wallet("step_failed", _params), do: "other"
  defp wallet(_event, _params), do: "ok"

  defp reply({:ok, %Finch.Response{status: status}}), do: Integer.to_string(status)
  defp reply({:ok, _streamed}), do: "ok"

  defp reply({:error, %{__struct__: error}}),
    do: error |> VisitLog.short() |> String.downcase() |> String.replace(".", "_")

  defp reply(_other), do: "error"

  defp ms(nil), do: nil
  defp ms(duration), do: System.convert_time_unit(duration, :native, :millisecond)
end

defmodule UpliftFactoryWeb.NotesLive do
  @moduledoc """
  The signed-in person's notes: a form bound to the note's own Ash actions and a
  list every open page of theirs keeps current, each note with the label Jev
  chose for it. Their titles also fill the shell's sidebar, where choosing one
  opens it in the form.

  Saving never touches the list directly. Each change reaches the list the same
  way, whether it came from this page, another tab or the API: the note's and
  its label decision's PubSub notifiers publish it after the transaction
  commits, the shell holds the subscription, and hands it on here as
  `send_update(NotesLive, id: "notes", change: {event, note_or_decision})`.
  Any change but a delete reads the note again with its latest label; a pin,
  unpin, archive or unarchive reads the list's first page again, since pinned
  notes come first and archived ones last. Archived notes stay out of the
  sidebar.

  The list comes a page at a time ("Older notes"). The notes live in
  streams; the page keeps only where the next page starts.
  """

  use UpliftFactoryWeb, :live_component

  import UpliftFactoryWeb.Components.PageHead

  alias Regent.Primitives
  alias UpliftFactory.Actors.Human
  alias UpliftFactory.Notes
  alias UpliftFactory.Notes.{Decision, Note}
  alias UpliftFactoryWeb.FormErrors
  alias UpliftFactoryWeb.Live.Session
  alias UpliftFactoryWeb.Read

  @impl true
  def mount(socket) do
    {:ok,
     socket
     |> Session.check_component_lease(&take_account/2)
     |> assign(
       actor: nil,
       notes: %Read{},
       older: %Read{},
       paging: nil,
       form: nil,
       editing: nil,
       notice: nil
     )
     |> stream(:notes, [])
     |> stream(:note_links, [], dom_id: &"note-link-#{&1.id}")}
  end

  @impl true
  def update(%{change: {event, note}}, socket), do: {:ok, apply_change(socket, event, note)}

  # The shell renders this with every update of its own, so the notes are read
  # again only when the person behind them changes.
  def update(%{id: id, lease: lease, account: account}, socket) do
    actor = account && Human.for_account(account)
    socket = assign(socket, id: id, lease: lease)

    if actor == socket.assigns.actor,
      do: {:ok, socket},
      else: {:ok, socket |> assign(:actor, actor) |> load()}
  end

  @impl true
  def handle_event("validate", %{"note" => params}, socket),
    do: {:noreply, assign(socket, :form, AshPhoenix.Form.validate(socket.assigns.form, params))}

  def handle_event("save", %{"note" => params}, socket) do
    case AshPhoenix.Form.submit(socket.assigns.form, params: params) do
      {:ok, _note} -> {:noreply, new_form(socket)}
      {:error, form} -> {:noreply, assign(socket, :form, form)}
    end
  end

  def handle_event("edit", %{"id" => id}, socket) do
    case Notes.get_my_note(id, actor: socket.assigns.actor) do
      {:ok, %Note{} = note} ->
        form = Notes.form_to_update_note(note, actor: socket.assigns.actor, as: "note")
        {:noreply, assign(socket, form: to_form(form), editing: note.id, notice: nil)}

      failure ->
        {:noreply, assign(socket, :notice, notice(failure, "loaded"))}
    end
  end

  def handle_event("cancel", _params, socket), do: {:noreply, new_form(socket)}

  def handle_event(
        "older",
        _params,
        %{assigns: %{paging: %{more?: true, cursor: cursor}}} = socket
      ) do
    actor = socket.assigns.actor

    {:noreply,
     socket
     |> Read.now(:older, actor.human_account_id, fn -> notes(actor, after: cursor) end)
     |> show_older()}
  end

  def handle_event("rate", %{"id" => id, "report" => report}, socket) do
    actor = socket.assigns.actor

    with {:ok, %Decision{} = decision} <- Notes.get_label_decision(id, actor: actor),
         {:ok, _decision} <- Notes.rate_label(decision, report, actor: actor) do
      {:noreply, assign(socket, :notice, nil)}
    else
      {:error, %Ash.Error.Invalid{}} ->
        {:noreply, assign(socket, :notice, "That label has already been rated.")}

      failure ->
        {:noreply, assign(socket, :notice, notice(failure, "rated"))}
    end
  end

  def handle_event("unpin", %{"id" => id}, socket) do
    actor = socket.assigns.actor

    with {:ok, %Note{} = note} <- Notes.get_my_note(id, actor: actor),
         {:ok, _note} <- Notes.unpin_note(note, actor: actor) do
      {:noreply, assign(socket, :notice, nil)}
    else
      failure -> {:noreply, assign(socket, :notice, notice(failure, "unpinned"))}
    end
  end

  def handle_event("archive", %{"id" => id}, socket) do
    actor = socket.assigns.actor

    with {:ok, %Note{} = note} <- Notes.get_my_note(id, actor: actor),
         {:ok, _note} <- Notes.archive_note(note, actor: actor) do
      {:noreply, assign(socket, :notice, nil)}
    else
      failure -> {:noreply, assign(socket, :notice, notice(failure, "archived"))}
    end
  end

  def handle_event("unarchive", %{"id" => id}, socket) do
    actor = socket.assigns.actor

    with {:ok, %Note{} = note} <- Notes.get_my_note(id, actor: actor),
         {:ok, _note} <- Notes.unarchive_note(note, actor: actor) do
      {:noreply, assign(socket, :notice, nil)}
    else
      failure -> {:noreply, assign(socket, :notice, notice(failure, "unarchived"))}
    end
  end

  def handle_event("delete", %{"id" => id}, socket) do
    actor = socket.assigns.actor

    with {:ok, %Note{} = note} <- Notes.get_my_note(id, actor: actor),
         :ok <- Notes.destroy_note(note, actor: actor) do
      {:noreply, assign(socket, :notice, nil)}
    else
      {:error, %Ash.Error.Invalid{errors: errors}} = failure ->
        if Enum.any?(errors, &is_struct(&1, Note.PinBeingPaid.Refused)),
          do:
            {:noreply,
             assign(
               socket,
               :notice,
               "A pin for this note is being paid for. Try again in a few minutes."
             )},
          else: {:noreply, assign(socket, :notice, notice(failure, "deleted"))}

      failure ->
        {:noreply, assign(socket, :notice, notice(failure, "deleted"))}
    end
  end

  # The account as it reads now, before each event and each background result
  # (`Session.check_component_lease/2`).
  defp take_account(socket, account), do: assign(socket, :actor, Human.for_account(account))

  @impl true
  def render(assigns) do
    ~H"""
    <article id="notes-page" class="account-page">
      <.portal id="notes-sidebar" target="#shell-sidebar-page">
        <div class="shell-sidebar__page">
          <ul :if={@actor} id="notes-sidebar-list" class="shell-sidebar__list" phx-update="stream">
            <li id="notes-sidebar-empty" class="shell-sidebar__empty">No notes yet.</li>
            <li :for={{dom_id, note} <- @streams.note_links} id={dom_id}>
              <button type="button" phx-click="edit" phx-value-id={note.id} phx-target={@myself}>
                {note.title}
              </button>
            </li>
          </ul>
          <p :if={!@actor} class="shell-sidebar__empty">Sign in to see your notes here.</p>
        </div>
      </.portal>
      <.page_head title="Notes">
        <:tip>
          Only you can read your notes. Every open page shows each change straight away,
          and each note you save gets a label, chosen automatically.
        </:tip>
      </.page_head>

      <.signed_out :if={is_nil(@actor)} id="notes-signed-out">Sign in to keep notes.</.signed_out>

      <div :if={@actor} class="account-grid">
        <section class="account-panel" aria-labelledby="note-form-title">
          <h2 id="note-form-title">{if @editing, do: "Edit note", else: "New note"}</h2>
          <.form
            for={@form}
            id="note-form"
            class="notes-form"
            phx-change="validate"
            phx-submit="save"
            phx-target={@myself}
          >
            <Primitives.field
              :let={field}
              id="note-title"
              label="Title"
              errors={FormErrors.messages(@form[:title])}
            >
              <input
                id={field.id}
                name={@form[:title].name}
                value={@form[:title].value}
                maxlength="120"
                autocomplete="off"
                phx-debounce="blur"
                aria-invalid={field.aria_invalid}
                aria-describedby={field.described_by}
              />
            </Primitives.field>
            <Primitives.field
              :let={field}
              id="note-body"
              label="Note"
              errors={FormErrors.messages(@form[:body])}
            >
              <textarea
                id={field.id}
                name={@form[:body].name}
                rows="6"
                maxlength="10000"
                phx-debounce="blur"
                aria-invalid={field.aria_invalid}
                aria-describedby={field.described_by}
              >{Phoenix.HTML.Form.normalize_value("textarea", @form[:body].value)}</textarea>
            </Primitives.field>
            <UpliftFactoryWeb.LiveConnection.offline
              id="note-form-offline"
              controls="#note-form-actions"
            />
            <fieldset id="note-form-actions" class="notes-form__actions">
              <Primitives.button type="submit" phx-disable-with="Saving…">
                {if @editing, do: "Save changes", else: "Add note"}
              </Primitives.button>
              <Primitives.button
                :if={@editing}
                type="button"
                variant="secondary"
                phx-click="cancel"
                phx-target={@myself}
              >
                Cancel
              </Primitives.button>
            </fieldset>
          </.form>
        </section>

        <section class="account-panel" aria-labelledby="notes-list-title">
          <h2 id="notes-list-title">Your notes</h2>
          <%!-- Always one line tall, so the list below never moves. --%>
          <p class="notes-notice" aria-live="polite">{@notice}</p>
          <Primitives.notice :if={@notes.state in [:error, :stale]} tone="error">
            Your notes couldn’t be loaded. Refresh the page to try again.
          </Primitives.notice>
          <ul id="notes-list" class="notes-list" data-state={@notes.state} phx-update="stream">
            <li id="notes-empty" class="notes-empty rg-muted">No notes yet.</li>
            <li :for={{dom_id, note} <- @streams.notes} id={dom_id} class="notes-item">
              <Primitives.status :if={note.pinned_at} tone="info">Pinned</Primitives.status>
              <Primitives.status :if={note.archived_at}>Archived</Primitives.status>
              <h3>{note.title}</h3>
              <p :if={note.body}>{note.body}</p>
              <p :if={note.agent_wallet} class="rg-muted">
                Saved by your agent
                <Primitives.address id={"#{dom_id}-agent"} address={note.agent_wallet} />
              </p>
              <.label decision={note.label} target={@myself} />
              <div class="notes-item__actions">
                <Primitives.button
                  type="button"
                  variant="quiet"
                  phx-click="edit"
                  phx-value-id={note.id}
                  phx-target={@myself}
                >
                  Edit
                </Primitives.button>
                <Primitives.button
                  :if={note.pinned_at}
                  type="button"
                  variant="quiet"
                  phx-click="unpin"
                  phx-value-id={note.id}
                  phx-target={@myself}
                >
                  Unpin
                </Primitives.button>
                <Primitives.button
                  type="button"
                  variant="quiet"
                  phx-click={if note.archived_at, do: "unarchive", else: "archive"}
                  phx-value-id={note.id}
                  phx-target={@myself}
                >
                  {if note.archived_at, do: "Unarchive", else: "Archive"}
                </Primitives.button>
                <Primitives.button
                  type="button"
                  variant="quiet"
                  phx-click="delete"
                  phx-value-id={note.id}
                  phx-target={@myself}
                  data-confirm="Delete this note?"
                  data-confirm-action="Delete"
                >
                  Delete
                </Primitives.button>
              </div>
            </li>
          </ul>
          <Primitives.button
            :if={@paging && @paging.more?}
            type="button"
            variant="secondary"
            class="notes-older"
            phx-click="older"
            phx-target={@myself}
            phx-disable-with="Loading…"
          >
            Older notes
          </Primitives.button>
          <Primitives.notice :if={@older.state in [:error, :stale]} tone="error">
            Older notes couldn’t be loaded. Try again.
          </Primitives.notice>
        </section>
      </div>
    </article>
    """
  end

  # A note's label as the list shows it: `%{id, state, choice, report}`.
  attr :decision, :map, default: nil
  attr :target, :any, required: true

  defp label(%{decision: nil} = assigns), do: ~H""

  defp label(%{decision: %{state: :pending}} = assigns) do
    ~H"""
    <p class="notes-label rg-muted" data-label-state="pending">Choosing a label…</p>
    """
  end

  defp label(%{decision: %{state: :failed}} = assigns) do
    ~H"""
    <p class="notes-label rg-muted" data-label-state="failed">No label this time.</p>
    """
  end

  defp label(%{decision: %{state: :answered}} = assigns) do
    ~H"""
    <div class="notes-label" data-label-state="answered">
      <Primitives.status tone="info">{String.capitalize(@decision.choice)}</Primitives.status>
      <span :if={@decision.report == :fits} class="rg-muted">You said this label fits.</span>
      <span :if={@decision.report == :does_not_fit} class="rg-muted">
        You said this label doesn’t fit.
      </span>
      <span :if={is_nil(@decision.report)} class="notes-label__rate">
        <span class="rg-muted">Does it fit?</span>
        <Primitives.button
          :for={{report, text} <- [fits: "Fits", does_not_fit: "Doesn’t fit"]}
          type="button"
          variant="quiet"
          phx-click="rate"
          phx-value-id={@decision.id}
          phx-value-report={report}
          phx-target={@target}
        >
          {text}
        </Primitives.button>
      </span>
    </div>
    """
  end

  defp load(%{assigns: %{actor: nil}} = socket) do
    socket
    |> Read.clear(:notes)
    |> Read.clear(:older)
    |> assign(:paging, nil)
    |> stream(:notes, [], reset: true)
    |> stream(:note_links, [], reset: true)
    |> assign(form: nil, editing: nil, notice: nil)
  end

  defp load(socket), do: socket |> reread() |> new_form()

  defp reread(%{assigns: %{actor: actor}} = socket) do
    socket
    |> Read.clear(:older)
    |> Read.now(:notes, actor.human_account_id, fn -> notes(actor, []) end)
    |> show_notes()
  end

  # A page of the person's notes: what the list shows of each, the last one's
  # cursor and whether more are left.
  defp notes(actor, page) do
    with {:ok, page} <- Notes.list_my_notes(actor: actor, page: page) do
      {:ok,
       %{
         shown: Enum.map(page.results, &shown/1),
         paging: %{more?: page.more?, cursor: cursor(page.results)}
       }}
    end
  end

  defp cursor([]), do: nil
  defp cursor(results), do: List.last(results).__metadata__.keyset

  defp shown(note) do
    %{
      id: note.id,
      title: note.title,
      body: note.body,
      pinned_at: note.pinned_at,
      archived_at: note.archived_at,
      agent_wallet: note.changed_by_agent && note.changed_by_agent.wallet_address,
      label: note.label_decision && Map.take(note.label_decision, [:id, :state, :choice, :report])
    }
  end

  # A failed read keeps the notes already on the page, so only a read that
  # landed replaces them. The streams keep the notes; the page keeps only where
  # the next page starts.
  defp show_notes(%{assigns: %{notes: %Read{state: :ready, value: value} = read}} = socket) do
    socket
    |> assign(notes: %{read | value: nil}, paging: value.paging)
    |> stream(:notes, value.shown, reset: true)
    |> stream(:note_links, Enum.reject(value.shown, & &1.archived_at), reset: true)
  end

  defp show_notes(socket), do: socket

  defp show_older(%{assigns: %{older: %Read{state: :ready, value: value} = read}} = socket) do
    socket
    |> assign(older: %{read | value: nil}, paging: value.paging)
    |> stream(:notes, value.shown)
    |> stream(:note_links, Enum.reject(value.shown, & &1.archived_at))
  end

  defp show_older(socket), do: socket

  defp apply_change(socket, "destroy", %Note{} = note) do
    socket = socket |> stream_delete(:notes, note) |> stream_delete(:note_links, note)
    if socket.assigns.editing == note.id, do: new_form(socket), else: socket
  end

  defp apply_change(socket, event, %Note{})
       when event in ["pin", "unpin", "archive", "unarchive"],
       do: reread(socket)

  defp apply_change(socket, _event, %Note{id: id}), do: refresh(socket, id)
  # A decision that outlived its note has nothing on this page to redraw.
  defp apply_change(socket, _event, %Decision{note_id: nil}), do: socket
  defp apply_change(socket, _event, %Decision{note_id: id}), do: refresh(socket, id)

  # A note already on the page is updated where it stands; a new one goes on
  # top. One deleted since the change leaves the page as it is.
  defp refresh(socket, id) do
    case Notes.get_my_note(id, actor: socket.assigns.actor) do
      {:ok, %Note{archived_at: nil} = note} ->
        socket
        |> stream_insert(:notes, shown(note), at: 0)
        |> stream_insert(:note_links, shown(note), at: 0)

      {:ok, %Note{} = note} ->
        socket
        |> stream_insert(:notes, shown(note))
        |> stream_delete(:note_links, note)

      {:ok, nil} ->
        socket

      {:error, _failure} ->
        assign(socket, :notice, "A change couldn’t be shown. Refresh the page to see it.")
    end
  end

  # A note that is gone (deleted elsewhere, or never this person's) says so; a
  # database that could not answer says to try again.
  defp notice({:ok, nil}, _verb), do: "That note is no longer here."
  defp notice({:error, %Ash.Error.Invalid{}}, _verb), do: "That note is no longer here."
  defp notice({:error, _failure}, verb), do: "That note couldn’t be #{verb}. Try again."

  defp new_form(socket) do
    form = Notes.form_to_create_note(actor: socket.assigns.actor, as: "note")
    assign(socket, form: to_form(form), editing: nil, notice: nil)
  end
end

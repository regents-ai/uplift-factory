defmodule UpliftFactory.Notes.Note do
  @moduledoc """
  A note one signed-in person wrote. Only its writer, or an agent they paired
  acting as them, can read, change or delete it; the agent that made the latest
  save is kept with the note (`changed_by_agent`). Every change is published on the writer's own topic, so each of their
  open pages shows it at once.

  When the site owner has set an address for saved notes, each save also
  queues one job, in the same transaction, that posts the save there
  (`UpliftFactory.Notes.Webhook`). A save that rolls back queues nothing. The job
  retries with backoff and records its last failure on the note.

  When the server can ask Jev, each save is told as `:note_saved`
  (`UpliftFactory.Notes.Signals`), and a question asks which label fits the note
  (`UpliftFactory.Notes.Decision`); `label_decision` is the latest one.

  A pinned note comes first among its writer's notes. An agent pins one by
  paying 1 USDC (`UpliftFactory.Payments.NotePin`).
  Unpinning is free. A note cannot be deleted while a pin for it is being paid
  for (`PinBeingPaid`).

  An archived note goes after all the others and keeps everything else,
  its pin included; archiving and unarchiving are free.

  Each new note is told as `:note_created`, and one an agent wrote for its
  person is offered to Regent Points (`UpliftFactory.Points.Award`). Once its
  transaction has committed it is told again as `:note_committed`, and the visit
  log writes its value step (`UpliftFactoryWeb.VisitLog.Events`).
  """

  use Ash.Resource,
    domain: UpliftFactory.Notes,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub],
    extensions: [AshOban]

  alias UpliftFactory.Notes.Note.{AskingJev, PinBeingPaid, RecordWebhook, WebhookAddressSet}
  alias UpliftFactory.Notes.Webhook

  @shown_text "Use letters, numbers and marks you can see."

  postgres do
    table "notes"
    repo(UpliftFactory.Repo)

    custom_indexes do
      index([:human_account_id, :inserted_at])
      # Search by title or text (`:search`). pg_trgm lives in public, beside
      # ash_required, so its operator class is named there.
      index(["title public.gin_trgm_ops"],
        name: "notes_title_trgm_index",
        using: "GIN",
        concurrently: true
      )

      index(["body public.gin_trgm_ops"],
        name: "notes_body_trgm_index",
        using: "GIN",
        concurrently: true
      )
    end
  end

  attributes do
    uuid_primary_key :id
    attribute :title, :string, allow_nil?: false, public?: true, constraints: [max_length: 120]
    attribute :body, :string, public?: true, constraints: [max_length: 10_000]
    timestamps(public?: true)
    attribute :changed_by_pairing_id, :uuid
    attribute :created_by_pairing_id, :uuid

    # Counts saves, so each one's job can tell whether the note was saved again since.
    attribute :revision, :integer, allow_nil?: false, default: 1

    # How the latest save's post to the site owner's address went; nil while no
    # address is set.
    attribute :webhook_state, :atom, constraints: [one_of: [:pending, :sent, :failed]]

    # When the note was pinned to the top of its writer's notes; nil when it is not.
    attribute :pinned_at, :utc_datetime_usec, public?: true

    # When the note was archived, after its writer's other notes; nil when it is not.
    attribute :archived_at, :utc_datetime_usec, public?: true
  end

  relationships do
    belongs_to :human_account, UpliftFactory.Accounts.HumanAccount do
      allow_nil? false
      attribute_type :integer
    end

    # The paired agent that made the latest save, as the writer; nil when they did.
    belongs_to :changed_by_agent, UpliftFactory.Agents.Agent, public?: true

    has_one :label_decision, UpliftFactory.Notes.Decision do
      public? true
      from_many? true
      sort inserted_at: :desc
    end
  end

  actions do
    defaults [:read]

    # A note with a pin on offer or paid and not yet applied stays until the pin
    # lands or its terms run out, so a pin is never paid for a note that is gone.
    destroy :destroy do
      primary? true
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change get_and_lock_for_update()
      change PinBeingPaid
    end

    # Pinned first and archived last, newest first within each, a page at a time.
    read :mine do
      prepare build(
                sort: [
                  archived_at: :desc_nils_first,
                  pinned_at: :desc_nils_last,
                  inserted_at: :desc,
                  id: :desc
                ]
              )

      pagination keyset?: true, required?: true, default_limit: 50, max_page_size: 50
    end

    # The person's notes whose title or text holds `text`, in any case. Words
    # under three letters find nothing, and no query runs: the trigram indexes
    # cannot serve them.
    read :search do
      argument :text, :ci_string, allow_nil?: false, constraints: [max_length: 100]
      filter expr(contains(title, ^arg(:text)) or contains(body, ^arg(:text)))
      prepare build(filter: false), where: [string_length(:text, max: 2)]
      prepare build(sort: [inserted_at: :desc], limit: 5)
    end

    create :create do
      primary? true
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      accept [:title, :body]
      argument :operation_id, :uuid
      validate match(:title, RegentFormat.Name.pattern()), message: @shown_text
      validate match(:body, RegentFormat.Text.pattern()), message: @shown_text

      change UpliftFactory.Agents.RequireOperationId

      change set_attribute(:id, arg(:operation_id)), where: [present(:operation_id)]
      change {UpliftFactory.Limits.LimitWrites, allowance: :note, field: :body}
      change set_attribute(:human_account_id, actor(:human_account_id))
      change set_attribute(:changed_by_agent_id, actor(:acting_agent_id))
      change set_attribute(:changed_by_pairing_id, actor(:pairing_id))
      change set_attribute(:created_by_pairing_id, actor(:pairing_id))
      change set_attribute(:webhook_state, :pending), where: [WebhookAddressSet]
      change run_oban_trigger(:send_webhook), where: [WebhookAddressSet]
      emit UpliftFactory.Notes.Signals, :note_saved, fields: [note_id: :id], where: [AskingJev]
      emit UpliftFactory.Notes.Signals, :note_created, fields: [note_id: :id]

      emit UpliftFactory.Notes.Signals, :note_committed,
        fields: [note_id: :id],
        phase: :after_transaction
    end

    # The save allowance is counted before the statement, so an edit is not a
    # single atomic statement.
    update :update do
      primary? true
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      accept [:title, :body]
      require_atomic? false
      # A title or body left as it was is not checked again, so an older note holding
      # a hidden character can still be renamed, or its words rewritten.
      validate match(:title, RegentFormat.Name.pattern()),
        message: @shown_text,
        where: changing(:title)

      validate match(:body, RegentFormat.Text.pattern()),
        message: @shown_text,
        where: changing(:body)

      change {UpliftFactory.Limits.LimitWrites, allowance: :note, field: :body}
      change atomic_update(:revision, expr(revision + 1))
      change set_attribute(:changed_by_agent_id, actor(:acting_agent_id))
      change set_attribute(:changed_by_pairing_id, actor(:pairing_id))
      change set_attribute(:webhook_state, :pending), where: [WebhookAddressSet]
      change run_oban_trigger(:send_webhook), where: [WebhookAddressSet]
      emit UpliftFactory.Notes.Signals, :note_saved, fields: [note_id: :id], where: [AskingJev]
    end

    # Run by `UpliftFactory.Payments.NotePin` once an agent's pin is paid for. The
    # note is read again under a row lock first, so a note already pinned stays
    # as it is.
    update :pin do
      require_atomic? false
      change get_and_lock_for_update()

      change before_action(fn
               %{data: %{pinned_at: nil}} = changeset, _context ->
                 Ash.Changeset.force_change_attribute(changeset, :pinned_at, DateTime.utc_now())

               changeset, _context ->
                 changeset
             end)
    end

    update :unpin do
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change set_attribute(:pinned_at, nil)
    end

    update :archive do
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change set_attribute(:archived_at, &DateTime.utc_now/0)
    end

    update :unarchive do
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change set_attribute(:archived_at, nil)
    end

    update :send_webhook do
      transaction? false
      require_atomic? false
      change Webhook
      change {RecordWebhook, state: :sent}
    end

    update :webhook_failed do
      change {RecordWebhook, state: :failed}
    end
  end

  oban do
    triggers do
      # Every save queues its own job, so there is no sweep to find missed ones.
      # A job whose note has since been sent, failed or deleted ends unrun.
      trigger :send_webhook do
        action :send_webhook
        where expr(webhook_state == :pending)

        extra_args &%{revision: &1.revision, pairing_id: &1.changed_by_pairing_id}

        queue :outside_calls
        max_attempts 5
        on_error :webhook_failed
        on_error_fails_job? true
        # A job that gives up logs one safe line (RegentHttp.UnexpectedFailure), not raw text.
        log_errors? false
        log_final_error? false
        lock_for_update? false
        scheduler_cron false
        worker_module_name UpliftFactory.Notes.Note.Workers.SendWebhook
      end
    end
  end

  policies do
    bypass AshOban.Checks.AshObanInteraction do
      authorize_if always()
    end

    # A label question's job reads the note it asks about as the system
    # (`UpliftFactory.Notes.Decision.AskJev`).
    bypass action(:read) do
      authorize_if actor_attribute_equals(:role, :system)
    end

    policy action_type(:create) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:read, :update, :destroy]) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:read, :update, :destroy]) do
      authorize_if expr(human_account_id == ^actor(:human_account_id))
    end

    # Only a settled payment pins, and its offer checks the payment
    # (`UpliftFactory.Payments.NotePin.carry_out/4`) before running it unauthorized.
    policy action(:pin) do
      forbid_if always()
    end
  end

  # Delivered after the transaction commits, as %{event: "create" | "update" |
  # "destroy", payload: note}, to `topic/1` of the note's writer. A webhook job
  # recording its outcome changes nothing the writer sees, so it is not published.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "notes"
    broadcast_type :broadcast
    transform & &1.data

    publish_all :create, [:human_account_id]
    publish :update, [:human_account_id]
    publish :pin, [:human_account_id]
    publish :unpin, [:human_account_id]
    publish :archive, [:human_account_id]
    publish :unarchive, [:human_account_id]
    publish_all :destroy, [:human_account_id]
  end

  @doc "The save a webhook job was queued for, from the job running `changeset`."
  def job_revision(%{context: %{ash_oban: %{job: %{args: %{"revision" => revision}}}}}),
    do: revision

  @doc "The topic every change to `human_account_id`'s notes is published on."
  def topic(human_account_id), do: "notes:#{human_account_id}"
end

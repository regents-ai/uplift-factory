defmodule UpliftFactory.Notes.Decision do
  @moduledoc """
  One question Jev was asked about one save of a note: which label fits it.

  Saving a note queues a job in the save's transaction, on the notes'
  `:note_saved` signal (`:request_label`). Once the save has committed, the job
  creates a pending decision in a short transaction of its own, and an AshOban
  trigger then asks Jev outside any transaction (`AskJev`). The row records what Jev chose, the model
  that answered, the tokens and what OpenRouter charged. A request that does
  not get through retries with backoff, then records its failure. The writer
  can say once whether the label fits.

  Every decision counts against the site's daily number of questions and the
  writer's share of it, checked by the create policy (`UnderDailyBudget`). A
  decision outlives its note: deleting the note leaves the row, with no note, so
  the day's count and what the question cost stay true. Only the note's writer
  reads its decisions; each change is published on the writer's notes topic.
  """

  use Ash.Resource,
    domain: UpliftFactory.Notes,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer],
    notifiers: [Ash.Notifier.PubSub],
    extensions: [AshOban]

  require Ash.Query

  alias UpliftFactory.Notes.Decision.{AskJev, RateOnce, RecordFailure, UnderDailyBudget}

  alias UpliftFactory.Notes.Labels

  postgres do
    table "note_decisions"
    repo(UpliftFactory.Repo)

    # A deleted note leaves its decisions behind: they are the day's budget count
    # and the record of what each question cost.
    references do
      reference(:note, on_delete: :nilify)
    end

    custom_indexes do
      # The daily budgets count today's rows, the site's and each person's; a
      # note shows its latest decision.
      index([:inserted_at])
      index([:human_account_id, :inserted_at])
      index([:note_id, :inserted_at])
    end
  end

  attributes do
    uuid_primary_key :id

    attribute :pairing_id, :uuid
    attribute :question, :string, allow_nil?: false, public?: true
    attribute :choices, {:array, :string}, allow_nil?: false, public?: true

    attribute :state, :atom,
      allow_nil?: false,
      default: :pending,
      public?: true,
      constraints: [one_of: [:pending, :answered, :failed]]

    attribute :choice, :string, public?: true
    attribute :confidence, :float, public?: true
    attribute :model, :string, public?: true
    attribute :input_tokens, :integer, public?: true
    attribute :output_tokens, :integer, public?: true
    attribute :cost_usd, :decimal, public?: true
    attribute :failure, :string, public?: true

    attribute :report, :atom, public?: true, constraints: [one_of: [:fits, :does_not_fit]]

    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :note, UpliftFactory.Notes.Note

    belongs_to :human_account, UpliftFactory.Accounts.HumanAccount do
      allow_nil? false
      attribute_type :integer
    end
  end

  signals_in do
    from UpliftFactory.Notes.Signals do
      # A job, queued in the save's transaction, so a save that rolls back asks
      # nothing, and the save never waits on the day's budget lock. Each save
      # emits its own signal, so Oban's uniqueness check has nothing to find and
      # would only add two queries to every save.
      on :note_saved, :request_label,
        delivery:
          {AshOban.Signals,
           queue: :default,
           max_attempts: 3,
           unique: false,
           actor_persister: UpliftFactory.Actors.Persister}
    end
  end

  actions do
    defaults [:read]

    # Asks for a label on the saved note, as the person or agent who saved it,
    # once the save has committed. The budget's lock, the day's counts and the
    # new decision share this action's short transaction, so two requests never
    # both take the last question. When the site has used today's questions the
    # note keeps no label; a note deleted before its job runs gets no question.
    action :request_label do
      transaction? true
      argument :signal, UpliftFactory.Notes.Signals.NoteSaved, allow_nil?: false

      run fn %{arguments: %{signal: %{note_id: note_id}}}, context ->
        note = Ash.Query.filter(UpliftFactory.Notes.Note, id == ^note_id)

        if Ash.exists?(note, authorize?: false) do
          :ok = UnderDailyBudget.lock()

          __MODULE__
          |> Ash.Changeset.for_create(:ask, %{note_id: note_id}, Ash.Context.to_opts(context))
          |> Ash.create()
          |> case do
            {:ok, _decision} -> :ok
            {:error, %Ash.Error.Forbidden{}} -> :ok
            {:error, error} -> {:error, error}
          end
        else
          {:error, AshOban.Errors.CancelJob.exception(reason: :note_deleted)}
        end
      end
    end

    create :ask do
      accept [:note_id]
      validate present(:note_id)
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      change set_attribute(:pairing_id, actor(:pairing_id))
      change set_attribute(:human_account_id, actor(:human_account_id))
      change set_attribute(:question, Labels.instructions())
      change set_attribute(:choices, Labels.keys())
      change run_oban_trigger(:ask_jev)
    end

    update :ask_jev do
      transaction? false
      require_atomic? false
      change AskJev
    end

    update :failed do
      argument :error, :term
      change RecordFailure
    end

    update :report do
      require_atomic? false
      change {RegentAgents.RequirePairing, repo: UpliftFactory.Repo}
      accept [:report]
      validate present(:report)
      validate RateOnce, always_atomic?: true
    end
  end

  oban do
    triggers do
      trigger :ask_jev do
        action :ask_jev
        where expr(state == :pending)
        # A model call, so it waits in the model queue for labels, never with webhooks.
        queue :labels
        max_attempts 3
        on_error :failed
        on_error_fails_job? true
        # A job that gives up logs one safe line (RegentHttp.UnexpectedFailure), not raw text.
        log_errors? false
        log_final_error? false
        lock_for_update? false
        scheduler_cron false
        worker_module_name UpliftFactory.Notes.Decision.Workers.AskJev
      end
    end
  end

  policies do
    bypass AshOban.Checks.AshObanInteraction do
      authorize_if always()
    end

    policy action([:request_label, :ask]) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action(:ask) do
      authorize_if UnderDailyBudget
    end

    policy action(:report) do
      authorize_if actor_attribute_equals(:role, :human)
      authorize_if {RegentAgents.Checks.Paired, repo: UpliftFactory.Repo}
    end

    policy action_type([:read, :update]) do
      authorize_if expr(human_account_id == ^actor(:human_account_id))
    end
  end

  # Delivered after the change commits, as %{event: "ask" | "ask_jev" | "failed"
  # | "report", payload: decision}, to the writer's notes topic.
  pub_sub do
    module Phoenix.PubSub
    name UpliftFactory.PubSub
    prefix "notes"
    broadcast_type :broadcast
    transform & &1.data

    publish_all :create, [:human_account_id]
    publish_all :update, [:human_account_id]
  end
end

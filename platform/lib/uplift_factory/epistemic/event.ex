defmodule UpliftFactory.Epistemic.Event do
  @moduledoc """
  Append-only typed event stream (`epistemic_events`) recording every contract
  freeze, distant-seed launch, Colab CU lease reconciliation, blind review,
  independent reproduction, sideways discovery, basin exit, split retirement,
  and saturation handover — broadcasting live over `UpliftFactory.PubSub`.
  """

  use Ash.Resource,
    domain: UpliftFactory.Epistemic,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  @event_types [
    :contract_frozen,
    :split_registered,
    :split_accessed,
    :split_retired,
    :wave_spawned,
    :seed_spawned,
    :colab_lease_reconciled,
    :control_eval_finished,
    :dead_end_recorded,
    :sideways_observed,
    :claim_submitted,
    :blind_review_verdict,
    :reviewer_calibrated,
    :reviewer_retired,
    :decision_record_logged,
    :incident_classified,
    :curiosity_probe_triggered,
    :reproduction_finished,
    :basin_exit_triggered,
    :controls_evolved,
    :loop_saturated,
    :handover_sealed,
    :campaign_finalized
  ]

  postgres do
    table "epistemic_events"
    repo(UpliftFactory.Repo)
  end

  attributes do
    uuid_primary_key :id

    attribute :event_type, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: @event_types]

    attribute :actor_role, :string,
      allow_nil?: false,
      default: "system",
      public?: true,
      constraints: [max_length: 64]

    attribute :wave, :integer, allow_nil?: false, default: 0, public?: true
    attribute :seed_id, :string, public?: true, constraints: [max_length: 120]
    attribute :mechanism_family, :string, public?: true, constraints: [max_length: 120]
    attribute :cu_delta, :float, allow_nil?: false, default: 0.0, public?: true
    attribute :payload, :map, allow_nil?: false, default: %{}, public?: true

    create_timestamp :inserted_at, public?: true
  end

  relationships do
    belongs_to :campaign, UpliftFactory.Epistemic.Campaign, allow_nil?: false, public?: true
  end

  actions do
    defaults [:read]

    read :for_campaign do
      argument :campaign_id, :uuid, allow_nil?: false
      filter expr(campaign_id == ^arg(:campaign_id))
      prepare build(sort: [inserted_at: :desc])
    end

    create :append do
      accept [
        :campaign_id,
        :event_type,
        :actor_role,
        :wave,
        :seed_id,
        :mechanism_family,
        :cu_delta,
        :payload
      ]

      change after_action(fn _changeset, event, _context ->
               if Process.whereis(UpliftFactory.PubSub) do
                 Phoenix.PubSub.broadcast(
                   UpliftFactory.PubSub,
                   "epistemic:events",
                   {:epistemic_event, event}
                 )
               end

               {:ok, event}
             end)
    end
  end

  policies do
    policy always() do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end
  end
end

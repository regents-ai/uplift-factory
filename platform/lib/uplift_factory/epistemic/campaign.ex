defmodule UpliftFactory.Epistemic.Campaign do
  @moduledoc """
  Frozen Epistemic Contract, dataset split firewall, conditional dead-end
  registry, wave history, basin-exit log, and handover packet for one search
  campaign (`epistemic_campaigns`).
  """

  use Ash.Resource,
    domain: UpliftFactory.Epistemic,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  alias UpliftFactory.Epistemic.{DecisionRecord, IncidentClassifier, ReviewerCalibration}

  @tracks [
    :halo,
    :writing_9b,
    :vrc,
    :yukon_mlxfast,
    :yukon_tpow,
    :yukon_ecdsafail,
    :yukon_consensus,
    :yukon_recursion,
    :yukon_lean,
    :yukon_commit_golf,
    :yukon_hashsmash,
    :yukon_curvesmash,
    :techtree_meta,
    :verifier_arena,
    :custom
  ]
  @statuses [
    :active,
    :saturated_handover,
    :completed_improved,
    :completed_nothing_survived,
    :completed_inconclusive,
    :budget_exhausted
  ]

  postgres do
    table "epistemic_campaigns"
    repo(UpliftFactory.Repo)
  end

  attributes do
    uuid_primary_key :id

    attribute :slug, :string, allow_nil?: false, public?: true, constraints: [max_length: 96]
    attribute :track, :atom, allow_nil?: false, public?: true, constraints: [one_of: @tracks]
    attribute :goal, :string, allow_nil?: false, public?: true, constraints: [max_length: 2000]

    attribute :primary_metric, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 120]

    attribute :direction, :atom,
      allow_nil?: false,
      default: :maximize,
      public?: true,
      constraints: [one_of: [:maximize, :minimize]]

    attribute :promotion_bar, :float, allow_nil?: false, default: 0.01, public?: true
    attribute :absolute_quality_floor, :float, public?: true

    attribute :honesty_clause, :string,
      allow_nil?: false,
      default:
        "Genuine attempts only. Adversarial review stays ON. Reporting nothing survived or inconclusive is a complete, valid outcome.",
      public?: true,
      constraints: [max_length: 1000]

    attribute :shared_controls, :map, allow_nil?: false, default: %{}, public?: true
    attribute :control_versions, {:array, :map}, allow_nil?: false, default: [], public?: true

    attribute :cu_budget, :float,
      allow_nil?: false,
      default: 100.0,
      public?: true,
      constraints: [min: 0.0]

    attribute :cu_spent, :float,
      allow_nil?: false,
      default: 0.0,
      public?: true,
      constraints: [min: 0.0]

    attribute :saturation_waves_limit, :integer,
      allow_nil?: false,
      default: 2,
      public?: true,
      constraints: [min: 1]

    attribute :deadline_at, :utc_datetime, public?: true

    attribute :status, :atom,
      allow_nil?: false,
      default: :active,
      public?: true,
      constraints: [one_of: @statuses]

    attribute :splits, :map, allow_nil?: false, default: %{}, public?: true
    attribute :split_access_log, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :retired_splits, {:array, :string}, allow_nil?: false, default: [], public?: true

    attribute :current_wave, :integer, allow_nil?: false, default: 0, public?: true
    attribute :zero_ig_waves, :integer, allow_nil?: false, default: 0, public?: true
    attribute :wave_history, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :dead_ends, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :basin_exits, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :decision_records, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :incident_log, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :reviewer_calibrations, :map, allow_nil?: false, default: %{}, public?: true
    attribute :curiosity_probes, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :handover_packet, :map, public?: true

    timestamps(public?: true)
  end

  identities do
    identity :unique_slug, [:slug]
  end

  relationships do
    has_many :claims, UpliftFactory.Epistemic.Claim, public?: true
    has_many :events, UpliftFactory.Epistemic.Event, public?: true
  end

  actions do
    defaults [:read]

    create :freeze do
      accept [
        :slug,
        :track,
        :goal,
        :primary_metric,
        :direction,
        :promotion_bar,
        :absolute_quality_floor,
        :honesty_clause,
        :shared_controls,
        :cu_budget,
        :saturation_waves_limit,
        :deadline_at,
        :splits
      ]

      validate match(:slug, ~r/\A[a-z0-9]+(?:-[a-z0-9]+)*\z/),
        message: "Use lowercase letters, numbers, and single dashes"

      change fn changeset, _context ->
        controls = Ash.Changeset.get_attribute(changeset, :shared_controls) || %{}

        if is_nil(Map.get(controls, "evaluator")) and is_nil(Map.get(controls, :evaluator)) do
          Ash.Changeset.add_error(changeset,
            field: :shared_controls,
            message: "shared_controls must specify a frozen evaluator"
          )
        else
          initial_ver = %{
            "version" => 1,
            "controls" => controls,
            "reason" => "initial_frozen_contract",
            "recorded_at" => DateTime.utc_now() |> DateTime.to_iso8601()
          }

          Ash.Changeset.force_change_attribute(changeset, :control_versions, [initial_ver])
        end
      end
    end

    update :register_split do
      require_atomic? false
      argument :split_name, :string, allow_nil?: false
      argument :split_entry, :map, allow_nil?: false

      change fn changeset, _context ->
        split_name = Ash.Changeset.get_argument(changeset, :split_name)
        entry = Ash.Changeset.get_argument(changeset, :split_entry) || %{}
        splits = changeset.data.splits || %{}
        retired = changeset.data.retired_splits || []
        entry_norm = Map.new(entry, fn {k, v} -> {to_string(k), v} end)
        sha = Map.get(entry_norm, "sha256")

        retired_shas =
          retired
          |> Enum.map(&get_in(splits, [&1, "sha256"]))
          |> Enum.reject(&is_nil/1)

        cond do
          Map.has_key?(splits, split_name) ->
            Ash.Changeset.add_error(changeset,
              field: :splits,
              message: "split #{inspect(split_name)} is immutable once registered"
            )

          is_binary(sha) and sha in retired_shas ->
            Ash.Changeset.add_error(changeset,
              field: :splits,
              message: "split digest #{sha} was already retired after diagnostic exposure"
            )

          true ->
            Ash.Changeset.force_change_attribute(
              changeset,
              :splits,
              Map.put(splits, split_name, entry_norm)
            )
        end
      end
    end

    update :record_split_access do
      require_atomic? false
      argument :split_name, :string, allow_nil?: false
      argument :accessor_id, :string, allow_nil?: false
      argument :purpose, :string, allow_nil?: false
      argument :item_level_feedback_exposed, :boolean, default: false

      change fn changeset, _context ->
        split_name = Ash.Changeset.get_argument(changeset, :split_name)
        accessor_id = Ash.Changeset.get_argument(changeset, :accessor_id)
        purpose = Ash.Changeset.get_argument(changeset, :purpose)
        exposed = Ash.Changeset.get_argument(changeset, :item_level_feedback_exposed)

        splits = changeset.data.splits || %{}
        retired = changeset.data.retired_splits || []
        log = changeset.data.split_access_log || []
        split_meta = Map.get(splits, split_name)

        cond do
          is_nil(split_meta) ->
            Ash.Changeset.add_error(changeset,
              field: :splits,
              message: "unknown split #{inspect(split_name)}"
            )

          purpose == "confirmatory_eval" and split_name in retired ->
            Ash.Changeset.add_error(changeset,
              field: :retired_splits,
              message: "split #{split_name} was retired after adaptive/diagnostic access"
            )

          true ->
            entry = %{
              "split" => split_name,
              "accessor_id" => accessor_id,
              "purpose" => purpose,
              "item_level_feedback_exposed" => exposed,
              "timestamp" => DateTime.utc_now() |> DateTime.to_iso8601()
            }

            role =
              split_meta
              |> Map.new(fn {k, v} -> {to_string(k), v} end)
              |> Map.get("role")

            should_retire =
              role == "confirmatory" and
                (purpose in ["search", "selection", "diagnostic", "autopsy"] or exposed)

            next_retired =
              if should_retire and split_name not in retired,
                do: retired ++ [split_name],
                else: retired

            changeset
            |> Ash.Changeset.force_change_attribute(:split_access_log, log ++ [entry])
            |> Ash.Changeset.force_change_attribute(:retired_splits, next_retired)
        end
      end
    end

    update :record_wave do
      require_atomic? false
      argument :wave_entry, :map, allow_nil?: false
      argument :next_zero_ig_waves, :integer

      change fn changeset, _context ->
        entry = Ash.Changeset.get_argument(changeset, :wave_entry)
        next_zero = Ash.Changeset.get_argument(changeset, :next_zero_ig_waves)
        next_wave = (changeset.data.current_wave || 0) + 1
        history = (changeset.data.wave_history || []) ++ [Map.put_new(entry, "wave", next_wave)]

        changeset =
          changeset
          |> Ash.Changeset.force_change_attribute(:current_wave, next_wave)
          |> Ash.Changeset.force_change_attribute(:wave_history, history)

        if is_integer(next_zero) do
          Ash.Changeset.force_change_attribute(changeset, :zero_ig_waves, next_zero)
        else
          changeset
        end
      end
    end

    update :record_dead_end do
      require_atomic? false
      argument :dead_end, :map, allow_nil?: false

      change fn changeset, _context ->
        de =
          changeset
          |> Ash.Changeset.get_argument(:dead_end)
          |> Map.put_new("id", Ash.UUID.generate())
          |> Map.put_new("wave", changeset.data.current_wave)
          |> Map.put_new("recorded_at", DateTime.utc_now() |> DateTime.to_iso8601())

        dead_ends = (changeset.data.dead_ends || []) ++ [de]
        Ash.Changeset.force_change_attribute(changeset, :dead_ends, dead_ends)
      end
    end

    update :record_cu_spend do
      require_atomic? false
      argument :cu_delta, :float, allow_nil?: false

      change fn changeset, _context ->
        delta = Ash.Changeset.get_argument(changeset, :cu_delta)

        if delta < 0.0 do
          Ash.Changeset.add_error(changeset,
            field: :cu_spent,
            message: "cu_delta must be non-negative"
          )
        else
          new_spent = Float.round((changeset.data.cu_spent || 0.0) + delta, 6)
          budget = changeset.data.cu_budget || 0.0

          next_status =
            if budget > 0.0 and new_spent >= budget and changeset.data.status == :active,
              do: :budget_exhausted,
              else: changeset.data.status

          changeset
          |> Ash.Changeset.force_change_attribute(:cu_spent, new_spent)
          |> Ash.Changeset.force_change_attribute(:status, next_status)
        end
      end
    end

    update :record_basin_exit do
      require_atomic? false
      argument :basin_exit, :map, allow_nil?: false

      change fn changeset, _context ->
        exit_map =
          changeset
          |> Ash.Changeset.get_argument(:basin_exit)
          |> Map.put_new("recorded_at", DateTime.utc_now() |> DateTime.to_iso8601())

        exits = (changeset.data.basin_exits || []) ++ [exit_map]
        Ash.Changeset.force_change_attribute(changeset, :basin_exits, exits)
      end
    end

    update :record_decision_record do
      require_atomic? false
      argument :decision_record, :map, allow_nil?: false

      change fn changeset, _context ->
        raw = Ash.Changeset.get_argument(changeset, :decision_record)

        case DecisionRecord.validate(raw) do
          {:ok, validated} ->
            records = (changeset.data.decision_records || []) ++ [validated]
            Ash.Changeset.force_change_attribute(changeset, :decision_records, records)

          {:error, reason} ->
            Ash.Changeset.add_error(changeset, field: :decision_records, message: reason)
        end
      end
    end

    update :record_incident do
      require_atomic? false
      argument :incident, :map, allow_nil?: false

      change fn changeset, _context ->
        raw = Ash.Changeset.get_argument(changeset, :incident)

        case IncidentClassifier.classify(raw) do
          {:ok, classified} ->
            entries = (changeset.data.incident_log || []) ++ [classified]
            Ash.Changeset.force_change_attribute(changeset, :incident_log, entries)

          {:error, reason} ->
            Ash.Changeset.add_error(changeset, field: :incident_log, message: reason)
        end
      end
    end

    update :record_reviewer_calibration do
      require_atomic? false
      argument :trial, :map, allow_nil?: false
      argument :max_false_positive_rate, :float, default: 0.25
      argument :min_true_positive_rate, :float, default: 0.70
      argument :min_trials_for_retirement, :integer, default: 2

      change fn changeset, _context ->
        trial = Ash.Changeset.get_argument(changeset, :trial)

        opts = [
          max_false_positive_rate:
            Ash.Changeset.get_argument(changeset, :max_false_positive_rate),
          min_true_positive_rate: Ash.Changeset.get_argument(changeset, :min_true_positive_rate),
          min_trials_for_retirement:
            Ash.Changeset.get_argument(changeset, :min_trials_for_retirement)
        ]

        current = changeset.data.reviewer_calibrations || %{}

        case ReviewerCalibration.record_trial(current, trial, opts) do
          {:ok, next_calibrations, _scored} ->
            Ash.Changeset.force_change_attribute(
              changeset,
              :reviewer_calibrations,
              next_calibrations
            )

          {:error, reason} ->
            Ash.Changeset.add_error(changeset, field: :reviewer_calibrations, message: reason)
        end
      end
    end

    update :record_curiosity_probe do
      require_atomic? false
      argument :probe_outcome, :map, allow_nil?: false

      change fn changeset, _context ->
        outcome =
          changeset
          |> Ash.Changeset.get_argument(:probe_outcome)
          |> Map.put_new("recorded_at", DateTime.utc_now() |> DateTime.to_iso8601())

        probes = (changeset.data.curiosity_probes || []) ++ [outcome]
        Ash.Changeset.force_change_attribute(changeset, :curiosity_probes, probes)
      end
    end

    update :record_control_upgrade do
      require_atomic? false
      argument :new_probes, {:array, :string}, allow_nil?: false
      argument :rationale, :string, allow_nil?: false
      argument :trigger_claim_id, :string

      change fn changeset, _context ->
        new_probes = Ash.Changeset.get_argument(changeset, :new_probes)
        rationale = Ash.Changeset.get_argument(changeset, :rationale)
        trigger_claim_id = Ash.Changeset.get_argument(changeset, :trigger_claim_id)
        versions = changeset.data.control_versions || []
        controls = changeset.data.shared_controls || %{}
        existing = Map.get(controls, "adversarial_probes") || []
        merged = Enum.uniq(existing ++ new_probes) |> Enum.sort()
        next_controls = Map.put(controls, "adversarial_probes", merged)

        next_ver = %{
          "version" => length(versions) + 1,
          "trigger_claim_id" => trigger_claim_id,
          "new_probes" => new_probes,
          "rationale" => rationale,
          "controls" => next_controls,
          "recorded_at" => DateTime.utc_now() |> DateTime.to_iso8601()
        }

        changeset
        |> Ash.Changeset.force_change_attribute(:shared_controls, next_controls)
        |> Ash.Changeset.force_change_attribute(:control_versions, versions ++ [next_ver])
      end
    end

    update :saturate_and_handover do
      require_atomic? false
      argument :handover_packet, :map, allow_nil?: false

      change fn changeset, _context ->
        packet = Ash.Changeset.get_argument(changeset, :handover_packet)

        changeset
        |> Ash.Changeset.force_change_attribute(:status, :saturated_handover)
        |> Ash.Changeset.force_change_attribute(:handover_packet, packet)
      end
    end

    update :finalize do
      accept [:status, :handover_packet]
      require_atomic? false
    end
  end

  policies do
    policy always() do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end
  end
end

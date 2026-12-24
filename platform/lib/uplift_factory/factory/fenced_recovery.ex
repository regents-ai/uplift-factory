defmodule UpliftFactory.Factory.FencedRecovery do
  @moduledoc """
  Generation-fenced unattended recovery state machine (PR C / R26-R30).

  Separates process heartbeat, remote worker tree, reusable archive integrity,
  checker receipts, spend reservations, and order delivery retries. Defaults to
  `:shadow` observation mode with opt-in `:canary` enforcement and instant
  rollback to `:shadow`.
  """

  @type mode :: :shadow | :canary

  @doc "Initializes an isolated fenced recovery state record for one job."
  @spec new(String.t(), non_neg_integer(), keyword()) :: map()
  def new(job_id, spend_cap_cents, opts \\ [])
      when is_binary(job_id) and is_integer(spend_cap_cents) and spend_cap_cents >= 0 do
    mode = Keyword.get(opts, :mode, :shadow)

    %{
      job_id: job_id,
      mode: mode,
      generation: Keyword.get(opts, :generation, 1),
      spend_cap_cents: spend_cap_cents,
      reserved_cents: 0,
      status: :running,
      archive_verified: false,
      checker_passed: false,
      delivery_status: :pending,
      delivery_attempts: 0,
      rebuilds_triggered: 0,
      pending_dispatch: nil,
      dispatch_intents: %{},
      audit_log: []
    }
  end

  @doc "Switches controller mode back to `:shadow` immediately."
  @spec rollback_to_shadow(map()) :: map()
  def rollback_to_shadow(state), do: %{state | mode: :shadow}

  @doc "Authorizes at most one generation-fenced replacement launch with atomic reservation (R26/R27)."
  @spec authorize_replacement(map(), map()) ::
          {:ok, map(), map()} | {:shadow, map(), map()} | {:error, atom(), map()}
  def authorize_replacement(state, req) when is_map(state) and is_map(req) do
    dispatch_key = Map.fetch!(req, :dispatch_key)

    case Map.get(state.dispatch_intents, dispatch_key) do
      %{} = existing ->
        state = append_audit(state, :dispatch_idempotent_replay, %{dispatch_key: dispatch_key})
        {:ok, existing, state}

      nil ->
        validate_and_commit_replacement(state, req, dispatch_key)
    end
  end

  defp validate_and_commit_replacement(state, req, dispatch_key) do
    case replacement_block_reason(state, req) do
      nil ->
        commit_replacement(state, req, dispatch_key)

      reason ->
        state =
          append_audit(state, :replacement_refused, %{reason: reason, dispatch_key: dispatch_key})

        {:error, reason, state}
    end
  end

  defp replacement_block_reason(state, req) do
    expected_gen = Map.fetch!(req, :expected_generation)
    reserve_cents = Map.get(req, :reserve_cents, 0)

    checks = [
      {not is_nil(state.pending_dispatch), :ambiguous_dispatch_pending_reconciliation},
      {expected_gen != state.generation, :stale_generation_fenced},
      {Map.get(req, :reusable_archive_intact, false), :reusable_intact_archive_present},
      {Map.get(req, :checkpoint_advancing, false), :checkpoint_advancing},
      {not fresh_full_tree?(req), :stale_or_incomplete_worker_poll},
      {has_live_work?(req), :active_workers_or_pending_work},
      {exceeds_spend_cap?(state, reserve_cents), :insufficient_remaining_spend_cap}
    ]

    Enum.find_value(checks, fn
      {true, reason} -> reason
      {false, _reason} -> nil
    end)
  end

  defp exceeds_spend_cap?(state, reserve_cents) do
    reserve_cents < 0 or state.reserved_cents + reserve_cents > state.spend_cap_cents
  end

  defp fresh_full_tree?(req) do
    launched = Map.get(req, :worker_launched_us)
    polled = Map.get(req, :latest_poll_us)

    Map.get(req, :covers_tree, true) == true and is_integer(launched) and is_integer(polled) and
      polled >= launched
  end

  defp has_live_work?(req) do
    Map.get(req, :active_workers, 0) > 0 or Map.get(req, :pending_launches, 0) > 0 or
      Map.get(req, :pending_descendants, 0) > 0
  end

  defp commit_replacement(%{mode: :shadow} = state, req, dispatch_key) do
    proposal = %{
      shadow_would_authorize: true,
      next_generation: state.generation + 1,
      reserve_cents: Map.get(req, :reserve_cents, 0),
      dispatch_key: dispatch_key
    }

    {:shadow, proposal, append_audit(state, :shadow_replacement_recommended, proposal)}
  end

  defp commit_replacement(state, req, dispatch_key) do
    reserve = Map.get(req, :reserve_cents, 0)
    next_gen = state.generation + 1

    intent = %{
      job_id: state.job_id,
      generation: next_gen,
      fencing_token: "#{state.job_id}:gen-#{next_gen}",
      dispatch_key: dispatch_key,
      reserve_cents: reserve,
      status: :dispatched,
      reservation_released: false
    }

    next_state =
      state
      |> Map.put(:generation, next_gen)
      |> Map.put(:reserved_cents, state.reserved_cents + reserve)
      |> Map.put(:rebuilds_triggered, state.rebuilds_triggered + 1)
      |> Map.put(:dispatch_intents, Map.put(state.dispatch_intents, dispatch_key, intent))
      |> append_audit(:replacement_authorized, intent)

    {:ok, intent, next_state}
  end

  @doc "Marks a launch ambiguous after a lost provider ACK, holding the reservation open (R27)."
  @spec mark_launch_ambiguous(map(), String.t(), String.t()) :: map()
  def mark_launch_ambiguous(state, dispatch_key, error \\ "ack_timeout") do
    intents =
      Map.update!(
        state.dispatch_intents,
        dispatch_key,
        &Map.merge(&1, %{status: :ambiguous_ack, error: error})
      )

    state
    |> Map.put(:dispatch_intents, intents)
    |> Map.put(:pending_dispatch, dispatch_key)
    |> Map.put(:status, :reconciling_launch)
    |> append_audit(:launch_ack_ambiguous, %{dispatch_key: dispatch_key, error: error})
  end

  @doc "Reconciles an ambiguous launch against authoritative provider state (R27)."
  @spec reconcile_launch(map(), String.t(), :accepted | :absent | :unresolved, String.t() | nil) ::
          {atom(), map()}
  def reconcile_launch(state, dispatch_key, :accepted, remote_handle) do
    intents =
      Map.update!(
        state.dispatch_intents,
        dispatch_key,
        &Map.merge(&1, %{status: :accepted_reconciled, remote_handle: remote_handle})
      )

    next =
      state
      |> Map.put(:dispatch_intents, intents)
      |> Map.put(:pending_dispatch, nil)
      |> Map.put(:status, :running)
      |> append_audit(:dispatch_reconciled_accepted, %{
        dispatch_key: dispatch_key,
        remote_handle: remote_handle
      })

    {:adopt_existing_worker, next}
  end

  def reconcile_launch(state, dispatch_key, :absent, _remote_handle) do
    intent = Map.fetch!(state.dispatch_intents, dispatch_key)
    release = if intent.reservation_released, do: 0, else: intent.reserve_cents

    intents =
      Map.put(
        state.dispatch_intents,
        dispatch_key,
        Map.merge(intent, %{status: :confirmed_absent, reservation_released: true})
      )

    next =
      state
      |> Map.put(:dispatch_intents, intents)
      |> Map.put(:reserved_cents, max(0, state.reserved_cents - release))
      |> Map.put(:pending_dispatch, nil)
      |> Map.put(:status, :ready_for_retry)
      |> append_audit(:dispatch_reconciled_absent, %{dispatch_key: dispatch_key})

    {:allow_fresh_fenced_launch, next}
  end

  def reconcile_launch(state, dispatch_key, :unresolved, _remote_handle) do
    next =
      state
      |> Map.put(:status, :held_for_review)
      |> append_audit(:dispatch_reconciled_unresolved, %{dispatch_key: dispatch_key})

    {:hold_for_review, next}
  end

  @doc "Fences stale-generation callbacks while preserving the audit log (R28)."
  @spec handle_callback(map(), pos_integer(), atom()) :: {:accepted | :ignored_stale, map()}
  def handle_callback(state, callback_generation, event_kind)
      when callback_generation < state.generation do
    next =
      append_audit(state, :stale_callback_ignored, %{
        callback_generation: callback_generation,
        current_generation: state.generation,
        event_kind: event_kind
      })

    {:ignored_stale, next}
  end

  def handle_callback(state, callback_generation, event_kind) do
    updated =
      case event_kind do
        :archive_verified -> %{state | archive_verified: true}
        :checker_passed -> %{state | checker_passed: true}
        _other -> state
      end

    {:accepted,
     append_audit(updated, :callback_accepted, %{
       callback_generation: callback_generation,
       event_kind: event_kind
     })}
  end

  @doc "Refuses job closure while active workers, pending launches, or descendants remain (R29)."
  @spec check_closure(map(), map()) :: {:ok, map()} | {:hold, atom(), map()}
  def check_closure(state, tree) do
    cond do
      not state.archive_verified or not state.checker_passed ->
        {:hold, :unverified_output_or_missing_checker,
         append_audit(state, :closure_held, %{reason: :unverified_output_or_missing_checker})}

      has_live_work?(tree) or not is_nil(state.pending_dispatch) ->
        {:hold, :workers_or_continuations_still_active,
         append_audit(state, :closure_held, %{reason: :workers_or_continuations_still_active})}

      true ->
        {:ok,
         state
         |> Map.put(:status, :completed_quiescent)
         |> append_audit(:closure_confirmed, %{generation: state.generation})}
    end
  end

  @doc "Isolates failed deliveries to retry upload only without rebuilding a completed job (R30)."
  @spec record_delivery_failure(map(), String.t()) :: {:retry_delivery_only, map()}
  def record_delivery_failure(state, error) do
    next =
      state
      |> Map.put(:delivery_attempts, state.delivery_attempts + 1)
      |> Map.put(:delivery_status, :retry_delivery_only)
      |> append_audit(:delivery_failed_retry_only, %{error: error})

    {:retry_delivery_only, next}
  end

  defp append_audit(state, event, detail) do
    entry = Map.merge(detail, %{event: event, ts: DateTime.utc_now() |> DateTime.to_iso8601()})
    %{state | audit_log: state.audit_log ++ [entry]}
  end
end

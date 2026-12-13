defmodule Mix.Tasks.UpliftFactory.Epistemic do
  @shortdoc "Runs UpliftFactory.Epistemic Ash backend actions via JSON stdin/stdout."
  @moduledoc """
  Operator and Python-runner CLI bridge into `UpliftFactory.Epistemic` Postgres
  resources (`Campaign`, `Claim`, `Event`) and engines (`BasinExitEngine`,
  `SaturationMonitor`, `ColabBurnAllocator`).

  Usage:
      echo '{"contract": {...}}' | mix uplift_factory.epistemic freeze
      mix uplift_factory.epistemic status
      mix uplift_factory.epistemic allocate
  """

  use Mix.Task

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Epistemic
  alias UpliftFactory.Epistemic.{BasinExitEngine, Claim, ColabBurnAllocator, SaturationMonitor}

  @impl Mix.Task
  def run([command | rest]) do
    Mix.Task.run("app.start")
    actor = %SystemActor{}
    input = parse_input(command, rest)

    case dispatch(command, input, actor) do
      {:ok, payload} ->
        IO.puts(Jason.encode!(payload))

      {:error, reason} ->
        Mix.raise("uplift_factory.epistemic #{command} failed: #{inspect(reason)}")
    end
  end

  def run([]) do
    Mix.raise(
      "Usage: mix uplift_factory.epistemic <freeze|event|claim|review|reproduce|allocate|basin-check|resurface|status> [--json '{...}']"
    )
  end

  defp parse_input(command, rest) do
    case OptionParser.parse(rest, strict: [json: :string, slug: :string]) do
      {[json: raw], _, _} -> decode_or_empty(String.trim(raw))
      {[slug: slug], _, _} -> %{"slug" => slug}
      _ when command in ["status", "allocate"] -> %{}
      _ -> read_stdin_json()
    end
  end

  defp dispatch("freeze", input, actor), do: handle_freeze(input, actor)
  defp dispatch("event", input, actor), do: handle_event(input, actor)
  defp dispatch("claim", input, actor), do: handle_claim(input, actor)
  defp dispatch("review", input, actor), do: handle_review(input, actor)
  defp dispatch("reproduce", input, actor), do: handle_reproduce(input, actor)
  defp dispatch("allocate", input, actor), do: handle_allocate(input, actor)
  defp dispatch("basin-check", input, actor), do: handle_basin_check(input, actor)
  defp dispatch("resurface", input, actor), do: handle_resurface(input, actor)
  defp dispatch("status", input, actor), do: handle_status(input, actor)
  defp dispatch(other, _input, _actor), do: {:error, "unknown epistemic command: #{other}"}

  defp handle_freeze(input, actor) do
    c = Map.get(input, "contract") || input

    attrs = %{
      slug: Map.fetch!(c, "slug"),
      track: String.to_existing_atom(Map.get(c, "track", "custom")),
      goal: Map.fetch!(c, "goal"),
      primary_metric: Map.fetch!(c, "primary_metric"),
      direction: String.to_existing_atom(Map.get(c, "direction", "maximize")),
      promotion_bar: to_float(Map.get(c, "promotion_bar", 0.01)),
      absolute_quality_floor: maybe_float(Map.get(c, "absolute_quality_floor")),
      honesty_clause:
        Map.get(
          c,
          "honesty_clause",
          "Genuine attempts only. Adversarial review stays ON."
        ),
      shared_controls: Map.get(c, "shared_controls", %{}),
      cu_budget: to_float(Map.get(c, "cu_budget", 100.0)),
      saturation_waves_limit: Map.get(c, "saturation_waves_limit", 2),
      deadline_at: parse_datetime(Map.get(c, "deadline_utc") || Map.get(c, "deadline_at")),
      splits: Map.get(c, "splits", %{})
    }

    with {:ok, camp} <- Epistemic.freeze_contract(attrs, actor: actor),
         {:ok, _ev} <-
           Epistemic.append_event(
             %{
               campaign_id: camp.id,
               event_type: :contract_frozen,
               actor_role: "coordinator",
               wave: 0,
               payload: %{"slug" => camp.slug, "track" => to_string(camp.track)}
             },
             actor: actor
           ) do
      {:ok, serialize_campaign(camp)}
    end
  end

  defp handle_event(input, actor) do
    slug = Map.fetch!(input, "slug")
    ev_type = String.to_existing_atom(Map.fetch!(input, "event_type"))
    cu_delta = to_float(Map.get(input, "cu_delta", 0.0))
    payload = Map.get(input, "payload", %{})

    with {:ok, camp} <- Epistemic.get_campaign_by_slug(slug, actor: actor),
         {:ok, ev} <-
           Epistemic.append_event(
             %{
               campaign_id: camp.id,
               event_type: ev_type,
               actor_role: Map.get(input, "actor_role", "system"),
               wave: Map.get(input, "wave", camp.current_wave),
               seed_id: Map.get(input, "seed_id"),
               mechanism_family: Map.get(input, "mechanism_family"),
               cu_delta: cu_delta,
               payload: payload
             },
             actor: actor
           ) do
      _ = project_campaign_state(camp, ev_type, cu_delta, payload, actor)
      {:ok, %{id: ev.id, event_type: to_string(ev.event_type), wave: ev.wave}}
    end
  end

  defp project_campaign_state(camp, :split_accessed, _cu, payload, actor) do
    Epistemic.record_split_access(
      camp,
      %{
        split_name: Map.get(payload, "split"),
        accessor_id: Map.get(payload, "accessor_id", "unknown"),
        purpose: Map.get(payload, "purpose", "diagnostic"),
        item_level_feedback_exposed: Map.get(payload, "item_level_feedback_exposed", false)
      },
      actor: actor
    )
  end

  defp project_campaign_state(camp, :wave_spawned, _cu, payload, actor) do
    Epistemic.record_wave(camp, %{wave_entry: payload}, actor: actor)
  end

  defp project_campaign_state(camp, :cu_spend_recorded, cu_delta, _payload, actor)
       when cu_delta > 0.0 do
    Epistemic.record_cu_spend(camp, %{cu_delta: cu_delta}, actor: actor)
  end

  defp project_campaign_state(camp, :dead_end_recorded, _cu, payload, actor) do
    Epistemic.record_dead_end(camp, %{dead_end: payload}, actor: actor)
  end

  defp project_campaign_state(camp, :basin_exit_triggered, _cu, payload, actor) do
    Epistemic.record_basin_exit(camp, %{basin_exit: payload}, actor: actor)
  end

  defp project_campaign_state(camp, ev_type, _cu, payload, actor)
       when ev_type in [:handover_sealed, :saturation_handover] do
    Epistemic.saturate_and_handover(camp, %{handover_packet: payload}, actor: actor)
  end

  defp project_campaign_state(camp, :campaign_finalized, _cu, payload, actor) do
    status_str = Map.get(payload, "status", "completed_inconclusive")
    status = String.to_existing_atom(status_str)
    handover = Map.get(payload, "handover_packet")
    Epistemic.finalize_campaign(camp, %{status: status, handover_packet: handover}, actor: actor)
  end

  defp project_campaign_state(_camp, _other, _cu, _payload, _actor), do: :ok

  defp handle_claim(input, actor) do
    slug = Map.fetch!(input, "slug")
    c = Map.get(input, "claim") || input

    with {:ok, camp} <- Epistemic.get_campaign_by_slug(slug, actor: actor),
         {:ok, claim} <-
           Epistemic.submit_claim(
             %{
               campaign_id: camp.id,
               kind: String.to_existing_atom(Map.get(c, "kind", "primary")),
               seed_id: Map.fetch!(c, "seed_id"),
               wave: Map.get(c, "wave", camp.current_wave),
               mechanism_family: Map.fetch!(c, "mechanism_family"),
               claimant_id: Map.fetch!(c, "claimant_id"),
               claim_statement: Map.fetch!(c, "claim_statement"),
               first_unjustified_step: Map.fetch!(c, "first_unjustified_step"),
               artifact_path: Map.get(c, "artifact_path", ""),
               artifact_sha256: Map.get(c, "artifact_sha256", "unhashed"),
               control_metrics: Map.get(c, "control_metrics", %{}),
               sideways_origin: Map.get(c, "sideways_origin"),
               required_failure_modes:
                 Map.get(c, "required_failure_modes", [
                   "evaluator_exploit_or_leakage",
                   "statistical_unit_mirage"
                 ])
             },
             actor: actor
           ) do
      {:ok, serialize_claim(claim)}
    end
  end

  defp handle_review(input, actor) do
    claim_id = Map.fetch!(input, "claim_id")
    r = Map.get(input, "review") || input

    with {:ok, claim} <- Epistemic.get_claim(claim_id, actor: actor),
         {:ok, updated} <-
           Epistemic.record_blind_review(
             claim,
             %{
               reviewer_id: Map.fetch!(r, "reviewer_id"),
               failure_mode: Map.fetch!(r, "failure_mode"),
               joint_status: Map.fetch!(r, "joint_status"),
               concrete_probe_run: Map.fetch!(r, "concrete_probe_run"),
               failure_found: Map.fetch!(r, "failure_found"),
               residual_uncertainty: Map.fetch!(r, "residual_uncertainty")
             },
             actor: actor
           ) do
      {:ok, serialize_claim(updated)}
    end
  end

  defp handle_reproduce(input, actor) do
    claim_id = Map.fetch!(input, "claim_id")
    r = Map.get(input, "reproduction") || input

    with {:ok, claim} <- Epistemic.get_claim(claim_id, actor: actor),
         {:ok, updated} <-
           Epistemic.record_reproduction(
             claim,
             %{
               reproducer_id: Map.fetch!(r, "reproducer_id"),
               reproduced: Map.fetch!(r, "reproduced"),
               measured_baseline: Map.get(r, "measured_baseline", %{}),
               measured_candidate: Map.get(r, "measured_candidate", %{}),
               discrepancy: Map.get(r, "discrepancy", ""),
               verdict: Map.fetch!(r, "verdict")
             },
             actor: actor
           ) do
      {:ok, serialize_claim(updated)}
    end
  end

  defp handle_allocate(input, actor) do
    cap = to_float(Map.get(input, "global_cu_cap", 1200.0))
    max_vms = Map.get(input, "max_vms", 3)

    with {:ok, campaigns} <- Epistemic.list_campaigns(actor: actor) do
      {:ok, ColabBurnAllocator.allocate(campaigns, global_cu_cap: cap, max_vms: max_vms)}
    end
  end

  defp handle_basin_check(input, actor) do
    slug = Map.fetch!(input, "slug")

    with {:ok, camp} <- Epistemic.get_campaign_by_slug(slug, actor: actor),
         {:ok, claims} <- Epistemic.list_claims_for_campaign(camp.id, actor: actor) do
      {:ok, BasinExitEngine.evaluate_basin(camp, claims)}
    end
  end

  defp handle_resurface(input, actor) do
    slug = Map.fetch!(input, "slug")
    triggers = Map.get(input, "triggers", [])

    with {:ok, camp} <- Epistemic.get_campaign_by_slug(slug, actor: actor) do
      {:ok, %{resurfaced: BasinExitEngine.resurface_dead_ends(camp.dead_ends, triggers)}}
    end
  end

  defp handle_status(input, actor) do
    case Map.get(input, "slug") do
      nil ->
        with {:ok, campaigns} <- Epistemic.list_campaigns(actor: actor) do
          {:ok,
           %{
             portfolio: ColabBurnAllocator.allocate(campaigns),
             campaigns: Enum.map(campaigns, &serialize_campaign/1)
           }}
        end

      slug ->
        with {:ok, camp} <- Epistemic.get_campaign_by_slug(slug, actor: actor),
             {:ok, claims} <- Epistemic.list_claims_for_campaign(camp.id, actor: actor) do
          {:ok,
           %{
             campaign: serialize_campaign(camp),
             claims: Enum.map(claims, &serialize_claim/1),
             saturation_preview: SaturationMonitor.evaluate_wave(camp, claims)
           }}
        end
    end
  end

  defp serialize_campaign(c) do
    %{
      id: c.id,
      slug: c.slug,
      track: to_string(c.track),
      status: to_string(c.status),
      cu_budget: c.cu_budget,
      cu_spent: c.cu_spent,
      current_wave: c.current_wave,
      zero_ig_waves: c.zero_ig_waves,
      retired_splits: c.retired_splits,
      dead_ends_count: length(c.dead_ends || []),
      basin_exits_count: length(c.basin_exits || [])
    }
  end

  defp serialize_claim(%Claim{} = c) do
    %{
      id: c.id,
      kind: to_string(c.kind),
      seed_id: c.seed_id,
      wave: c.wave,
      mechanism_family: c.mechanism_family,
      state: to_string(c.state),
      reviews_count: length(c.reviews || []),
      reproduced: get_in(c.reproduction || %{}, ["reproduced"])
    }
  end

  defp read_stdin_json do
    case IO.read(:stdio, :eof) do
      :eof -> %{}
      {:error, _} -> %{}
      raw when is_binary(raw) -> decode_or_empty(String.trim(raw))
    end
  end

  defp decode_or_empty(""), do: %{}
  defp decode_or_empty(text), do: Jason.decode!(text)

  defp parse_datetime(nil), do: nil

  defp parse_datetime(raw) when is_binary(raw) do
    case DateTime.from_iso8601(raw) do
      {:ok, dt, _} -> dt
      _ -> nil
    end
  end

  defp to_float(v) when is_float(v), do: v
  defp to_float(v) when is_integer(v), do: v * 1.0
  defp to_float(_), do: 0.0

  defp maybe_float(nil), do: nil
  defp maybe_float(v), do: to_float(v)
end

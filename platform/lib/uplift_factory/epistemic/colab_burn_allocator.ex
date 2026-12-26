defmodule UpliftFactory.Epistemic.ColabBurnAllocator do
  @moduledoc """
  Portfolio UCB scheduler allocating up to 3 concurrent Google Colab VMs across
  active `UpliftFactory.Epistemic` campaigns under a hard global CU ceiling
  (default 1,200.0 CU).
  """

  @default_global_cu_cap 1200.0
  @default_max_vms 3

  @cu_per_hour %{
    "CPU" => 0.08,
    "T4" => 1.24,
    "L4" => 2.33,
    "A100" => 8.16,
    "G4" => 11.20,
    "H100" => 14.50
  }

  @track_default_gpu %{
    halo: "G4",
    writing_9b: "G4",
    vrc: "L4",
    yukon_mlxfast: "A100",
    yukon_tpow: "H100",
    yukon_ecdsafail: "CPU",
    yukon_consensus: "CPU",
    yukon_recursion: "CPU",
    yukon_lean: "CPU",
    yukon_commit_golf: "CPU",
    yukon_hashsmash: "L4",
    yukon_curvesmash: "L4",
    techtree_meta: "A100",
    verifier_arena: "A100",
    custom: "L4"
  }

  @doc """
  Graduated F6 Multi-Agent Quota & VM Fan-Out Cap.
  Caps simultaneous worker launches against remaining turn quota (holding back a
  reserve for submission/recovery turns) and active VM concurrency limits.
  """
  @spec plan_quota_safe_fanout(keyword()) :: map()
  def plan_quota_safe_fanout(opts \\ []) do
    req = max(1, Keyword.get(opts, :requested_agents, 1))
    rem_turns = max(0, Keyword.get(opts, :remaining_quota_turns, 0))
    per_agent = max(1, Keyword.get(opts, :expected_turns_per_agent, 12))
    reserve = opts |> Keyword.get(:reserve_fraction, 0.20) |> to_float() |> min(0.50) |> max(0.0)
    max_vms = max(1, Keyword.get(opts, :max_vms, @default_max_vms))
    max_per_vm = max(1, Keyword.get(opts, :max_agents_per_vm, 2))

    usable_turns = trunc(rem_turns * (1.0 - reserve))
    quota_cap = div(usable_turns, per_agent)
    vm_cap = max_vms * max_per_vm
    approved = min(req, min(quota_cap, vm_cap))
    throttled = approved < req

    reason =
      cond do
        approved == 0 -> "quota_exhausted_defer_wave"
        throttled -> "throttled_for_quota_and_vm_safety"
        true -> "within_quota_and_vm_budget"
      end

    %{
      requested_agents: req,
      approved_agents: approved,
      throttled: throttled,
      usable_turns: usable_turns,
      quota_cap: quota_cap,
      vm_cap: vm_cap,
      reason: reason
    }
  end

  @doc "Computes portfolio CU consumption and schedules up to `max_vms` concurrent Colab slots."
  @spec allocate([map()], keyword()) :: map()
  def allocate(campaigns, opts \\ []) when is_list(campaigns) do
    global_cap = Keyword.get(opts, :global_cu_cap, @default_global_cu_cap) * 1.0
    max_vms = Keyword.get(opts, :max_vms, @default_max_vms)
    total_spent = sum_spent(campaigns)
    remaining = max(0.0, Float.round(global_cap - total_spent, 4))

    if remaining <= 0.0 do
      halted_allocation(global_cap, total_spent, max_vms)
    else
      active_allocation(campaigns, global_cap, total_spent, remaining, max_vms, opts)
    end
  end

  defp halted_allocation(global_cap, total_spent, max_vms) do
    %{
      global_cu_cap: global_cap,
      total_cu_spent: total_spent,
      global_cu_remaining: 0.0,
      max_concurrent_vms: max_vms,
      slots: [],
      halted_reason: "global_cu_cap_reached"
    }
  end

  defp active_allocation(campaigns, global_cap, total_spent, remaining, max_vms, opts) do
    now = Keyword.get(opts, :now, DateTime.utc_now())
    preferred_tiers = Keyword.get(opts, :preferred_tiers, %{})
    active = Enum.filter(campaigns, &eligible_campaign?/1)
    total_waves = total_campaign_waves(active)

    ranked =
      active
      |> Enum.map(&score_campaign(&1, total_waves, now))
      |> Enum.sort_by(&elem(&1, 0), :desc)
      |> Enum.take(max_vms)

    slots = build_slots(ranked, remaining, preferred_tiers)

    %{
      global_cu_cap: global_cap,
      total_cu_spent: total_spent,
      global_cu_remaining: remaining,
      max_concurrent_vms: max_vms,
      slots: slots,
      halted_reason: nil
    }
  end

  defp sum_spent(campaigns) do
    campaigns
    |> Enum.reduce(0.0, fn c, acc -> acc + to_float(Map.get(c, :cu_spent, 0.0)) end)
    |> Float.round(4)
  end

  defp eligible_campaign?(c) do
    Map.get(c, :status) == :active and
      to_float(Map.get(c, :cu_budget, 0.0)) > to_float(Map.get(c, :cu_spent, 0.0))
  end

  defp total_campaign_waves(active) do
    active
    |> Enum.reduce(0, fn c, acc -> acc + max(1, Map.get(c, :current_wave, 0)) end)
    |> max(1)
  end

  defp score_campaign(c, total_waves, now) do
    ig_total =
      (Map.get(c, :wave_history) || [])
      |> Enum.map(&stringify_keys/1)
      |> Enum.reduce(0, fn w, acc -> acc + Map.get(w, "information_gain", 0) end)

    cu_eff = max(1.0, to_float(Map.get(c, :cu_spent, 0.0)))
    pulls = max(1, Map.get(c, :current_wave, 0))
    exploit = (ig_total + 1.0) / cu_eff
    explore = :math.sqrt(2.0 * :math.log(total_waves + 2.0) / pulls)
    urgency = deadline_urgency(Map.get(c, :deadline_at), now)
    {(exploit + explore) * urgency, urgency, c}
  end

  defp build_slots(ranked, remaining, preferred_tiers) do
    slot_count = max(1, length(ranked))

    {slots, _pool_left} =
      ranked
      |> Enum.with_index(1)
      |> Enum.map_reduce(remaining, fn {{ucb, urgency, c}, idx}, pool_left ->
        camp_rem =
          max(0.0, to_float(Map.get(c, :cu_budget, 0.0)) - to_float(Map.get(c, :cu_spent, 0.0)))

        denom = max(1, slot_count - idx + 1)
        slice = min(camp_rem, min(pool_left / denom, 80.0)) |> Float.round(2)
        slug = Map.get(c, :slug)
        track = Map.get(c, :track, :custom)
        gpu = Map.get(preferred_tiers, slug) || Map.get(@track_default_gpu, track, "L4")

        slot = %{
          slot_index: idx,
          campaign_slug: slug,
          track: to_string(track),
          gpu_tier: gpu,
          cu_per_hour: Map.get(@cu_per_hour, gpu, 2.33),
          recommended_cu_slice: slice,
          ucb_score: Float.round(ucb, 4),
          urgency_multiplier: Float.round(urgency, 2)
        }

        {slot, max(0.0, pool_left - slice)}
      end)

    slots
  end

  defp deadline_urgency(nil, _now), do: 1.0

  defp deadline_urgency(%DateTime{} = deadline, %DateTime{} = now) do
    hours_left = DateTime.diff(deadline, now, :second) / 3600.0

    cond do
      hours_left <= 0.0 -> 0.1
      hours_left <= 24.0 -> 3.0
      hours_left <= 48.0 -> 2.0
      hours_left <= 168.0 -> 1.35
      true -> 1.0
    end
  end

  defp deadline_urgency(deadline_str, now) when is_binary(deadline_str) do
    case DateTime.from_iso8601(deadline_str) do
      {:ok, dt, _} -> deadline_urgency(dt, now)
      _ -> 1.0
    end
  end

  defp deadline_urgency(_, _), do: 1.0

  defp stringify_keys(map) when is_map(map) do
    Map.new(map, fn {k, v} -> {to_string(k), v} end)
  end

  defp to_float(v) when is_float(v), do: v
  defp to_float(v) when is_integer(v), do: v * 1.0
  defp to_float(_), do: 0.0
end

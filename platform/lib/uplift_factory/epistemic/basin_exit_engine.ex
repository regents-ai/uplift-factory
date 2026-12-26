defmodule UpliftFactory.Epistemic.BasinExitEngine do
  @moduledoc """
  Thermodynamic idea-basin exit controller and conditional dead-end resurrection
  matcher for `UpliftFactory.Epistemic`.

  Operationalizes the B.6 distant-seed and idea-basin-exit discipline:
  1. Validates that parallel waves span distinct mechanism families (`>= min_families`).
  2. Detects local-basin trapping via rolling novelty collapse and zero recent
     verified promotions per compute unit.
  3. Emits deterministic escape directives cycling through four orthogonal
     operators: `:inversion`, `:dual_flip`, `:cross_campaign_transplant`, and
     `:worst_slice_refocus`.
  4. Resurfaces dormant conditional dead ends whenever changed hardware,
     base model, upstream head, or parser satisfies their `retest_triggers`.
  """

  @escape_operators [
    :inversion,
    :dual_flip,
    :cross_campaign_transplant,
    :worst_slice_refocus
  ]

  @default_curiosity_fraction 0.08
  @min_curiosity_fraction 0.05
  @max_curiosity_fraction 0.10

  @doc "Validates that a proposed wave explores distinct mechanism families."
  @spec validate_distant_wave([map()], pos_integer()) ::
          {:ok, [String.t()]} | {:error, String.t()}
  def validate_distant_wave(seeds, min_families \\ 4) when is_list(seeds) do
    families =
      Enum.map(seeds, fn seed ->
        seed
        |> stringify_keys()
        |> Map.get("mechanism_family", "")
        |> to_string()
        |> String.trim()
      end)

    unique_count = families |> Enum.uniq() |> length()

    cond do
      Enum.count_until(seeds, min_families) < min_families ->
        {:error,
         "distant-seed wave requires at least #{min_families} seeds; got #{length(seeds)}"}

      Enum.any?(families, &(&1 == "")) ->
        {:error, "every seed must declare a non-empty mechanism_family"}

      unique_count < min_families ->
        {:error,
         "local-basin clone rejected: only #{unique_count} distinct families < #{min_families}"}

      true ->
        {:ok, families}
    end
  end

  @doc """
  Evaluates whether a campaign is trapped in a local idea basin and, if so,
  returns the next escape operator and structured directive.
  """
  @spec evaluate_basin(map(), [map()], [map()], keyword()) :: map()
  def evaluate_basin(campaign, claims, other_verified_claims \\ [], opts \\ []) do
    waves = Map.get(campaign, :wave_history) || []

    case waves do
      [_, _ | _] ->
        evaluate_mature_basin(campaign, waves, claims, other_verified_claims, opts)

      _too_few ->
        %{
          trapped: false,
          reason: "insufficient_waves_for_basin_detection",
          novelty_ratio: 1.0,
          operator: nil,
          directive: nil
        }
    end
  end

  @doc """
  Enforces the Ship-First-Valid-#1 Two-Stage Shipping Gate so campaigns do not
  burn hours polishing marginal parameters once a verified candidate clears the
  live promotion bar on an uncontested track or past `max_polish_minutes`.
  """
  @spec evaluate_ship_first(map(), keyword()) :: map()
  def evaluate_ship_first(candidate, opts \\ []) when is_map(candidate) do
    cand = stringify_keys(candidate)
    direction = Map.get(cand, "direction", Keyword.get(opts, :direction, "minimize"))
    eq_passed? = Map.get(cand, "equivalence_passed") == true
    cand_score = to_float(Map.get(cand, "candidate_score"))
    live_score = to_float(Map.get(cand, "live_frontier_score"))
    min_delta = to_float(Keyword.get(opts, :min_delta, 0.0))

    validating_rivals =
      Map.get(cand, "validating_rivals", Keyword.get(opts, :validating_rivals, 0))

    polish_minutes =
      to_float(
        Map.get(cand, "polish_minutes_elapsed", Keyword.get(opts, :polish_minutes_elapsed, 0.0))
      )

    max_polish = to_float(Keyword.get(opts, :max_polish_minutes, 20.0))

    delta = Float.round(cand_score - live_score, 6)

    improved? =
      case direction do
        "maximize" -> cand_score - live_score > min_delta
        _minimize -> live_score - cand_score > min_delta
      end

    cond do
      not eq_passed? ->
        %{
          should_ship_now: false,
          action: "block_unverified_candidate",
          improved: false,
          delta: delta,
          reason: "Candidate has not passed exact equivalence/parity verification."
        }

      not improved? ->
        %{
          should_ship_now: false,
          action: "keep_searching",
          improved: false,
          delta: delta,
          reason: "Candidate does not yet clear the live promotion bar."
        }

      validating_rivals == 0 or polish_minutes >= max_polish ->
        trigger = if(validating_rivals == 0, do: "uncontested_track", else: "polish_cap_reached")

        %{
          should_ship_now: true,
          action: "freeze_and_submit_wave1",
          improved: true,
          trigger: trigger,
          delta: delta,
          reason:
            "Verified #1 clears live frontier (trigger=#{trigger}); freeze and submit Wave 1 now and stack polish into Wave 2."
        }

      true ->
        %{
          should_ship_now: false,
          action: "brief_bounded_polish",
          improved: true,
          delta: delta,
          remaining_polish_minutes: Float.round(max(0.0, max_polish - polish_minutes), 2),
          reason: "Verified #1 under active rival contention within bounded polish window."
        }
    end
  end

  @doc """
  Graduated F5 Phase 0 Harness-Telemetry & Pre-Code Prior-Art Readiness Gate.
  Blocks coding or submission when scorer source, recent prior-art ablations,
  or oracle calibration are missing, or when `candidate_mechanism` overlaps an
  already-nulled peer ablation.
  """
  @spec audit_phase0_readiness(map()) :: map()
  def audit_phase0_readiness(params) when is_map(params) do
    p = stringify_keys(params)
    harness_ok? = Map.get(p, "harness_source_audited") == true
    prior_ok? = Map.get(p, "prior_art_checked") == true
    cal_ok? = Map.get(p, "oracle_calibrated", true) == true
    mech = normalize_token(Map.get(p, "candidate_mechanism", ""))
    nulled = Map.get(p, "known_nulled_ablations") || []

    missing =
      []
      |> maybe_add(not harness_ok?, "harness_source_audited")
      |> maybe_add(not prior_ok?, "prior_art_checked")
      |> maybe_add(not cal_ok?, "oracle_calibrated")
      |> Enum.reverse()

    matched_nulled =
      if mech == "" do
        []
      else
        Enum.filter(nulled, fn item ->
          norm = normalize_token(item)
          norm != "" and (String.contains?(mech, norm) or String.contains?(norm, mech))
        end)
      end

    cond do
      matched_nulled != [] ->
        %{
          ready: false,
          action: "reject_duplicate_nulled_ablation",
          missing_checks: missing,
          matched_nulled_ablations: matched_nulled,
          reason:
            "Candidate overlaps already-nulled prior-art ablation(s); pivot to a fresh axis."
        }

      missing != [] ->
        %{
          ready: false,
          action: "block_incomplete_phase0",
          missing_checks: missing,
          matched_nulled_ablations: [],
          reason:
            "Phase 0 readiness incomplete; audit scorer source, prior art, and oracle calibration first."
        }

      true ->
        %{
          ready: true,
          action: "allow_coding_and_submission",
          missing_checks: [],
          matched_nulled_ablations: [],
          reason: "Phase 0 harness-telemetry, prior-art, and oracle calibration checks passed."
        }
    end
  end

  @doc """
  Graduated F6 Zero-Overlap Multi-Agent Ownership Guard.
  Rejects parallel worker plans with overlapping `owned_paths` prefixes or
  colliding `log_paths`.
  """
  @spec validate_zero_overlap_ownership([map()]) :: {:ok, map()} | {:error, map()}
  def validate_zero_overlap_ownership(assignments) when is_list(assignments) do
    {conflicts, _files, _logs} =
      assignments
      |> Enum.with_index(1)
      |> Enum.reduce({[], [], %{}}, fn {raw, idx}, {confs, seen_files, seen_logs} ->
        item = stringify_keys(raw)
        wid = to_string(Map.get(item, "worker_id") || Map.get(item, "seed_id") || "worker_#{idx}")

        owned =
          item
          |> Map.get("owned_paths", [])
          |> Enum.map(&normalize_rel_path/1)
          |> Enum.reject(&(&1 == ""))

        logs =
          item
          |> Map.get("log_paths", [])
          |> Enum.map(&normalize_rel_path/1)
          |> Enum.reject(&(&1 == ""))

        {confs1, seen_logs1} =
          Enum.reduce(logs, {confs, seen_logs}, fn lp, {c_acc, l_acc} ->
            case Map.get(l_acc, lp) do
              nil ->
                {c_acc, Map.put(l_acc, lp, wid)}

              ^wid ->
                {c_acc, l_acc}

              prev ->
                {[%{kind: "log_path_collision", path: lp, workers: [prev, wid]} | c_acc], l_acc}
            end
          end)

        {confs2, seen_files2} =
          Enum.reduce(owned, {confs1, seen_files}, fn op, {c_acc, f_acc} ->
            overlaps =
              Enum.flat_map(f_acc, fn {pw, pp} ->
                if pw != wid and paths_overlap?(op, pp) do
                  [%{kind: "owned_path_overlap", paths: [pp, op], workers: [pw, wid]}]
                else
                  []
                end
              end)

            {overlaps ++ c_acc, [{wid, op} | f_acc]}
          end)

        {confs2, seen_files2, seen_logs1}
      end)

    result = %{
      valid: conflicts == [],
      action:
        if(conflicts == [], do: "allow_parallel_wave", else: "reject_overlapping_ownership"),
      workers_checked: length(assignments),
      conflicts: Enum.reverse(conflicts)
    }

    if conflicts == [], do: {:ok, result}, else: {:error, result}
  end

  @doc "Returns conditional dead ends whose retest_triggers overlap with `active_triggers`."
  @spec resurface_dead_ends([map()], [String.t()]) :: [map()]
  def resurface_dead_ends(dead_ends, active_triggers)
      when is_list(dead_ends) and is_list(active_triggers) do
    trigger_set = MapSet.new(active_triggers)

    Enum.flat_map(dead_ends, fn raw ->
      de = stringify_keys(raw)
      triggers = Map.get(de, "retest_triggers", [])

      matched =
        triggers |> Enum.filter(&MapSet.member?(trigger_set, &1)) |> Enum.uniq() |> Enum.sort()

      maybe_resurface_entry(de, matched)
    end)
  end

  @doc """
  Reserves a configurable 5–10% Dead-End Curiosity Budget to randomly re-probe
  skipped dead-end routes so the Dead-End Ledger never ossifies.

  Options:
  - `:budget_fraction` — exploration fraction in `[0.05, 0.10]` (default `0.08`).
  - `:wave_budget` — total exploration budget (e.g. CU or trial slots, default `100.0`).
  - `:seed` — deterministic PRNG seed for reproducible selection.
  - `:max_probes` — maximum dead ends to probe in one wave (default `2`).
  """
  @spec select_curiosity_probes([map()], keyword()) :: {:ok, map()} | {:error, String.t()}
  def select_curiosity_probes(dead_ends, opts \\ []) when is_list(dead_ends) do
    fraction = to_float(Keyword.get(opts, :budget_fraction, @default_curiosity_fraction))
    wave_budget = to_float(Keyword.get(opts, :wave_budget, 100.0))
    seed = Keyword.get(opts, :seed, 20_261_224)
    max_probes = Keyword.get(opts, :max_probes, 2)

    cond do
      fraction < @min_curiosity_fraction or fraction > @max_curiosity_fraction ->
        {:error,
         "curiosity budget_fraction must be between #{@min_curiosity_fraction} and #{@max_curiosity_fraction}; got #{fraction}"}

      wave_budget <= 0.0 ->
        {:error, "wave_budget must be positive"}

      true ->
        reserved = Float.round(wave_budget * fraction, 4)
        normalized = Enum.map(dead_ends, &stringify_keys/1)

        selected =
          case normalized do
            [] ->
              []

            list ->
              probe_count =
                list
                |> length()
                |> min(max(1, min(max_probes, ceil(length(list) * fraction))))

              seeded_sample(list, probe_count, seed)
          end

        {:ok,
         %{
           "budget_fraction" => fraction,
           "wave_budget" => wave_budget,
           "reserved_curiosity_budget" => reserved,
           "dead_end_pool_size" => length(normalized),
           "probes" =>
             Enum.map(selected, fn de ->
               %{
                 "dead_end_id" => Map.get(de, "id"),
                 "mechanism_family" => Map.get(de, "mechanism_family"),
                 "hypothesis" => Map.get(de, "hypothesis"),
                 "suspected_mechanism" => Map.get(de, "suspected_mechanism"),
                 "selection_reason" => "curiosity_budget_reprobe"
               }
             end)
         }}
    end
  end

  @doc "Logs a dead-end curiosity re-probe result and flags missed wins when a dead end succeeds."
  @spec record_curiosity_outcome(map(), map()) :: map()
  def record_curiosity_outcome(probe, outcome) when is_map(probe) and is_map(outcome) do
    p = stringify_keys(probe)
    o = stringify_keys(outcome)
    metric_gain = to_float(Map.get(o, "metric_gain", 0.0))
    missed_win? = Map.get(o, "missed_win") == true or metric_gain > 0.0

    %{
      "dead_end_id" => Map.get(p, "dead_end_id"),
      "mechanism_family" => Map.get(p, "mechanism_family"),
      "hypothesis" => Map.get(p, "hypothesis"),
      "missed_win" => missed_win?,
      "metric_gain" => Float.round(metric_gain, 6),
      "evidence" => Map.get(o, "evidence", %{}),
      "action_recommended" =>
        if(missed_win?, do: "reopen_mechanism_family", else: "keep_in_dead_end_ledger"),
      "recorded_at" => DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()
    }
  end

  defp seeded_sample(items, count, seed) do
    items
    |> Enum.with_index()
    |> Enum.sort_by(fn {item, idx} ->
      key = "#{seed}:#{Map.get(item, "id", idx)}:#{Map.get(item, "mechanism_family", "")}"
      :crypto.hash(:sha256, key)
    end)
    |> Enum.take(count)
    |> Enum.map(&elem(&1, 0))
  end

  defp evaluate_mature_basin(campaign, waves, claims, other_verified_claims, opts) do
    novelty_floor = Keyword.get(opts, :novelty_floor, 0.5)
    min_gain_per_cu = Keyword.get(opts, :min_gain_per_cu, 0.0005)
    recent_waves = waves |> Enum.take(-2) |> Enum.map(&stringify_keys/1)

    novelty_ratio = compute_novelty_ratio(recent_waves)
    promoted_recent = count_recent_promotions(claims, Map.get(campaign, :current_wave, 0))
    recent_cu = sum_recent_cu(recent_waves)
    gain_per_cu = promoted_recent / max(1.0, recent_cu)

    trapped =
      novelty_ratio < novelty_floor or promoted_recent == 0 or
        (recent_cu >= 10.0 and gain_per_cu < min_gain_per_cu)

    if trapped do
      build_escape_result(campaign, claims, other_verified_claims, novelty_ratio, promoted_recent)
    else
      %{
        trapped: false,
        reason: "healthy_exploration_frontier",
        novelty_ratio: Float.round(novelty_ratio, 4),
        operator: nil,
        directive: nil
      }
    end
  end

  defp build_escape_result(
         campaign,
         claims,
         other_verified_claims,
         novelty_ratio,
         promoted_recent
       ) do
    exits = Map.get(campaign, :basin_exits) || []
    operator = Enum.at(@escape_operators, rem(length(exits), length(@escape_operators)))
    directive = build_directive(operator, campaign, claims, other_verified_claims)

    %{
      trapped: true,
      exit_index: length(exits) + 1,
      wave: Map.get(campaign, :current_wave, 0),
      operator: Atom.to_string(operator),
      novelty_ratio: Float.round(novelty_ratio, 4),
      promoted_recent: promoted_recent,
      directive: directive
    }
  end

  defp compute_novelty_ratio(recent_waves) do
    families = Enum.flat_map(recent_waves, &Map.get(&1, "families", []))

    case families do
      [] -> 1.0
      list -> (list |> Enum.uniq() |> length()) / length(list)
    end
  end

  defp count_recent_promotions(claims, current_wave) do
    Enum.count(claims, fn c ->
      Map.get(c, :wave, 0) >= current_wave - 1 and Map.get(c, :state) == :verified_promoted
    end)
  end

  defp sum_recent_cu(recent_waves) do
    Enum.reduce(recent_waves, 0.0, fn w, acc ->
      acc + to_float(Map.get(w, "cu_spent", 0.0))
    end)
  end

  defp maybe_resurface_entry(_de, []), do: []

  defp maybe_resurface_entry(de, matched) do
    [
      %{
        "dead_end_id" => Map.get(de, "id"),
        "mechanism_family" => Map.get(de, "mechanism_family"),
        "hypothesis" => Map.get(de, "hypothesis"),
        "suspected_mechanism" => Map.get(de, "suspected_mechanism"),
        "matched_triggers" => matched
      }
    ]
  end

  defp build_directive(:inversion, campaign, _claims, _others) do
    %{
      "operator" => "inversion",
      "instruction" =>
        "Negate the dominant assumption of the prior two waves; forbid repeated mechanism families.",
      "forbidden_families" => recent_dead_families(campaign, 8)
    }
  end

  defp build_directive(:dual_flip, _campaign, claims, _others) do
    sideways_ids =
      claims
      |> Enum.filter(fn c ->
        Map.get(c, :kind) == :sideways_dual and Map.get(c, :state) == :sideways_cleared
      end)
      |> Enum.map(&Map.get(&1, :id))

    %{
      "operator" => "dual_flip",
      "instruction" =>
        "Switch optimization space (primal latency -> memory/occupancy dual; raw completions -> redline edit diffs; reactive control -> offline trajectory + residual).",
      "cleared_sideways_claim_ids" => sideways_ids
    }
  end

  defp build_directive(:cross_campaign_transplant, _campaign, _claims, other_verified_claims) do
    donors =
      other_verified_claims
      |> Enum.take(5)
      |> Enum.map(fn c ->
        %{
          "claim_id" => Map.get(c, :id),
          "mechanism_family" => Map.get(c, :mechanism_family),
          "claim_statement" => Map.get(c, :claim_statement)
        }
      end)

    %{
      "operator" => "cross_campaign_transplant",
      "instruction" => "Transplant a verified mechanism from another Epistemic campaign.",
      "verified_donors" => donors
    }
  end

  defp build_directive(:worst_slice_refocus, campaign, _claims, _others) do
    %{
      "operator" => "worst_slice_refocus",
      "instruction" =>
        "Re-weight the working split onto the hardest 20% failure cluster hidden by aggregate means.",
      "forbidden_families" => recent_dead_families(campaign, 4)
    }
  end

  defp recent_dead_families(campaign, limit) do
    (Map.get(campaign, :dead_ends) || [])
    |> Enum.map(fn raw -> raw |> stringify_keys() |> Map.get("mechanism_family") end)
    |> Enum.reject(&is_nil/1)
    |> Enum.uniq()
    |> Enum.take(-limit)
  end

  defp stringify_keys(map) when is_map(map) do
    Map.new(map, fn {k, v} -> {to_string(k), v} end)
  end

  defp to_float(v) when is_float(v), do: v
  defp to_float(v) when is_integer(v), do: v * 1.0
  defp to_float(_), do: 0.0

  defp maybe_add(list, true, val), do: [val | list]
  defp maybe_add(list, false, _val), do: list

  defp normalize_token(raw) do
    raw
    |> to_string()
    |> String.downcase()
    |> String.replace(~r/[^a-z0-9]+/, " ")
    |> String.trim()
  end

  defp normalize_rel_path(raw) do
    raw
    |> to_string()
    |> String.replace("\\", "/")
    |> String.trim()
    |> String.trim("/")
    |> String.split("/")
    |> Enum.reject(&(&1 in ["", "."]))
    |> Enum.join("/")
  end

  defp paths_overlap?(a, b) do
    a == b or String.starts_with?(a, b <> "/") or String.starts_with?(b, a <> "/")
  end
end

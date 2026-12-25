# End-to-end Ash + Postgres + Factory verification for the four inheritance lessons:
# 1. Paired-Contrast Skill Adoption Gate (`adoption_gate_v1`, 4 verdicts, customer-safe guard, ManagedOrder $1-$5)
# 2. Two-Session Blind Reviewer Calibration (runnable check gate, Session A/B parity, noisy reviewer retirement)
# 3. Decision Records (explicit_bound-only family retirement), Incident Classifier, Curiosity Budget (5-10%)
# 4. Graduated Environment Guards in OrderBridge (Poll-Freshness Guard + Intact-Archive Recovery Guard)
#
# Run with:
#   export PATH="$HOME/.local/share/mise/shims:$PATH"
#   cd platform && mix run scripts/verify_inheritance_lessons.exs

require Ecto.Query

alias UpliftFactory.Actors.System, as: SystemActor
alias UpliftFactory.Epistemic
alias UpliftFactory.Epistemic.{BasinExitEngine, ReviewerCalibration}
alias UpliftFactory.Factory.{AdoptionGate, ManagedOrder, OrderBridge}

counter = :atomics.new(1, signed: false)

assert! = fn
  true, _msg ->
    :atomics.add(counter, 1, 1)
    :ok

  false, msg ->
    raise("INHERITANCE VERIFICATION FAILED: #{msg}")
end

# ---------------------------------------------------------------------------
# 1. AdoptionGate (all 4 honest verdicts + customer-safe guard + ManagedOrder)
# ---------------------------------------------------------------------------
assert!.(ManagedOrder.pilot_offer?("skills-adoption-gate-v1"), "adoption-gate offer recognized")

{:ok, adopt_payload} =
  AdoptionGate.evaluate(%{
    "target_model" => "gemini-4-neon",
    "target_harness" => "techtree-skill-harness-v2",
    "budget_usd" => 5.0,
    "total_cost_usd" => 2.15,
    "human_rescue_minutes" => 0.0,
    "baseline_human_rescue_minutes" => 12.0,
    "baseline_jobs" => [
      %{
        "output_verified" => true,
        "all_workers_terminated_cleanly" => true,
        "orphaned_workers" => 0
      }
    ],
    "candidate_jobs" => [
      %{
        "output_verified" => true,
        "all_workers_terminated_cleanly" => true,
        "orphaned_workers" => 0
      },
      %{
        "output_verified" => true,
        "all_workers_terminated_cleanly" => false,
        "orphaned_workers" => 1
      },
      %{
        "output_verified" => true,
        "all_workers_terminated_cleanly" => true,
        "orphaned_workers" => 0
      }
    ],
    "paired_results" => [
      %{
        "pair_id" => "p1",
        "intervene" => %{"case_id" => "p1_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p1_b", "baseline_score" => 0.5, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p2",
        "intervene" => %{"case_id" => "p2_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p2_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p3",
        "intervene" => %{"case_id" => "p3_i", "baseline_score" => 0.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p3_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

assert!.(adopt_payload["verdict"] == "adopt_skill_patch", "verdict adopt_skill_patch")
assert!.(adopt_payload["verdict_label"] == "Adopt Skill Patch", "canonical verdict_label")

assert!.(
  get_in(adopt_payload, ["headline_metrics", "unattended_verified_jobs_completed"]) == 2,
  "canonical headline_metrics.unattended_verified_jobs_completed"
)

assert!.(
  get_in(adopt_payload, ["headline_metrics", "worst_case_regression", "delta_pp"]) == 0.0,
  "canonical worst_case_regression.delta_pp"
)

assert!.(length(adopt_payload["paired_cases"]) == 6, "canonical flat paired_cases emitted")

assert!.(
  get_in(adopt_payload, ["decision_record", "limiting_assumption_type"]) ==
    "single_machine_measurement",
  "canonical decision_record emitted"
)

assert!.(
  adopt_payload["unattended_verified_jobs_completed"] == 2,
  "unclean worker excluded from count"
)

assert!.(adopt_payload["worst_case_regression"] == 0.0, "worst_case_regression surfaced")

assert!.(
  AdoptionGate.validate_customer_safe(adopt_payload) == :ok,
  "adopt payload is customer safe"
)

# Billing tier follows model only (effort never downgrades frontier -> mid_level),
# and multi-effort runs produce distinct per-(model, effort) deliverable variant_ids.
{:ok, astra_low} =
  AdoptionGate.evaluate(%{
    "skill_name" => "media-use",
    "target_model" => "gpt-6.3-astra",
    "target_effort" => "low",
    "target_harness" => "claude-code",
    "paired_results" => [
      %{
        "pair_id" => "p1",
        "intervene" => %{"case_id" => "p1_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p1_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p2",
        "intervene" => %{"case_id" => "p2_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p2_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p3",
        "intervene" => %{"case_id" => "p3_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p3_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

{:ok, astra_high} =
  AdoptionGate.evaluate(%{
    "skill_name" => "media-use",
    "target_model" => "gpt-6.3-astra",
    "target_effort" => "high",
    "target_harness" => "claude-code",
    "paired_results" => [
      %{
        "pair_id" => "p1",
        "intervene" => %{"case_id" => "p1_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p1_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p2",
        "intervene" => %{"case_id" => "p2_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p2_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p3",
        "intervene" => %{"case_id" => "p3_i", "baseline_score" => 0.5, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p3_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

assert!.(astra_low["model_tier"] == "frontier", "gpt-6.3-astra @ low stays in frontier tier")
assert!.(astra_high["model_tier"] == "frontier", "gpt-6.3-astra @ high stays in frontier tier")

assert!.(
  astra_low["variant_id"] == "media-use_Astra_6_3_low",
  "variant_id media-use_Astra_6_3_low generated"
)

assert!.(
  astra_high["variant_id"] == "media-use_Astra_6_3_high",
  "variant_id media-use_Astra_6_3_high generated"
)

# Portable Multi-Variant Skill Bundle (variants/manifest.json + select-skill.mjs)
alias UpliftFactory.Factory.VariantBundle

{:ok, bundle_manifest, bundle_files} =
  VariantBundle.build_files("media-use", [
    %{
      "target_model" => "gpt-6.3-astra",
      "target_effort" => "high",
      "model_tier" => "frontier",
      "target_harness" => "claude-code",
      "skill_md" => "# media-use high\n",
      "adoption_gate" => astra_high
    },
    %{
      "target_model" => "gpt-6.3-astra",
      "target_effort" => "low",
      "model_tier" => "frontier",
      "target_harness" => "claude-code",
      "skill_md" => "# media-use low\n",
      "adoption_gate" => astra_low
    }
  ])

assert!.(bundle_manifest["variant_count"] == 2, "multi-variant bundle holds 2 variants")
bundle_paths = Enum.map(bundle_files, &elem(&1, 0))
assert!.("variants/manifest.json" in bundle_paths, "variants/manifest.json emitted")
assert!.("variants/select-skill.mjs" in bundle_paths, "variants/select-skill.mjs emitted")

assert!.(
  "variants/media-use_Astra_6_3_high/SKILL.md" in bundle_paths,
  "high variant SKILL.md emitted"
)

assert!.(
  "variants/media-use_Astra_6_3_low/SKILL.md" in bundle_paths,
  "low variant SKILL.md emitted"
)

{:ok, picked_low, "exact_model_effort_harness"} =
  VariantBundle.select_variant(bundle_manifest, %{
    model: "gpt-6.3-astra",
    effort: "low",
    harness: "claude-code"
  })

assert!.(
  picked_low["variant_id"] == "media-use_Astra_6_3_low",
  "VariantBundle routes low effort to media-use_Astra_6_3_low"
)

{:ok, picked_high, "exact_model_effort_harness"} =
  VariantBundle.select_variant(bundle_manifest, %{
    model: "gpt-6.3-astra",
    effort: "high",
    harness: "claude-code"
  })

assert!.(
  picked_high["variant_id"] == "media-use_Astra_6_3_high",
  "VariantBundle routes high effort to media-use_Astra_6_3_high"
)

{:ok, keep_payload} =
  AdoptionGate.evaluate(%{
    "target_model" => "claude-opus-5-5",
    "target_harness" => "cloak-agent-v1",
    "paired_results" => [
      %{
        "pair_id" => "p1",
        "intervene" => %{"case_id" => "p1_i", "baseline_score" => 0.0, "candidate_score" => 1.0},
        "back_off" => %{
          "case_id" => "p1_b",
          "baseline_score" => 1.0,
          "candidate_score" => 0.0,
          "over_triggered" => true
        }
      },
      %{
        "pair_id" => "p2",
        "intervene" => %{"case_id" => "p2_i", "baseline_score" => 0.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p2_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p3",
        "intervene" => %{"case_id" => "p3_i", "baseline_score" => 0.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p3_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

assert!.(
  keep_payload["verdict"] == "keep_current_skill",
  "over-trigger regression keeps current skill"
)

assert!.(keep_payload["worst_case_regression"] == -1.0, "worst_case_regression=-1.0 reported")

{:ok, grad_payload} =
  AdoptionGate.evaluate(%{
    "target_model" => "gemini-4-neon",
    "target_harness" => "techtree-skill-harness-v2",
    "paired_results" => [
      %{
        "pair_id" => "poll_freshness_zero_worker",
        "failure_class" => "deterministic_environment",
        "guard_id" => "poll_freshness_guard",
        "intervene" => %{"case_id" => "pf_i", "baseline_score" => 1.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "pf_b", "baseline_score" => 0.0, "candidate_score" => 0.0}
      },
      %{
        "pair_id" => "p2",
        "intervene" => %{"case_id" => "p2_i", "baseline_score" => 1.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p2_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      },
      %{
        "pair_id" => "p3",
        "intervene" => %{"case_id" => "p3_i", "baseline_score" => 1.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "p3_b", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

assert!.(
  grad_payload["verdict"] == "graduate_to_environment_check",
  "deterministic failure graduates to environment check"
)

assert!.(
  get_in(grad_payload, ["environment_guard_patch", "guard_id"]) == "poll_freshness_guard",
  "concrete guard patch emitted"
)

assert!.(
  is_binary(grad_payload["environment_check_snippet"]) and
    String.contains?(
      grad_payload["environment_check_snippet"],
      "latest_poll_at < worker_launched_at"
    ),
  "canonical environment_check_snippet populated for graduation verdict"
)

assert!.(
  not String.contains?(
    get_in(grad_payload, ["environment_guard_patch", "verification_command"]),
    "test_adoption_gate_and_inheritance"
  ),
  "no internal unittest path leaked into customer verification_command"
)

# Zero-case Adoption Gate check_pilot_material + materialize_contrast_cases! + CaseFiles kind support
gate_tmp = Path.join(System.tmp_dir!(), "uf-gate-intake-#{System.unique_integer([:positive])}")
File.mkdir_p!(gate_tmp)
File.write!(Path.join(gate_tmp, "SKILL.md"), "---\nname: test\ndescription: d\n---\nBase\n")

File.write!(
  Path.join(gate_tmp, "PROPOSED_SKILL.md"),
  "---\nname: test\ndescription: d\n---\nProp\n"
)

assert!.(
  OrderBridge.check_pilot_material(
    %{skills_pilot_success: "Gate check", env_mode: "adoption_gate"},
    gate_tmp
  ) == :ok,
  "zero-case adoption_gate intake accepted when SKILL.md + PROPOSED_SKILL.md present"
)

gate_cases_dir = Path.join(gate_tmp, "pilot-cases")
AdoptionGate.materialize_contrast_cases!(gate_cases_dir)
gate_case_files = UpliftFactory.Factory.Job.CaseFiles.files(gate_cases_dir)
assert!.(length(gate_case_files) == 6, "materialized 6 canonical paired contrast cases")

assert!.(
  Enum.all?(gate_case_files, &(UpliftFactory.Factory.Job.CaseFiles.read(&1) != nil)),
  "all materialized contrast cases with kind field pass CaseFiles.read/1"
)

File.rm_rf!(gate_tmp)

# ---------------------------------------------------------------------------
# 5. PR C: Elixir FencedRecovery Generation Fencing, ACK Reconcile, Closure & Delivery Isolation
# ---------------------------------------------------------------------------
alias UpliftFactory.Factory.FencedRecovery

fr0 = FencedRecovery.new("job-elixir-fenced", 1_000, mode: :shadow)

{:shadow, sh_prop, fr_shadow} =
  FencedRecovery.authorize_replacement(fr0, %{
    expected_generation: 1,
    dispatch_key: "d-sh",
    reserve_cents: 200,
    worker_launched_us: 100,
    latest_poll_us: 200
  })

assert!.(sh_prop.shadow_would_authorize == true, "shadow mode recommends without mutating")

assert!.(
  fr_shadow.generation == 1 and fr_shadow.reserved_cents == 0,
  "shadow mode keeps gen/spend unchanged"
)

fr1 = FencedRecovery.new("job-elixir-canary", 1_000, mode: :canary)

{:ok, intent1, fr2} =
  FencedRecovery.authorize_replacement(fr1, %{
    expected_generation: 1,
    dispatch_key: "d1",
    reserve_cents: 250,
    worker_launched_us: 100,
    latest_poll_us: 200
  })

assert!.(intent1.generation == 2 and fr2.reserved_cents == 250, "R26 atomic gen+reservation")

{:error, :stale_generation_fenced, _} =
  FencedRecovery.authorize_replacement(fr2, %{
    expected_generation: 1,
    dispatch_key: "d2",
    reserve_cents: 250,
    worker_launched_us: 100,
    latest_poll_us: 200
  })

assert!.(true, "R26 racing launcher with stale generation refused")

fr_amb = FencedRecovery.mark_launch_ambiguous(fr2, "d1", "ack_timeout")

{:error, :ambiguous_dispatch_pending_reconciliation, _} =
  FencedRecovery.authorize_replacement(fr_amb, %{
    expected_generation: 2,
    dispatch_key: "d3",
    reserve_cents: 250,
    worker_launched_us: 100,
    latest_poll_us: 200
  })

{:adopt_existing_worker, fr_rec} =
  FencedRecovery.reconcile_launch(fr_amb, "d1", :accepted, "vm-99")

assert!.(
  fr_rec.pending_dispatch == nil and fr_rec.reserved_cents == 250,
  "R27 ambiguous ACK reconciled"
)

{:ignored_stale, fr_stale_cb} = FencedRecovery.handle_callback(fr_rec, 1, :checker_passed)
assert!.(fr_stale_cb.checker_passed == false, "R28 stale callback fenced without mutating state")

{:accepted, fr_v1} = FencedRecovery.handle_callback(fr_stale_cb, 2, :archive_verified)
{:accepted, fr_v2} = FencedRecovery.handle_callback(fr_v1, 2, :checker_passed)

{:hold, :workers_or_continuations_still_active, _} =
  FencedRecovery.check_closure(fr_v2, %{active_workers: 0, pending_descendants: 1})

{:ok, fr_closed} =
  FencedRecovery.check_closure(fr_v2, %{active_workers: 0, pending_descendants: 0})

assert!.(fr_closed.status == :completed_quiescent, "R29 quiescent closure verified")

{:retry_delivery_only, fr_deliv} = FencedRecovery.record_delivery_failure(fr_closed, "HTTP 502")

assert!.(
  fr_deliv.generation == 2 and fr_deliv.rebuilds_triggered == 1,
  "R30 delivery retry isolated"
)

{:ok, inc_payload} =
  AdoptionGate.evaluate(%{
    "target_model" => "gemini-4-neon",
    "target_harness" => "techtree-skill-harness-v2",
    "paired_results" => [
      %{
        "pair_id" => "only_one",
        "intervene" => %{"case_id" => "o1", "baseline_score" => 0.0, "candidate_score" => 1.0},
        "back_off" => %{"case_id" => "o2", "baseline_score" => 1.0, "candidate_score" => 1.0}
      }
    ]
  })

assert!.(inc_payload["verdict"] == "inconclusive", "insufficient pairs return inconclusive")

assert!.(
  match?(
    {:error, _},
    AdoptionGate.validate_customer_safe(Map.put(adopt_payload, "compute_units_used", 2.0))
  ),
  "internal CU field rejected"
)

assert!.(
  match?(
    {:error, _},
    AdoptionGate.validate_customer_safe(
      Map.put(adopt_payload, "verdict_rationale", "Uses fail-closed checks")
    )
  ),
  "banned public phrasing rejected"
)

# ---------------------------------------------------------------------------
# 2 & 3. Live Postgres Ash Campaign: ReviewerCalibration, DecisionRecord,
#        IncidentClassifier, Curiosity Budget
# ---------------------------------------------------------------------------
actor = %SystemActor{}
slug = "inheritance-selftest-#{System.unique_integer([:positive])}"

{:ok, camp} =
  Epistemic.freeze_contract(
    %{
      slug: slug,
      track: :techtree_meta,
      goal: "Verify four inheritance lessons on live Ash Postgres",
      primary_metric: "unattended_verified_jobs_completed",
      direction: :maximize,
      promotion_bar: 0.05,
      shared_controls: %{"evaluator" => "python3 runners/skill_improvement/adoption_gate.py"},
      cu_budget: 50.0,
      splits: %{"working" => %{"role" => "working", "sha256" => "111"}}
    },
    actor: actor
  )

{:ok, claim} =
  Epistemic.submit_claim(
    %{
      campaign_id: camp.id,
      kind: :primary,
      seed_id: "w1-s1",
      wave: 1,
      mechanism_family: "paired_contrast_patch",
      claimant_id: "claimant-a",
      claim_statement: "Patch reduces over-triggering on stale polls.",
      first_unjustified_step: "Needs two-session blind calibration",
      artifact_path: "/tmp/patch",
      artifact_sha256: String.duplicate("b", 64),
      control_metrics: %{"baseline" => 0.5, "candidate" => 1.0}
    },
    actor: actor
  )

# Prose-only review rejected
{:error, _} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "rev-prose",
      failure_mode: "evaluator_exploit_or_leakage",
      joint_status: "broken",
      concrete_probe_run: "eyeballed diff",
      failure_found: "seems weak",
      residual_uncertainty: "high",
      verification_check: %{
        "command" => "This looks weak and might fail on edge cases",
        "expected_exit_code" => 1,
        "expected_assertion" => "weak"
      }
    },
    actor: actor
  )

assert!.(true, "prose-only verification_check rejected by Ash action")

runnable_check = %{
  "command" =>
    "python3 -m unittest runners/test_adoption_gate_and_inheritance.py -k poll_freshness",
  "expected_exit_code" => 0,
  "expected_assertion" => "OK"
}

# Two-session calibration retires noisy reviewer across 2 trials
{:ok, camp} =
  Epistemic.record_reviewer_calibration(
    camp,
    %{
      trial: %{
        "reviewer_id" => "rev-noisy",
        "failure_mode" => "evaluator_exploit_or_leakage",
        "session_a" => %{
          "session_id" => "sa-1",
          "joint_status" => "broken",
          "check_reproduced_defect" => true,
          "verification_check" => runnable_check
        },
        "session_b" => %{
          "session_id" => "sb-1",
          "joint_status" => "broken",
          "check_passed_on_repair" => true,
          "verification_check" => runnable_check
        }
      }
    },
    actor: actor
  )

{:ok, camp} =
  Epistemic.record_reviewer_calibration(
    camp,
    %{
      trial: %{
        "reviewer_id" => "rev-noisy",
        "failure_mode" => "evaluator_exploit_or_leakage",
        "session_a" => %{
          "session_id" => "sa-2",
          "joint_status" => "broken",
          "check_reproduced_defect" => true,
          "verification_check" => runnable_check
        },
        "session_b" => %{
          "session_id" => "sb-2",
          "joint_status" => "broken",
          "check_passed_on_repair" => true,
          "verification_check" => runnable_check
        }
      }
    },
    actor: actor
  )

assert!.(
  ReviewerCalibration.retired?(camp.reviewer_calibrations, "rev-noisy"),
  "noisy reviewer retired"
)

# Retired reviewer blocked from reviewing claims
{:error, _} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "rev-noisy",
      failure_mode: "evaluator_exploit_or_leakage",
      joint_status: "broken",
      concrete_probe_run: "probe",
      failure_found: "spurious",
      residual_uncertainty: "none",
      verification_check: runnable_check,
      retired_reviewer_ids: ["rev-noisy"]
    },
    actor: actor
  )

assert!.(true, "retired reviewer blocked from submitting blind review")

# Pre-experiment Decision Record: non-explicit_bound cannot retire family
{:error, _} =
  Epistemic.record_decision_record(
    camp,
    %{
      decision_record: %{
        "mechanism_family" => "fam_single_machine",
        "action" => "retire_family",
        "best_plausible_gain" => 0.15,
        "limiting_assumption_kind" => "single_machine_measurement",
        "reopen_trigger" => "retest on H100"
      }
    },
    actor: actor
  )

{:ok, camp} =
  Epistemic.record_decision_record(
    camp,
    %{
      decision_record: %{
        "mechanism_family" => "fam_bounded",
        "action" => "retire_family",
        "best_plausible_gain" => 0.001,
        "limiting_assumption_kind" => "explicit_bound",
        "reopen_trigger" => "only if roofline doubles"
      }
    },
    actor: actor
  )

assert!.(length(camp.decision_records) == 1, "explicit_bound decision record persisted")

# Incident classifier persists environment_guard bucket
{:ok, camp} =
  Epistemic.record_incident(
    camp,
    %{
      incident: %{
        "summary" => "SSH drop while target archive already existed intact on disk",
        "kind" => "intact_archive_restart",
        "deterministic" => true
      }
    },
    actor: actor
  )

assert!.(
  hd(camp.incident_log)["bucket"] == "environment_guard" and
    hd(camp.incident_log)["recommended_guard_id"] == "intact_archive_recovery_guard",
  "incident classified as intact_archive_recovery_guard"
)

# Dead-End Curiosity Budget (5-10%)
{:ok, camp} =
  Epistemic.record_dead_end(
    camp,
    %{
      dead_end: %{
        "mechanism_family" => "dormant_route",
        "hypothesis" => "Quantized residual adapter",
        "suspected_mechanism" => "early_hyperparam_miss"
      }
    },
    actor: actor
  )

{:error, _} = BasinExitEngine.select_curiosity_probes(camp.dead_ends, budget_fraction: 0.20)

{:ok, sel} =
  BasinExitEngine.select_curiosity_probes(camp.dead_ends,
    budget_fraction: 0.08,
    wave_budget: 100.0
  )

assert!.(
  sel["reserved_curiosity_budget"] == 8.0 and length(sel["probes"]) == 1,
  "8% curiosity budget selected probe"
)

missed = BasinExitEngine.record_curiosity_outcome(hd(sel["probes"]), %{"metric_gain" => 0.09})
{:ok, camp} = Epistemic.record_curiosity_probe(camp, %{probe_outcome: missed}, actor: actor)

assert!.(
  hd(camp.curiosity_probes)["missed_win"] == true,
  "curiosity missed win logged in Postgres"
)

# ---------------------------------------------------------------------------
# 4. OrderBridge Graduated Environment Guards (Poll-Freshness + Intact-Archive)
# ---------------------------------------------------------------------------
launched = ~U[2026-12-24 10:00:00Z]
stale_poll = ~U[2026-12-24 09:59:15Z]
fresh_poll = ~U[2026-12-24 10:00:20Z]

assert!.(
  match?(
    {:stale_poll, %{allow_replacement: false}},
    OrderBridge.check_poll_freshness(launched, stale_poll, 0)
  ),
  "OrderBridge refuses stale 0-worker poll"
)

assert!.(
  match?(
    {:ok, :keep_running, %{forced_fresh_poll: true}},
    OrderBridge.guard_replacement_launch(launched, stale_poll,
      fresh_poll_fn: fn -> {fresh_poll, 1} end
    )
  ),
  "OrderBridge forces fresh poll and keeps running active worker"
)

assert!.(
  match?(
    {:ok, :allow_replacement, %{forced_fresh_poll: true}},
    OrderBridge.guard_replacement_launch(launched, stale_poll,
      fresh_poll_fn: fn -> {fresh_poll, 0} end
    )
  ),
  "OrderBridge allows replacement only after fresh 0-worker poll"
)

# Intact-Archive Recovery Guard on real .tar.gz file
tmp_dir =
  Path.join(System.tmp_dir!(), "uf_order_bridge_guard_#{System.unique_integer([:positive])}")

File.mkdir_p!(tmp_dir)
archive_path = Path.join(tmp_dir, "bundle.tar.gz")
sample_file = Path.join(tmp_dir, "SKILL.md")
File.write!(sample_file, "# Verified Skill\n")

:ok =
  :erl_tar.create(
    String.to_charlist(archive_path),
    [{~c"SKILL.md", String.to_charlist(sample_file)}],
    [:compressed]
  )

archive_sha = :sha256 |> :crypto.hash(File.read!(archive_path)) |> Base.encode16(case: :lower)

assert!.(
  match?(
    {:recover_existing_archive, %{kill_or_restart: false, sha256: ^archive_sha}},
    OrderBridge.inspect_dropped_order_archive(archive_path, expected_sha256: archive_sha)
  ),
  "OrderBridge recovers intact archive on disk without restarting"
)

assert!.(
  match?(
    {:wait_for_checkpoint, %{kill_or_restart: false}},
    OrderBridge.inspect_dropped_order_archive(Path.join(tmp_dir, "missing.tar.gz"),
      checkpoint_history: [%{"step" => 10}, %{"step" => 25}]
    )
  ),
  "OrderBridge backs off when checkpoints advance"
)

assert!.(
  match?(
    {:restart_allowed, %{kill_or_restart: true}},
    OrderBridge.inspect_dropped_order_archive(Path.join(tmp_dir, "missing.tar.gz"),
      checkpoint_history: [%{"step" => 25}, %{"step" => 25}]
    )
  ),
  "OrderBridge permits restart only when archive missing and checkpoints stalled"
)

# OrderBridge live FencedRecovery wiring (shadow default, canary enforcement, R30 delivery-only)
assert!.(
  OrderBridge.fenced_recovery_mode() == :shadow,
  "OrderBridge FencedRecovery defaults strictly to :shadow mode"
)

ob_shadow_state = FencedRecovery.new("ob-job-1", 1000, mode: OrderBridge.fenced_recovery_mode())

{:shadow, ob_shadow_res, ob_shadow_after} =
  OrderBridge.evaluate_fenced_replacement(ob_shadow_state, %{
    worker_launched_at: ~U[2026-12-24 10:00:00Z],
    latest_poll_at: ~U[2026-12-24 10:05:00Z],
    active_workers: 0,
    expected_generation: 1,
    dispatch_key: "ob-d1",
    reserve_cents: 250
  })

assert!.(
  ob_shadow_res.mode == :shadow and ob_shadow_after.generation == 1,
  "OrderBridge shadow mode audits without mutating generation"
)

ob_canary_state = FencedRecovery.new("ob-job-2", 1000, mode: :canary)

{:ok, ob_canary_res, ob_canary_gen2} =
  OrderBridge.evaluate_fenced_replacement(ob_canary_state, %{
    worker_launched_at: ~U[2026-12-24 10:00:00Z],
    latest_poll_at: ~U[2026-12-24 10:05:00Z],
    active_workers: 0,
    expected_generation: 1,
    dispatch_key: "ob-c1",
    reserve_cents: 250
  })

assert!.(
  ob_canary_res.mode == :canary and ob_canary_gen2.generation == 2,
  "OrderBridge canary mode commits generation 2"
)

{:error, :stale_generation_fenced, _} =
  OrderBridge.evaluate_fenced_replacement(ob_canary_gen2, %{
    worker_launched_at: ~U[2026-12-24 10:00:00Z],
    latest_poll_at: ~U[2026-12-24 10:06:00Z],
    active_workers: 0,
    expected_generation: 1,
    dispatch_key: "ob-c2",
    reserve_cents: 250
  })

assert!.(true, "OrderBridge canary fences stale generation 1 launcher")

{:retry_delivery_only, ob_deliv} =
  OrderBridge.record_delivery_failure_fenced(ob_canary_gen2, "HTTP 502")

assert!.(
  ob_deliv.generation == 2 and ob_deliv.rebuilds_triggered == 1,
  "OrderBridge delivery failure retries delivery only without rebuilding"
)

File.rm_rf!(tmp_dir)

# Clean up live Postgres test rows
UpliftFactory.Repo.delete_all(
  Ecto.Query.from(e in UpliftFactory.Epistemic.Event, where: e.campaign_id == ^camp.id),
  prefix: "uplift_factory_app"
)

UpliftFactory.Repo.delete_all(
  Ecto.Query.from(c in UpliftFactory.Epistemic.Claim, where: c.campaign_id == ^camp.id),
  prefix: "uplift_factory_app"
)

UpliftFactory.Repo.delete_all(
  Ecto.Query.from(c in UpliftFactory.Epistemic.Campaign, where: c.id == ^camp.id),
  prefix: "uplift_factory_app"
)

total_passed = :atomics.get(counter, 1)

IO.puts(
  "INHERITANCE_LESSONS_OK (#{total_passed} passed; 0 failed — AdoptionGate + ReviewerCalibration + DecisionRecord + IncidentClassifier + CuriosityBudget + OrderBridge Guards)"
)

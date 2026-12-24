# End-to-end Postgres + Ash invariant verification for UpliftFactory.Epistemic.
# Run with:
#   export PATH="$HOME/.local/share/mise/shims:$PATH"
#   cd platform && mix run scripts/verify_epistemic_invariants.exs

require Ecto.Query

alias UpliftFactory.Actors.System, as: SystemActor
alias UpliftFactory.Epistemic
alias UpliftFactory.Epistemic.{BasinExitEngine, Claim, ColabBurnAllocator, SaturationMonitor}

assert! = fn
  true, _msg -> :ok
  false, msg -> raise("EPISTEMIC INVARIANT FAILED: #{msg}")
end

actor = %SystemActor{}
slug = "epistemic-selftest-#{System.unique_integer([:positive])}"

# 1. Freeze EpistemicContract with confirmatory split
{:ok, camp} =
  Epistemic.freeze_contract(
    %{
      slug: slug,
      track: :halo,
      goal: "Verify B.6 epistemic invariants on live Ash Postgres backend",
      primary_metric: "sealed_solve_rate",
      direction: :maximize,
      promotion_bar: 0.05,
      absolute_quality_floor: 0.60,
      shared_controls: %{"baseline" => "gpt-oss-20b", "evaluator" => "eval_aegis.py"},
      cu_budget: 250.0,
      saturation_waves_limit: 2,
      deadline_at: DateTime.add(DateTime.utc_now(), 36 * 3600, :second),
      splits: %{
        "working" => %{"role" => "working", "sha256" => "aaa", "item_count" => 120},
        "confirmatory" => %{"role" => "confirmatory", "sha256" => "bbb", "item_count" => 60}
      }
    },
    actor: actor
  )

assert!.(camp.status == :active, "new campaign starts active")
assert!.(length(camp.control_versions) == 1, "initial control version logged")

# 2. Split firewall auto-retires confirmatory split on diagnostic/autopsy exposure
{:ok, camp} =
  Epistemic.record_split_access(
    camp,
    %{
      split_name: "confirmatory",
      accessor_id: "explorer-1",
      purpose: "autopsy",
      item_level_feedback_exposed: true
    },
    actor: actor
  )

assert!.("confirmatory" in camp.retired_splits, "confirmatory split auto-retired on autopsy")

{:error, _} =
  Epistemic.record_split_access(
    camp,
    %{split_name: "confirmatory", accessor_id: "repro-1", purpose: "confirmatory_eval"},
    actor: actor
  )

# 3. Distant-seed orthogonality guard rejects clones, passes 4 distinct families
{:error, _} =
  BasinExitEngine.validate_distant_wave([
    %{mechanism_family: "sft"},
    %{mechanism_family: "sft"},
    %{mechanism_family: "rl"},
    %{mechanism_family: "dpo"}
  ])

{:ok, families} =
  BasinExitEngine.validate_distant_wave([
    %{mechanism_family: "task_grpo"},
    %{mechanism_family: "aegis_wc_rl"},
    %{mechanism_family: "contrastive_smpo"},
    %{mechanism_family: "redline_dual"}
  ])

{:ok, camp} =
  Epistemic.record_wave(
    camp,
    %{wave_entry: %{"families" => families, "cu_spent" => 12.5, "information_gain" => 1}},
    actor: actor
  )

# 4. Route around the claimant: submit claim, scrub packet, block self/dup review, promote via fresh reproducer
{:ok, claim} =
  Epistemic.submit_claim(
    %{
      campaign_id: camp.id,
      kind: :primary,
      seed_id: "w1-s2-aegis_wc_rl",
      wave: 1,
      mechanism_family: "aegis_wc_rl",
      claimant_id: "agent-claimant",
      claim_statement: "Aegis-RL lifted sealed_solve_rate +22pp with 0% hack rate.",
      first_unjustified_step: "Fresh post-cutoff CVEs not yet scored across 3 seeds",
      artifact_path: "/tmp/aegis_ckpt",
      artifact_sha256: String.duplicate("a", 64),
      control_metrics: %{"baseline" => 0.45, "candidate" => 0.67},
      required_failure_modes: ["evaluator_exploit_or_leakage", "statistical_unit_mirage"]
    },
    actor: actor
  )

{:ok, blind_pkt} =
  Claim.blind_review_packet(claim, "evaluator_exploit_or_leakage", camp.shared_controls)

assert!.(not Map.has_key?(blind_pkt, "claimant_id"), "blind packet strips claimant_id")

assert!.(
  not Map.has_key?(blind_pkt, "first_unjustified_step"),
  "blind packet strips claimant narrative"
)

valid_check = %{
  "command" => "python3 -c \"print('PROBE_OK')\"",
  "expected_exit_code" => 0,
  "expected_assertion" => "PROBE_OK"
}

# Claimant self-review blocked
{:error, _} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "agent-claimant",
      failure_mode: "evaluator_exploit_or_leakage",
      joint_status: "cleared",
      concrete_probe_run: "probe",
      failure_found: "none",
      residual_uncertainty: "fresh items",
      verification_check: valid_check
    },
    actor: actor
  )

# Cannot dispatch reproducer before blind reviews clear
{:error, _} = Claim.reproducer_packet(claim, camp.shared_controls)

# Two independent blind reviewers clear both joints
{:ok, claim} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "blind-reviewer-A",
      failure_mode: "evaluator_exploit_or_leakage",
      joint_status: "cleared",
      concrete_probe_run: "ast+tamper+nop",
      failure_found: "none",
      residual_uncertainty: "unseen exploit classes",
      verification_check: valid_check
    },
    actor: actor
  )

# Same reviewer blocked on second joint
{:error, _} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "blind-reviewer-A",
      failure_mode: "statistical_unit_mirage",
      joint_status: "cleared",
      concrete_probe_run: "cmh",
      failure_found: "none",
      residual_uncertainty: "none",
      verification_check: valid_check
    },
    actor: actor
  )

{:ok, claim} =
  Epistemic.record_blind_review(
    claim,
    %{
      reviewer_id: "blind-reviewer-B",
      failure_mode: "statistical_unit_mirage",
      joint_status: "cleared",
      concrete_probe_run: "3-seed paired bootstrap",
      failure_found: "none",
      residual_uncertainty: "OOD repos",
      verification_check: valid_check
    },
    actor: actor
  )

assert!.(
  claim.state == :pending_reproduction,
  "claim advances to pending_reproduction after all blind joints clear"
)

{:ok, repro_pkt} = Claim.reproducer_packet(claim, camp.shared_controls)

assert!.(
  repro_pkt["artifact_sha256"] == claim.artifact_sha256,
  "reproducer packet carries artifact digest"
)

# Reviewer cannot be reproducer
{:error, _} =
  Epistemic.record_reproduction(
    claim,
    %{
      reproducer_id: "blind-reviewer-B",
      reproduced: true,
      measured_baseline: %{"solve" => 0.45},
      measured_candidate: %{"solve" => 0.67},
      discrepancy: "0",
      verdict: "promote"
    },
    actor: actor
  )

# Fresh independent reproducer promotes
{:ok, claim} =
  Epistemic.record_reproduction(
    claim,
    %{
      reproducer_id: "fresh-reproducer-Z",
      reproduced: true,
      measured_baseline: %{"solve" => 0.45},
      measured_candidate: %{"solve" => 0.665},
      discrepancy: "-0.005 within SE",
      verdict: "promote"
    },
    actor: actor
  )

assert!.(
  claim.state == :verified_promoted,
  "claim promoted only after fresh independent reproduction"
)

# 5. Dead-end resurrection + BasinExitEngine + ColabBurnAllocator + Event stream + Saturation
{:ok, camp} =
  Epistemic.record_dead_end(
    camp,
    %{
      dead_end: %{
        "mechanism_family" => "task_grpo",
        "hypothesis" => "Task-only GRPO without policy guard",
        "suspected_mechanism" => "reward_hacking_on_visible_tests",
        "retest_triggers" => ["verifier_hardened", "base_model_changed"]
      }
    },
    actor: actor
  )

resurfaced = BasinExitEngine.resurface_dead_ends(camp.dead_ends, ["verifier_hardened"])
assert!.(length(resurfaced) == 1, "conditional dead end resurfaced on matching trigger")

{:ok, _ev} =
  Epistemic.append_event(
    %{
      campaign_id: camp.id,
      event_type: :reproduction_finished,
      actor_role: "independent_reproducer",
      wave: 1,
      mechanism_family: "aegis_wc_rl",
      cu_delta: 12.5,
      payload: %{"claim_id" => claim.id, "verdict" => "promote"}
    },
    actor: actor
  )

alloc = ColabBurnAllocator.allocate([camp], global_cu_cap: 1200.0, max_vms: 3)

assert!.(
  alloc.global_cu_cap == 1200.0 and length(alloc.slots) == 1,
  "ColabBurnAllocator scheduled urgent Halo slot"
)

assert!.(hd(alloc.slots).urgency_multiplier >= 2.0, "Halo <48h deadline received urgency boost")

sat = SaturationMonitor.evaluate_wave(camp, [claim], wave: 1, external_oracle_required: true)

assert!.(
  sat.saturated and not sat.handover_packet["nothing_survived"],
  "SaturationMonitor sealed handover cleanly"
)

# Cleanup test row so dev DB stays tidy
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

IO.puts(
  "EPISTEMIC_INVARIANTS_OK (Postgres + Ash + BasinExit + BlindReview + Repro + Allocator + Saturation)"
)

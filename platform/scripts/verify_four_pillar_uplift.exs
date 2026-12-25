# Live Elixir verification for all 4 uplift tracks in uplift-factory:
# 1. Track 1: Verified skills.sh 16x3 Adoption Gate audit JSON passes Package cost-key & AdoptionGate checks
# 2. Track 2: SkillDiet customer-safe validation + ManagedOrder `skill-diet-v1` terms
# 3. Track 3: ReviewerGauntlet cost-aware routing, auto-retirement, and live ReviewerGauntletWorker run
# 4. Track 4: ManagedOrder `cloak-model-pack-v1` terms + Package metadata audit hygiene
#
# Run with:
#   export PATH="$HOME/.local/share/mise/shims:$PATH"
#   cd platform && mix run scripts/verify_four_pillar_uplift.exs

require Ecto.Query

alias UpliftFactory.Actors.System, as: SystemActor
alias UpliftFactory.Epistemic
alias UpliftFactory.Epistemic.{ReviewerGauntlet, ReviewerGauntletWorker}
alias UpliftFactory.Factory.{ManagedOrder, Package, SkillDiet}

counter = :atomics.new(1, signed: false)

assert! = fn
  true, _msg ->
    :atomics.add(counter, 1, 1)
    :ok

  false, msg ->
    raise("FOUR_PILLAR VERIFICATION FAILED: #{msg}")
end

# 1. Track 1 — skills.sh 16x3 audit JSON hygiene & schema
audit_path =
  Path.expand("../../benchmarks/skills_sh_16_3tier/adoption_gate_audit.v1.json", __DIR__)

audit = audit_path |> File.read!() |> Jason.decode!()
assert!.(audit["schema_version"] == "techtree.skills_sh_audit.v1", "audit schema matches")
assert!.(audit["skills_audited"] == 16, "16 skills audited")
assert!.(audit["total_tier_verdict_cells"] == 48, "48 tier cells audited")
assert!.(not Package.has_internal_cost_key?(audit), "audit JSON exposes zero internal cost keys")

# 2. Track 2 — SkillDiet + ManagedOrder `skill-diet-v1`
assert!.(ManagedOrder.skill_diet_offer?("skill-diet-v1"), "skill-diet-v1 recognized")
assert!.(ManagedOrder.pilot_offer?("skill-diet-v1"), "skill-diet-v1 is a pilot offer")

{:ok, diet_rb} =
  ManagedOrder.runbook(%{
    "offer" => "skill-diet-v1",
    "kind" => "skill",
    "quote_cents" => 300,
    "cogs_cap_cents" => 1_500,
    "manual_started_at" => "2026-12-24T18:00:00Z",
    "success" => "Shrink SKILL.md >= 30% with 0 back-off regressions",
    "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => 1_500}
  })

assert!.(diet_rb.managed_offer == "skill-diet-v1", "skill-diet-v1 runbook accepted")

valid_diet = %{
  "schema_version" => "skill_diet_v1",
  "verdict" => "adopt_diet_and_code_guards",
  "rollback_command" => "git apply -R SKILL.md.patch",
  "metrics" => %{"token_reduction_pct" => 52.5, "rules_graduated_to_code" => 4}
}

assert!.(SkillDiet.validate_customer_safe(valid_diet) == :ok, "valid skill_diet_v1 passes")

assert!.(
  match?(
    {:error, _},
    SkillDiet.validate_customer_safe(Map.put(valid_diet, "compute_units_used", 1.5))
  ),
  "internal CU key blocked in skill_diet_v1"
)

# 3. Track 3 — ReviewerGauntlet routing + live ReviewerGauntletWorker
runnable_check = %{
  "command" => "python3 -c \"print('OK')\"",
  "expected_exit_code" => 0,
  "expected_assertion" => "OK"
}

trials = [
  %{
    "reviewer_id" => "rev-qwen4",
    "session_a" => %{
      "session_id" => "a1",
      "joint_status" => "broken",
      "check_reproduced_defect" => true,
      "verification_check" => runnable_check
    },
    "session_b" => %{
      "session_id" => "b1",
      "joint_status" => "cleared",
      "check_passed_on_repair" => true,
      "verification_check" => runnable_check
    }
  },
  %{
    "reviewer_id" => "rev-opus",
    "session_a" => %{
      "session_id" => "a2",
      "joint_status" => "broken",
      "check_reproduced_defect" => true,
      "verification_check" => runnable_check
    },
    "session_b" => %{
      "session_id" => "b2",
      "joint_status" => "cleared",
      "check_passed_on_repair" => true,
      "verification_check" => runnable_check
    }
  },
  %{
    "reviewer_id" => "rev-noisy",
    "session_a" => %{
      "session_id" => "a3",
      "joint_status" => "broken",
      "check_reproduced_defect" => true,
      "verification_check" => runnable_check
    },
    "session_b" => %{
      "session_id" => "b3",
      "joint_status" => "broken",
      "check_passed_on_repair" => true,
      "verification_check" => runnable_check
    }
  },
  %{
    "reviewer_id" => "rev-noisy",
    "session_a" => %{
      "session_id" => "a4",
      "joint_status" => "broken",
      "check_reproduced_defect" => true,
      "verification_check" => runnable_check
    },
    "session_b" => %{
      "session_id" => "b4",
      "joint_status" => "broken",
      "check_passed_on_repair" => true,
      "verification_check" => runnable_check
    }
  }
]

{:ok, cals, summary} =
  ReviewerGauntlet.run_trials(%{}, trials,
    cost_map_usd: %{"rev-qwen4" => 0.02, "rev-opus" => 0.12, "rev-noisy" => 0.01}
  )

assert!.("rev-noisy" in summary["retired_reviewers"], "noisy reviewer retired by gauntlet")

assert!.(
  hd(summary["recommended_routing"])["reviewer_id"] == "rev-qwen4",
  "highest utility per dollar routed first"
)

assert!.(map_size(cals) == 3, "all 3 reviewers tracked")

# Live Postgres ReviewerGauntletWorker check
actor = %SystemActor{}
slug = "gauntlet-worker-selftest-#{System.unique_integer([:positive])}"

{:ok, camp} =
  Epistemic.freeze_contract(
    %{
      slug: slug,
      track: :verifier_arena,
      goal: "Verify nightly ReviewerGauntletWorker",
      primary_metric: "reviewer_utility",
      direction: :maximize,
      promotion_bar: 0.05,
      shared_controls: %{"evaluator" => "runners/epistemic/reviewer_gauntlet.py"},
      cu_budget: 5.0
    },
    actor: actor
  )

{:ok, camp} = Epistemic.record_reviewer_calibration(camp, %{trial: hd(trials)}, actor: actor)

assert!.(
  ReviewerGauntletWorker.perform(%Oban.Job{args: %{}}) == :ok,
  "ReviewerGauntletWorker executed cleanly"
)

{:ok, events} = Epistemic.list_events_for_campaign(camp.id, actor: actor)

assert!.(
  Enum.any?(events, &(&1.actor_role == "nightly_reviewer_gauntlet")),
  "nightly gauntlet audit event recorded"
)

UpliftFactory.Repo.delete_all(
  Ecto.Query.from(e in UpliftFactory.Epistemic.Event, where: e.campaign_id == ^camp.id),
  prefix: "uplift_factory_app"
)

UpliftFactory.Repo.delete_all(
  Ecto.Query.from(c in UpliftFactory.Epistemic.Campaign, where: c.id == ^camp.id),
  prefix: "uplift_factory_app"
)

# 4. Track 4 — ManagedOrder `cloak-model-pack-v1`
assert!.(
  ManagedOrder.cloak_model_pack_offer?("cloak-model-pack-v1"),
  "cloak-model-pack-v1 recognized"
)

{:ok, pack_rb} =
  ManagedOrder.runbook(%{
    "offer" => "cloak-model-pack-v1",
    "kind" => "model",
    "model_tier" => "mid_level",
    "quote_cents" => 9_900,
    "cogs_cap_cents" => 10_000,
    "manual_started_at" => "2026-12-24T18:00:00Z",
    "success" => "2x decode speed + >=15pp domain uplift on Cloak Desktop",
    "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => 10_000}
  })

assert!.(pack_rb.managed_offer == "cloak-model-pack-v1", "cloak-model-pack-v1 runbook accepted")

total = :atomics.get(counter, 1)

IO.puts(
  "FOUR_PILLAR_ELIXIR_OK (#{total} passed; 0 failed — SkillsAudit + SkillDiet + ReviewerGauntlet + CloakModelPack)"
)

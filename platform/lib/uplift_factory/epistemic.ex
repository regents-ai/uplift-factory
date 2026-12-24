defmodule UpliftFactory.Epistemic do
  @moduledoc """
  Epistemic Search & Idea-Basin-Exit domain for Uplift Factory.

  Operationalizes the five B.6 research principles across every track (Halo,
  Writing 9B, Vercel Racing League, Yukon `mlx.fast`, Techtree 6-Lane
  Meta-Eval, and Verifier Red-Team Arena):
  1. Frozen `Campaign` contracts with explicit `:completed_nothing_survived` and
     `:completed_inconclusive` terminal states and adaptive-overfitting split
     retirement.
  2. Distant-seed waves with mandatory `first_unjustified_step` and conditional
     dead-end memory (`BasinExitEngine`).
  3. Route-around-the-claimant `Claim` verification enforcing physically
     scrubbed blind failure-mode review (`>= 2` independent reviewers) prior to
     independent fresh-agent reproduction.
  4. First-class sideways/dual breakthrough triage (`kind: :sideways_dual`).
  5. Append-only `Event` stream with Phoenix PubSub broadcasts, automated
     saturation detection (`SaturationMonitor`), and portfolio Colab CU
     allocation (`ColabBurnAllocator`).
  """

  use Ash.Domain

  resources do
    resource UpliftFactory.Epistemic.Campaign do
      define :freeze_contract, action: :freeze
      define :get_campaign, action: :read, get_by: [:id]
      define :get_campaign_by_slug, action: :read, get_by: [:slug]
      define :list_campaigns, action: :read
      define :register_split, action: :register_split
      define :record_split_access, action: :record_split_access
      define :record_wave, action: :record_wave
      define :record_dead_end, action: :record_dead_end
      define :record_cu_spend, action: :record_cu_spend
      define :record_basin_exit, action: :record_basin_exit
      define :record_decision_record, action: :record_decision_record
      define :record_incident, action: :record_incident
      define :record_reviewer_calibration, action: :record_reviewer_calibration
      define :record_curiosity_probe, action: :record_curiosity_probe
      define :record_control_upgrade, action: :record_control_upgrade
      define :saturate_and_handover, action: :saturate_and_handover
      define :finalize_campaign, action: :finalize
    end

    resource UpliftFactory.Epistemic.Claim do
      define :submit_claim, action: :submit
      define :get_claim, action: :read, get_by: [:id]
      define :list_claims, action: :read
      define :list_claims_for_campaign, action: :for_campaign, args: [:campaign_id]
      define :record_blind_review, action: :record_blind_review
      define :record_reproduction, action: :record_reproduction
    end

    resource UpliftFactory.Epistemic.Event do
      define :append_event, action: :append
      define :list_events, action: :read
      define :list_events_for_campaign, action: :for_campaign, args: [:campaign_id]
    end
  end
end

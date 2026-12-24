defmodule UpliftFactory.Factory.Runbook do
  @moduledoc """
  Declarative automation policy stored on `UpliftFactory.Factory.Job` (embedded
  JSONB, zero extra tables).

  Defaults to `:supervised` so every existing manual job behaves identically.
  When `mode: :auto`, `UpliftFactory.Factory.Autopilot` advances past human
  gates only while hard invariants hold (0 unusable intake cases, GPU estimate
  within both `max_gpu_cents` and remaining `spend_cap_cents`, zero `nop > 0`
  leaky verifiers, non-regressing final verdict, verified source weights);
  any breach records `escalation_reason` on the job instead of shipping or
  burning compute.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :mode, :atom,
      allow_nil?: false,
      default: :supervised,
      public?: true,
      constraints: [one_of: [:supervised, :auto]]

    # Present only for the customer-accepted Skills report offer, from the site.
    attribute :managed_offer, :string, public?: true
    attribute :order_success, :string, public?: true
    attribute :model_tier, :string, public?: true
    attribute :manual_started_at, :utc_datetime_usec, public?: true
    attribute :skills_pilot_offer, :string, public?: true
    attribute :skills_pilot_success, :string, public?: true
    attribute :preferred_model, :string, public?: true
    attribute :target_harness, :string, public?: true
    attribute :target_effort, :string, public?: true
    attribute :api_provider, :string, public?: true
    attribute :api_model, :string, public?: true
    attribute :evaluation_mode, :string, public?: true
    attribute :eval_hf_model, :string, public?: true
    attribute :recommended_gpu, :string, public?: true
    attribute :env_mode, :string, public?: true
    attribute :synthesize_env, :boolean, default: false, public?: true
    attribute :case_format, :string, public?: true
    attribute :repo_url, :string, public?: true
    attribute :payment_rail, :string, public?: true
    attribute :coupled_env_snapshots, :boolean, default: false, public?: true
    attribute :collateral_urls, {:array, :string}, default: [], public?: true
    attribute :input_fileverse_url, :string, public?: true

    attribute :auto_deliver, :boolean,
      allow_nil?: false,
      default: false,
      public?: true

    attribute :max_gpu_cents, :integer,
      allow_nil?: false,
      default: 500,
      public?: true,
      constraints: [min: 0]

    attribute :default_gpu, :atom,
      allow_nil?: false,
      default: :auto,
      public?: true,
      constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

    attribute :default_learning_rate, :float,
      allow_nil?: false,
      default: 0.0002,
      public?: true,
      constraints: [greater_than: 0.0]

    attribute :default_training_mode, :atom,
      allow_nil?: false,
      default: :sft,
      public?: true,
      constraints: [one_of: [:sft, :rl]]
  end
end

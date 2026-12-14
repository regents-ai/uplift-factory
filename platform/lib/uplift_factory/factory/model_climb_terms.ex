defmodule UpliftFactory.Factory.ModelClimbTerms do
  @moduledoc """
  What a Model-Climb job must show, as agreed before execution runs: the
  hypothesis statement, competition track (`:weights` surgical null-space RLVR,
  `:architecture` capacity-packing & STE-W8A8 calibration, or `:inference`
  training-free routing, recurrence & speculative optimization with blind
  placebo controls), execution backend
  (`:local` deterministic verification or `:colab` NVIDIA GPU), optional Colab
  GPU tier and `max_cu` hard brake, rollout token budget (`rollout_max_tokens`,
  defaulting to 4096 to avoid long-CoT math truncation), minimum improvement
  bar, significance level, and who agreed and when.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. Once
  recorded it never changes: a changed agreement is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true

    attribute :track, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: [:weights, :architecture, :inference]]

    attribute :backend, :atom,
      allow_nil?: false,
      default: :local,
      public?: true,
      constraints: [one_of: [:local, :colab]]

    attribute :gpu, :atom,
      public?: true,
      constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

    attribute :max_cu, :float,
      allow_nil?: false,
      default: 60.0,
      public?: true,
      constraints: [greater_than: 0.0]

    attribute :rollout_max_tokens, :integer,
      allow_nil?: false,
      default: 4096,
      public?: true,
      constraints: [min: 512]

    attribute :recipe_dir, :string, public?: true

    attribute :improvement_bar, :float,
      allow_nil?: false,
      default: 0.0,
      public?: true,
      constraints: [min: 0.0]

    attribute :level, :float,
      allow_nil?: false,
      default: 0.05,
      public?: true,
      constraints: [greater_than: 0.0, less_than: 1.0]

    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

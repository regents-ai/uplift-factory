defmodule UpliftFactory.Factory.TrainingApproval do
  @moduledoc """
  A person's approval of a model job's training, given once its training plan
  is written: the learning rate training runs at, which the plan leaves to
  prime-rl's default, who approved and when. Training runs on this machine
  (`UpliftFactory.Factory.Training`), on the plan the job wrote, and costs
  nothing.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. Once
  recorded it never changes: training again is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :learning_rate, :float,
      allow_nil?: false,
      public?: true,
      constraints: [greater_than: 0.0]

    attribute :backend, :atom,
      allow_nil?: false,
      default: :local,
      public?: true,
      constraints: [one_of: [:local, :colab]]

    attribute :gpu, :atom,
      public?: true,
      constraints: [one_of: [:auto, :L4, :G4, :A100, :H100]]

    attribute :mode, :atom,
      allow_nil?: false,
      default: :sft,
      public?: true,
      constraints: [one_of: [:sft, :rl]]

    attribute :optimizer, :atom,
      allow_nil?: false,
      default: :adamw,
      public?: true,
      constraints: [one_of: [:adamw, :muon]]

    attribute :approved_by, :string, allow_nil?: false, public?: true
    attribute :approved_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

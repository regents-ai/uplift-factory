defmodule UpliftFactory.Factory.ForecastTerms do
  @moduledoc """
  What a forecasting job must show, as agreed with its customer before any
  walk-forward evaluation runs: the statement of what the forecast is for,
  the baseline and candidate models (both checked against the commercial license
  allowlist), forecast horizon, season length, number of rolling origins, origin
  step size, temporal cutoff ratio, minimum relative CRPS improvement bar,
  significance level, and who agreed and when.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. Once
  recorded it never changes: a changed agreement is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true
    attribute :baseline_model, :string, allow_nil?: false, public?: true
    attribute :candidate_model, :string, allow_nil?: false, public?: true

    attribute :horizon, :integer,
      allow_nil?: false,
      default: 7,
      public?: true,
      constraints: [min: 1]

    attribute :season_length, :integer,
      allow_nil?: false,
      default: 7,
      public?: true,
      constraints: [min: 1]

    attribute :n_origins, :integer,
      allow_nil?: false,
      default: 20,
      public?: true,
      constraints: [min: 2]

    attribute :step_size, :integer,
      allow_nil?: false,
      default: 3,
      public?: true,
      constraints: [min: 1]

    attribute :cutoff_ratio, :float,
      allow_nil?: false,
      default: 0.7,
      public?: true,
      constraints: [min: 0.2, max: 0.9]

    attribute :improvement_bar, :float,
      allow_nil?: false,
      default: 0.05,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :level, :float,
      allow_nil?: false,
      default: 0.05,
      public?: true,
      constraints: [greater_than: 0.0, less_than: 1.0]

    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

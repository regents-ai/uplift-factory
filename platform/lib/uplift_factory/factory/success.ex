defmodule UpliftFactory.Factory.Success do
  @moduledoc """
  What success means for a job, as agreed with its customer before anything is
  changed: a short statement; the pass bar (the share of the final measurement's
  attempts that must pass, from 0 to 1); how many times each task is asked in
  every measurement (`repeats`, the same in every arm); who agreed and when.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. A
  Skill job also agrees the split of its cases and the rules its selection and
  final test follow (`UpliftFactory.Factory.SkillTerms`) at the same time. Once recorded it never changes: a changed agreement is a new
  job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true

    attribute :pass_bar, :float,
      allow_nil?: false,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :repeats, :integer, allow_nil?: false, public?: true, constraints: [min: 1]

    attribute :scorer, :atom,
      allow_nil?: false,
      default: :exact,
      public?: true,
      constraints: [one_of: [:exact, :local_judge, :brier, :crps]]

    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

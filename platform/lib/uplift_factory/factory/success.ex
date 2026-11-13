defmodule UpliftFactory.Factory.Success do
  @moduledoc """
  What success means for a job, as agreed with its customer before anything is
  changed: a short statement; two sets of tasks, each a folder taken into the
  workspace (relative to it): the learning tasks, which the improvement may
  learn from, and the unseen tasks, kept for the final test alone; the pass bar
  (the share of the unseen tasks the Skill must solve, from 0 to 1); who agreed
  and when.

  Kept on its job (`UpliftFactory.Factory.Job`, `:agree`), all of it or none of
  it. Once recorded it never changes: a changed agreement is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true
    attribute :learning_tasks, :string, allow_nil?: false, public?: true
    attribute :unseen_tasks, :string, allow_nil?: false, public?: true

    attribute :pass_bar, :float,
      allow_nil?: false,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

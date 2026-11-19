defmodule UpliftFactory.Factory.Coverage do
  @moduledoc """
  What an environment job must deliver, as agreed with its customer before any
  task is made: what the environment must cover (`statement`), how many tasks
  it holds (`tasks`), the bar for a sound task (`sound_bar`: its known-good
  solution scores at least this reward, from 0 to 1, and an empty or wrong
  attempt scores below it), how many times each task is asked in its baseline
  (`repeats`), whether the baseline uses one reply or multi-turn command
  feedback, and who agreed and when.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. Once
  recorded it never changes: a changed agreement is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true
    attribute :tasks, :integer, allow_nil?: false, public?: true, constraints: [min: 1]

    attribute :sound_bar, :float,
      allow_nil?: false,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :repeats, :integer, allow_nil?: false, public?: true, constraints: [min: 1]

    attribute :baseline_mode, :atom,
      allow_nil?: false,
      public?: true,
      default: :one_reply,
      constraints: [one_of: [:one_reply, :multi_turn]]

    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

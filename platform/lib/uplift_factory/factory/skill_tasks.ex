defmodule UpliftFactory.Factory.SkillTasks do
  @moduledoc """
  The two task sets a Skill job agrees with its success
  (`UpliftFactory.Factory.Success`), each a folder taken into the workspace
  (relative to it): the learning tasks, the only ones the improvement may learn
  from, and the unseen tasks, kept for the baseline and the final test alone.

  Kept on its job (`UpliftFactory.Factory.Job`, `:agree_skill`) with its agreement,
  and like it, never changed.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :learning, :string, allow_nil?: false, public?: true
    attribute :unseen, :string, allow_nil?: false, public?: true
  end
end

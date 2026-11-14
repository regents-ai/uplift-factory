defmodule UpliftFactory.Factory.CaseRevision do
  @moduledoc """
  One revision of a Skill job's cases while its scoring check holds the job
  (`UpliftFactory.Factory.Job`, `:revise_cases`): the cases whose answer or
  wrong answer was fixed, the cases dropped and why, who revised them and when.
  A dropped case leaves its set for good, its file kept apart in the job's
  intake (`dropped-cases/`); the split agreed (`UpliftFactory.Factory.SkillTerms`)
  is left as it was. Kept on its job in order, and never changed.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :fixed, {:array, :string}, allow_nil?: false, default: [], public?: true
    attribute :dropped, {:array, :string}, allow_nil?: false, default: [], public?: true
    attribute :reason, :string, public?: true
    attribute :revised_by, :string, allow_nil?: false, public?: true
    attribute :revised_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end

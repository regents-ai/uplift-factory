defmodule UpliftFactory.Factory.Review do
  @moduledoc """
  An eval job's case review, recorded after its success is agreed and before
  anything is built: who reviewed the cases and when, their notes, if any, and
  the cases they rejected (by id). A rejected case is left out of the build,
  and the job's report lists it.

  Kept on its job (`UpliftFactory.Factory.Job`). Once recorded it never
  changes: a changed review is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :reviewed_by, :string, allow_nil?: false, public?: true
    attribute :reviewed_at, :utc_datetime_usec, allow_nil?: false, public?: true
    attribute :notes, :string, public?: true

    attribute :rejected, {:array, :string},
      allow_nil?: false,
      default: [],
      public?: true
  end
end

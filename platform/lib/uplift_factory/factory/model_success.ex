defmodule UpliftFactory.Factory.ModelSuccess do
  @moduledoc """
  What success means for a model job, as agreed with its customer before
  anything is measured or trained. A model job asks two questions, each with its
  own bar:

  - training (`training_bar`): after training, the candidate model solves at
    least this share more of the held-out attempts than it did before, by more
    than chance;
  - replacement (`replacement_bar`): the trained candidate solves at least this
    share of the held-out attempts, the bar for it to replace the reference.

  It names the small model to train (`candidate_model`, as Ollama serves it on
  this machine, and `candidate_weights`, the Hugging Face repository training
  would start from), the model it would replace (`reference_model`), how many
  times each case is asked in every measurement (`repeats`) and who agreed and
  when. It also records the split of the cases, made once when it is agreed:
  the cases training may use (`training_cases`) and those held out to measure it
  (`held_out_cases`), by id. No held-out case is ever given to a step that
  prepares training.

  Kept on its job (`UpliftFactory.Factory.Job`), all of it or none of it. Once
  recorded it never changes: a changed agreement is a new job.
  """

  use Ash.Resource, data_layer: :embedded

  attributes do
    attribute :statement, :string, allow_nil?: false, public?: true
    attribute :candidate_model, :string, allow_nil?: false, public?: true
    attribute :candidate_weights, :string, allow_nil?: false, public?: true
    attribute :reference_model, :string, allow_nil?: false, public?: true

    attribute :training_bar, :float,
      allow_nil?: false,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :replacement_bar, :float,
      allow_nil?: false,
      public?: true,
      constraints: [min: 0.0, max: 1.0]

    attribute :repeats, :integer, allow_nil?: false, public?: true, constraints: [min: 1]
    attribute :training_cases, {:array, :string}, allow_nil?: false, public?: true
    attribute :held_out_cases, {:array, :string}, allow_nil?: false, public?: true
    attribute :agreed_by, :string, allow_nil?: false, public?: true
    attribute :agreed_at, :utc_datetime_usec, allow_nil?: false, public?: true
  end
end
